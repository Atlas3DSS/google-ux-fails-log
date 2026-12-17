#!/usr/bin/env python3
"""Live-append CLI for the private raw UX fails log and public redacted repo.

Appends a new episode to the private 0600 markdown log and index, runs the
fail-closed deterministic redactor + zero-leak gate into the public repository,
and commits + pushes on zero leaks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import redact_and_sync as RS  # noqa: E402


def _atomic_write_0600(target: Path, content: str) -> None:
    """Write content atomically preserving strict 0600 permissions."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{target.name}.",
        dir=str(target.parent),
    )
    tmp_path = Path(tmp_name)
    try:
        os.chmod(tmp_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, target)
        os.chmod(target, 0o600)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise


def _parse_line_range(raw: str | None) -> list[int]:
    if not raw:
        return [0, 0]
    cleaned = raw.replace("..", ",").replace("-", ",").replace(":", ",")
    parts = [p.strip() for p in cleaned.split(",") if p.strip()]
    if len(parts) != 2:
        raise ValueError(f"Expected two integers for --line-range, got {raw!r}")
    return [int(parts[0]), int(parts[1])]


def _parse_anchor_lines(raw: str | None) -> list[int]:
    if not raw:
        return []
    return [int(p.strip()) for p in raw.split(",") if p.strip()]


def _update_markdown_log(
    raw_text: str,
    *,
    episode_id: str,
    episodes_logged: int,
    next_episode_number: int,
    conv_id: str,
    conv_short: str,
    timestamp: str,
    line_range: list[int],
    anchor_lines: list[int],
    tag: str,
    summary: str,
    body: str,
) -> str:
    updated = re.sub(
        r"(?m)^episodes_logged:\s*\d+\s*$",
        f"episodes_logged: {episodes_logged}",
        raw_text,
        count=1,
    )
    updated = re.sub(
        r"(?m)^next_episode_number:\s*\d+\s*$",
        f"next_episode_number: {next_episode_number}",
        updated,
        count=1,
    )
    range_str = f"{line_range[0]}..{line_range[1]}"
    clean_summary = summary.replace("|", "/").strip()
    table_row = (
        f"| `{episode_id}` | `{timestamp}` | `{conv_short}` | "
        f"`{range_str}` | `{tag}` | {clean_summary} |\n"
    )
    marker = "\n## Chronological Windowed Episodes"
    if marker in updated:
        updated = updated.replace(marker, f"{table_row}{marker}", 1)
    else:
        updated = updated.rstrip("\n") + "\n" + table_row

    section = (
        f"\n### {episode_id} — `{conv_short}` (`{timestamp}` | lines `{range_str}`)\n\n"
        f"- **Conversation ID:** `{conv_id}`\n"
        f"- **Anchor Lines:** `{anchor_lines}`\n"
        f"- **Tag:** `{tag}`\n\n"
        f"```text\n{body.strip()}\n```\n"
    )
    return updated.rstrip("\n") + "\n" + section


