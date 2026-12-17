#!/usr/bin/env python3
"""Deterministic unit tests for UX fails redactor, zero-leak gate, and append CLI."""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import append_ux_fail as AUF  # noqa: E402
import redact_and_sync as RS  # noqa: E402

SYNTHETIC_DENYLIST = {
    "schema": "synthetic_test_denylist/v1",
    "rules": [
        {"id": "host_alpha", "pattern": "alpha-node", "category": "HOST", "regex": False, "ignore_case": True},
        {"id": "vendor_acme", "pattern": "VendorAcme", "category": "VENDOR", "regex": False, "ignore_case": True},
        {"id": "person_bob", "pattern": "ExamplePerson", "category": "PERSON", "regex": False, "ignore_case": True},
        {"id": "handle_zeta", "pattern": "ZetaHandle", "category": "HANDLE", "regex": False, "ignore_case": True},
    ],
}

SYNTHETIC_PATH_1 = "file://" + "/home/" + "alice/secret/file.py"
SYNTHETIC_PATH_2 = "/mnt/" + "storage/archive/item.bin"
SYNTHETIC_PATH_3 = "/mnt/" + "nvme/weights/model.bin"
SYNTHETIC_PATH_4 = "/home/" + "alice/.local/state/ux/raw_log.md"
SYNTHETIC_PATH_5 = "/home/" + "alice/.state/transcript.jsonl"
SYNTHETIC_PATH_6 = "/home/" + "alice/work/test.py"
SYNTHETIC_IP = "192.0" + ".2.42"
SYNTHETIC_EMAIL = "alice" + "@example.com"
SYNTHETIC_DISCORD = "123456789" + "012345678"
SYNTHETIC_AMT_1 = "$" + "123k"
SYNTHETIC_AMT_2 = "$" + "9,876.54"
SYNTHETIC_AMT_3 = "$" + "4.2k"
SYNTHETIC_AMT_4 = "$" + "7M"
SYNTHETIC_AMT_5 = "$" + "88k"
SYNTHETIC_TOKEN = "ghp_" + "abcdefghijklmnopqrstuvwxyz123456"
SYNTHETIC_SSH = "SHA" + "256:AbCdEfGhIjKlMnOpQrStUvWxYz0123456789abcdef0"

SYNTHETIC_RAW_MD = (
    "---\n"
    "schema: atlas_google_ux_fails_log/v1\n"
    "append_only: true\n"
    "episodes_logged: 1\n"
    "next_episode_number: 2\n"
    "---\n\n"
    "# UX Fails Log\n\n"
    "## Summary Index Table\n\n"
    "| Episode ID | Timestamp | Conv Short | Line Range | Tag | Summary |\n"
    "|---|---|---|---|---|---|\n"
    "| `UX-FAIL-001` | `2026-01-01T00:00:00Z` | `11111111` | `10..20` | `GUARDRAIL_FALSE_POSITIVE` | Synthetic episode |\n\n"
    "## Chronological Windowed Episodes\n\n"
    "### UX-FAIL-001 — `11111111` (`2026-01-01T00:00:00Z` | lines `10..20`)\n\n"
    "- **Conversation ID:** `11111111-2222-3333-4444-555555555555`\n"
    "- **Anchor Lines:** `[15]`\n"
    "- **Tag:** `GUARDRAIL_FALSE_POSITIVE`\n\n"
    "```text\n"
    f"Check {SYNTHETIC_PATH_1} and {SYNTHETIC_PATH_2} on alpha-node ({SYNTHETIC_IP}).\n"
    f"Contact ExamplePerson at {SYNTHETIC_EMAIL} or discord {SYNTHETIC_DISCORD} "
    f"about VendorAcme ({SYNTHETIC_AMT_1} / {SYNTHETIC_AMT_2} / {SYNTHETIC_AMT_3} / {SYNTHETIC_AMT_4}).\n"
    f"Token {SYNTHETIC_TOKEN} and {SYNTHETIC_SSH}.\n"
    f"Handle ZetaHandle noted {SYNTHETIC_PATH_3}.\n"
    "```\n"
)

