#!/usr/bin/env python3
"""Deterministic fail-closed redactor and zero-leak gate for UX fails log.

Reads raw private markdown/index artifacts, scrubs sensitive paths, hosts,
network/credential tokens, financial amounts, and private denylist entities
into `[REDACTED_<CATEGORY>]` markers, writes public redacted artifacts, and
verifies zero leak hits across every file in the public repository.
"""
from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

DEFAULT_STATE_DIR = Path.home() / ".local" / "state" / "atlas-ux-feedback"
DEFAULT_RAW_LOG = DEFAULT_STATE_DIR / "google_ux_fails_log.md"
DEFAULT_RAW_INDEX = DEFAULT_STATE_DIR / "google_ux_fails_index.json"
DEFAULT_DENYLIST = DEFAULT_STATE_DIR / "private_redaction_denylist.json"
ENV_DENYLIST = "UX_FAILS_DENYLIST"

PUBLIC_LOG_NAME = "UX_FAILS_LOG.md"
PUBLIC_INDEX_NAME = "ux_fails_index.json"

TEXT_SCAN_SUFFIXES = {".md", ".json", ".py", ".txt", ".yml", ".yaml", ".toml"}
EXCLUDED_DIRS = {".git", "__pycache__", ".pytest_cache"}


@dataclasses.dataclass(frozen=True)
class RedactionRule:
    """Single compiled redaction and leak-scan rule."""

    rule_id: str
    category: str
    pattern: re.Pattern[str]
    source: str

    @property
    def replacement(self) -> str:
        return f"[REDACTED_{self.category}]"


def _build_structural_rules() -> list[RedactionRule]:
    specs: list[tuple[str, str, str, int]] = [
        (
            "struct_token",
            "TOKEN",
            r"(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
            r"sk-[A-Za-z0-9_-]{16,}|AIza[0-9A-Za-z_-]{20,}|"
            r"xox[baprs]-[A-Za-z0-9-]{10,}|Bearer\s+[A-Za-z0-9._-]{12,})",
            0,
        ),
        (
            "struct_ssh_fingerprint",
            "SSH_FINGERPRINT",
            r"(?:SHA256:[A-Za-z0-9+/=]{20,}|MD5:(?:[0-9a-fA-F]{2}:){15}[0-9a-fA-F]{2})",
            0,
        ),
        (
            "struct_email",
            "EMAIL",
            r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
            0,
        ),
        (
            "struct_local_path",
            "PATH",
            r"(?:file://)?/(?:home|mnt|tmp|opt|var|etc|root)/[^\s\)\]`>,;\"']+",
            0,
        ),
        (
            "struct_ipv4",
            "IP",
            r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b",
            0,
        ),
        (
            "struct_discord_id",
            "DISCORD_ID",
            r"\b\d{17,19}\b",
            0,
        ),
        (
            "struct_amount",
            "AMOUNT",
            r"\$[0-9][0-9,.]*(?:\s*[kKmMbB])?\+?",
            0,
        ),
    ]
    return [
        RedactionRule(
            rule_id=rule_id,
            category=category,
            pattern=re.compile(raw_pat, flags),
            source="structural",
        )
        for rule_id, category, raw_pat, flags in specs
    ]


def load_denylist_rules(denylist_path: Path) -> list[RedactionRule]:
    """Load private entity rules fail-closed from a JSON denylist file."""
    if not denylist_path.exists():
        raise FileNotFoundError(f"Private redaction denylist not found: {denylist_path}")
    data = json.loads(denylist_path.read_text(encoding="utf-8"))
    raw_rules = data.get("rules")
    if not isinstance(raw_rules, list) or not raw_rules:
        raise ValueError(f"Denylist must contain a non-empty 'rules' list: {denylist_path}")

    rules: list[RedactionRule] = []
    for idx, item in enumerate(raw_rules):
        if not isinstance(item, dict):
            raise ValueError(f"Invalid denylist rule at index {idx}")
        rule_id = str(item.get("id") or f"private_{idx}")
        category = str(item.get("category") or "ENTITY").upper()
        raw_pattern = item.get("pattern")
        if not isinstance(raw_pattern, str) or not raw_pattern:
            raise ValueError(f"Empty pattern in denylist rule {rule_id!r}")
        is_regex = bool(item.get("regex", False))
        ignore_case = bool(item.get("ignore_case", True))
        regex_text = raw_pattern if is_regex else rf"\b{re.escape(raw_pattern)}\b"
        flags = re.IGNORECASE if ignore_case else 0
        rules.append(
            RedactionRule(
                rule_id=rule_id,
                category=category,
                pattern=re.compile(regex_text, flags),
                source="denylist",
            )
        )
    return rules


def build_rules(denylist_path: Path) -> list[RedactionRule]:
    """Return ordered structural + private denylist rules."""
    return _build_structural_rules() + load_denylist_rules(denylist_path)


def redact_text(text: str, rules: list[RedactionRule]) -> str:
    """Apply all redaction rules deterministically in order."""
    out = text
    for rule in rules:
        out = rule.pattern.sub(rule.replacement, out)
    return out


def redact_json_value(value: Any, rules: list[RedactionRule]) -> Any:
    """Recursively redact all string values inside parsed JSON."""
    if isinstance(value, str):
        return redact_text(value, rules)
    if isinstance(value, list):
        return [redact_json_value(v, rules) for v in value]
    if isinstance(value, dict):
        return {redact_text(str(k), rules): redact_json_value(v, rules) for k, v in value.items()}
    return value