def append_episode(
    *,
    raw_log_path: Path,
    raw_index_path: Path,
    denylist_path: Path,
    repo_root: Path,
    tag: str,
    summary: str,
    body: str,
    conversation_id: str = "manual",
    timestamp: str | None = None,
    line_range: list[int] | None = None,
    anchor_lines: list[int] | None = None,
    commit: bool = True,
    push: bool = True,
) -> dict[str, Any]:
    """Append an episode to private raw files, redact/sync public repo, and optionally commit/push."""
    if not raw_log_path.is_file() or not raw_index_path.is_file():
        raise FileNotFoundError("Private raw log/index files must exist before appending.")
    if not body.strip():
        raise ValueError("Episode body cannot be empty.")

    rules = RS.build_rules(denylist_path)

    index_data = json.loads(raw_index_path.read_text(encoding="utf-8"))
    next_num = int(index_data.get("next_episode_number") or (len(index_data.get("episodes", [])) + 1))
    episode_id = f"UX-FAIL-{next_num:03d}"
    ts = timestamp or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lr = line_range if line_range is not None else [0, 0]
    anchors = anchor_lines if anchor_lines is not None else []
    conv_short = conversation_id[:8] if conversation_id else "manual"

    raw_text = raw_log_path.read_text(encoding="utf-8")
    new_episodes_count = len(index_data.get("episodes", [])) + 1
    new_next_num = next_num + 1

    updated_md = _update_markdown_log(
        raw_text,
        episode_id=episode_id,
        episodes_logged=new_episodes_count,
        next_episode_number=new_next_num,
        conv_id=conversation_id,
        conv_short=conv_short,
        timestamp=ts,
        line_range=lr,
        anchor_lines=anchors,
        tag=tag,
        summary=summary,
        body=body,
    )
    new_log_sha = hashlib.sha256(updated_md.encode("utf-8")).hexdigest()

    episode_entry = {
        "id": episode_id,
        "conversation_id": conversation_id,
        "conv_short": conv_short,
        "timestamp": ts,
        "line_range": lr,
        "anchor_lines": anchors,
        "tag": tag,
        "summary": summary.strip(),
    }
    index_data.setdefault("episodes", []).append(episode_entry)
    index_data["episodes_count"] = len(index_data["episodes"])
    index_data["next_episode_number"] = new_next_num
    index_data["log_sha256"] = new_log_sha

    updated_index_text = json.dumps(index_data, indent=2, ensure_ascii=True) + "\n"

    _atomic_write_0600(raw_log_path, updated_md)
    _atomic_write_0600(raw_index_path, updated_index_text)

    sync_res = RS.sync_public_repo(
        raw_log_path=raw_log_path,
        raw_index_path=raw_index_path,
        denylist_path=denylist_path,
        repo_root=repo_root,
    )

    commit_sha: str | None = None
    pushed = False
    if commit:
        redacted_summary = RS.redact_text(summary.strip(), rules)
        subprocess.run(
            ["git", "add", RS.PUBLIC_LOG_NAME, RS.PUBLIC_INDEX_NAME],
            cwd=str(repo_root),
            check=True,
        )
        diff_proc = subprocess.run(
            ["git", "diff", "--cached", "--quiet"],
            cwd=str(repo_root),
        )
        if diff_proc.returncode != 0:
            subprocess.run(
                ["git", "commit", "-m", f"Append {episode_id}: {redacted_summary[:72]}"],
                cwd=str(repo_root),
                check=True,
            )
            commit_sha = subprocess.check_output(
                ["git", "rev-parse", "HEAD"],
                cwd=str(repo_root),
                text=True,
            ).strip()
            if push:
                subprocess.run(
                    ["git", "push", "origin", "main"],
                    cwd=str(repo_root),
                    check=True,
                )
                pushed = True

    return {
        "schema": "atlas_ux_fails_append/v1",
        "episode_id": episode_id,
        "raw_log_sha256": new_log_sha,
        "sync": sync_res,
        "commit_sha": commit_sha,
        "pushed": pushed,
    }


def main(argv: list[str] | None = None) -> int:
    repo_default = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(
        prog="ux-fail-append",
        description="Append a new UX fail episode privately and sync/push redacted repo",
    )
    ap.add_argument("--tag", required=True, help="Failure category tag")
    ap.add_argument("--summary", required=True, help="One-line summary")
    ap.add_argument("--conversation-id", default="manual")
    ap.add_argument("--timestamp", default=None, help="ISO-8601 UTC timestamp")
    ap.add_argument("--line-range", default=None, help="Line range like '100..120'")
    ap.add_argument("--anchor-lines", default=None, help="Comma-separated anchor line numbers")
    src = ap.add_mutually_exclusive_group()
    src.add_argument("--body", default=None, help="Inline episode text")
    src.add_argument("--body-file", type=Path, default=None, help="File containing episode text")
    ap.add_argument("--raw-log", type=Path, default=RS.DEFAULT_RAW_LOG)
    ap.add_argument("--raw-index", type=Path, default=RS.DEFAULT_RAW_INDEX)
    ap.add_argument("--denylist", type=Path, default=None)
    ap.add_argument("--repo-root", type=Path, default=repo_default)
    ap.add_argument("--no-commit", action="store_true")
    ap.add_argument("--no-push", action="store_true")
    args = ap.parse_args(argv)

    if args.body is not None:
        body = args.body
    elif args.body_file is not None:
        body = args.body_file.read_text(encoding="utf-8")
    else:
        body = sys.stdin.read()

    denylist_path = RS.resolve_denylist_path(args.denylist)
    res = append_episode(
        raw_log_path=args.raw_log,
        raw_index_path=args.raw_index,
        denylist_path=denylist_path,
        repo_root=args.repo_root,
        tag=args.tag,
        summary=args.summary,
        body=body,
        conversation_id=args.conversation_id,
        timestamp=args.timestamp,
        line_range=_parse_line_range(args.line_range),
        anchor_lines=_parse_anchor_lines(args.anchor_lines),
        commit=not args.no_commit,
        push=not args.no_push,
    )
    print(json.dumps(res, indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
