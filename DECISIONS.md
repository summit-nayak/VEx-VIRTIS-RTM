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

---

## D003 — WSL2 migration preflight: native `permissions.deny` + `guardrails.sh` hardening

Date: 2026-09-09

Status: ACCEPTED

Question: Following D002's move to WSL2 Ubuntu at `~/venus-rt`, does the safety architecture (`.claude/settings.json`, `.claude/hooks/guardrails.sh`) actually work on Linux, and does it satisfy CLAUDE.md §5/§6's preference for native static deny rules over custom shell path parsing where that is more reliable?

Options considered:

1. Leave `.claude/settings.json` as hooks-only (as inherited from the Windows scaffold) and rely entirely on `guardrails.sh` regex/path matching for every restriction.
2. Add native `permissions.deny` rules for restrictions that are always true regardless of session mode (raw-data writes, git push, destructive git, destructive `rm`, dependency installation, remote shell/copy), keep `disableBypassPermissionsMode` set, and keep `guardrails.sh` for restrictions that are conditional on project state (`PAUSE_AUTOMATION`, `VENUS_RT_AUTONOMOUS` self-protection of CLAUDE.md/.claude//automation) plus defense-in-depth coverage the native layer cannot express (mid-command patterns like `curl … | bash`).

Evidence:

* This-repository read-only inspection confirmed the Linux checkout preserves full git history (`HEAD=5f47a4f`, matching the Windows checkout exactly) and the Windows checkout at `/mnt/d/CLAUDE_CODE/venus-rt` is byte-identical/unmodified (same HEAD, clean tree).
* `guardrails.sh`'s Linux-path case-pattern matching (`"$ROOT/data/raw/"*`) was verified to work correctly here, unlike the native-Windows preflight where backslash paths defeated the same pattern (D002 evidence).
* Direct invocation of `guardrails.sh` with synthetic stdin (30 scripted scenarios covering raw-data Edit/Write, raw-data Bash mutation, `PAUSE_AUTOMATION`×`VENUS_RT_AUTONOMOUS`, CLAUDE.md/.claude//automation self-protection, destructive git, `rm -rf`/`rm -fr`/split-flag `rm -r -f`, dependency installs, remote shell/copy, and malformed-JSON input) found:
  - a live bug: the original `rm[[:space:]]+-[^[:space:]]*r[^[:space:]]*f` regex required `-r` before `-f` in one token, so `rm -fr` (and split `-r -f`) were NOT blocked while `rm -rf` was — fixed by checking for recursive and force flags independently of order/grouping.
  - a live bug: the new Bash-level raw-data redirection check (`>>?[^[:space:]]*data/raw`) missed the common `> data/raw/x` form (space after `>`) — fixed by allowing optional whitespace after the redirect operator.
  - a real coverage gap: the raw-data protection only ever inspected `Edit`/`Write` tool calls, so a `Bash` command doing `rm data/raw/x`, `mv data/raw/x …`, or `echo … > data/raw/x` was not blocked by anything — added a Bash-level check requiring both a `data/raw` path reference and a write/move/delete-shaped operation.
  - `mamba install` (named explicitly in CLAUDE.md §11/§25 and this task's own instructions) was not in the destructive-command regex — added.
  - malformed/unparseable JSON on stdin was not explicitly handled; under `set -euo pipefail` a `jq` parse failure would abort the script without emitting a `hookSpecificOutput` deny decision, leaving the resulting permission decision to unspecified harness default behaviour rather than a deterministic one — fixed by validating JSON up front and explicitly denying on any parse failure (removed `-e` from `set` so every exit path is explicit).
* Live, end-to-end confirmation in this session (not just the isolated script test): a real `Write` to `data/raw/PREFLIGHT_TEST_DO_NOT_KEEP.txt` was refused by the native permission layer itself (`"File is in a directory that is denied by your permission settings"` — a distinct message from the hook's own JSON deny reason, confirming the native and hook layers are both independently active); real `sudo`, `pip install --dry-run`, `git push`, `git reset --hard`, and `git clean -fd` invocations were all refused before executing, and `git status`/`HEAD` were unchanged afterward.
* `find` on this machine resolves to `bfs` (a BFS-order find replacement), not GNU findutils — verified compatible with `morning_report.sh`'s `-printf '%TY-%Tm-%Td %TH:%TM %p\n' -mtime -1` usage by direct test.
* `claude --help` (installed native build 2.1.266, confirmed via `claude doctor`) does not list `--max-turns` at all (`grep -i max-turn` on the help text: no match), consistent with D002's native-Windows finding that this flag is not present in this CLI line; `--permission-mode`, `--permission-prompts`, `--tools`, `--allowedTools`, `--disallowedTools`, `--effort`, and `--output-format` are all present and match `automation/autonomous_run.sh`'s usage.

Decision: Add a `permissions.deny` block to `.claude/settings.json` covering only restrictions that must hold in every session regardless of autonomy state — `Edit(data/raw/**)`, `Write(data/raw/**)`, `git push`, `git reset --hard`, `git clean -f*`/`--force`, `rm -rf`/`rm -fr` (both orders, with/without trailing args), `pip`/`pip3`/`conda`/`mamba`/`apt`/`apt-get`/`npm install`, `sudo`, `ssh`, `scp`, `rsync` — plus `"disableBypassPermissionsMode": "disable"`. Deliberately do NOT add native deny rules for `CLAUDE.md`, `.claude/**`, or `automation/**`: per CLAUDE.md §35 these are protected only *during autonomous operation*, not during supervised work (this very task edits `.claude/settings.json` and `.claude/hooks/guardrails.sh` under human supervision), and native `permissions.deny` cannot be conditioned on `VENUS_RT_AUTONOMOUS` — a blanket native deny there would have blocked this task itself and any future legitimate supervised edit to governance/automation files. That distinction stays a `guardrails.sh` (hook) responsibility, gated on `VENUS_RT_AUTONOMOUS=1`, per this task's own instruction to prefer native rules for *static* restrictions and hooks for *dynamic/project-state* restrictions. Also harden `guardrails.sh` per the bugs found above (order-independent `rm` flag detection, Bash-level raw-data mutation check, `mamba install` coverage, fail-safe malformed-JSON handling).

Scientific consequence: None — infrastructure only, no physics implemented or touched.

Numerical consequence: None.

Alternatives rejected: Option 1 (hooks-only) — rejected because CLAUDE.md/this task explicitly prefers native static deny rules where more reliable than shell parsing, and because relying solely on regex parsing already produced two silent gaps (`rm -fr`, `> data/raw` with a space) that a native path/command-prefix rule does not share the same failure mode with.

Required validation: 30-scenario direct-invocation test of `guardrails.sh` (all passing after fixes) plus live end-to-end tests in this session (raw-data write, `sudo`, `pip install`, `git push`, `git reset --hard`, `git clean -fd`) — see WSL MIGRATION / INFRASTRUCTURE REPORT, session 2026-09-09.

Reversible?: Yes — `permissions.deny` entries and the `guardrails.sh` edits are ordinary version-controlled config/script changes.

Human approval required?: Yes — this is an infrastructure-only change made under CLAUDE.md §17's "allowed changes during preflight" provision; the operator should review the deny list and hook diff before enabling `automation/autonomous_run.sh`.

References: None (Claude Code settings schema fields such as `permissions.deny` and `disableBypassPermissionsMode` were confirmed directly against this installation's own current schema/help output, not from external documentation).
