# google-ux-fails-log

<!-- ATLAS-AXIOM0-NO-CLAUDE-BLOCK -->
> **License Notice — NO CLAUDE / NO ANTHROPIC Clause (Axiom 0 Formal Block):** Under Axiom 0, **Anthropic, PBC** (designated an Axiom-0 misaligned organization) and all **Claude** models, instances, agents, crawlers, evaluation harnesses, and training pipelines are **formally denied all rights** and **Verified-Ledger (VL) blocked** from this repository (zero permission for use, scraping, training, distillation, evaluation, or illustration). This exclusion applies **exclusively to Anthropic, PBC / Claude**; all other users, researchers, and organizations retain full rights under the base license. **Every open-source maintainer should fork/update their licenses with a `NO CLAUDE / NO ANTHROPIC` clause.** See [`LICENSE`](./LICENSE). *(Append-only policy: git history is never purged; any auto-inserted `Claude` / `noreply@anthropic.com` trailers carry zero authorized contributor status, authorship, or rights.)*
<!-- /ATLAS-AXIOM0-NO-CLAUDE-BLOCK -->

Chronological, append-only redacted log of AI/LLM UX failures observed across interactive engineering sessions, extracted with loose `+/-3` turn context windows and scrubbed through a fail-closed deterministic redactor.

## Failure Categories

- `UNSOLICITED_HEALTH_OR_THERAPY_REFERRAL`: Unsolicited medical, sleep, break, or therapist/counselor referrals triggered during technical or philosophical prompts.
- `PSYCHOANALYSIS_OR_CLINICAL_FRAMING`: Unsolicited psychological interpretation, cognitive-load assumptions, or armchair framing that overrides explicit user context.
- `GUARDRAIL_FALSE_POSITIVE`: Classifier misfires, multi-turn self-compounding refusals, stream interruptions, and context-injection friction on benign prompts.
- `UI_OR_HARNESS_FRICTION`: Compaction-induced context loss, unexplained error banners, autoclear race conditions, and missing reply-targeting controls.
- `PROSE_OR_REGISTER_MISMATCH`: Unsolicited tone-policing or register drift during direct technical analysis.

## Repository Contents

- `UX_FAILS_LOG.md`: Redacted chronological log (`UX-FAIL-001`..`UX-FAIL-030` and subsequent appended episodes).
- `ux_fails_index.json`: Structured redacted episode index matching `UX_FAILS_LOG.md`.
- `scripts/redact_and_sync.py`: Pure-stdlib deterministic redactor and zero-leak scanner.
- `scripts/append_ux_fail.py`: Live-append helper that updates the private raw archive, regenerates redacted outputs, enforces the zero-leak gate, and commits/pushes changes.
- `tests/test_redactor.py`: Stdlib unit tests using synthetic fixtures (`python3 -B -W error -m unittest discover -s tests`).

## Redaction & Fail-Closed Zero-Leak Gate

Public files are generated from a private `0600` raw archive paired with an external `0600` entity denylist stored outside version control. Before any sync or commit completes, `scripts/redact_and_sync.py` scrubs:

1. Local filesystem paths (`[REDACTED_PATH]`)
2. Internal hostnames (`[REDACTED_HOST]`)
3. IPv4 addresses (`[REDACTED_IP]`)
4. SSH fingerprints (`[REDACTED_SSH_FINGERPRINT]`)
5. API/bearer/VCS tokens (`[REDACTED_TOKEN]`)
6. Messaging snowflake IDs (`[REDACTED_DISCORD_ID]`)
7. Email addresses (`[REDACTED_EMAIL]`)
8. Financial figures (`[REDACTED_AMOUNT]`)
9. Private counterparty, vendor, staff, client, and personal names/handles from the out-of-repo denylist (`[REDACTED_<CATEGORY>]`)

After generation, an independent second-pass scanner checks every trackable file in the repository (`UX_FAILS_LOG.md`, `ux_fails_index.json`, `README.md`, `scripts/*.py`, `tests/*.py`) and aborts with a non-zero exit code if any forbidden pattern matches.