SYNTHETIC_RAW_INDEX = {
    "schema": "atlas_google_ux_fails_index/v1",
    "append_only": True,
    "log_path": SYNTHETIC_PATH_4,
    "log_sha256": "0" * 64,
    "next_episode_number": 2,
    "episodes_count": 1,
    "scanned_transcripts": [
        {
            "uuid": "11111111-2222-3333-4444-555555555555",
            "path": SYNTHETIC_PATH_5,
            "sha256": "1" * 64,
        }
    ],
    "episodes": [
        {
            "id": "UX-FAIL-001",
            "conversation_id": "11111111-2222-3333-4444-555555555555",
            "conv_short": "11111111",
            "timestamp": "2026-01-01T00:00:00Z",
            "line_range": [10, 20],
            "anchor_lines": [15],
            "tag": "GUARDRAIL_FALSE_POSITIVE",
            "summary": "Synthetic episode from ExamplePerson",
        }
    ],
}


class TestRedactorAndLiveAppend(unittest.TestCase):
    def test_01_fail_closed_when_denylist_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "missing_denylist.json"
            with self.assertRaises(FileNotFoundError):
                RS.load_denylist_rules(missing)

    def test_02_structural_and_denylist_redaction_zero_leaks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            denylist_path = td_path / "denylist.json"
            denylist_path.write_text(json.dumps(SYNTHETIC_DENYLIST), encoding="utf-8")
            rules = RS.build_rules(denylist_path)

            redacted = RS.redact_text(SYNTHETIC_RAW_MD, rules)
            self.assertIn("[REDACTED_PATH]", redacted)
            self.assertIn("[REDACTED_HOST]", redacted)
            self.assertIn("[REDACTED_IP]", redacted)
            self.assertIn("[REDACTED_EMAIL]", redacted)
            self.assertIn("[REDACTED_DISCORD_ID]", redacted)
            self.assertIn("[REDACTED_VENDOR]", redacted)
            self.assertIn("[REDACTED_PERSON]", redacted)
            self.assertIn("[REDACTED_HANDLE]", redacted)
            self.assertIn("[REDACTED_AMOUNT]", redacted)
            self.assertIn("[REDACTED_TOKEN]", redacted)
            self.assertIn("[REDACTED_SSH_FINGERPRINT]", redacted)

            for forbidden in (
                "/home/" + "alice",
                "/mnt/" + "storage",
                "/mnt/" + "nvme",
                "alpha-node",
                SYNTHETIC_IP,
                SYNTHETIC_EMAIL,
                SYNTHETIC_DISCORD,
                "VendorAcme",
                "ExamplePerson",
                "ZetaHandle",
                SYNTHETIC_AMT_1,
                SYNTHETIC_AMT_2,
                SYNTHETIC_AMT_3,
                SYNTHETIC_AMT_4,
                SYNTHETIC_TOKEN,
            ):
                self.assertNotIn(forbidden, redacted)

            hits = RS.scan_text_for_leaks(redacted, rules)
            self.assertEqual(hits, [])

    def test_03_sync_public_repo_is_deterministic_and_scans_all_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            raw_dir = td_path / "raw"
            pub_dir = td_path / "pub"
            raw_dir.mkdir()
            pub_dir.mkdir()
            raw_log = raw_dir / "raw.md"
            raw_idx = raw_dir / "raw.json"
            denylist = raw_dir / "denylist.json"
            raw_log.write_text(SYNTHETIC_RAW_MD, encoding="utf-8")
            raw_idx.write_text(json.dumps(SYNTHETIC_RAW_INDEX), encoding="utf-8")
            denylist.write_text(json.dumps(SYNTHETIC_DENYLIST), encoding="utf-8")
            (pub_dir / "README.md").write_text("# Synthetic Public Repo\n", encoding="utf-8")

            r1 = RS.sync_public_repo(
                raw_log_path=raw_log,
                raw_index_path=raw_idx,
                denylist_path=denylist,
                repo_root=pub_dir,
            )
            r2 = RS.sync_public_repo(
                raw_log_path=raw_log,
                raw_index_path=raw_idx,
                denylist_path=denylist,
                repo_root=pub_dir,
            )
            self.assertEqual(r1["leak_hits_count"], 0)
            self.assertEqual(r1["public_log_sha256"], r2["public_log_sha256"])
            self.assertEqual(r1["public_index_sha256"], r2["public_index_sha256"])

            pub_idx = json.loads((pub_dir / RS.PUBLIC_INDEX_NAME).read_text(encoding="utf-8"))
            self.assertEqual(pub_idx["log_path"], "[REDACTED_PATH]")
            self.assertEqual(pub_idx["scanned_transcripts"][0]["path"], "[REDACTED_PATH]")
            self.assertEqual(pub_idx["episodes"][0]["summary"], "Synthetic episode from [REDACTED_PERSON]")

    def test_04_scan_only_blocks_unredacted_file_in_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            denylist = td_path / "denylist.json"
            pub_dir = td_path / "pub"
            pub_dir.mkdir()
            denylist.write_text(json.dumps(SYNTHETIC_DENYLIST), encoding="utf-8")
            (pub_dir / "README.md").write_text("Leaky VendorAcme reference\n", encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-W",
                    "error",
                    str(SCRIPTS_DIR / "redact_and_sync.py"),
                    "--scan-only",
                    "--denylist",
                    str(denylist),
                    "--repo-root",
                    str(pub_dir),
                ],
                capture_output=True,
                text=True,
            )
            self.assertNotEqual(proc.returncode, 0)
            payload = json.loads(proc.stdout)
            self.assertGreater(payload["leak_hits_count"], 0)

    def test_05_live_append_preserves_0600_and_commits_cleanly(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            raw_dir = td_path / "raw"
            pub_dir = td_path / "pub"
            raw_dir.mkdir(mode=0o700)
            pub_dir.mkdir()

            raw_log = raw_dir / "raw.md"
            raw_idx = raw_dir / "raw.json"
            denylist = raw_dir / "denylist.json"
            raw_log.write_text(SYNTHETIC_RAW_MD, encoding="utf-8")
            raw_idx.write_text(json.dumps(SYNTHETIC_RAW_INDEX), encoding="utf-8")
            denylist.write_text(json.dumps(SYNTHETIC_DENYLIST), encoding="utf-8")
            os.chmod(raw_log, 0o600)
            os.chmod(raw_idx, 0o600)
            os.chmod(denylist, 0o600)

            subprocess.run(["git", "init", "-b", "main"], cwd=str(pub_dir), check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test" + "@example.com"], cwd=str(pub_dir), check=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=str(pub_dir), check=True)
            (pub_dir / "README.md").write_text("# Test Repo\n", encoding="utf-8")
            subprocess.run(["git", "add", "README.md"], cwd=str(pub_dir), check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=str(pub_dir), check=True, capture_output=True)

            res = AUF.append_episode(
                raw_log_path=raw_log,
                raw_index_path=raw_idx,
                denylist_path=denylist,
                repo_root=pub_dir,
                tag="UI_OR_HARNESS_FRICTION",
                summary=f"New fail from VendorAcme on alpha-node ({SYNTHETIC_AMT_5})",
                body=f"Owner saw VendorAcme fail at {SYNTHETIC_PATH_6} with {SYNTHETIC_AMT_5} stake.",
                conversation_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                timestamp="2026-01-02T03:04:05Z",
                line_range=[1, 5],
                anchor_lines=[3],
                commit=True,
                push=False,
            )
            self.assertEqual(res["episode_id"], "UX-FAIL-002")
            self.assertEqual(res["sync"]["episodes_count"], 2)
            self.assertEqual(res["sync"]["leak_hits_count"], 0)
            self.assertTrue(res["commit_sha"])

            self.assertEqual(stat.S_IMODE(raw_log.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(raw_idx.stat().st_mode), 0o600)

            pub_md = (pub_dir / RS.PUBLIC_LOG_NAME).read_text(encoding="utf-8")
            self.assertIn("UX-FAIL-002", pub_md)
            self.assertNotIn("VendorAcme", pub_md)
            self.assertNotIn("alpha-node", pub_md)
            self.assertNotIn(SYNTHETIC_AMT_5, pub_md)
            self.assertNotIn("/home/" + "alice", pub_md)


if __name__ == "__main__":
    unittest.main(verbosity=2)
