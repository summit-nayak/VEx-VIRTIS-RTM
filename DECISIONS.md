# Scientific and Technical Decision Log

## Decision template

## DXXX — Decision title

Date:

Status: PROPOSED / ACCEPTED / SUPERSEDED

Question:

Options considered:

Evidence:

Decision:

Scientific consequence:

Numerical consequence:

Alternatives rejected:

Required validation:

Reversible?:

Human approval required?:

References:

---

## D001 — Adopt recommended repository structure and governance documents

Date: 2026-09-08

Status: ACCEPTED

Question: What repository layout, governance documents and autonomy guardrails should the Venus-RT project use before any scientific implementation begins?

Options considered: Ad hoc repository growth vs. adopting a fully specified structure (directory layout, CLAUDE.md, TASK_QUEUE.md, VALIDATION_MATRIX.md, DATASET_REGISTRY.md, CLAIMS_LEDGER.md, automation scripts, guardrail hook) supplied directly by the project operator.

Evidence: Complete template supplied by the operator covering directory structure, governing rules, validation ladder, dataset roles, autonomy runner and safety hooks.

Decision: Adopt the supplied structure and documents verbatim as the initial scaffold.

Scientific consequence: None yet — no physics implemented. Establishes the process by which future physical/scientific decisions must be recorded.

Numerical consequence: None.

Alternatives rejected: Starting without formal governance documents (rejected — inconsistent with reproducibility and validation requirements in CLAUDE.md).

Required validation: Not applicable (infrastructure only).

Reversible?: Yes — documents can be amended through further DECISIONS.md entries during supervised work.

Human approval required?: Yes — operator supplied and should review the scaffold before enabling `automation/autonomous_run.sh`.

References: None.

---

## D002 — Migrate execution runtime from native Windows to WSL2 Ubuntu

Date: 2026-09-09

Status: ACCEPTED (migration pending manual prerequisite steps — not yet executed)

Question: Should Venus-RT's automation/solver runtime run on native Windows (Git Bash) or WSL2, given the SUPERVISED INFRASTRUCTURE PREFLIGHT findings?

Options considered:

1. Patch native-Windows Git Bash environment in place (install `jq`, replace/remove `flock`, rewrite `guardrails.sh` path handling, add a PowerShell-aware hook branch, fix/reinstall the `claude` CLI launcher).
2. Migrate the execution runtime to WSL2 Ubuntu, keeping the Windows checkout as an unused scaffold/backup.

Evidence (from the SUPERVISED INFRASTRUCTURE PREFLIGHT, native Windows, 2026-09-08/09):

* `guardrails.sh` cannot execute at all on native Windows — `jq` is not installed.
* `flock` is not available on native Windows/Git Bash (no bundled equivalent); confirmed present natively on WSL2 Ubuntu (`/usr/bin/flock`).
* The hook's `case`-pattern path matching (raw-data, CLAUDE.md/.claude/automation self-protection) was demonstrated broken for Windows-style backslash paths, which is the path convention this session's own tool calls actually use on native Windows.
* `.claude/settings.json`'s hook `matcher` (`Bash|Edit|Write`) does not cover the PowerShell tool, leaving a coverage gap specific to the dual Bash+PowerShell native-Windows environment.
* `python`/`python3` on native Windows resolve to inert Microsoft Store app-execution-alias stubs, not a real interpreter; WSL2 Ubuntu 24.04.3 LTS has a working `python3 3.12.3`.
* The installed native `claude.exe` (2.1.260) did not expose `--max-turns` in `--help`, and `claude doctor` independently flagged the native launcher as broken (`claude` command at `.local\bin\claude.exe` "missing or broken"), consistent with the operator's assessment that this is a stale/broken install rather than a real CLI limitation.
* A nested `claude -p` test on native Windows returned "Not logged in" — the standalone CLI has no credentials of its own on this machine, independent of the OS question.
* Externally, ARTS 2.6.18's precompiled PyARTS packages are distributed for Linux/macOS via Miniforge/`mamba`, not Windows — relevant to the eventual V5 (CLAUDE.md §18) independent-solver comparison stage.
* Read-only inspection (2026-09-09) confirmed WSL2 is already installed on this machine with an existing Ubuntu 24.04.3 LTS distribution (user `summit_nayak`, `$HOME=/home/summit_nayak`), so no `wsl --install` is required — only Claude Code installation and interactive browser login remain as manual prerequisites.

Decision: Move the production execution runtime (git repository, Claude Code, Python/Miniforge, automation scripts) to WSL2 Ubuntu at `~/venus-rt` (Linux filesystem, not `/mnt/d/...`). The existing Windows checkout at `D:\CLAUDE_CODE\venus-rt` remains as the original scaffold/backup and is not the execution environment going forward.

Scientific consequence: None — no physics has been implemented under either environment. Affects tooling/reproducibility infrastructure only (CLAUDE.md §25).

Numerical consequence: None yet.

Alternatives rejected: Patching native Windows in place (Option 1) — rejected because it would require fixing `jq`, `flock`, hook path-matching, the PowerShell coverage gap, and the `claude` launcher, only to still lack a supported PyARTS install path for the future V5 ARTS-comparison stage (CLAUDE.md §18/§19).

Required validation: A WSL2 SUPERVISED INFRASTRUCTURE MIGRATION preflight (hook discovery, pause switch, raw-data protection, native `permissions.deny` design, tool availability) must pass before T000 begins in the new environment.

Reversible?: Yes — the Windows checkout is preserved unmodified as a backup; no destructive action was taken against it.

Human approval required?: Yes — this is the operator's own direction change, given in response to the Windows preflight report.

References: None (external Claude Code / ARTS documentation cited by the operator was not independently re-verified by this session; treat as operator-supplied evidence pending direct inspection of the installed WSL `claude --help` output).