def scan_text_for_leaks(
    text: str,
    rules: list[RedactionRule],
    *,
    rel_path: str = "<text>",
) -> list[dict[str, Any]]:
    """Return list of rule violations found in text (empty list == zero leaks)."""
    hits: list[dict[str, Any]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        for rule in rules:
            for m in rule.pattern.finditer(line):
                hits.append(
                    {
                        "file": rel_path,
                        "line": line_no,
                        "rule_id": rule.rule_id,
                        "category": rule.category,
                        "source": rule.source,
                        "span": [m.start(), m.end()],
                    }
                )
    return hits


def iter_repo_scan_files(repo_root: Path) -> list[Path]:
    """Collect all trackable text files inside repo_root (excluding .git and caches)."""
    files: list[Path] = []
    for path in sorted(repo_root.rglob("*")):
        if any(part in EXCLUDED_DIRS for part in path.parts):
            continue
        if path.is_file() and (path.suffix in TEXT_SCAN_SUFFIXES or path.name == ".gitignore"):
            files.append(path)
    return files


def scan_repo_for_leaks(repo_root: Path, rules: list[RedactionRule]) -> list[dict[str, Any]]:
    """Scan every trackable file in repo_root against all structural and denylist rules."""
    all_hits: list[dict[str, Any]] = []
    for path in iter_repo_scan_files(repo_root):
        rel = str(path.relative_to(repo_root))
        content = path.read_text(encoding="utf-8")
        all_hits.extend(scan_text_for_leaks(content, rules, rel_path=rel))
    return all_hits


def sync_public_repo(
    *,
    raw_log_path: Path,
    raw_index_path: Path,
    denylist_path: Path,
    repo_root: Path,
) -> dict[str, Any]:
    """Redact raw log + index into repo_root and fail-closed on any leak hit."""
    if not raw_log_path.is_file():
        raise FileNotFoundError(f"Raw log not found: {raw_log_path}")
    if not raw_index_path.is_file():
        raise FileNotFoundError(f"Raw index not found: {raw_index_path}")

    rules = build_rules(denylist_path)

    raw_log_text = raw_log_path.read_text(encoding="utf-8")
    raw_index_data = json.loads(raw_index_path.read_text(encoding="utf-8"))

    redacted_log = redact_text(raw_log_text, rules)
    redacted_index = redact_json_value(raw_index_data, rules)
    redacted_index["redacted"] = True
    redacted_index["public_log_file"] = PUBLIC_LOG_NAME
    redacted_index_text = json.dumps(redacted_index, indent=2, ensure_ascii=True) + "\n"

    public_log_path = repo_root / PUBLIC_LOG_NAME
    public_index_path = repo_root / PUBLIC_INDEX_NAME
    public_log_path.write_text(redacted_log, encoding="utf-8")
    public_index_path.write_text(redacted_index_text, encoding="utf-8")

    # Second-pass fail-closed check across every file in the public repo.
    leak_hits = scan_repo_for_leaks(repo_root, rules)
    episodes = redacted_index.get("episodes", [])
    result = {
        "schema": "atlas_ux_fails_sync/v1",
        "repo_root": str(repo_root),
        "episodes_count": len(episodes) if isinstance(episodes, list) else 0,
        "public_log_sha256": hashlib.sha256(redacted_log.encode("utf-8")).hexdigest(),
        "public_index_sha256": hashlib.sha256(redacted_index_text.encode("utf-8")).hexdigest(),
        "files_scanned": len(iter_repo_scan_files(repo_root)),
        "leak_hits_count": len(leak_hits),
        "leak_hits": leak_hits,
    }
    if leak_hits:
        raise RuntimeError(
            f"Fail-closed zero-leak gate blocked sync: {len(leak_hits)} hit(s): "
            + json.dumps(leak_hits[:10], ensure_ascii=True)
        )
    return result


def resolve_denylist_path(cli_arg: Path | None) -> Path:
    if cli_arg is not None:
        return cli_arg
    env_val = os.environ.get(ENV_DENYLIST, "").strip()
    if env_val:
        return Path(env_val)
    return DEFAULT_DENYLIST


def main(argv: list[str] | None = None) -> int:
    repo_default = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(
        prog="redact_and_sync",
        description="Deterministic fail-closed UX fails redactor and zero-leak verifier",
    )
    ap.add_argument("--raw-log", type=Path, default=DEFAULT_RAW_LOG)
    ap.add_argument("--raw-index", type=Path, default=DEFAULT_RAW_INDEX)
    ap.add_argument("--denylist", type=Path, default=None)
    ap.add_argument("--repo-root", type=Path, default=repo_default)
    ap.add_argument(
        "--scan-only",
        action="store_true",
        help="Run zero-leak scanner on existing repo files without regenerating outputs",
    )
    args = ap.parse_args(argv)

    denylist_path = resolve_denylist_path(args.denylist)
    if args.scan_only:
        rules = build_rules(denylist_path)
        hits = scan_repo_for_leaks(args.repo_root, rules)
        report = {
            "schema": "atlas_ux_fails_scan/v1",
            "repo_root": str(args.repo_root),
            "files_scanned": len(iter_repo_scan_files(args.repo_root)),
            "leak_hits_count": len(hits),
            "leak_hits": hits,
        }
        print(json.dumps(report, indent=2, ensure_ascii=True))
        return 0 if not hits else 2

    res = sync_public_repo(
        raw_log_path=args.raw_log,
        raw_index_path=args.raw_index,
        denylist_path=denylist_path,
        repo_root=args.repo_root,
    )
    print(json.dumps(res, indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
