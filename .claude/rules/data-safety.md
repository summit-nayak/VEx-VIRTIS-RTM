# Rule: Data Safety

Quick-reference extract of CLAUDE.md §16, §24, §25, §34, §35, §36. CLAUDE.md is authoritative.

* `data/raw/` is immutable during autonomous work: never overwrite, rename, delete or otherwise modify raw products or calibration files (CLAUDE.md §24). Enforced mechanically by `.claude/hooks/guardrails.sh` (denies any Edit/Write under `data/raw/`). Derived products go in `data/processed/`.
* Checksums live in `data/RAW_MANIFEST.sha256`. If a raw-data checksum changes unexpectedly: STOP and mark `HUMAN REVIEW REQUIRED — RAW DATA INTEGRITY`; do not continue analysis on the affected product.
* HELD_OUT datasets (DATASET_REGISTRY.md) may never be used for parameter tuning; changing a HELD_OUT designation requires a DECISIONS.md entry (CLAUDE.md §16).
* Do not install or upgrade packages autonomously unless the active TASK_QUEUE item explicitly authorises it (CLAUDE.md §25). A dependency change affecting numerical output requires a reason, a DECISIONS.md entry, a requirements.lock update, and reruns of affected benchmarks.
* During autonomous operation: git status/diff/log/show are allowed; force push, remote push, history rewrite, hard reset, destructive clean, and direct `.git/` modification are not (CLAUDE.md §34). Use `automation/safe_checkpoint.sh` for local checkpoints only.
* Autonomous sessions must not modify CLAUDE.md, `.claude/`, automation safety scripts, `automation/autonomy.env`, or raw-data protection mechanisms (CLAUDE.md §35) — enforced by the guardrail hook when `VENUS_RT_AUTONOMOUS=1`.
* If `PAUSE_AUTOMATION` exists in the repository root, do not begin another scientific task; finish the current step to a safe boundary, update AGENT_STATE.md if permitted, and stop (CLAUDE.md §36). Never delete `PAUSE_AUTOMATION` yourself.

See also: [[../../CLAUDE.md]] sections 16, 24, 25, 34, 35, 36.
