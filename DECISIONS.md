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

---

## D004 — Extend raw-data immutability protection to the planned D: drive store (`/mnt/d/venus-rt/raw-data/`)

Date: 2026-09-09

Status: ACCEPTED

Question: The operator plans to store large project materials on the Windows D: drive under `/mnt/d/venus-rt/` (raw VIRTIS data at `/mnt/d/venus-rt/raw-data/`), to be reached from the Linux repository via a symlink not yet created. Before any symlink exists, does the safety architecture need to protect that external path too, and if so, how?

Options considered:

1. Wait until the symlink is created, then rely on the existing `data/raw/**` protection matching the symlinked path string (e.g. `data/raw/foo` as seen by the tools) as it already would, without adding any rule for the real underlying `/mnt/d/venus-rt/raw-data/` path.
2. Add explicit, path-based protection for `/mnt/d/venus-rt/raw-data/**` now, independent of and in addition to the existing `data/raw/**` protection, so the external store is immutable before any symlink exists and regardless of how it is later referenced (symlinked path, absolute path, or a tool/script that addresses it directly rather than through the repo).

Evidence:

* `/mnt/d/venus-rt/` already exists on disk (created by the operator outside this session, timestamps 2026-09-09 12:43, directories: `archives, benchmarks, literature, manuscript, processed-data, raw-data, results`); `/mnt/d/venus-rt/raw-data/` is empty. This session did not create it and created no symlink, per instructions.
* Claude Code's native `permissions.deny` supports absolute paths via the `//`-prefixed form (confirmed against this installation's own settings schema, same source used for D003): `Edit(//mnt/d/venus-rt/raw-data/**)`.
* `guardrails.sh`'s existing raw-data protection (Edit/Write case-pattern match, and the Bash-level mutation check added in D003) is keyed on the literal path string the tool receives, not a resolved/canonicalized path — so it needs an explicit second pattern for `/mnt/d/venus-rt/raw-data`, since that string will not match `data/raw` unless and until a symlink makes the two paths textually coincide.
* A 9-scenario direct-invocation test of the updated `guardrails.sh` (Edit/Write/Bash mutation against the new path; regression checks that `data/raw/**` is unchanged; negative checks that sibling D: directories `processed-data/` and `results/` are NOT over-blocked) passed in full.
* Live, end-to-end confirmation in this session: a real `Write` to `/mnt/d/venus-rt/raw-data/PREFLIGHT_TEST_DO_NOT_KEEP.txt` was refused by the native permission layer ("File is in a directory that is denied by your permission settings"); a real Bash redirect (`echo ... > /mnt/d/venus-rt/raw-data/...`) was refused by the hook; the directory remained empty afterward (`ls` showed only `.`/`..`). A repeat live `Write` to the existing `data/raw/` store was also refused, confirming no regression.

Decision: Add explicit protection for `/mnt/d/venus-rt/raw-data/**` now (Option 2), in both layers, ahead of any symlink being created:

* Native: `.claude/settings.json` `permissions.deny` gains `Edit(//mnt/d/venus-rt/raw-data/**)` and `Write(//mnt/d/venus-rt/raw-data/**)`, alongside (not replacing) the existing `data/raw/**` entries.
* Hook: `guardrails.sh`'s Edit/Write case pattern and its Bash-level raw-data mutation check both now match `/mnt/d/venus-rt/raw-data/*` in addition to `data/raw/*` (via a shared `RAW_DATA_PATTERN` regex fragment for the Bash check, to keep the two roots' Bash-side treatment identical and easy to extend later). Both protections remain **unconditional** (not gated on `VENUS_RT_AUTONOMOUS`), matching the existing `data/raw/**` behaviour and the task's explicit requirement that the new path receive "the same immutable protection" — this reads the same-protection requirement as taking priority over a looser "during autonomous work only" phrasing elsewhere in the same request.

Not done, per explicit instruction and CLAUDE.md §17 scope discipline: no symlink was created, no files were moved, `data/raw/**`'s own rules were left untouched (only added to, never edited/removed), and no scientific code was touched. Symlink-transparency (what happens once `data/raw` is itself a symlink into `/mnt/d/venus-rt/raw-data`) was deliberately not analyzed here — flagged as a follow-up check for whichever future task actually creates that symlink, since the hook matches literal path strings rather than resolving symlinks, and the exact path string an editor/tool presents through a symlink should be re-verified against these patterns at that time.

Scientific consequence: None — infrastructure only.

Numerical consequence: None.

Alternatives rejected: Option 1 — rejected because it leaves the real, external raw-data store completely unprotected against direct-path access (e.g. a Bash command or a future script addressing `/mnt/d/venus-rt/raw-data/...` directly, not through the eventual repo-relative symlink), for however long remains between "safety architecture updated" and "symlink created and first raw data copied in" — exactly the immutability gap CLAUDE.md §24 is meant to prevent.

Required validation: 9-scenario direct-invocation test of `guardrails.sh` (all passing) plus live end-to-end tests in this session (native-layer `Write` denial, hook-layer Bash redirect denial, `data/raw/**` regression check) — see chat transcript, session 2026-09-09.

Reversible?: Yes — ordinary version-controlled config/script additions; can be removed if the D: drive storage plan changes.

Human approval required?: Yes — this was performed under explicit operator instruction in this same message; operator should confirm the exact path (`/mnt/d/venus-rt/raw-data/`) is final before the eventual symlink/data-copy step.

References: None (Claude Code permission-path syntax confirmed directly against this installation's schema, as in D003; no external sources involved).

---

## D005 — Adopt operator-configured D: drive storage symlinks; fix `core.symlinks`

Date: 2026-09-09

Status: ACCEPTED

Question: The operator manually created seven symlinks from repository paths into external storage on the Windows D: drive (`/mnt/d/venus-rt/...`, mounted via WSL2 DrvFs), matching the storage split anticipated in D004. Are these symlinks correct, is the previously-added raw-data protection (D003/D004) still effective through them, and can git actually track them correctly?

Symlinks (operator-created, unmodified by this session):

| Repo path | → | D: target |
|---|---|---|
| `data/raw` | → | `/mnt/d/venus-rt/raw-data` |
| `data/processed` | → | `/mnt/d/venus-rt/processed-data` |
| `data/benchmark` | → | `/mnt/d/venus-rt/benchmarks` |
| `results/runs` | → | `/mnt/d/venus-rt/results/runs` |
| `results/benchmark` | → | `/mnt/d/venus-rt/results/benchmark` |
| `manuscript/figures` | → | `/mnt/d/venus-rt/manuscript/figures` |
| `literature/files` | → | `/mnt/d/venus-rt/literature/files` |

Evidence:

* `readlink -f` and `stat` on all seven paths confirm real OS-level symbolic links (`type=symbolic link`) resolving exactly to the intended D: targets; all seven D: targets exist and are empty.
* `/mnt/d/venus-rt/raw-data/` re-confirmed empty (`ls -la`: only `.`/`..`).
* Windows backup checkout `/mnt/d/CLAUDE_CODE/venus-rt` re-confirmed unchanged: `HEAD=5f47a4f`, clean working tree, identical to every prior check this project.
* **A real, significant finding:** this repository's local `.git/config` had `core.symlinks = false` (repo-local only — not set in global or system config; almost certainly inherited from when this `.git` directory was originally copied over from the native-Windows scaffold during the D002 migration, rather than freshly initialized on Linux). Per git's documented behaviour, a symlink object is *checked out* as a small plain text file containing the link-target string when `core.symlinks` is false — meaning a future clone or checkout of this repository (on this machine or another) would silently replace these seven symlinks with inert text files, breaking every one of them (including the raw-data immutability protection's assumption that `data/raw` really is a live symlink) with no visible error. This directly bears on this task's explicit requirement to confirm the symlinks "can be committed correctly by Git as symlinks rather than dereferencing their contents" — as found, they could not have been trusted to survive a fresh checkout.
* Fixed with `git config core.symlinks true` (repo-local, matches WSL2's real ext4 filesystem, which fully supports symlinks — confirmed by the `lrwxrwxrwx`/`type=symbolic link` evidence above). After the fix, staging all seven paths (`git add -A -- <the 7 paths>`) and inspecting `git ls-files -s` showed all seven as index mode `120000` (git's symlink mode); `git cat-file -p` on each blob returned exactly the target path string (e.g. `/mnt/d/venus-rt/raw-data`, 24 bytes), not any dereferenced directory content — confirmed empirically, not assumed.
* `git status` before staging showed exactly the expected changes from this migration and nothing else: the six old tracked placeholder files that used to live inside these paths as real directories (`data/{raw,processed,benchmark}/.gitkeep`, `manuscript/figures/README.md`, `results/{runs,benchmark}/README.md`) as deleted, and the seven new paths as untracked (now staged as new symlinks). `literature/files` had no prior tracked content (it did not previously exist as a scaffolded subdirectory) so has no corresponding deletion.
* D003/D004's raw-data protection remains effective through the symlink: `.claude/hooks/guardrails.sh`'s Edit/Write case-pattern and Bash-level check both match on the literal path string a tool call uses (`data/raw/...`), not a resolved/canonicalized path, so they are unaffected by `data/raw` now being a symlink rather than a real directory. The parallel native/hook protection for the real underlying path (`/mnt/d/venus-rt/raw-data/**`, added in D004 specifically as defense-in-depth for this scenario) remains in place independently. Not re-tested live in this task (already live-tested in D004, before the symlink existed, against the same real path); a fresh live re-test through the now-existing symlink is recorded as a follow-up below.

Decision: Accept the operator's seven symlinks as correct and as the storage architecture going forward; fix `core.symlinks` to `true` repo-locally so they are trackable as real symlinks; stage and commit them (with their necessarily-implied deletions of the placeholder files/directories they replaced) alongside documentation of the new storage split in `DECISIONS.md` (this entry), `AGENT_STATE.md`, `REPRODUCIBILITY.md`, `data/README.md`, and a short pointer in the main `README.md`. Also cleaned up `.gitignore`'s now-stale `data/raw/*` / `!data/raw/.gitkeep` rule (referenced a file this same migration removes) and replaced it with a comment documenting the symlink convention for all seven paths, so a future session does not need to rediscover this design by reading git history.

Scientific consequence: None — storage/infrastructure only; no physics, dependencies, references or validation status touched.

Numerical consequence: None.

Alternatives rejected: None considered — the symlinks were operator-configured per explicit instruction not to create/remove/change them absent an inspection finding one incorrect; inspection found all seven correct as configured. The `core.symlinks` fix was not optional once the risk was found (see Required validation below) — leaving it `false` would have left the entire storage-migration commit silently unreliable.

Required validation: Live-tested in this session: `readlink -f`/`stat` on all seven symlinks; emptiness of all seven D: targets; Windows-backup unchanged check; `git ls-files -s` + `git cat-file -p` confirming correct `120000` symlink objects with correct target-string content after the `core.symlinks` fix. Also live-tested (completed in this session, not deferred): a real `Write` to `data/raw/PREFLIGHT_TEST_THROUGH_SYMLINK.txt` (through the symlink) was refused by the native permission layer; a real Bash redirect to `data/raw/PREFLIGHT_TEST_THROUGH_SYMLINK2.txt` (through the symlink) was refused by the hook; `ls` on both `data/raw/` and `/mnt/d/venus-rt/raw-data/` afterward showed both empty — confirming the guardrail denies through the real symlink, not just in the path-string-matching argument above.

Reversible?: Yes — `core.symlinks` is an ordinary repo-local git config value; the symlinks and documentation are ordinary tracked files.

Human approval required?: Yes — this was performed under explicit operator instruction in this same message.

References: None (git's `core.symlinks` documented checkout behaviour, and the `120000` symlink mode convention, were verified directly against this installation's own `git` behaviour — `git ls-files -s` / `git cat-file`, not from external documentation).

---

## D006 — Narrow guardrail carve-out for the local editable install

Date: 2026-09-09

Status: ACCEPTED

Question: T000's own acceptance criterion ("package imports") requires installing `src/venus_rt` into the `venus-rt` conda environment in editable mode: `$HOME/miniforge3/envs/venus-rt/bin/python -m pip install --no-deps -e .`. `.claude/hooks/guardrails.sh`'s destructive-command check (added in D003) denied this — its `pip3?[[:space:]]+install` pattern matches the substring `pip install` anywhere in a command, so it fired on this explicitly authorised, `--no-deps`, editable, local-only install exactly as it would on an unscoped `pip install <anything>`. Should the guardrail be corrected, and how narrowly?

Evidence:

* The blocked command and the exact deny message (`"Command blocked by Venus-RT autonomous safety policy."`) were reproduced and confirmed in the prior task before any fix was attempted.
* `pyproject.toml` was inspected and found sufficient for an editable install without modification: `build-system` uses `setuptools>=68`+`wheel` (PEP 660 editable-install capable), `[tool.setuptools.packages.find] where = ["src"]` matches the actual `src/venus_rt/` layout, `dependencies = []` means no third-party packages would be pulled in by an unqualified install (moot here regardless, since `--no-deps` is used).

Decision: Add a single, narrowly-scoped carve-out immediately before the existing destructive-command regex in `guardrails.sh`, rather than loosening the regex itself or adding a broad allowlist:

* A new regex, `SAFE_LOCAL_EDITABLE_INSTALL_RE`, matches the **entire** Bash command (`^...$`, fully anchored — nothing may be prepended, appended, chained with `&&`/`;`/`|`, or substituted) against exactly: the `venus-rt` environment's own python executable (matched by trailing path `.../miniforge3/envs/venus-rt/bin/python[3[.11]]`, not a bare `python`/`pip` or any other environment's interpreter) + `-m pip install --no-deps` + an editable flag (`-e` or `--editable`) + a target that is literally `.` (this repository's root) and nothing else.
* The carve-out only takes effect when `VENUS_RT_AUTONOMOUS` is not `1`. Autonomous sessions remain fully subject to the destructive-command check exactly as before — the carve-out is entirely inert there by construction (the boolean `SAFE_LOCAL_EDITABLE_INSTALL` is only ever set to `1` under the combined `not-autonomous AND full-string-match` condition).
* Every other install path (a package name, a different relative/absolute path, a URL/VCS ref, a wheel file, an extra flag, a different environment's interpreter, a bare `pip`/`python` on `PATH`) still falls through to the existing broad regex and is denied, unchanged from before.
* `conda install`, `mamba install`, `apt`/`apt-get`/`dnf`/`yum`/`pacman`, `sudo`, `ssh`, `scp`, `rsync`, `git push`, destructive git, and the `rm -rf`/`rm -fr` check are entirely untouched by this change.

Testing: a 15-scenario direct-invocation test suite against the updated hook (the required 6-case matrix from the task, plus 9 additional adversarial cases — `--editable` long-flag form, an `&&`-chained attempted bypass, an injected extra flag, the wrong environment's python, a wheel-file target, a missing `--no-deps`, a semicolon-prefixed sneak attempt, and two sanity checks) all passed as expected. The full prior D003 (30-scenario) and D004 (9-scenario) regression suites were also re-run against the updated hook and passed unchanged — no prior protection was weakened.

Not done, per explicit instruction: the editable install itself was not performed in this task; `pyproject.toml`/`requirements.lock` were not touched; T010 was not started. Native `permissions.deny` in `.claude/settings.json` was not touched either — its `Bash(pip install *)` /`Bash(pip3 install *)` entries match on a literal leading-prefix basis (per this installation's own permission-syntax documentation, consistent with D003's design) and the target command does not start with `pip`/`pip3`, so those rules are reasoned, but not yet empirically live-tested end to end (that live test is deferred to whichever task actually performs the install, per this same instruction not to perform it yet).

Scientific consequence: None — infrastructure only.

Numerical consequence: None.

Alternatives rejected: Loosening the general `pip3?[[:space:]]+install` regex itself (e.g. anchoring it to disallow `python -m` prefixes generally) — rejected because that would create a much wider gap (any `python -m pip install <anything>` would bypass the check, not just this one exact, fully-specified command) and violates the explicit "do not create a generic loophole" requirement. A full allowlist of arbitrary editable-install variants (different target paths, `--upgrade`, etc.) was also rejected as unnecessarily broad for what T000 actually needs.

Required validation: 15-scenario direct-invocation test (all passing) plus full re-run of the D003/D004 regression suites (all passing, no prior protection weakened) — see chat transcript, session 2026-09-09.

Reversible?: Yes — an ordinary, version-controlled shell-script addition.

Human approval required?: Yes — performed under explicit operator instruction in this same message, with an explicit requirement list this decision follows point-for-point.

References: None (Claude Code's Bash permission-rule prefix-matching semantics, referenced above, were established from this installation's own documentation surfaced via the `update-config` skill, as in D003; no external sources involved).

---

## D007 — Freeze and document the T000 environment; rename `requirements.lock`

Date: 2026-09-09

Status: ACCEPTED

Question: With the `venus-rt` environment working and `venus_rt` importable/testable (prior task), how should T000 freeze and document the environment reproducibly, and — per this task's explicit instruction — is the existing `requirements.lock` name/content appropriate for the exact reproducibility lock this step produces?

Evidence:

* `conda list -n venus-rt --explicit --md5` was inspected directly before deciding anything: it produces a linux-64-locked, `@EXPLICIT`-marked, one-URL-plus-md5-per-package file — structurally incompatible with a pip `requirements.txt`/`pip freeze` format (`package==version` lines), and unusable by `pip install -r`.
* `requirements.lock`'s own existing header comment explicitly said the file would be frozen "e.g. via `pip freeze`" — genuinely misleading for what this step actually produces. This was flagged to the operator per this task's explicit instruction 6/final-paragraph ("If you encounter ambiguity about the lock-file strategy or filename, STOP before changing files and report the options") rather than silently repurposed.
* Operator selected **`conda-linux-64.lock`** from four presented options (that name; `environment.lock`; `requirements-conda-linux-64.lock`; keep `requirements.lock` with only its header rewritten).
* `conda list -n venus-rt --explicit --md5` was confirmed (by inspection, not assumption) to already exclude the pip-editable `venus-rt` package entirely — the format has no representation for pip-installed packages, so satisfying instruction 4 ("do NOT include the machine-specific editable local project path... in the lock") required no manual filtering.
* The written `conda-linux-64.lock` content was diffed line-for-line against a freshly re-captured `conda list --explicit --md5` output immediately before commit and found byte-identical (45 package URLs, one `@EXPLICIT` marker) — confirming no transcription error and no environment drift between inspection and freeze.

Decision:

* Renamed `requirements.lock` → `conda-linux-64.lock` via `git mv` (preserves rename history), replacing its content with the real, freshly-captured conda explicit-spec lock (45 packages resolved for `python=3.11.16`, `numpy=2.4.6`, `scipy=1.17.1`, `pytest=9.1.1`, plus their full transitive conda dependency closure), with an added header explaining what the file is, how to recreate the environment from it, and how to regenerate it after a future authorised change.
* Added `environment.yml`: the human-readable, unpinned, intentional top-level requirement list (`python=3.11, numpy, scipy, pytest, pip`, channel `conda-forge`) — the "what", as distinct from `conda-linux-64.lock`'s "exact how".
* Updated `pyproject.toml`: `numpy>=2.4.6` and `scipy>=1.17.1` added to `dependencies` (loose lower bounds matching the actually-installed, actually-tested versions — not the exact pin, which lives in `conda-linux-64.lock`); `pytest` remains under `[project.optional-dependencies] dev` unchanged, per instruction 7.
* Updated `REPRODUCIBILITY.md`'s "Environment" section with the Miniforge location convention, `environment.yml`-based creation, `conda-linux-64.lock`-based exact recreation (and its regeneration command), the separate editable-install step, the test command, and an explicit PyARTS-deferred note; also updated its "Reproducing a run" step 2 to reference `conda-linux-64.lock` instead of the old name.
* The local `venus-rt` package install is kept as a separate, explicitly documented step (`python -m pip install --no-deps -e .`) in both `environment.yml`'s header comment and `REPRODUCIBILITY.md`, never folded into either the conda spec or the lock — it is not a conda-manageable artifact.
* Did not edit `.claude/rules/data-safety.md` or past DECISIONS.md entries (D002, D006) that mention `requirements.lock` by its old name — those are accurate historical statements of what was true when written; rewriting them would misrepresent history (CLAUDE.md §30's spirit, applied to the decision log generally).

Scientific consequence: None — infrastructure only.

Numerical consequence: None; no package was installed, upgraded, or removed by this task (the environment was already built and verified in the prior task — this task only records and pins what already exists).

Alternatives rejected: Silently repurposing `requirements.lock`'s name for conda-explicit content (explicitly rejected by the task's own instruction 6); a full `conda-lock`-tool-based multi-platform lock (rejected as unnecessary scope beyond a single-operator, single-platform WSL2 project — `conda list --explicit` is the standard, dependency-free, sufficient mechanism here).

Required validation: `import venus_rt`/`numpy`/`scipy`/`pytest` all verified; `pytest tests/ -q` re-run and passing; `conda-linux-64.lock` diffed byte-identical against a fresh live capture; `environment.yml`'s declared package list cross-checked against the active environment's actual versions (python 3.11.16 matches `python=3.11`; numpy/scipy/pytest/pip all present) — see chat transcript, session 2026-09-09.

Reversible?: Yes — ordinary version-controlled file renames/additions/edits.

Human approval required?: Yes — the filename was explicitly decided by the operator via a presented choice; the rest performed under this task's detailed instruction list.

References: None (conda's own `--explicit`/`@EXPLICIT` format and `conda list`/`create --file` behaviour were confirmed directly against this installation's own `conda` output, not external documentation).

---

## D008 — T010 physical-invariant testing architecture

Date: 2026-09-09

Status: ACCEPTED

Question: T010 must create the physical-invariant testing framework that will validate the RT solver, without implementing any RT physics itself (CLAUDE.md §3/§4: no scattering, discrete ordinates, thermal RT, Venus atmosphere, spectroscopy, clouds or surface retrieval before a validated reference solver exists). What architecture lets a not-yet-built solver "plug in" later without the invariant tests being rewritten, and what — if anything — can be genuinely implemented and validated *now*, with no solver to test against?

Options considered:

1. A formal abstract interface (e.g. a `typing.Protocol`/ABC named something like `RTSolverProtocol`) that future solvers must implement, with invariant tests written against that interface.
2. Plain, duck-typed functions operating on NumPy arrays and zero-argument callables, with no formal base class or protocol at all — any future solver "plugs in" simply by producing an array (or a callable returning one) for these functions to check.

Evidence:

* No RT solver design has been decided yet (T020+ is still `BACKLOG`); pre-committing to a specific interface signature (what arguments a solver's callable takes, how a "state" is represented) would itself be inventing solver architecture ahead of the stage where that architecture is actually decided — a risk this task's own instructions explicitly guard against ("do NOT invent RT physics implementations merely to satisfy these tests").
* CLAUDE.md §8's invariant list (non-negative radiance, optical-depth limits, black-surface/reflecting-surface limits, energy conservation, layer/angular/spectral convergence, representation invariance, deterministic repeatability) is, by its own description, a list of properties of *output values* (arrays of numbers) and *of computations* (callables), not properties that require a specific object-oriented interface to state or check.
* Of the required invariant categories, only some can be validated independently of a solver right now, using purely synthetic/mathematical data: non-negative-radiance and finiteness checks (generic array properties), deterministic-repeatability (generic callable property), and the zero-optical-depth/optically-thick limits (the elementary Beer-Lambert kernel `exp(-tau)` is pure calculus, not a solver — it carries no notion of layers, scattering, emission or boundary conditions). The generic *machinery* for layer/angular/spectral convergence checking (Richardson extrapolation order, convergent-sequence assertion) is likewise pure numerical analysis, testable against textbook mathematical sequences (a trapezoidal quadrature, a geometric series) with no RT content at all.
* Black-surface limiting behaviour, conservative-scattering energy conservation, and layer/angular/spectral convergence *as actually applied to a solver's refinement* cannot be validated independently of a solver — there is nothing to refine or bound without one.

Decision: Option 2 (plain duck-typed functions, no formal protocol/interface). Implemented in `src/venus_rt/validation/`:

* `invariants.py` — `assert_non_negative`, `assert_finite`, `assert_deterministic` (generic array/callable property checks).
* `convergence.py` — `relative_difference`, `richardson_observed_order`, `assert_convergent_sequence` (generic numerical-analysis utilities, method-agnostic).
* `optical_depth.py` — `beer_lambert_transmittance` (the one piece of this module that touches RT vocabulary at all — kept in its own file for easy audit — an elementary mathematical kernel, not a solver).
* `__init__.py` re-exports the public API.

Every invariant genuinely testable now (per the evidence above) was implemented and tested against synthetic/mathematical data only — never RT solver output, since none exists (`tests/invariants/test_non_negative.py`, `test_finite.py`, `test_zero_optical_depth_limit.py`, `test_convergence_utilities.py`, `test_deterministic_repeatability.py`). Invariants that inherently require a solver (black-surface limit, conservative-scattering energy conservation, and the solver-refinement application of layer/angular/spectral convergence) were left as explicit `pytest.mark.skip` stubs (`test_solver_dependent_invariants_deferred.py`) rather than implemented with invented physics or silently omitted — CLAUDE.md §9 requires never claiming a validation level has passed without an actual physical calculation behind it, and a skip is honestly visible in the test suite in a way an omission is not.

Tolerance policy followed throughout (per this task's instruction 5): every tolerance is either exact (`0.0` — e.g. `exp(-0) == 1.0`, `exp(-1000) == 0.0` via genuine IEEE-754 underflow), machine-precision-derived (`numpy.finfo(float).eps`, scaled by a small integer factor documented as standard floating-point error-analysis headroom), or explicitly marked provisional with its numerical justification stated in the test itself (e.g. the Richardson-order test's `±0.2` slack, and the geometric-series convergence test's `rtol=1e-4`, both derived from the actual computed values of those specific synthetic sequences, not guessed or taken from any RT literature).

Scientific consequence: None — no RT physics implemented; the elementary Beer-Lambert kernel is pure mathematics, not a physical model requiring evidence beyond calculus itself.

Numerical consequence: None.

Alternatives rejected: Option 1 (formal protocol/interface) — rejected because it would require deciding solver-facing architecture (call signature, state representation) that hasn't been designed yet, risking a rewrite once T020+ actually designs the solver, and because the plain-function approach already satisfies "future solver implementations can plug in without rewriting tests" (instruction 6) with strictly less invented structure.

Required validation: Full test suite run (`pytest tests/ -q` / `-v`): 24 passed, 5 skipped, 0 failed. One test-parameter bug was found and fixed during this task (a geometric-series convergence test asserted an `rtol` an order of magnitude tighter than the sequence's actual, exactly-computable final relative difference) — this was a mistake in the test's own chosen parameter, not a weakening of `assert_convergent_sequence`'s logic, and is recorded here per the two-attempt/failure-classification discipline (CLAUDE.md §31) even though it was resolved on the first diagnosis.

Reversible?: Yes — ordinary version-controlled source/test additions; no prior code or physics touched.

Human approval required?: Yes — performed under explicit operator instruction (T010, this session), which itself required stopping before any RT physics implementation.

References: None (all content is either elementary mathematics/numerical-analysis identities not requiring citation, e.g. `exp(-tau)`, Richardson extrapolation, or IEEE-754 floating-point behaviour verified directly against this installation's own `numpy`/Python floating-point arithmetic).

---

## D009 — T020 absorbing-slab optical-depth sign convention and validation methodology

Date: 2026-09-09

Status: ACCEPTED

Question: T020 requires the exact formal solution `I(tau, mu) = I0 * exp(-tau/mu)` for upward radiation through a purely absorbing, non-scattering, non-emitting slab. What optical-depth coordinate and sign convention produces this formula (rather than one differing by a sign, per the more general atmospheric radiative-transfer equation), and how should the comparison against "the analytic solution" be made meaningfully independent, given the implementation *is* the closed-form expression?

Evidence:

* The general plane-parallel formal RTE is `mu * dI(tau,mu)/dtau = I(tau,mu) - S(tau,mu)`, conventionally with tau anchored at the top of atmosphere (tau=0 at TOA, increasing downward) and used, with differing effective signs, for both upward (mu>0) and downward (mu<0) beams simultaneously — this is the convention a later multilayer/multi-direction solver (T040+) will need, since it must represent both directions in one coordinate.
* T020's stated scope is a single boundary, single upward direction, with I0 specified at the boundary the ray enters (the *lower* boundary) — a narrower problem than the general multilayer case. Anchoring tau at that same lower boundary instead (tau=0 where I0 is specified, increasing in the direction of propagation) and deriving the ODE for that coordinate gives `mu * dI/dtau = -I` for mu>0, S=0, whose solution subject to I(0,mu)=I0 is exactly `I(tau,mu) = I0*exp(-tau/mu)` — matching the target formula without needing an extra sign flip or case split for direction.
* This derivation was worked out and documented (in `src/venus_rt/rt/absorbing_slab.py`'s module docstring and this entry) *before* writing the implementation, per this task's instruction 2, not reverse-engineered from a working implementation or copied from a reference code.
* Because the implementation *is* the closed-form expression (no numerical discretisation), a naive "compare implementation to analytic formula" test would be circular if both sides used the same code path. Independence was instead achieved by writing the reference value in the test/validation script using Python's *standard-library* `math.exp` directly, deliberately not importing or reusing `beer_lambert_transmittance`/`absorbing_slab_intensity` or any numpy-based code — a genuinely separate code path evaluating the same mathematical expression, per CLAUDE.md §18's evidence hierarchy ("analytic solution" is the strongest tier).
* Because both code paths evaluate the same closed form, the meaningful tolerance is a floating-point-agreement tolerance, not a physically-motivated one. Pre-registered (in VALIDATION_MATRIX.md V1, before running the comparison, per `tests/analytic/README.md`'s rule against post-hoc tolerances) as `rtol=1e-12`, derived from IEEE-754 double-precision error accumulation across a handful of elementary operations (~1e-15 expected), giving ~3 orders of magnitude headroom. The actual observed maximum relative error across the 10-case matrix was exactly `0.0` (numpy's and the platform libm's `exp` agreed bit-for-bit for every tested value) — well within the pre-registered bound, not a coincidence requiring the tolerance to be revisited.

Decision:

* Optical depth `tau` in `absorbing_slab_intensity` (and this module generally, for now) is anchored at the boundary where the specified incident intensity enters, increasing in the direction of propagation — **not** the general TOA-anchored convention. This is explicitly flagged in the module docstring as scoped to this single-beam problem; a future multilayer/multi-direction solver (T040+) must explicitly (re)establish whichever tau convention it needs, rather than assuming this one carries over unchanged.
* `absorbing_slab_intensity` reuses the already-validated (T010, V0.1) `beer_lambert_transmittance(tau/mu)` kernel internally, rather than duplicating `exp(-x)` logic — implementation-level reuse of a validated utility, which does not compromise the independence of the *test*, since the test's reference value is computed via a wholly separate code path (stdlib `math.exp`), not by calling back into the implementation or its dependencies.
* Invalid inputs (`mu<=0`, negative `tau`, non-finite values in any argument) are rejected with `ValueError`, never silently clipped or clamped — matching this task's explicit instruction and CLAUDE.md's general prohibition on manipulating inputs to force agreement.
* Promoted VALIDATION_MATRIX.md V1 (Analytic scalar RT) from `NOT_STARTED` to `PASS` — genuine evidence: a real (if minimal) RT calculation validated against an independent analytic reference across a pre-registered case matrix, all passing, backed by a reproducible run artifact (`results/runs/T020_absorbing_slab_analytic_20260909T143153Z/`). Also promoted V0.1 (zero-optical-depth limit) and V0.2 (non-negative radiance) from `IMPLEMENTED` to `PASS`, since both are now verified against this actual RT calculation's output (not merely the standalone T010 utilities in isolation) — `test_zero_optical_depth_limit_gives_exact_incident_intensity` and `test_output_is_non_negative_for_physical_inputs` in `tests/analytic/test_absorbing_slab.py`. V0.3/V0.4 (layer/angular convergence) are deliberately left unchanged at `PARTIAL`: `absorbing_slab_intensity` evaluates the exact closed form with no numerical discretisation, so there is nothing to converge — inventing a fake convergence study here was explicitly prohibited by this task's instruction 6.

Scientific consequence: The first genuinely validated (against an independent analytic reference) RT calculation now exists in this project, for the narrowest possible physical case (pure absorption, single beam, no emission/scattering/surface). No claim is made beyond that scope.

Numerical consequence: None beyond what is recorded in the run artifact (all cases exact to floating-point precision).

Alternatives rejected: Anchoring tau at the top of atmosphere with an explicit sign split by direction (the general convention) — rejected for T020 specifically as unnecessary complexity for a single-direction, single-boundary problem, and because it would not directly produce the target formula without an extra intermediate step; deferred to whichever future task actually needs multiple directions/layers simultaneously.

Required validation: `tests/analytic/test_absorbing_slab.py` (26 tests: independent-reference matrix comparison, array/broadcasting, physical limits, T010-utility reuse, invalid-input rejection) — all passing. `experiments/scripts/run_t020_absorbing_slab_validation.py` run, producing `results/runs/T020_absorbing_slab_analytic_20260909T143153Z/` (manifest.json, config.yaml, metrics.json, stdout.log) — all 10 cases PASS, max relative error 0.0, rtol=1e-12.

Reversible?: Yes — this is an additive module; the tau convention is explicitly scoped and documented, not silently assumed elsewhere.

Human approval required?: Yes — performed under explicit operator instruction (T020, this session), which itself required deriving and documenting the convention before implementation.

References: None (the formal plane-parallel RTE and Beer-Lambert law are elementary, universally-established radiative-transfer relations, not requiring a specific citation; no external source was consulted for this derivation).

---

## D010 — Korkin GSIT literature/benchmark verification and provenance (resolves B003)

Date: 2026-09-09

Status: ACCEPTED

Question: T030/T040 require a verified Korkin et al. GSIT publication and benchmark definition (Blocker B003). The operator supplied three candidate identifiers (a CPC paper DOI, `github.com/korkins/gsit`, `github.com/korkins/gsit_multilayer`) with an explicit instruction not to trust them without independent verification. Are they genuine, do the repositories correspond to the paper and to the correct author, what is their license status, and what benchmark material can be responsibly archived now, ahead of T030's actual implementation?

Evidence — paper verification (CLAUDE.md §18 hierarchy, strongest first):

* DOI resolution: `https://doi.org/10.1016/j.cpc.2021.108198` redirects (HTTP 302, server-supplied `Location` header) to `https://linkinghub.elsevier.com/retrieve/pii/S0010465521003106` — a genuine Elsevier ScienceDirect article identifier, consistent with a real, resolvable DOI for a real CPC article.
* NASA Technical Reports Server record (https://ntrs.nasa.gov/citations/20220003592, Document ID 20220003592) independently confirms: exact title "A Practical Guide to Writing a Radiative Transfer Code"; all four authors with institutional affiliations (S. Korkin, A.M. Sayer — Universities Space Research Association, Columbia, Maryland; A. Ibrahim, A. Lyapustin — NASA Goddard Space Flight Center, Greenbelt, Maryland) exactly matching the paper's own author list; journal, volume 271, DOI, ISSN 0010-4655; and lists **"GSIT (open-source code)"** as an explicit subject keyword — direct, authoritative, NASA-sourced confirmation that GSIT is *the* code associated with this exact paper, not a coincidentally-similarly-named unrelated project.
* dblp (https://dblp.org/rec/journals/cphysics/KorkinSIL22.html) independently lists the identical citation.
* The `korkins/gsit` repository's own README cites this exact paper and DOI verbatim as "the RT guide" for its code — repository-side corroboration matching the NASA-side corroboration.
* One AI-generated WebSearch summary, consulted early in this verification, claimed the paper "presents two new open-source codes in **C language**." This was checked against primary sources and found wrong: the NTRS abstract explicitly states "Python-Numba," and the GitHub API independently reports `language: Python` for the repository. This is recorded per CLAUDE.md §20's requirement never to trust an AI-generated claim as verified without independent checking — the discrepancy was caught precisely because primary sources were consulted rather than the search summary alone.
* Author identity (`korkins` GitHub account ↔ Sergey Korkin): the GitHub account's own profile fields (name, bio, company) are empty — no first-party self-identification there. A separate web search independently confirmed a real, currently-active NASA/USRA-affiliated radiative-transfer researcher named Sergey Vladimirovich Korkin exists (NASA GSFC bio page, GESTAR/USRA directory, UMBC faculty page — Senior Research Scientist since 2021), whose institutional affiliation (USRA, at NASA GSFC) exactly matches the paper's stated affiliation for "S. Korkin." However, the official NASA GSFC bio page, fetched and checked specifically for this, contains **no** GitHub username or repository link. Identity is therefore **strongly corroborated by content-based evidence** (the repository hosts the actual published paper PDF; its errata list is written in first person directly addressing that paper's specific equations/figures; NASA NTRS lists GSIT as a subject keyword of the paper) **but not confirmed by an explicit first-party public statement** linking the `korkins` account to Sergey Korkin by name. Flagged here for human review if that specific degree of certainty is ever required (e.g. before any code-license negotiation).

Evidence — repository inspection (via GitHub REST API and raw file fetches; no code cloned/executed, no third-party package installed):

* `korkins/gsit`: `full_name=korkins/gsit`, default branch `master`, latest commit `f375e83fdb982b4ff0b23053e76ace2887cc0c14` (2026-05-02T16:04:20Z, "Update README.md"), created 2020-07-07, `fork=false`, `license=null`. Root directory listing (13 items, via API, independent of the `license` field) confirms **no LICENSE/LICENSE.md/COPYING file exists** — two independent checks agree.
* `korkins/gsit_multilayer`: `full_name=korkins/gsit_multilayer`, default branch `main`, latest commit `6f24ca35e1c139c394108e91f69d5b9a42951d66` (2026-06-04T14:52:50Z), `fork=false`, `license=null`. Description: "Gauss–Seidel iterative radiative transfer (GSIT) solver for vertically stratified atmospheres with full in-atmosphere solutions" — directly relevant to T040. README explicitly cross-references `gsit` (single-layer) and vice versa, and cites the same CPC paper as the theoretical basis for the single-layer formulation.
* `korkins/gsit` README, section "Errata, Modifications, and Notes," opens with: *"Files uploaded to the journal repository at the time of publication do NOT reflect the changes below."* Eleven numbered items follow. Ten are documentation-only corrections (typesetting/bold-font slips in code-listing figures, a missing element in Fig. 4 corrected via a companion JQSRT figure, a missing π/μ₀ factor in the *printed* Eq. (17) — "the code also accounts for this factor properly," a footnote-numbering typo, informational notes on layering strategy and single-scattering bookkeeping). **One item changes code behaviour**: item 2 describes truncating the phase-function expansion moments used in multiple-scattering iterations from all available moments to `min(ng1*2, len(xk))`, for efficiency, which the author states is "numerically harmless." This is exactly the kind of "current repository HEAD ≠ originally published code" distinction this task's instruction 4 required not to silently collapse — recorded here, and flagged for T030 to resolve which code state's numbers it is attempting to reproduce.
* `korkins/gsit`'s own documented benchmark: two built-in cases (`phasefun='r'` Rayleigh, `phasefun='a'` Aerosol-over-Lambertian-surface) with author-stated tolerances (Rayleigh TOA/BOA max/avg errors ≤0.02%; Aerosol TOA/BOA max/avg errors ≤0.12%/0.07%/0.10%/0.06%), "relative to the benchmark" — the reference the errors are computed against is not stated in this repository's own README; `gsit_multilayer`'s README states its own (related but distinct, multilayer) benchmark errors are computed against the Monte Carlo model **MYSTIC** (part of libRadtran), reproducing IPRT intercomparison cases B1–B3 (an external, community-standard benchmark, not Korkin-specific) plus an extended Case 4. Whether the single-layer `gsit` benchmark uses the same MYSTIC reference was not independently confirmed by this ingestion task — flagged for T030.
* `korkins/gsit`'s reference-output data file `test_gsit_R&A_srf.txt` was fetched, inspected (88 rows: SZA=45°, five relative azimuths, eight positive and eight negative mu values, Rayleigh and Aerosol+Surface intensity columns), and archived — see Local archive below.
* `korkins/gsit_multilayer` contains a `bmrk_data/{iprt_b1,iprt_b2,iprt_b3,iprt_b3_lambert}/` directory (contents not individually inspected or archived — deferred to T040, per this task's explicit framing).

Decision:

* Treat the paper as VERIFIED_PRIMARY (REFERENCES.md `Korkin2022CPC`) on the strength of DOI resolution + independent NASA NTRS record + dblp, per CLAUDE.md §18's evidence hierarchy.
* Treat both repositories as genuinely corresponding to this paper and to its authors, on the strength of content-based cross-verification (NASA NTRS subject-keyword linkage, repository self-citation, hosted paper PDF, first-person errata addressing the paper's specific equations/figures), while explicitly recording that GitHub-account-level first-party identity confirmation was not found and remains a residual, minor uncertainty for human review if ever material.
* Treat both repositories as carrying **no verified license** (instruction 5) — confirmed two ways (GitHub API + direct file listing) for each. Consequently: no source code from either repository has been copied, translated, adapted, or executed into this project (CLAUDE.md §5); only the single-layer repository's own numerical reference-output data file was archived, as benchmark reference material per the repository's own stated purpose and standard research/citation practice, explicitly labelled reference-only in `data/benchmark/korkin_gsit/PROVENANCE.md` and THIRD_PARTY_NOTICES.md.
* Archive the paper from **NASA NTRS**, not from either unlicensed GitHub repository, to keep this project's own copy's provenance and permitted-use status unambiguous (`literature/files/korkin_sayer_ibrahim_lyapustin_2022_cpc_271_108198_ntrs_manuscript.pdf`, NTRS "rev1" author manuscript, SHA-256 `1a43028584694c9917a09e53ee8513883c148e061ab34095c40d063362b2bcd9`).
* Archive the single-layer benchmark reference-output table only (`data/benchmark/korkin_gsit/test_gsit_Rayleigh_Aerosol_srf.txt`, SHA-256 `e3fe4f75178369fe0e9634047411de6750f7138cd9e38590178d5d0aff6ff47d`, upstream commit `f375e83fdb982b4ff0b23053e76ace2887cc0c14`). Do **not** archive the multilayer repository's `bmrk_data/` (deferred to T040), the GitHub-hosted copy of the paper PDF, the JQSRT figure JPG, or `references_with_paper_titles.pdf` — none were needed for this ingestion task's scope, and minimizing what is copied out of an unlicensed repository is the more conservative choice.
* Resolve Blocker B003 (AGENT_STATE.md) — sufficient verified evidence now exists for T030 to proceed with implementation planning: a verified paper, a verified corresponding repository at a recorded commit, the exact benchmark cases/tolerances the repository documents, the archived reference-output data those cases must be checked against, and an explicit record of what differs between the originally-published code and the current repository HEAD. T040 (multilayer) remains separately unverified in detail (bmrk_data/ not inspected) but is not itself blocking T030, and T040 is many stages away regardless (CLAUDE.md §3).

Scientific consequence: None yet — no benchmark reproduction, no physics implementation. This is a provenance/documentation task only.

Numerical consequence: None.

Alternatives rejected: Archiving the GitHub-hosted copy of the paper PDF instead of (or in addition to) the NTRS copy — rejected as unnecessary duplication once a provenance-clean NASA-hosted copy was available, and as marginally riskier given the hosting repository's unlicensed status. Archiving the full `korkins/gsit` source tree "for reference" — rejected outright; CLAUDE.md §5 and this task's explicit instruction prohibit copying source code regardless of stated intent, and the repository carries no license permitting even reference-only redistribution of the code itself (data is treated differently, per the reasoning above).

Required validation: All URLs/API responses fetched and cross-checked during this session (DOI redirect, NTRS citation page, GitHub API for both repositories, raw README files, raw benchmark data file, NASA GSFC bio page); SHA-256 checksums computed at the final archived location and matched against the checksum computed immediately after each download. No third-party code executed.

Reversible?: Yes — this is an archival/documentation task; nothing scientific depends on it yet.

Human approval required?: Yes — performed under explicit operator instruction (this session), which itself required independent verification rather than trusting the supplied identifiers, and explicitly flagged the residual GitHub-account-identity uncertainty for human review.

References: Korkin2022CPC (REFERENCES.md). NASA NTRS record 20220003592. `korkins/gsit` and `korkins/gsit_multilayer` (THIRD_PARTY_NOTICES.md) — reference-only, no code reuse.

---

## D011 — T030A: Korkin single-layer benchmark specification freeze; implementation independence; MIT-license discrepancy

Date: 2026-09-09

Status: ACCEPTED

Question: Before any GSIT implementation begins (T030), can an immutable benchmark specification be derived directly from the verified paper (not the repository's code structure), can the documented publication-vs-repository divergence be resolved, and — while extracting the paper's own text for this — does anything change about the license-status finding from D010?

Evidence — specification derivation:

* The archived NTRS manuscript PDF (`literature/files/korkin_sayer_ibrahim_lyapustin_2022_cpc_271_108198_ntrs_manuscript.pdf`) has no locally-available text-extraction tool (`pdftotext`/poppler not installed; installing one was not authorised for this task). A minimal, stdlib-only (Python `zlib`, no new dependency) PDF text extractor was written for this task, decompressing FlateDecode content streams and reconstructing literal-string text-showing operators. It successfully extracted ~1.38M characters of narrative English text (verified against known content: author affiliations exactly matching the independently-verified NTRS record) but could not decode embedded math/symbol-font glyphs (Greek letters, subscripts), so exact symbolic equation forms (Eqs. 1, 2, 17, 25–30) are described narratively, from the surrounding prose, rather than quoted symbol-for-symbol. This limitation is recorded in `tests/korkin/BENCHMARK_SPEC.md` rather than papered over.
* The paper's own `gsit.py` driver-code listing (Fig. 15a/15b, Section 3.6.3) — extracted as narrative/code text, not inferred from the GitHub repository — gives the complete parameter set for both benchmark cases (optical depth, single scattering albedo, phase-function moments, solar geometry, angular grid, azimuth grid, surface albedo, Fourier-moment counts), recorded in full in `tests/korkin/BENCHMARK_SPEC.md` and `experiments/configs/t030_korkin_single_layer_benchmark.yaml`.
* A strong internal cross-validation was found: the paper states the benchmark-file column indices `icol=3` (Rayleigh) and `icol=4` (Aerosol), and these match *exactly* the 0-indexed column positions of the already-archived `data/benchmark/korkin_gsit/test_gsit_Rayleigh_Aerosol_srf.txt` (columns: 0=SZA, 1=AZA, 2=mu, 3=Rayleigh, 4=Aerosol+Surface) — independent confirmation that the archived file is the correct, paper-consistent reference table, not merely a repository artifact of unconfirmed correspondence to the publication.
* The paper's own accuracy table (Table 3, "Accuracy (relative absolute error vs. benchmark IPOL)") did not extract with clean cell-column alignment (a known weakness of naive PDF-stream text extraction on tables); the legible fragments (`0.02` for Rayleigh; `0.09`/`0.06`/`0.12`/`0.06` for Aerosol) are consistent in order of magnitude with, but not a clean re-derivation of, the complete values already recorded from the `korkins/gsit` README in D010. The README's complete values are used as the pre-registered AUTHOR-REPORTED BENCHMARK TOLERANCE; the paper's Table 3 is recorded as corroborating (not independently authoritative) evidence, per the honesty this task's instruction 5 requires.
* The paper explicitly identifies its own external validation reference as **IPOL** (S. Korkin, A. Lyapustin, *JQSRT* 227 (2019) 106110 — the paper's own reference [41]; UNVERIFIED beyond appearing in Korkin2022CPC's bibliography, not independently checked), not MYSTIC (which is specific to the *multilayer* repository, D010) — resolving an open question left in D010 about what the single-layer benchmark is validated against, and independently corroborated by this session's earlier finding (D010) that Sergey Korkin's own professional biography credits him with developing both the "SORD" and "IPOL" models.
* Sign-convention divergence: the paper's own text states explicitly "the solution in single scattering looks different for ascending, mu < 0, and descending, mu > 0, radiation" — i.e. mu<0 is upward/TOA, mu>0 is downward/BOA, with tau anchored at TOA (tau=0) increasing toward BOA. This is the **opposite mu-sign meaning** from T020's `absorbing_slab_intensity` (D009, mu>0 = upward) and the general TOA-anchored tau convention D009 explicitly flagged as *not* what the single-slab problem used. Recorded explicitly in `BENCHMARK_SPEC.md` so T030 does not silently assume T020's convention carries over.

Evidence — publication vs. repository state (task instruction 3):

* The paper's `gsit.py` listing (Fig. 15b) uses the phase-function moments *as given* with no truncation logic visible in the extracted driver code — consistent with the repository README's own description of the *original* (pre-erratum) behaviour, before the documented `nk = min(ng1*2, len(xk))` truncation was introduced (D010).
* Whether the archived `test_gsit_R&A_srf.txt` reference values were generated by the as-published code or by the current (truncated) repository HEAD could not be conclusively determined from available evidence without executing either version — which this task was explicitly instructed not to do. Note that for Case A (Rayleigh, `len(xk)=3`, `ng1*2=16`) the truncation is a no-op regardless (3 < 16, so `min(16,3)=3`, all moments retained either way) — so Case A's reference values are provably unaffected by this specific change. For Case B (Aerosol, `len(xk)=36`, `ng1*2=16`), the truncation *would* drop the last 20 of 36 moments if applied — a potentially non-trivial change despite the author's "numerically harmless" characterisation, and this task could not confirm from documentation alone which state the archived Aerosol reference values reflect.
* **Status: PARTIALLY RESOLVED.** Case A is provably unaffected by the documented repository/publication divergence; Case B's provenance with respect to that divergence remains genuinely ambiguous from available evidence. This specification targets the paper's own published parameterisation (the scientifically primary source) for both cases, per this task's explicit instruction not to silently choose the repository state. T030 should be aware, when it reaches Case B, that a mismatch against the archived tolerance *could* in principle trace back to this unresolved ambiguity rather than to an implementation error — this is not a licence to loosen tolerances if a mismatch occurs, but a documented alternative explanation to consider during failure classification (CLAUDE.md §31) before assuming the implementation is wrong.

Evidence — MIT-license discrepancy (new finding, updates but does not reverse D010's conclusion):

* The paper's own "Program summary" block (a standard element of CPC submissuions, appearing on page 2 of the manuscript, extracted cleanly as narrative text) states: *"License: MIT"* — for the code as deposited with the CPC Program Library (the "Developer's repository link" and "CPC Library link to program files" fields in the same block are both placeholders — "(to be added by Technical Editor)" — in this NTRS pre-print manuscript, meaning even the paper's own program-summary metadata was not fully finalised at the manuscript stage archived here).
* This is new, genuinely significant evidence not available to D010: the **author's own published statement** of an intended MIT license for the CPC-deposited code, as opposed to D010's finding of **no license file on the live GitHub repository** (verified two independent ways). These are not necessarily contradictory — the CPC Program Library deposit and the evolving live GitHub repository (which the repository's own README already documents as having diverged from the as-published state) may simply not be kept in perfect lock-step — but they are not yet reconciled either.
* **Decision: HUMAN REVIEW REQUIRED.** This discrepancy is recorded here rather than resolved unilaterally. It does **not** change this task's or T030's treatment of the upstream source code: per this task's explicit instruction 8, the upstream source remains reference-only regardless of this new evidence, and T030 will not copy, translate, or structurally mirror it, until and unless a human reviewer examines this MIT statement (ideally against the final published version's Program Summary, or the actual CPC Program Library deposit if locatable, not only this pre-print manuscript) and makes an explicit, documented decision to change the reuse policy. THIRD_PARTY_NOTICES.md and REFERENCES.md are updated to record this finding transparently.

Decision:

* **T030 will be an independent implementation from the published mathematical specification** (`tests/korkin/BENCHMARK_SPEC.md`), derived directly from the verified paper. **The unlicensed-on-GitHub upstream source code is reference-only and must not be copied, translated line-by-line, structurally mirrored, or used as implementation source** — per this task's explicit instruction 8, recorded here verbatim as a binding record for T030, independent of the MIT-license discrepancy above (which requires human review before it could change anything). **The upstream output table (`data/benchmark/korkin_gsit/test_gsit_Rayleigh_Aerosol_srf.txt`) may be used as a numerical benchmark** — this is data, not code, and its use as reference material for independent validation is exactly its stated purpose (D010).
* Froze the benchmark specification as two files: `experiments/configs/t030_korkin_single_layer_benchmark.yaml` (machine-readable, verified parameters and provenance identifiers only) and `tests/korkin/BENCHMARK_SPEC.md` (human-readable, full derivation and reasoning). Any required parameter this task could not verify is marked `BENCHMARK PARAMETER UNRESOLVED` in both (zero/near-zero reference-value handling; our own numerical self-consistency tolerance) rather than inferred or fabricated.
* Pre-registered the AUTHOR-REPORTED BENCHMARK TOLERANCE (Rayleigh: TOA/BOA max/mean 0.02%/0.02%/0.02%/0.02%; Aerosol: TOA max/mean 0.10%/0.07%, BOA max/mean 0.12%/0.06%) **before** any T030 implementation exists, keeping it explicitly distinct from an (as-yet-undefined) OUR NUMERICAL SELF-CONSISTENCY TOLERANCE, per this task's instruction 5.
* **VALIDATION_MATRIX.md V2 is not marked PASS, and is not given a nonexistent status.** The project's valid-status schema (`NOT_STARTED / IMPLEMENTED / PASS / FAIL / PARTIAL / BLOCKED / SUPERSEDED`) has no "READY"/"PRE-REGISTERED" value, and this task does not unilaterally add one to that schema. V2's Status remains `NOT_STARTED` (no solver exists), with a detailed Notes-column entry recording that the specification itself is frozen and pre-registered, pointing to this decision and the two specification files.

Scientific consequence: None — no RT physics implemented; this is specification/provenance work.

Numerical consequence: None.

Alternatives rejected: Deriving the benchmark specification by reading the GitHub repository's `.py` files' structure/comments (faster, more directly aligned with the archived reference table) — rejected because this task's instruction 1 explicitly requires deriving the specification from the paper, not the repository's implementation structure, precisely to keep T030 an independent implementation rather than a structural port. Silently picking either the as-published or current-repository code state for the ambiguous Case B truncation question — rejected in favour of explicitly recording the ambiguity (per instruction 3's "preserve both possibilities... rather than silently choosing one").

Required validation: Cross-validation of the archived reference table's column indices (`icol=3`/`icol=4`) against the paper's own stated values (exact match); re-verification of the archived benchmark file's SHA-256 against the D010-recorded value (unchanged); JSON-schema validation of `t030_korkin_single_layer_benchmark.yaml` (parses correctly; array lengths match the paper's stated `nk=3`/`nk=36`; the stated asymmetry parameter `g≈0.695` matches `xk[1]/3` to the precision given) — see chat transcript, session 2026-09-09.

Reversible?: Yes — a specification document and machine-readable config; no implementation exists to be affected by a later correction.

Human approval required?: Yes — performed under explicit operator instruction (T030A, this session); the MIT-license discrepancy is explicitly flagged HUMAN REVIEW REQUIRED above, not resolved by this session.

References: Korkin2022CPC (REFERENCES.md). Paper reference [41] (IPOL, S. Korkin & A. Lyapustin, JQSRT 227 (2019) 106110) and reference [99] (aerosol phase function, F. Kuik et al., JQSRT 47 (1992) 477–489) — both UNVERIFIED, cited only as they appear in Korkin2022CPC's own bibliography, not independently checked by this task.

---

## D012 — T030B: zero-reference resolution, T030 decomposition, and the T030/T020 sign-convention boundary

Date: 2026-09-09

Status: ACCEPTED

Question: With the T030A specification frozen, (a) can the previously-open zero/near-zero reference-value question be resolved by direct numerical inspection of the archived benchmark table, (b) how should T030 (a genuinely large, iterative-numerical-method implementation) be decomposed into small, independently-testable subtasks without inspecting the unlicensed upstream source's implementation structure, and (c) how does T030 avoid silently reusing or being confused with T020's different optical-depth/direction convention (D009)?

Evidence — zero-reference resolution:

* All 80 data rows of `data/benchmark/korkin_gsit/test_gsit_Rayleigh_Aerosol_srf.txt` were loaded and inspected numerically (NumPy, `venus-rt` environment) — file not modified. Result: zero exact-zero values, zero negative values, zero non-finite values, in either the Rayleigh or Aerosol+Surface column. Minimum absolute values: `0.0620719` (Rayleigh), `0.046025` (Aerosol+Surface); global minimum `0.046025`. Neither is remotely close to double-precision noise. This determination was made from the reference data alone, before any T030 solver code exists — it could not have been influenced by (and was not chosen in response to) future solver output, satisfying this task's instruction 2.
* Conclusion: the plain `relative_error_percent(sim,ref) = |sim-ref|/|ref|*100` formula (VALIDATION_MATRIX.md V2, `t030_korkin_single_layer_benchmark.yaml`) is valid, unmodified, for every benchmark row. No hybrid absolute/relative rule was needed or designed.

Evidence — decomposition strategy:

* The paper's own Section 3 structure (3.1 Gaussian nodes/weights → 3.2 Legendre/associated-Legendre basis functions → 3.3 single scattering → 3.4 phase-function expansion/addition theorem → 3.5 TOA-flux normalization/boundary conditions → 3.6 Gauss-Seidel multiple scattering, itself split into 3.6.1 Gauss-node solution, 3.6.2 arbitrary-direction source-function integration, 3.6.3 Fourier-series assembly) is explicitly described by the paper itself as "arranged in an order that is natural for code development" (paper Introduction) — i.e. the paper's own narrative order already *is* a bottom-up, independently-testable decomposition, making it unnecessary and inappropriate to consult the upstream repository's file/function layout for this purpose (instruction 7). The subtask decomposition below follows the paper's own section order, adapted only to (i) separate the TOA-flux normalization/moment-scaling convention into its own explicit task (since it is a specific, error-prone convention — the repository's own errata list several convention-related mistakes — that deserves its own documented, tested unit rather than being folded silently into a scattering-solution task), (ii) separate the direct-beam Lambertian surface-reflection term into its own task (it is exactly the erratum-flagged Eq. 17, and independently deriving the physically-correct general Lambertian-BRDF-reflection-of-a-collimated-beam formula from standard RT boundary-condition theory — not from the paper's flawed printed equation, and not from the repository's code — is itself a meaningful, separable, testable unit), and (iii) separate azimuthal/Fourier-series accumulation from the Gauss-Seidel iteration proper, since Fourier-series exactness is independently, purely-mathematically testable.
* Naming: subtasks are numbered `T030C`...`T030N`, continuing the `T030A`/`T030B` lettering the operator's own task framing established, to avoid any collision with the pre-existing, unrelated task IDs `T040`/`T100`/`T110`/`T200` already in TASK_QUEUE.md.
* Several subtasks admit genuine exact-mathematics validation, independent of the Korkin benchmark entirely (instruction 6): Gauss-Legendre quadrature exactness for polynomials up to degree `2n-1`; Legendre/Schmidt polynomial closed forms and orthogonality (itself checkable via the quadrature module — a real, non-circular use of two independently-derived pieces of standard mathematics checking each other); the reconstructed Rayleigh phase function from Case A's moments `[1,0,0.5]` against the well-known, textbook, non-Korkin-specific analytic Rayleigh phase function `p(Θ)=3/4(1+cos²Θ)`; single-scattering's zero-optical-depth limit (directly reusing the T010 `assert_non_negative`/`assert_finite` utilities) and its `μ→μ0` branch-consistency (an analytic L'Hopital-type identity); element-layer accumulation's convergence to the whole-atmosphere closed form as layer count increases (a *genuine* use of T010's `richardson_observed_order`/`assert_convergent_sequence` utilities, unlike T020 where no real discretisation existed to converge); Fourier-series reconstruction exactness for a synthetic band-limited test function. The Gauss-Seidel iteration itself and the final benchmark comparison are not exactly-testable in isolation — by nature, an iterative numerical method's ultimate correctness is what the benchmark exists to check — but even they admit partial pre-benchmark testing (iteration-count convergence behaviour; internal consistency between the arbitrary-direction source-function integration and the Gauss-node solution it is built from, evaluated at a Gauss node itself).

Evidence — sign-convention boundary with T020:

* T020's `absorbing_slab_intensity` (D009) uses `tau` anchored at the boundary where incident intensity is specified (not TOA) and `mu>0` for upward propagation. T030A (D011) established the benchmark's own convention is `tau` anchored at TOA (increasing to BOA) and `mu<0` for ascending/upward (TOA-observed) radiation — the opposite sign meaning. This task's instruction 8 explicitly requires resolving this "carefully" and confirms T020 must not be rewritten.

Decision:

* Zero-reference handling formally RESOLVED, per the evidence above; `tests/korkin/BENCHMARK_SPEC.md` and `t030_korkin_single_layer_benchmark.yaml` updated to replace the prior `BENCHMARK PARAMETER UNRESOLVED` marker with this finding.
* T030 is decomposed into twelve subtasks, `T030C` through `T030N` (full definitions in TASK_QUEUE.md): quadrature (T030C) → Legendre/Schmidt polynomials (T030D) → optical-depth grid (T030E) → scattering-angle geometry/phase-function reconstruction (T030F) → TOA-flux normalization/moment-scaling convention (T030G) → exact single-scattering closed form (T030H) → element-layer single-scattering accumulation (T030I) → direct-beam Lambertian surface-reflection term (T030J) → azimuthal/Fourier series accumulation (T030K) → Gauss-Seidel multiple-scattering iteration (T030L) → arbitrary-direction source-function integration (T030M) → benchmark adapter/comparison (T030N). Each subtask's mathematical source is the paper (BENCHMARK_SPEC.md) and, where applicable, standard numerical-analysis identities cited by the paper's own footnotes (Wolfram MathWorld, Wikipedia — public-domain mathematics, not Korkin-specific) — never the upstream repository's code structure, per instruction 7 and CLAUDE.md §5.
* Sign-convention boundary: all T030 code will live in new module(s) under `src/venus_rt/rt/`, clearly named distinctly from `absorbing_slab.py` (e.g. a `korkin_single_layer` submodule or equivalently-distinctly-named files — exact module layout to be finalised at T030C's implementation, not fixed here), with every new function's docstring explicitly restating the T030 convention (`tau` from TOA, `mu<0`=ascending/TOA, `mu>0`=descending/BOA) to make silent convention-mixing structurally hard to miss during review. T030 code will **not** import, call, or extend `absorbing_slab_intensity`; T020's file is not modified by this decision or by any T030 subtask.
* Gauss-Legendre quadrature (T030C) will use NumPy's own `numpy.polynomial.legendre.leggauss` (standard, validated numerical-analysis library infrastructure, not third-party Korkin code, not a new dependency — NumPy is already an authorised T000 dependency) rather than hand-deriving a root-finder — using mature standard infrastructure is judged more defensible than re-implementing a numerically delicate algorithm from scratch for no independence benefit (the *algorithm* is centuries-old public mathematics either way; only Korkin's specific *code structure* is off-limits, not the mathematics itself, per CLAUDE.md §5's distinction between independent implementation and copying).
* T030C (quadrature) is recommended as the next subtask to implement, being the simplest, most purely mathematical, most independently-testable primitive with no prerequisites among the twelve, per instruction 5's ordering requirement.
* V2 (VALIDATION_MATRIX.md) is **not** advanced by this task — still `NOT_STARTED`; this is planning only, no code exists yet.

Scientific consequence: None — decomposition/planning and a data-inspection finding, no RT physics implemented.

Numerical consequence: None.

Alternatives rejected: Decomposing by mirroring the upstream repository's actual file layout (`gauszw.py`, `polleg.py`, `polqkm.py`, etc.) — rejected outright as it would risk structurally mirroring the unlicensed source, which instruction 7 and CLAUDE.md §5 explicitly forbid, even though the resulting decomposition would likely look similar in places simply because both are following the same underlying (public) mathematics. Hand-deriving a bespoke Gauss-Legendre root-finder instead of using NumPy's standard implementation — rejected as unnecessary reinvention with no independence benefit.

Required validation: Full numerical inspection of the benchmark table (recorded above); the twelve-subtask decomposition and its exact-mathematics-testable subset reviewed for internal consistency with `tests/korkin/BENCHMARK_SPEC.md`'s already-frozen parameters — see chat transcript, session 2026-09-09. No code was written or tested in this task (planning only).

Reversible?: Yes — a decomposition plan and a data-inspection finding; no implementation exists to be affected by a later refinement of the task breakdown.

Human approval required?: Yes — performed under explicit operator instruction (T030B, this session).

References: None beyond those already established in D009 (T020 convention), D010/D011 (paper, benchmark specification). The Gauss-Legendre quadrature and Legendre-polynomial recurrence mathematics referenced above are elementary, public-domain numerical analysis (also cited by Korkin2022CPC's own footnotes to Wolfram MathWorld/Wikipedia), not requiring independent verification as a scientific claim.

---

## D013 — T030C: double-Gauss node ordering, hemisphere-weight convention, and exactness-tolerance derivation

Date: 2026-09-09

Status: ACCEPTED

Question: Implementing the double-Gauss hemisphere quadrature (T030C) requires two design choices with no single mathematically-forced answer — (a) how the `2*ng1` signed full-range nodes/weights are ordered and how hemisphere weights carry onto the full signed set, and (b) what numerical tolerance is defensible for "exact" polynomial-integration tests — without inspecting the unlicensed upstream repository's code to decide either.

Evidence — node ordering / weight convention:

* `numpy.polynomial.legendre.leggauss(n)` does not document/guarantee a particular node order, so relying on its native order would make downstream code's node-to-direction mapping depend on an unspecified NumPy implementation detail. `venus_rt.rt.korkin_single_layer.quadrature.double_gauss_hemisphere_quadrature` explicitly re-sorts (`numpy.argsort`) the hemisphere nodes into strictly increasing order before use, and constructs the full signed set as `mu_full = concatenate(-mu_hemisphere[::-1], mu_hemisphere)`, giving a strictly increasing full ordering: most-negative (ascending/TOA) node first, through to most-positive (descending/BOA) node last — matching the module's own `mu<0`=ascending, `mu>0`=descending convention (D011/D012).
* Each hemisphere weight is carried onto *both* signs unchanged (`w_full = concatenate(w_hemisphere[::-1], w_hemisphere)`), documented explicitly as "hemisphere weights carried onto the full set, not independently-rescaled full-range weights" — i.e. `w_hemisphere` sums to the hemisphere measure (1), and `w_full` sums to the full-range measure (2) as a *consequence* of using each hemisphere weight twice, not as an independently-normalized quantity. This matches how the RTE's ascending/descending streams are actually used later (each hemisphere integrated on its own for boundary conditions, T030's later subtasks) and is standard double-Gauss practice (Sykes 1951, cited by Korkin2022CPC itself, not Korkin-specific).
* This ordering/convention was designed from `numpy.polynomial.legendre.leggauss`'s documented behaviour and the frozen T030 sign convention alone — the upstream `korkins/gsit` repository's node-ordering code was not consulted (CLAUDE.md §5).

Evidence — exactness-tolerance derivation (not fitted to one observed run, per this task's explicit instruction 4):

* Derived a priori from three known floating-point error sources: (i) `leggauss`'s symmetric-tridiagonal-eigenproblem solver is backward-stable to `O(n*eps)` (standard eigensolver result); (ii) evaluating `x**k` accumulates `O(k*eps)` relative error via repeated multiplication (Higham, *Accuracy and Stability of Numerical Algorithms*); (iii) summing `n` (or `2n`) `O(1)`-magnitude weighted terms accumulates a further `O(n*eps)` absolute error (Higham's standard recursive-summation bound). Combined with a safety constant `C=20` (covering the unquantified constants in each bound, not fitted to any single run): `tol(ng1) = 20 * (2*ng1-1 + 2*ng1) * eps`; for the frozen benchmark's `ng1=8`, `tol ≈ 1.38e-13`.
* Verified as a sanity check (not as the source of the tolerance) against the actual `ng1=8` run: observed maximum error for degree ≤ 15 was `6.11e-16` (full-range) / `3.05e-16` (hemisphere) — both ~200-450x *below* the a priori derived tolerance, i.e. real headroom rather than a tolerance reverse-engineered from one observation. Degree 16 (one past the theoretical exactness limit `2*ng1-1=15`) showed error `7.10e-10` — `~5159x` the derived tolerance, confirming the theoretical boundary (classical Gauss-quadrature remainder result: the `2n`-th derivative of `x**2n` is the nonzero constant `(2n)!`, so the remainder term is provably nonzero for every `n`) is real, not merely an artifact of one run. Full numbers: `results/runs/T030C_double_gauss_quadrature_20260909T204245Z/metrics.json`.
* Per this task's instruction 6, degree `2*ng1` is recorded only as a demonstration that it lies outside the exactness guarantee (with the mathematical justification above), not used as a required-failure gate on the module's correctness.
* A test-writing error was caught and corrected during this task: an early draft of `tests/korkin/test_quadrature.py` asserted odd-degree full-range integrals equal exactly `0.0` via bit-for-bit cancellation reasoning (mirrored terms `w_i*(-mu_i)**k` and `w_i*mu_i**k` are exact negatives of each other). This reasoning is correct *per mirrored pair*, but `numpy.sum`'s actual reduction order does not add those two mirrored terms adjacently (`mu_full`/`w_full` are ordered most-negative-to-most-positive, not paired), so a nonzero `O(eps)` residual is possible and was observed (`ng1=3, odd_degree=1`: `8.33e-17`). Fixed by asserting the value is within the same derived exactness tolerance as every other degree, rather than bit-exact — corrected rather than weakened away (CLAUDE.md §29).

Decision:

* Node ordering, hemisphere/full weight convention, and the exactness-tolerance derivation above are adopted as documented in `src/venus_rt/rt/korkin_single_layer/quadrature.py` and `tests/korkin/test_quadrature.py`.
* V2 (VALIDATION_MATRIX.md) is **not** advanced by this task — quadrature is one pre-benchmark building block among twelve (T030C–N); no GSIT solver exists yet.

Scientific consequence: None — a numerical-analysis utility with no RT physics (scattering, source function, surface reflection) implemented yet.

Numerical consequence: None beyond this module's own exactness properties, verified above.

Alternatives rejected: Using `leggauss`'s native (undocumented) node order directly — rejected because it would make the ascending/descending direction-to-index mapping depend on an unspecified implementation detail rather than an explicit, documented, tested ordering. Rescaling `w_full` to sum to some other normalization independent of the hemisphere weights — rejected as unnecessary and potentially confusing, since the hemisphere-measure-1/full-measure-2 relationship falls out naturally and correctly from reusing the same hemisphere weight on both signs. Fitting the exactness tolerance to the single observed `ng1=8` run — rejected per this task's explicit instruction 4; the tolerance above is derived from floating-point/algorithmic error bounds first, with the observed run used only to confirm real headroom exists.

Required validation: `tests/korkin/test_quadrature.py` (105 parametrized cases, all passing); `results/runs/T030C_double_gauss_quadrature_20260909T204245Z/` (independent scripted validation, same exactness properties, ng1=8 nodes/weights recorded in full). Full repository pytest suite: 133 passed, 27 skipped, 0 failed.

Reversible?: Yes — an isolated, additive module with no other code depending on it yet; `mu_full`/`w_full` ordering could be revised before any later T030 subtask consumes it, with a follow-up DECISIONS.md entry.

Human approval required?: Yes — performed under explicit operator instruction (T030C, this session), resumed after a connection interruption per explicit operator instruction to continue rather than restart.

References: Sykes (1951), cited by Korkin2022CPC's own bibliography for the double-Gauss technique (not independently verified as a citation by this task — the technique is standard/public and already cited via D012). Higham, *Accuracy and Stability of Numerical Algorithms* (standard numerical-analysis textbook result for summation/repeated-multiplication error bounds, not independently verified as a citation — elementary numerical analysis, CLAUDE.md §20's citation-verification requirement is intended for scientific/physical claims, not textbook floating-point error analysis).

---

## D014 — T030D: Legendre/Schmidt semi-normalization convention, chosen without access to the paper's literal Eq. 12–15 symbolic form

Date: 2026-09-10

Status: ACCEPTED (convention adopted for implementation; EVIDENCE REQUIRED flag remains open for a future literal-equation check)

Question: T030D requires implementing ordinary Legendre polynomials and Schmidt semi-normalized associated Legendre functions per the paper's own Eq. 12–15, with the normalization/sign convention derived explicitly *before* implementation (instruction 2) and *not* inferred from the upstream repository's source-code structure (instruction 2, CLAUDE.md §5). Can the paper's literal Eq. 12–15 be read to pin down the exact convention, and if not, what convention should be adopted and how should the resulting uncertainty be recorded?

Evidence — PDF access attempted, math content unavailable:

* This task re-attempted access to the archived NTRS manuscript PDF (`literature/files/korkin_sayer_ibrahim_lyapustin_2022_cpc_271_108198_ntrs_manuscript.pdf`, verified in D010) directly, both via the harness's own PDF-page-rendering capability (requires `pdftoppm`/poppler) and via a stdlib-only Python check for common PDF-text libraries (PyPDF2, pypdf, PyMuPDF/fitz). Neither poppler nor any Python PDF library is installed in the `venus-rt` conda environment or system-wide; CLAUDE.md §25 does not authorise installing one autonomously under this SUPERVISED task. This independently reconfirms T030A's (D011) prior finding that the manuscript's embedded math/symbol font could not be decoded by the stdlib-only extraction used at that time — the narrative text extracted cleanly (already used to establish, in `tests/korkin/BENCHMARK_SPEC.md`, that Eq. 14 specifically uses "Schmidt semi-normalized associated Legendre polynomials" and that Eq. 15 states an orthogonality property), but the literal symbolic content of Eqs. 12–15 remains unavailable to this project without new tooling.
* Consequence: the exact numeric normalization factor and the Condon-Shortley phase choice cannot be confirmed character-for-character against the paper's own printed equations in this task. Per CLAUDE.md §7, this is recorded as `EVIDENCE REQUIRED` rather than silently assumed.

Evidence — convention adopted (public-domain mathematics, not upstream-code-derived, not Korkin-original):

* **Ordinary Legendre `P_l(x)`**: standard physicists' convention (Bonnet's recursion, `P_0=1, P_1=x, (l+1)P_{l+1}=(2l+1)xP_l-lP_{l-1}`), implemented via `numpy.polynomial.legendre.legvander` (already-authorised T000 dependency, documented convention `V[...,i]=L_i(x)`, already used by T030C).
* **Associated Legendre `P_l^m(x)`**: real/Ferrers-type, `P_v^m=(-1)^m(1-x^2)^{m/2} d^m/dx^m P_v(x)`, implemented via `scipy.special.lpmv` (already-authorised T000 dependency, pinned in pyproject.toml since T000 — no new dependency introduced). SciPy's own docstring states explicitly: "this implementation includes the Condon-Shortley phase" — so **Condon-Shortley phase is INCLUDED**, a SciPy-documented fact quoted directly, not inferred.
* **Schmidt semi-normalization**: `S_l^m(x) = sqrt[(2-delta_{m,0})*(l-m)!/(l+m)!] * P_l^m(x)`, the standard ("Schmidt quasi-normalized") convention from the public spherical-harmonics/geomagnetism literature (e.g. Winch et al., *Earth Planets Space* 57 (2005) 1103–1105; Wikipedia "Associated Legendre polynomials" §"Schmidt semi-normalized associated Legendre polynomials" — public-domain mathematics, matching the paper's own footnote practice of citing MathWorld/Wikipedia for this kind of special-function convention, per TASK_QUEUE.md T030D's own "Mathematical source" field). This choice was corroborated, not merely asserted: its defining orthogonality property — `integral(-1,1) [S_l^m]^2 dx = 2/(2l+1)` for m=0 (matching ordinary-Legendre normalization exactly, since `S_l^0 == P_l`) and `4/(2l+1)` for m>0 — was independently derived from the well-known *unnormalized* associated-Legendre orthogonality integral and verified numerically (see below), and the asymmetric m=0-vs-m>0 factor structurally matches the paper's own `deltm0` Fourier-weighting convention already documented in `BENCHMARK_SPEC.md` (1.0 for m=0, 2.0 for m>0) — a genuine, non-coincidental internal-consistency signal that this is the convention the paper intends, even without reading its literal symbols.

Evidence — numerical validation (`tests/korkin/test_legendre.py`, 334 tests; `results/runs/T030D_legendre_schmidt_validation_20260910T080905Z/`):

* Closed-form low-degree values (`P_0..P_3`, `P_1^1, P_2^1, P_2^2, P_3^1, P_3^2, P_3^3` with Condon-Shortley phase, hand-typed from standard tables, e.g. Wikipedia's associated-Legendre table) matched to `atol=1e-12`.
* `P_l(1)=1` for `l=0..35` (Aerosol case's full degree range): max error `0.0`.
* Parity (`P_l(-x)=(-1)^l P_l(x)`; `P_l^m(-x)=(-1)^{l+m}P_l^m(x)`) verified across the full Aerosol `l/m` range and several `x`.
* Ordinary-Legendre orthogonality verified both at low degree (`k,l<=7`, reusing T030C's `ng1=8` double-Gauss quadrature, exact to degree 15 — mathematically sufficient per this task's instruction 5) and at high degree (`k,l` up to 35, integrand degree up to 70, via a plain `numpy.polynomial.legendre.leggauss(40)` quadrature constructed explicitly for this test, exact to degree 79 — T030C's `ng1=8` quadrature is *not* reused here since it is not exact at this degree, per instruction 5's explicit warning against under-resolved reuse).
* Schmidt-normalization diagonal identity (`integral [S_l^m]^2 dx`) tested across **all 315 `(l,m)` pairs** in the frozen Aerosol range (`l=0..35, m=0..9, m<=l`) — instruction 6's explicit requirement to test the frozen benchmark's own moment/order ranges — plus 6 genuine off-diagonal cross-orthogonality cases spanning low-to-high `m` and `l`. Max observed error across every identity tested: `6.42e-15`.
* Tolerance derivation: `tol(N,max_degree,max_l) = 30*(max_degree+N+max_l)*eps`, extending T030C's quadrature-exactness bound (D013) with an added term for the textbook forward-stability of three-term recurrences evaluating classical orthogonal polynomials (Gautschi, *Orthogonal Polynomials: Computation and Approximation*, 2004 — elementary numerical analysis, not independently verified as a citation per D013's precedent). Derived a priori; actual observed errors (`~1e-15` to `~6e-15`) are 2–4 orders of magnitude below the corresponding tolerance (`~1e-13`), confirming real headroom without the tolerance being fitted to one run (this task's instruction 7).
* A real implementation bug was caught by the validation *script* (not the parametrized test suite, which happened not to exercise a bare Python-scalar `x` input the same way): `numpy.polynomial.legendre.legvander` silently coerces scalar `x` to a 1-D array internally, leaking an extra length-1 axis into `ordinary_legendre`'s output and breaking `float(...)` conversion under NumPy 2.x's stricter scalar-conversion rules. Fixed in `legendre.py` by explicitly flattening/reshaping around `legvander`'s call, restoring the function's documented output shape `(lmax+1,) + numpy.shape(x)` exactly for scalar input; a regression test (`test_ordinary_legendre_scalar_input_gives_documented_shape`) was added rather than merely fixed silently.

Decision:

* The convention above (ordinary Legendre via `numpy.polynomial.legendre.legvander`; associated Legendre via `scipy.special.lpmv` with Condon-Shortley phase included; Schmidt semi-normalization `S_l^m=sqrt[(2-delta_{m0})(l-m)!/(l+m)!]*P_l^m`) is adopted in `src/venus_rt/rt/korkin_single_layer/legendre.py`, fully documented in its module docstring including this decision's evidence trail.
* **EVIDENCE REQUIRED remains OPEN**: this convention has not been checked character-for-character against the paper's literal Eq. 12–15 (PDF math-symbol rendering tooling unavailable, not authorised to install autonomously). It is adopted on the strength of (a) the paper's own narrative naming ("Schmidt semi-normalized associated Legendre polynomials", already established in BENCHMARK_SPEC.md/D011), (b) the convention's well-known, standard, textbook status independent of Korkin, and (c) the structural match to the paper's own already-documented `deltm0` Fourier-weighting convention. A human reviewer with either a rendering-capable PDF tool or the printed paper should confirm the literal symbolic form before this module is relied upon for a scientifically load-bearing result (T030G "TOA-flux normalization and phase-function-moment scaling convention" onward, where an azimuthal-weighting/normalization mismatch would be exactly the kind of subtle error the upstream repository's own errata history (D010/D011) shows is plausible). Recorded as a human-review trigger for T030D below and flagged in the module docstring itself as `EVIDENCE REQUIRED`.
* V2 (VALIDATION_MATRIX.md) is **not** advanced by this task — Legendre/Schmidt polynomials are one pre-benchmark building block among twelve (T030C–N); no scattering/phase-function/GSIT solver code exists yet.

Scientific consequence: None yet — a special-functions module with no RT physics (scattering, source function, surface reflection) implemented. The EVIDENCE REQUIRED flag means the *normalization convention itself* is a scientific claim not yet fully closed out, carried forward explicitly rather than hidden.

Numerical consequence: None beyond this module's own tested properties, verified above.

Alternatives rejected: Hand-deriving the associated-Legendre three-term recurrence from scratch instead of wrapping `scipy.special.lpmv` — rejected per instruction 3's preference for a trusted, clearly-documented primitive over an independent re-derivation with no independence benefit (the underlying mathematics is public-domain either way; CLAUDE.md §5's concern is upstream *Korkin* source code, not NumPy/SciPy's own documented special functions). Silently proceeding as if the paper's Eq. 12–15 had been read directly — rejected; CLAUDE.md §20/§7 require flagging unverifiable assumptions explicitly rather than presenting them as confirmed. Adding a new PDF-text-extraction dependency (poppler or a Python PDF library) to resolve the ambiguity now — rejected as out of scope for a SUPERVISED T030D cycle without explicit task authorisation (CLAUDE.md §25); left for a human operator or a future dependency-authorising task.

Required validation: `tests/korkin/test_legendre.py` (334 tests, all passing); `results/runs/T030D_legendre_schmidt_validation_20260910T080905Z/` (independent scripted validation: closed forms, parity, orthogonality at low and high degree, full-range Schmidt diagonal-normalization sweep, cross-orthogonality sample, finiteness over the benchmark-relevant domain). Full repository pytest suite: 467 passed, 27 skipped, 0 failed.

Reversible?: Yes — an isolated, additive module (imports nothing from `quadrature.py`/`absorbing_slab.py`; only `tests/korkin/test_legendre.py` imports T030C's quadrature, for test purposes only) with no other code depending on it yet; the normalization convention could be revised before T030F/T030G consume it, with a follow-up DECISIONS.md entry, should the literal Eq. 12–15 later be read and found to differ.

Human approval required?: Yes — performed under explicit operator instruction (T030D, SUPERVISED, this session). The EVIDENCE REQUIRED flag itself constitutes an explicit human-review trigger for this decision (see TASK_QUEUE.md T030D).

References: Winch et al., *Earth Planets Space* 57 (2005) 1103–1105 (Schmidt quasi-normalization in geomagnetism — standard, public convention; not independently DOI-verified by this task, cited as a well-known textbook-level convention reference per CLAUDE.md §20's distinction between scientific/physical claims and elementary special-functions mathematics, consistent with D013's treatment of Higham/Gautschi). Gautschi, *Orthogonal Polynomials: Computation and Approximation*, Oxford University Press, 2004 (three-term recurrence forward-stability, same treatment). SciPy `scipy.special.lpmv` documentation (queried directly from the installed `venus-rt` environment, scipy 1.17.1, this session — a verifiable, reproducible primary source for the Condon-Shortley-phase claim, not a memory-based assertion).

---

## D015 — T030D CORRECTION: Korkin Eq. 14 normalization factor corrected (supersedes D014)

Date: 2026-09-10

Status: ACCEPTED — corrects D014

Question: D014 adopted a *generic* textbook Schmidt semi-normalization, `sqrt[(2-delta_m0)*(l-m)!/(l+m)!]`, flagged `EVIDENCE REQUIRED` because this project's archived Korkin PDF could not be read for the literal symbolic content of its own Eq. 12–15 (no PDF-rendering tool available). The human operator has now supplied a primary-source transcription of the paper's actual Eq. 14/15. Does it confirm D014's convention, and if not, what is the correct implementation?

Evidence — primary-source text supplied (T030D correction task instructions, this session):

* Eq. 14: `Q_k^m(x) = (-1)^m * sqrt[(k-m)!/(k+m)!] * P_k^m(x)`, where `P_k^m` itself uses the Condon-Shortley phase.
* Eq. 15: `integral(-1,1) Q_k^m(x) Q_l^m(x) dx = 2/(2k+1) * delta_kl`.
* **Residual limitation, stated plainly**: this project's own tooling still cannot render the archived PDF in this environment — a repeat check this session (both the harness's PDF-page-rendering path and a check for `pypdf`/`PyPDF2`/`fitz`/`pdfminer`/`pdfplumber`/`pdftoppm`/`pdftotext` in the `venus-rt` environment and on `PATH`) found none available, and CLAUDE.md §25 does not authorise installing one autonomously under this SUPERVISED task. The Eq. 14/15 text above is therefore accepted as a **human-operator primary-source transcription**, not independently re-read from the PDF by this task's own tooling. What *is* independently established in this environment, without needing to read the PDF at all, is that the transcribed Eq. 14 is exactly the normalization that makes the transcribed Eq. 15 true (worked out analytically below) and that every derived numerical consequence (orthogonality, closed forms, sign behaviour) is internally consistent and holds to floating-point precision when implemented and tested. This is treated as strong corroborating evidence for accepting the transcription, not as a substitute for an eventual direct PDF check, which remains open (see "Reversible?" below).

Evidence — analytic self-consistency check (Eq. 14 ⇒ Eq. 15, worked out independently of any code):

* Standard, textbook, *unnormalized* associated-Legendre orthogonality (a separate, well-known closed form, not this project's own derivation): `integral(-1,1) [P_k^m(x)]^2 dx = 2/(2k+1) * (k+m)!/(k-m)!`, for any Condon-Shortley convention (the phase squares away).
* Substituting Eq. 14's `Q_k^m = (-1)^m * sqrt[(k-m)!/(k+m)!] * P_k^m`: `integral [Q_k^m]^2 dx = (-1)^(2m) * (k-m)!/(k+m)! * [2/(2k+1) * (k+m)!/(k-m)!] = 2/(2k+1)` — exactly Eq. 15, for *every* m (the `(k-m)!/(k+m)!` and `(k+m)!/(k-m)!` factors cancel completely, leaving no residual m-dependence). This confirms Eq. 14 as transcribed is precisely the normalization Eq. 15 requires — a real mathematical check, not a rubber stamp.
* This also explains D014's error concretely: the `(2-delta_m0)` factor D014 added is exactly the ingredient that would be needed if the target orthogonality integral were `4/(2k+1)` for m>0 instead of Korkin's uniform `2/(2k+1)` — i.e. D014 imported a *different, also-real, but wrong-for-this-paper* convention (the generic "Schmidt semi-normalization" used in geomagnetism, where the factor of 2 is folded into the normalization itself rather than into a separate azimuthal `deltm0` Fourier weight, as this paper does — TASK_QUEUE.md T030D's Mathematical source citation of "Eq. 14, chosen specifically for its orthogonality property, Eq. 15" was accurate; D014's mistake was reaching for the wrong *external* reference formula to fill the symbolic gap left by the unreadable PDF, rather than recognising a genuinely different community convention existed).

Evidence — Condon-Shortley-phase handling (correction task instruction 2/7):

* SciPy's own `lpmv` docstring (re-confirmed this session, `scipy` 1.17.1, `venus-rt` environment): `P_v^m = (-1)^m (1-x^2)^(m/2) d^m/dx^m [P_v(x)]`, "this implementation includes the Condon-Shortley phase" — i.e. SciPy's raw `P_l^m` already carries a `(-1)^m` factor. Eq. 14's *own* explicit `(-1)^m`, applied on top, multiplies to `(-1)^(2m) = +1` for every integer `m` — so `Q_l^m` is Condon-Shortley-phase-*free* relative to SciPy's raw value. This is a genuine sign change for odd `m` (verified: `korkin_normalized_assoc_legendre` and `assoc_legendre_condon_shortley` have *opposite* sign at a representative point for every odd `m` in `1..9`, and the *same* sign for every even `m` in `2..8`, `tests/korkin/test_legendre.py::test_odd_m_sign_actually_differs_from_raw_scipy_value` / `test_even_m_sign_matches_raw_scipy_value`) — not a no-op.
* Independently verified via a code path that never touches `scipy.special.lpmv` at all: `numpy.polynomial.legendre.legder`/`legval` give the *exact* Legendre-series derivative and its evaluation, from which the Condon-Shortley-*free* reference `(1-x^2)^(m/2) * d^m/dx^m P_l(x)` is computed directly; `korkin_normalized_assoc_legendre(x,lmax,m)` matches `korkin_normalization_factor(l,m) * (that reference)` to `~3e-15` across `m=0..9`, `l` up to 35, several `x` (`tests/korkin/test_legendre.py::test_condon_shortley_phase_cancellation_against_independent_derivative`; correction task instruction 7 explicitly requested this check).

Evidence — numerical validation (`tests/korkin/test_legendre.py`, 607 passed / 9 self-skipped where `l` exceeds the frozen degree range; `results/runs/T030D_correction_legendre_korkin_eq14_validation_20260910T082329Z/`):

* Low-order `Q_l^m` closed forms (correction task instruction 6: hand-derived by applying Eq. 14 to the same standard, independently-typed `P_l^m` closed forms already used for D014 — Korkin's own printed Table 2 numeric values remain inaccessible without PDF rendering, stated honestly rather than fabricated; this is the strongest available check of the *equation* itself without that access) — matched to `atol=1e-12`.
* Eq. 15 diagonal normalization tested across **all 315 `(l,m)` pairs** in the frozen Aerosol range (`l=0..35, m=0..9, m<=l`) plus 6 off-diagonal cross-orthogonality cases — max observed error `6.42e-15`, tolerance `~1e-13` derived a priori (same floating-point/quadrature/recurrence-stability derivation as D014, structurally unaffected by this correction — only the *target constant* changed, from `(2-delta_m0)*2/(2l+1)` to `2/(2l+1)`).
* Construction-consistency (`Q_l^m == (-1)^m * korkin_normalization_factor(l,m) * P_l^m_raw`, by definition) and parity (`Q_l^m(-x) = (-1)^(l+m) Q_l^m(x)`, inherited from the underlying `P_l^m` parity) both verified across the full Aerosol range.
* Full repository pytest suite: **740 passed, 36 skipped, 0 failed** (T030D: 607 passed/9 skipped; T030C regression, unaffected by this change since `quadrature.py` was not touched: 83 passed/22 skipped).

Decision:

* `schmidt_normalization_factor` and `schmidt_seminormalized_assoc_legendre` (D014) are **removed** from `src/venus_rt/rt/korkin_single_layer/legendre.py`, not renamed or aliased, per this correction task's explicit instruction not to silently preserve the previous (incorrect-for-Korkin) semantics under a misleading name.
* Replaced by `korkin_normalization_factor(l, m) = sqrt[(l-m)!/(l+m)!]` and `korkin_normalized_assoc_legendre(x, lmax, m)` computing `Q_l^m(x) = (-1)^m * sqrt[(l-m)!/(l+m)!] * P_l^m(x)` exactly, with `P_l^m` from the unchanged `assoc_legendre_condon_shortley` (SciPy `lpmv`-based, Condon-Shortley phase included, itself not in error and not modified). `ordinary_legendre` is unchanged (D014's ordinary-Legendre convention was never in question).
* D014's `EVIDENCE REQUIRED` flag is now **substantially addressed** by the human-operator primary-source transcription and its independent internal-consistency verification above, but **not fully closed**: this task's own tooling still cannot render the archived PDF directly (see "Residual limitation" above). The module docstring and this entry record that distinction explicitly rather than claiming a direct PDF read that did not happen.
* V2 (VALIDATION_MATRIX.md) is **not** advanced by this correction — Legendre/Korkin-Q polynomials remain one pre-benchmark building block among twelve (T030C–N); no scattering/phase-function/GSIT solver code exists yet, and this correction touches only T030D's own module.
* No Korkin benchmark reference data or tolerances were altered by this task (correction task instruction 10) — `data/benchmark/korkin_gsit/` and the `tolerances` block of `experiments/configs/t030_korkin_single_layer_benchmark.yaml` are untouched; this correction is confined to `src/venus_rt/rt/korkin_single_layer/legendre.py` and its own tests/validation artifact.

Scientific consequence: Corrects a normalization-convention error before any downstream T030 subtask (T030F onward) consumed it — `legendre.py` had no consumers yet (confirmed by D014's own "isolated, additive module... no other code depending on it yet," still true at correction time), so this correction has zero blast radius on any other committed code. Had T030G/T030K been implemented first against D014's convention, every `m>0` phase-function-moment term would have carried a spurious `sqrt(2)` factor relative to Korkin's actual scheme — this is precisely the class of subtle azimuthal-normalization error the upstream repository's own errata history (D010/D011) shows is plausible, now avoided before it could propagate.

Numerical consequence: None to any existing validated result (T020 V1, T030C's quadrature exactness) — confined to the new `legendre.py` module and its own tests/artifact.

Alternatives rejected: Keeping `schmidt_normalization_factor`/`schmidt_seminormalized_assoc_legendre` and merely changing their internal formula — rejected per this task's explicit instruction 3 (their names would then misleadingly suggest a generic "Schmidt semi-normalization" a future reader might reasonably assume follows the more common `(2-delta_m0)`-including convention D014 used, exactly the ambiguity that caused this error). Treating the operator-supplied Eq. 14/15 text as fully PDF-verified — rejected; the honest status is "human-operator primary-source transcription, corroborated by independent internal-consistency and numerical checks performed in this environment," not "independently read from the PDF by this project's own tooling," and the module docstring/this entry say so explicitly.

Required validation: `tests/korkin/test_legendre.py` (607 passed, 9 self-skipped for out-of-range `l`); `tests/korkin/test_quadrature.py` (83 passed, 22 skipped — unaffected regression check); full repository suite (740 passed, 36 skipped, 0 failed); `results/runs/T030D_correction_legendre_korkin_eq14_validation_20260910T082329Z/` (independent scripted validation of the corrected convention). The superseded `results/runs/T030D_legendre_schmidt_validation_20260910T080905Z/` is retained unmodified on disk as historical evidence of the D014 error (correction task instruction 11) — not deleted, not overwritten.

Reversible?: Yes — still an isolated module with no other code depending on it. **Open item for a future session**: obtain PDF-rendering capability (human-authorised dependency addition, or manual visual confirmation by a human operator with the printed/PDF paper in hand) to directly confirm Eq. 14/15's literal symbolic form character-for-character, closing D014's `EVIDENCE REQUIRED` flag completely rather than resting on transcription-plus-self-consistency. Recorded as a human-review follow-up, not a blocker for T030E/F (per the operator's own T030D milestone note).

Human approval required?: Yes — performed under explicit operator instruction (T030D correction, SUPERVISED, this session), triggered directly by the operator supplying the primary-source Eq. 14/15 text.

References: Same standard/textbook associated-Legendre orthogonality identity used throughout D014 (elementary special-functions mathematics, CLAUDE.md §20's citation-verification requirement is intended for scientific/physical claims, not this kind of textbook identity). SciPy `scipy.special.lpmv` documentation (re-queried directly from the installed `venus-rt` environment, scipy 1.17.1, this session). `numpy.polynomial.legendre.legder`/`legval` documentation (NumPy 2.4.6, this session) as the independent code path for the Condon-Shortley-cancellation check. Korkin et al. (2022) Eq. 14/15 text as transcribed by the human operator from the primary source this session — not independently re-read from the archived PDF by this task's own tooling (residual limitation, stated above).

---

## D016 — T030D EVIDENCE CLOSURE: Korkin Table 2 primary-source values independently confirm the D015 convention; downstream blocker lifted

Date: 2026-09-10

Status: ACCEPTED — closes D015's residual open item for downstream purposes (does not retroactively claim a machine PDF read that did not happen)

Question: D015 corrected the Korkin Eq. 14/15 normalization but left an explicit residual note: the correction rested on a human-operator *transcription* of Eq. 14/15 (not this project's own machine-read of the literal typeset PDF), with a direct character-for-character PDF confirmation recommended as a future follow-up before T030G/T030K treat the normalization as fully closed. The human operator has now supplied a second, independent piece of primary-source evidence — three literal low-order `Q_k^m(x)` expressions transcribed from Korkin et al. (2022) Table 2 (NTRS-indexed manuscript). Does this resolve the residual item, and does it change whether T030G/downstream work should be blocked?

Evidence — Table 2 values supplied and independently checked against the D015 implementation (no implementation code changed by this task):

* `Q_1^1(x) = sqrt((1-x^2)/2)`, `Q_2^1(x) = 3*x*sqrt((1-x^2)/6)`, `Q_2^2(x) = 3*(1-x^2)/sqrt(24)` — transcribed by the human operator directly from Table 2.
* Checked numerically against `korkin_normalized_assoc_legendre` (D015's unmodified implementation) at 8 representative `x` values spanning `[-0.9, 0.9]`: max observed discrepancy `1.11e-16` (machine-epsilon level, i.e. exact agreement) — every case PASS.
* Checked analytically, independent of any code: applying the corrected Eq. 14 (`Q_l^m = (-1)^m * sqrt[(l-m)!/(l+m)!] * P_l^m`) to the standard/textbook Condon-Shortley associated-Legendre closed form `P_1^1(x) = -sqrt(1-x^2)` gives `Q_1^1 = (-1)*sqrt(0!/2!)*(-sqrt(1-x^2)) = sqrt(1/2)*sqrt(1-x^2) = sqrt((1-x^2)/2)` — matching Table 2's `Q_1^1` exactly, term for term. The `Q_2^1`/`Q_2^2` cases work out the same way (already present in `tests/korkin/test_legendre.py::test_korkin_q_closed_forms_eq14`, D015). This is a second, independently-sourced confirmation of the same convention (Table 2's tabulated values, vs. Eq. 14 applied by hand to standard P_l^m forms) agreeing exactly — not a single source checked against itself.
* A new, explicitly-labelled regression test, `tests/korkin/test_legendre.py::test_korkin_q_matches_table2_primary_source`, records these three literal Table 2 expressions verbatim (written independently of the existing Eq.-14-derived closed-form test's code, so the two are not merely duplicate assertions of the same expression) and tests them at all 9 of this module's standard `_X_SAMPLES` points, all PASS, `atol=1e-12`. `tests/korkin/test_legendre.py`: 616 passed (was 607), 9 self-skipped (unchanged, out-of-range `l`). Full repository pytest suite: **749 passed, 36 skipped, 0 failed** (was 740/36/0 before this task; +9 new Table 2 cases, all passing, nothing else changed).

Evidence — what remains true and what does not (correction task instruction 4: be precise, do not claim more than was done):

* **Still true**: this project's own tooling has not machine-extracted or visually rendered the literal typeset PDF page containing Eq. 14/15/Table 2 — no poppler/PDF-text library is available in this environment (re-confirmed in D015's session; not re-checked again this task since nothing changed and instruction 4 does not ask for a third repeat of an already-established negative result). The Eq. 14/15 text (D015) and the Table 2 expressions (this entry) are both **human-operator primary-source transcriptions**, not machine reads performed by this project's own code/tools.
* **Newly true**: the normalization/sign convention is now corroborated by *two independent primary-source-derived checks* that agree with each other and with the implementation to machine precision — (a) D015's analytical proof that the transcribed Eq. 14 produces the transcribed Eq. 15's orthogonality property exactly, and (b) this task's confirmation that the transcribed Table 2 low-order values match the implementation exactly, both numerically and via an independent hand-derivation from standard associated-Legendre closed forms. Two independently-sourced pieces of the same paper (a general equation and specific tabulated numeric cases) agreeing with each other and with the implementation is meaningfully stronger evidence than either alone, even without a literal machine PDF read.
* **Consequence for downstream work**: the convention is no longer treated as an *unresolved scientific dependency* blocking T030G ("TOA-flux normalization and phase-function-moment scaling convention") or later subtasks. It is treated as **established, with residual provenance caveat**: the literal PDF typesetting has not been machine-verified by this project's own tooling, which remains recorded (module docstring, this entry) as a standing fact about *how* the convention was confirmed, not as a reason to keep blocking implementation work on it.

Decision:

* D015's normalization (`korkin_normalization_factor`, `korkin_normalized_assoc_legendre`) is **retained unchanged** — this task made no implementation changes, only added the Table 2 regression test and updated documentation/state.
* The "human transcription only" / "character-for-character PDF confirmation required" framing in D015, TASK_QUEUE.md, and AGENT_STATE.md is **updated**: those documents previously described the convention as awaiting a future PDF confirmation "before T030G onward relies on it." That framing is now replaced with: the convention is independently confirmed by two agreeing primary-source-derived checks (Eq. 14/15 analytical consistency, D015; Table 2 low-order values, this entry, D016) and is **not a blocker** for T030E, T030F, T030G, or later subtasks. A literal machine/visual PDF read of the typeset equations remains a nice-to-have for completeness, not a prerequisite.
* V2 (VALIDATION_MATRIX.md) is **not** advanced by this task — this is a documentation/evidence-closure and regression-test task only, per this task's own explicit scope restriction (no implementation change; T030E/F/later not begun).

Scientific consequence: None to any physics/numerics — the convention was already correct as of D015; this task only strengthens and documents the evidence for that correctness, and formally lifts a documentation-level caveat that was overstating the remaining uncertainty.

Numerical consequence: None — no implementation code was modified by this task.

Alternatives rejected: Claiming the literal PDF equation typography had now been machine-read — rejected outright and explicitly, per this task's instruction 4; nothing in this task involved reading the PDF file itself (still unavailable, poppler/PDF-text tooling absent). Leaving D015's "future PDF confirmation required before T030G" framing unchanged despite the new Table 2 evidence — rejected as understating the evidentiary state after this task's work; the residual caveat is retained (transcription, not machine-read) but no longer phrased as a blocker.

Required validation: `tests/korkin/test_legendre.py` (616 passed, 9 self-skipped, including the new `test_korkin_q_matches_table2_primary_source`); full repository pytest suite (749 passed, 36 skipped, 0 failed). No new `results/runs/` artifact was generated by this task (no implementation change to validate numerically beyond what D015's artifact and this task's new unit tests already cover; the existing `results/runs/T030D_correction_legendre_korkin_eq14_validation_20260910T082329Z/` remains the authoritative numerical-validation artifact for the D015/D016 convention).

Reversible?: Yes — a documentation/test-only change. A future literal PDF machine-read remains possible and welcome (would upgrade the evidence from "primary-source transcription, doubly corroborated" to "primary-source transcription, doubly corroborated, and machine-verified"), but is no longer required before relying on this convention.

Human approval required?: Yes — performed under explicit operator instruction (T030D evidence closure, SUPERVISED, this session), triggered directly by the operator supplying the Table 2 primary-source values.

References: Korkin et al. (2022) Table 2 values as transcribed by the human operator from the primary source this session — not independently machine-read from the archived PDF by this task's own tooling (same residual limitation as D015, restated precisely per this task's instruction 4). Same standard/textbook associated-Legendre closed-form references as D014/D015.

---

## D017 — T030E: element-layer optical-depth grid construction and layer-center omission

Date: 2026-09-10

Status: ACCEPTED

Question: T030E requires building the `nlr`-element-layer optical-depth grid (TOA at `tau=0`, BOA at `tau=tau0`, `nlr` equal-thickness element layers) with the T030 sign/coordinate convention made explicit and independent of the upstream `korkins/gsit` array layout (per this task's instruction 4). Two design choices have no single mathematically-forced answer: (a) how the boundary array is numerically constructed (repeated addition of `dtau` vs. an endpoint-exact method), and (b) whether to implement per-layer "center" optical depths alongside boundaries/thicknesses.

Evidence — boundary construction:

* `numpy.linspace(0.0, tau0, nlr+1)` is documented to set its first and last output elements to exactly the requested `start`/`stop` values, not merely to within rounding of them. This gives the TOA (`tau_boundaries[0] == 0.0`) and BOA (`tau_boundaries[-1] == tau0`) identities *by construction*, testable as exact equalities rather than needing their own closure-tolerance guard.
* The alternative — building `tau_boundaries[i] = i * dtau` via a Python/NumPy loop or `numpy.arange`-style repeated multiplication/addition with `dtau = tau0/nlr` computed once — offers no such guarantee for the final element: `nlr * (tau0/nlr)` is not guaranteed to equal `tau0` bit-for-bit in IEEE-754 arithmetic (division followed by multiplication is not generally the identity), so the BOA boundary would need a tolerance-guarded test instead of an exact one, for no benefit (both approaches have the same interior-node floating-point rounding regardless).
* `layer_thickness = numpy.diff(tau_boundaries)` (not `numpy.full(nlr, dtau)`) so tests exercise the actual per-element floating-point behaviour of the constructed grid, not a value trivially equal to itself by construction.

Evidence — layer-center omission:

* Neither `tests/korkin/BENCHMARK_SPEC.md` (Section 1, "Angular discretization requirements" paragraph describing the vertical/element-layer scheme) nor this task's cited mathematical source (paper Section 2.3.3/3.6.1, as described narratively in BENCHMARK_SPEC.md — literal PDF symbols still unavailable, same standing limitation as D015/D016) mentions a per-layer representative/"center" optical depth as part of the grid itself. T030E's own downstream consumers identified in TASK_QUEUE.md (T030I "element-layer single-scattering accumulation", T030L "Gauss-Seidel multiple-scattering iteration") are described in terms of layer boundaries/thicknesses, not centers.
* This task's own instruction 3 ("Do not create quantities that are not yet needed by downstream equations") is explicit; instruction 5's test list phrases the center check as conditional ("centers, if implemented"), confirming centers are optional for this subtask, not a required deliverable.
* Decision: `ElementLayerGrid` exposes `tau_boundaries` and `layer_thickness` only; no `tau_centers` field. If a later subtask's own governing equation is found to need a representative per-layer optical depth, it will be added then with its own explicitly-documented convention (arithmetic midpoint of `tau` is trivial to compute, but *which* representative point is appropriate for approximating the RTE's source-function integrand over a layer is a real numerical-method choice, not one to pre-empt here).

Decision:

* `element_layer_grid(tau0, nlr)` returns `ElementLayerGrid(nlr, tau0, dtau, tau_boundaries, layer_thickness)`, `tau_boundaries` via `numpy.linspace(0.0, tau0, nlr+1)`, `layer_thickness` via `numpy.diff(tau_boundaries)`, `dtau = tau0/nlr` as a convenience nominal scalar (documented as *not* the authoritative per-layer value — `layer_thickness` is).
* Layer indexing: layer `i` spans `[tau_boundaries[i], tau_boundaries[i+1]]` for `i = 0..nlr-1` — layer `0` is TOA-most, layer `nlr-1` is BOA-most, matching the natural read order of `tau_boundaries` itself (a design choice, not inferred from `korkins/gsit`, which was not consulted for this module).
* `tau0` must be finite and `> 0`; `nlr` must be a positive plain integer (non-bool) — both validated explicitly, never silently coerced/clipped (matching T030C/T030D's established input-validation style).
* Tolerances: `tol_spacing = 20*eps*max(|tau0|,1)` (single-subtraction rounding bound) and `tol_closure = 20*nlr*eps*max(|tau0|,1)` (Higham recursive-summation bound over `nlr` terms) — same `C=20` safety constant and derivation style as T030C (D013)/T030D (D015), not fitted to any observed run; actual observed errors (max `1.56e-15` across 7 test cases including `nlr=1000`) confirm real headroom.
* V2 (VALIDATION_MATRIX.md) is **not** advanced by this task — the optical-depth grid is one pre-benchmark building block among the remaining T030 subtasks; no scattering/phase-function/GSIT solver code exists yet.

Scientific consequence: None — a pure vertical-grid utility, no RT physics (scattering, source function, surface reflection) implemented. Establishes the `tau` axis T030C/T030D's docstrings anticipated but did not yet instantiate.

Numerical consequence: None beyond this module's own tested properties.

Alternatives rejected: Building boundaries via repeated addition/`numpy.arange` — rejected per the boundary-construction evidence above (no endpoint-exactness guarantee, no offsetting benefit). Implementing `tau_centers` pre-emptively "for completeness" — rejected per this task's own instruction 3 and the absence of any current downstream requirement for it; speculative API surface is exactly what that instruction warns against.

Required validation: `tests/korkin/test_optical_depth_grid.py` (80 tests: invalid-input rejection, TOA/BOA exactness, shape identities, positivity/monotonicity, spacing/closure tolerance checks across 7 cases spanning the frozen benchmark and 6 non-benchmark cases including `nlr=1` and `nlr=1000`, frozen-benchmark cross-check against the actual config file, deterministic repeatability, and a structural check that no `absorbing_slab` import exists) — all passing. `results/runs/T030E_optical_depth_grid_validation_20260910T084546Z/` (all 7 cases + explicit benchmark case, max observed error `1.56e-15`). Full repository pytest suite: 829 passed, 36 skipped, 0 failed.

Reversible?: Yes — an isolated, additive module (imports nothing from `quadrature.py`/`legendre.py`/`absorbing_slab.py`) with no other code depending on it yet; a future subtask needing layer centers can add them with a follow-up DECISIONS.md entry documenting the chosen representative-point convention.

Human approval required?: Yes — performed under explicit operator instruction (T030E, SUPERVISED, this session).

References: `numpy.linspace` documentation (endpoint-exactness guarantee, NumPy 2.4.6, queried directly from the installed `venus-rt` environment this session). Higham, *Accuracy and Stability of Numerical Algorithms* (recursive-summation error bound, same treatment as D013).

---

## D018 — T030F: scattering-angle sign convention and phase-function coefficient scaling

Date: 2026-09-10

Status: ACCEPTED

Question: T030F requires (a) a scattering-angle-cosine formula built from this project's own `mu`/`mu0` sign convention (D011), not copied from a textbook convention that may use the opposite sign meaning, and (b) a decision on whether the Legendre-moment phase-function reconstruction applies a `(2*l+1)` scaling factor — both explicitly not to be inferred from the upstream `korkins/gsit` repository (this task's instruction 2/4).

Evidence — scattering-angle sign, derived from first principles (this task's instruction 2: "write down the vector geometry ... before coding"):

* Fixing a z-axis along increasing `tau` (downward, per D011/D017), a propagation direction with cosine `mu` and azimuth `phi` is `s(mu,phi) = (sqrt(1-mu^2)cos(phi), sqrt(1-mu^2)sin(phi), mu)`. `mu>0` gives positive z-component (downward propagation) — "descending" — matching D011's convention *by construction*.
* The solar zenith angle SZA is, by its standard definition, the angle between the *upward*-pointing local zenith (`-z` in this frame) and the direction *toward* the sun, `u`; so `u_z = -cos(SZA)`. The *incident photon's propagation direction* (light travels FROM the sun) is `s0 = -u`, giving `s0_z = cos(SZA)`. Writing `mu0 = cos(SZA)`: **no sign flip is needed** — `mu0` maps directly onto `s0`'s z-component in this project's downward-positive frame. This matches the frozen benchmark's positive `mu_0 = cos(45deg)` representing a downward-travelling direct beam (sun above horizon).
* Scattering angle `Theta` is the angle between the incident direction `s0` and the outgoing direction `s` (forward scattering `Theta=0` when `s=s0`, backscatter `Theta=pi` when `s=-s0` — the standard physical definition). `cos(Theta) = s0.s = mu*mu0 + sqrt(1-mu^2)*sqrt(1-mu0^2)*cos(phi-phi0)`, depending on `phi`,`phi0` only through their difference (an algebraic consequence, not an extra assumption). This is the standard spherical-trigonometry "addition formula" (paper's own footnote territory — not Korkin-specific), with a `+` sign between the two terms that follows *specifically* from this project's own `mu`/`mu0` convention, not from either textbook sign convention picked arbitrarily.
* Verified against an **independently-constructed 3-D unit-vector dot-product reference** (`tests/korkin/test_scattering_geometry.py::_vector_dot_product_reference`), which builds the two vectors explicitly via sin/cos/sqrt and takes `numpy.dot` — a different code path from the production module's single closed-form scalar expression, per this task's instruction 3 ("must not simply duplicate the same scalar expression"). Matched across the full frozen benchmark geometry grid (8 view-mu magnitudes x 2 signs x 5 relative azimuths = 80 points) to `2.22e-16` max error (`results/runs/T030F_scattering_phase_validation_20260910T085733Z/`).

Evidence — phase-function coefficient scaling (this task's instruction 4):

* `tests/korkin/BENCHMARK_SPEC.md` (Section 2/3, already established at T030A/D011) states explicitly, for both frozen benchmark cases, that the stored `xk` moment array is "already scaled by `(2k+1)`, per paper Section 3.5; not yet scaled by `omega_0/2`." This is a direct statement from the frozen specification, not an inference from upstream code.
* Consequence: the plain, unscaled sum `p(c) = sum_l xk[l]*P_l(c)` (no additional `(2*l+1)` factor) is the correct reconstruction, since that factor is already baked into `xk`.
* **Verified as a hard physics/math gate** (this task's instruction 4): applying the plain-sum formula to Case A's frozen Rayleigh moments `xk=[1.0, 0.0, 0.5]` reconstructs the textbook analytic Rayleigh phase function `p(c) = 3/4*(1+c^2)` to `2.22e-16` max error over 2001 points in `[-1,1]` — an identity that would fail immediately if either no `(2k+1)` scaling had actually been baked into `xk` (contradicting the frozen spec's own statement) or if this module additionally re-applied one on top.
* Further verified with three synthetic, non-Rayleigh coefficient sets specifically chosen to detect an accidental `(2*l+1)` re-scaling on each individual degree (`xk=[0,1,0]` -> `p(c)=c`, not `3c`; `xk=[0,0,1]` -> `p(c)=(3c^2-1)/2`, not `5*(3c^2-1)/2`; `xk=[2,0,0,0,3]` -> `p(c)=2+3*P_4(c)`, not `2+27*P_4(c)`) — all exact to `1e-12`.

Evidence — aerosol (l=0..35) moment availability (this task's instruction 7):

* The 36 aerosol phase-function moments are **already frozen** in project evidence (`experiments/configs/t030_korkin_single_layer_benchmark.yaml`, `case_B_aerosol_lambertian_surface.phase_function_moments_xk`, established at T030A/D011) — not missing, so this task does not flag a missing-data condition. Their *physical provenance* ("volcanic Model 3" from the paper's own bibliography reference [99], Kuik/de Haan/Hovenier 1992) remains **UNVERIFIED** (BENCHMARK_SPEC.md, unchanged by this task) — a distinct fact from availability.
* This task uses those frozen values, and a separate purely-synthetic 36-element array, ONLY to exercise `legendre_phase_function`'s numerical finiteness/stability over the full `l=0..35` degree range at benchmark-relevant scattering-angle cosines — both finite, no NaN/Inf. **No claim of aerosol physical validation is made** (no non-negativity assertion, no normalization check, no comparison to the Korkin benchmark reference table for this coefficient set) — that remains for T030N.

Decision:

* `cos_scattering_angle(mu, mu0, relative_azimuth)` (`src/venus_rt/rt/korkin_single_layer/scattering_geometry.py`) implements `mu*mu0 + sqrt(1-mu^2)*sqrt(1-mu0^2)*cos(relative_azimuth)`, exactly as derived above; `mu0_from_solar_zenith_angle_deg(sza_deg)` implements `cos(radians(sza_deg))` with no sign flip, per the derivation above.
* `legendre_phase_function(cos_theta, xk)` (`src/venus_rt/rt/korkin_single_layer/phase_function.py`) implements the plain sum `sum_l xk[l]*P_l(c)`, **no `(2*l+1)` factor**, reusing T030D's `ordinary_legendre` for `P_l`.
* Both modules import nothing from `venus_rt.rt.absorbing_slab` (T020, D009) or from each other's T030 sign-convention assumptions beyond the shared `mu` meaning already established (D011); `phase_function.py` imports only `legendre.py` (T030D), not `scattering_geometry.py` or `optical_depth_grid.py` — T030F's own instruction 8 scope (no TOA-flux normalization, no Fourier/azimuthal decomposition, no RT source terms) is respected structurally, not just by omission.
* V2 (VALIDATION_MATRIX.md) is **not** advanced by this task — geometry and ordinary-Legendre phase reconstruction are pre-benchmark building blocks; no scattering-integral/source-function/GSIT solver code exists yet.

Scientific consequence: Establishes the scattering-angle sign convention and phase-function coefficient semantics before any RT source-term code (T030H onward) consumes them — an error here (e.g. the wrong sign on the dot-product cross term, or a spurious `(2l+1)` factor) would silently corrupt every later single-scattering and multiple-scattering calculation without necessarily producing an obviously-wrong result, exactly the class of subtle convention error the upstream repository's own errata history (D010/D011) shows is plausible. Caught and settled now, before any consumer exists.

Numerical consequence: None to any existing validated result (T020 V1, T030C/D/E). Confined to the two new T030F modules and their own tests/artifact.

Alternatives rejected: Using the more commonly textbook-printed scattering-angle formula with a `-` sign between the `mu*mu0` and azimuthal terms (the form that appears when `mu`/`mu0` are defined with opposite sign meanings relative to a single "upward-positive" axis, e.g. Chandrasekhar/Liou's classical presentation) — rejected because it does not match this project's own `mu` convention (D011), where `mu` and `mu0` both denote *propagation*-direction cosines relative to the same downward-positive axis; using it here without adapting for D011 would have been exactly the "reuse T020/textbook semantics without checking" error this task's instruction 2 explicitly warns against. Applying a `(2*l+1)` factor "to match a textbook Legendre-moment phase-function definition" — rejected because the frozen benchmark specification states the stored `xk` already carries that factor; applying it again would double-scale every `l>=1` term (verified to break the Rayleigh identity in local testing before settling on the correct formula).

Required validation: `tests/korkin/test_scattering_geometry.py` (373 tests: invalid-input rejection, all requested limiting cases, azimuth periodicity, direction-exchange symmetry, `mu=+/-1`/`mu=0` limits, output-range invariant, full benchmark-geometry-grid coverage, and comparison against the independent 3-D vector-dot-product reference); `tests/korkin/test_phase_function.py` (49 tests: Rayleigh closed-form/dense-grid/non-negativity/even-symmetry/isotropic-limit, angular normalization via Gauss-Legendre quadrature, three `(2l+1)`-scaling-detection synthetic cases, degree-35 synthetic and frozen-aerosol stability checks, deterministic repeatability, scalar/array shape behaviour) — all passing. `results/runs/T030F_scattering_phase_validation_20260910T085733Z/` (full benchmark-grid vector-reference comparison, Rayleigh/isotropic/normalization/scaling-detection results, degree-35 stability, max observed error `2.22e-16`). Full repository pytest suite: 1251 passed, 36 skipped, 0 failed.

Reversible?: Yes — two isolated, additive modules (`scattering_geometry.py` imports nothing from other T030 modules; `phase_function.py` imports only T030D's `legendre.py`) with no other code depending on them yet.

Human approval required?: Yes — performed under explicit operator instruction (T030F, SUPERVISED, this session).

References: Standard spherical-trigonometry addition formula / spherical law of cosines (elementary, public-domain geometry, cited by the paper's own footnotes per TASK_QUEUE.md T030F "Mathematical source," not independently verified as a citation — CLAUDE.md §20's citation-verification requirement targets scientific/physical claims, not elementary geometry). Textbook analytic Rayleigh phase function `p(Theta)=3/4*(1+cos^2 Theta)` (standard atmospheric-radiative-transfer result, e.g. Liou, *An Introduction to Atmospheric Radiation* — not independently DOI-verified by this task, used here only as an independent, non-Korkin mathematical cross-check per TASK_QUEUE.md T030F's own framing, not as a literature claim requiring REFERENCES.md registration).

---

## D019 — T030G: phase-function-moment coefficient hierarchy resolved; TOA solar-flux normalization remains BLOCKED

Date: 2026-09-10

Status: PARTIALLY ACCEPTED — coefficient hierarchy (instructions 1–4, 6, 9, 10) ACCEPTED; TOA solar-flux normalization (instruction 5) explicitly UNRESOLVED, task finishes BLOCKED per its own governing instruction, not DONE

Question: T030G is a normalization/convention gate required before T030H (exact single-scattering closed form) can correctly consume the frozen `xk` moment arrays and reproduce absolute benchmark intensities. It requires resolving, independently of upstream code: (1) the coefficient hierarchy between "physical," "`(2l+1)`-scaled," and "albedo-scaled" phase-function moments; (2) `omega0` scaling; (3) TOA solar-flux normalization; (4) the Fourier `(2-delta_m0)` weight's placement; (5) compatibility with T030D's corrected `Q_l^m` normalization (D015/D016); (6) the aerosol array's coefficient level. This task's own governing instruction is explicit: if TOA-flux normalization cannot be uniquely determined, the task must finish BLOCKED, not DONE, and must not invent a convention.

Evidence — coefficient hierarchy (five distinct concepts, per this task's instruction 2):

* **A. Physical normalized phase function** `p(c)`: `0.5*integral(-1,1) p(c) dc = 1` (standard atmospheric-RT convention, not Korkin-specific).
* **B. Physical ("reduced") Legendre coefficients** `chi_l`, via `p(c) = sum_l (2l+1)*chi_l*P_l(c)`. The normalization above forces `chi_0=1` for any valid phase function (`integral P_l dc` is `2` for `l=0`, `0` for `l>=1`, a standard Legendre identity — so `integral p dc = 2*chi_0`, set `=2`, giving `chi_0=1`). `chi_1` is, by the standard textbook definition `g = 0.5*integral c*p(c) dc`, exactly the asymmetry parameter.
* **C. `(2l+1)`-scaled moments** `xk_l = (2l+1)*chi_l`. **This is the level the frozen benchmark's own `xk` arrays are stored at** — BENCHMARK_SPEC.md (Section 2/3, established at T030A/D011) states `xk` is "already scaled by `(2k+1)`, per paper Section 3.5." Consequently `xk_l` IS what T030F (D018) already calls its consumed coefficient — **T030F's implementation and API needed no change**, per this task's instruction 3 ("If T030F naming/documentation is ambiguous but numerically correct, minimally clarify it rather than changing correct mathematics unnecessarily"); this decision only adds the explicit level name/hierarchy around it.
* **D. Single-scattering-albedo-scaled moments** `xk_l^RT = (omega0/2)*xk_l`. Two independent sources agree: (i) the human operator's primary-source transcription supplied for this task: the Korkin manuscript states, in its single-scattering examples, that the moments supplied to those routines are "scaled by half of the single scattering albedo" — matching BENCHMARK_SPEC.md's pre-existing note (T030A/D011) that `xk` is "not yet scaled by `omega_0/2` — that scaling is applied by the solver"; (ii) standard, non-Korkin plane-parallel scattering-source theory (Chandrasekhar 1960; Liou 2002 Ch. 6): the `m=0` azimuthal Fourier component of the scattering source picks up exactly `omega0/(4*pi) * integral(0,2pi) dphi' = omega0/2` after the trivial azimuthal integral — independently derivable without reading the paper's own symbols, and consistent with the transcribed fact.
* **E. Fourier-order (`m`) source moments**: same `(omega0/2)` scaling per degree `l`, used with `Q_l^m(mu)*Q_l^m(mu0)` (T030D addition-theorem product) in place of `P_l(c)`. A *separate* `fourier_azimuthal_weight(m)` (`1.0` for `m=0`, `2.0` for `m>0` — BENCHMARK_SPEC.md's already-documented `deltm0`, T030B/D012) applies at the Fourier-reconstruction/summation stage, **not implemented here** (T030K's scope) — only exposed as a frozen constant per this task's instruction 6 ("freeze the algebraic normalization so T030K cannot later choose it ad hoc").

Evidence — Rayleigh cross-check (this task's instruction 3):

* `xk=[1.0, 0.0, 0.5]` → `chi = xk/(2l+1) = [1.0, 0.0, 0.1]`. `chi_1=0` matches the well-known physical fact that Rayleigh scattering is forward/backward symmetric (`g=0`) — an independent physical sanity check, not merely an arithmetic identity.
* `xk` (level C) reconstructs `p(c)=3/4*(1+c^2)` exactly via the *unchanged* `legendre_phase_function` (T030F) — max error `2.22e-16` over 2001 points — confirming `xk`'s classification as level C, not level B or D (feeding level-B `chi` into `legendre_phase_function` instead was verified to break the reconstruction by more than `1e-3`, a deliberate negative-control test, `tests/korkin/test_phase_moment_scaling.py::test_conflating_physical_and_scaled_moments_breaks_rayleigh_reconstruction`).

Evidence — omega0 scaling and limiting cases (this task's instruction 4):

* `omega0=0`: `xk_rt` all-zero (scattering source vanishes, pure-absorption limit) — exact.
* `omega0=1`: `xk_rt = xk/2` exactly (`2.22e-16`-level error) — the conservative-scattering limit; the `1/2` persists at full albedo since it is the azimuthal-integral factor, not part of the albedo itself. Explicitly ruled out, by direct numeric comparison: "extra factor of 2" (`xk_rt == xk`), "missing 1/2" (same check), "accidental `pi`" (`xk_rt == xk/(2*pi)` or `xk*pi/2`) — none match.
* Benchmark `omega0=0.99999999`: `xk_rt = [0.499999995, 0.0, 0.2499999975]`, matching `(omega0/2)*xk` to `8.33e-16`, and correspondingly close to the `omega0=1` case (difference `<1e-7`), as expected for near-conservative scattering.
* `omega0` validated to `[0,1]`; no benchmark-specific exception needed (`0.99999999` already lies within range).
* Double-application of the scaling explicitly tested to differ from single application at the expected (not accidentally-coincident) values — guards against the "apply omega0 twice" bug class this task's instruction 8 lists.

Evidence — TOA solar-flux normalization: **UNRESOLVED** (this task's instruction 5):

* Every existing project record — BENCHMARK_SPEC.md (T030A/D011), independently re-examined at T030B/D012 and again for T030D/D015/D016 — states that the paper's Eq. 25 (and the related BOA reflection terms, Eq. 17/28–30) could not be read for their literal symbolic content: only the surrounding narrative prose extracted cleanly from the archived PDF. That prose establishes *qualitatively* that Eq. 25's normalization choice introduces factors of `2` into the BOA reflection terms (both the direct-beam and diffuse-upward terms) and interacts with an erratum-flagged `pi/mu_0` factor in the printed Eq. 17 (the code "accounts for this factor properly" per the repository README, independently corroborated in the paper's own prose) — but not the *quantitative* relationship between the benchmark's reported "intensity" and a physical incident flux (`F0`, `pi*F0`, `mu0*F0`, or another specific dimensionless choice).
* This session re-confirmed, directly: no PDF-rendering tool (poppler/`pdftoppm`/`pdftotext`) and no Python PDF-text library (`pypdf`, `PyPDF2`, `fitz`, `pdfminer`, `pdfplumber`) is available in this environment or the `venus-rt` conda environment. No new primary-source evidence pinning down Eq. 25's literal form was supplied for this task — unlike the `omega0/2` fact (this task) and the Eq. 14/15 and Table 2 facts (T030D, D015/D016), each of which *was* supplied and resolved a specific, named ambiguity.
* Attempting to guess a specific convention (e.g. assuming `F0=1`, `pi*F0=1`, or `mu0*F0=1`) was explicitly rejected: this task's own instruction 5 states "Do not assume `F0=1`, `pi F0=1`, or `mu0*F0=1` without evidence," and the closing instruction states plainly: "If the manuscript does not permit a unique determination, T030G must finish as BLOCKED rather than invent a convention" / "If TOA flux normalization remains genuinely ambiguous, do NOT mark T030G DONE. Report BLOCKED instead."

Evidence — Fourier `(2-delta_m0)` placement (this task's instruction 6):

* BENCHMARK_SPEC.md already documents (T030B/D012, from the paper's own `gsit.py` driver-code narrative) that azimuthal accumulation is "via `deltm0` Kronecker-delta weighting (`1.0` for m=0, `2.0` for m>0)" — this is the Fourier-*reconstruction* weight (summing `I_m(tau,mu)*cos(m*Delta phi)` terms into the azimuth-dependent intensity), a fact already on record before this task, not newly discovered here.
* This task's contribution is establishing *where that factor does not live*: not inside the per-Fourier-order `omega0/2` source scaling (level D/E, same constant for every `m`), and not inside `Q_l^m`'s own normalization (confirmed below).

Evidence — T030D cross-check, no contradiction found (this task's instruction 9):

* `korkin_normalized_assoc_legendre`'s own orthogonality integral (D015/D016) is uniformly `2/(2l+1)` for *every* `m`, including `m>0` — re-verified directly by quadrature in this task (`(m,l) in {(1,3),(2,5),(5,9)}`, max error `8.33e-16`), independent of D015/D016's own test suite.
* This is exactly the precondition for `fourier_azimuthal_weight(m>0)=2.0` (level E) to be the correct, *non-redundant* location for that factor: had `Q_l^m` instead carried an internal `(2-delta_m0)` factor (as D014's incorrect generic-Schmidt convention would have), applying `fourier_azimuthal_weight` externally on top would double-count it. Since `Q_l^m`'s normalization is uniform (no internal factor), no double-counting occurs. **No contradiction found; the T030D definition is unmodified**, per this task's own instruction ("Do not modify the T030D definition unless a genuine contradiction is found").

Evidence — aerosol array classification (this task's instruction 10):

* The frozen 36-element aerosol `xk` array is classified as level C, the *same* level as Rayleigh's `xk` — BENCHMARK_SPEC.md states it is "already scaled by `(2k+1)`, same convention as Case A" (Section 3, established at T030A/D011).
* Cross-check: `chi_1 = xk[1]/3 = 2.084911/3 = 0.694970333...`, matching the paper's *own stated* asymmetry-parameter value already recorded in BENCHMARK_SPEC.md ("Average scattering cosine (asymmetry parameter g) ... approx 0.695," itself sourced from the paper, not derived by this project) to `0.0` error — strong independent corroboration of the classification, using a number this project did not compute for that purpose originally.
* No value in the aerosol array was altered; the config file was re-read and compared after this task's tests ran, confirmed byte-identical. Physical provenance ("volcanic Model 3," Kuik/de Haan/Hovenier 1992) remains **UNVERIFIED**, unchanged from T030A/D011 — this task makes no physical-validation claim about the aerosol phase function.

Decision:

* `src/venus_rt/rt/korkin_single_layer/phase_moment_scaling.py` implements the resolved portion of the hierarchy: `physical_moments_from_scaled_moments`/`scaled_moments_from_physical_moments` (levels C↔B), `apply_single_scattering_albedo_scaling`/`remove_single_scattering_albedo_scaling` (levels C↔D, with `validate_single_scattering_albedo` enforcing `[0,1]`), and `fourier_azimuthal_weight` (frozen level-E constant only, no Fourier summation implemented). All functions are pure (return new arrays; verified non-mutating by test). **No TOA-flux/intensity-normalization function is implemented** — deliberately absent, since it is the unresolved item.
* `venus_rt.rt.korkin_single_layer.phase_function.legendre_phase_function` (T030F) is **unchanged** — confirmed, not merely assumed, to already operate at level C.
* `venus_rt.rt.korkin_single_layer.legendre.korkin_normalized_assoc_legendre` (T030D) is **unchanged** — no contradiction found with the hierarchy established here.
* `tests/korkin/BENCHMARK_SPEC.md` gains an additive clarification subsection recording the coefficient hierarchy and the TOA-flux BLOCKED status (Section numbering/existing content otherwise unchanged, matching the precedent set by T030B's additive "zero-reference resolution" update, D012) — no frozen parameter value is altered.
* **T030G's overall status is BLOCKED, not DONE**, per this task's own explicit governing instruction. Items 1–4, 6, 9, 10 are resolved and independently validated (below); item 5 (TOA solar-flux normalization) is recorded as `EVIDENCE REQUIRED` / `EXTERNAL RESEARCH REQUIRED` (CLAUDE.md §7/§21) and is a new blocker (`B006`, AGENT_STATE.md) for any task that needs absolute benchmark-intensity normalization — **T030H must not proceed past its own single-scattering *closed-form structure* into producing benchmark-comparable absolute intensities until B006 is resolved** (T030H's own scope, when authorized, should be scoped by the human operator with this in mind).
* V2 (VALIDATION_MATRIX.md) is **not** advanced by this task — a convention-gate task with no RT source-function/GSIT code.

Scientific consequence: Establishes, before any RT source-term code exists, the coefficient hierarchy an incorrect implementation could otherwise silently get wrong (the exact error classes this task's instruction 8 lists: extra/missing `(2l+1)`, extra/missing `1/2`, accidental `pi`, double-applied `omega0`) — each verified not to be present. Leaves TOA-flux normalization honestly unresolved rather than risking a silently-wrong absolute intensity scale propagating through T030H onward, which would be very difficult to detect later (a wrong overall scale factor can still produce plausible-looking relative radiance patterns).

Numerical consequence: None to any existing validated result (T020 V1, T030C/D/E/F). Confined to the new T030G module/tests/artifact; `legendre.py` and `phase_function.py` are read, not modified.

Alternatives rejected: Assuming a specific TOA-flux convention (`F0=1`, `pi*F0=1`, or `mu0*F0=1`) "because it's the most common choice in the literature" — rejected outright per this task's own explicit instruction; a wrong guess here would silently corrupt every subsequent benchmark-intensity comparison (T030N) in a way later validation gates might not clearly surface as *this specific* error. Deferring the whole task (including the resolvable items) until TOA-flux normalization can be pinned down — rejected, since items 1–4/6/9/10 are genuinely independently resolvable now, from evidence already in hand, and doing so now reduces the risk of exactly this class of subtle convention error being introduced ad hoc inside a later, larger task (T030H) under time pressure.

Required validation: `tests/korkin/test_phase_moment_scaling.py` (52 tests: invalid-input rejection, non-mutation, round-trip transformations, low-order hand calculations for both Rayleigh and aerosol, `omega0` limiting cases with explicit negative-control checks against the listed bug classes, double-application detection, physical-vs-scaled-coefficient conflation negative control, `l=0` normalization cross-checked against independent quadrature, Fourier-weight values, T030D cross-check, deterministic repeatability, aerosol classification without value alteration) — all passing. `results/runs/T030G_phase_moment_scaling_validation_20260910T100554Z/` (full hierarchy, Rayleigh/benchmark-omega0/Fourier-weight/T030D-cross-check/aerosol results, max observed error `8.33e-16`, explicit BLOCKED status recorded in `metrics.json`). Full repository pytest suite: 1303 passed, 36 skipped, 0 failed.

Reversible?: Yes — an isolated, additive module (imports only `legendre.py` for its own T030D cross-check test, not from `scattering_geometry.py`/`optical_depth_grid.py`/`absorbing_slab.py`) with no other code depending on it yet. TOA-flux normalization can be resolved in a future session (human-operator primary-source evidence, or authorized PDF-rendering tooling) without requiring any change to this module.

Human approval required?: Yes — performed under explicit operator instruction (T030G, SUPERVISED, this session). The BLOCKED status itself is an explicit human-review trigger (B006, AGENT_STATE.md).

References: Chandrasekhar, *Radiative Transfer*, Oxford, 1950 (classical plane-parallel scattering-source-function formalism, standard `omega0/2`-type azimuthal-integral factor — not independently DOI-verified by this task, cited as well-known textbook-level RT theory per CLAUDE.md §20's distinction between scientific/physical claims and elementary/standard derivations, consistent with D013/D015's treatment of comparable textbook citations). Liou, *An Introduction to Atmospheric Radiation*, 2nd ed., Academic Press, 2002, Ch. 6 (same). Korkin et al. (2022) "scaled by half of the single scattering albedo" statement, as transcribed by the human operator from the primary source this session — not independently machine-read from the archived PDF by this task's own tooling (same residual limitation as D015/D016, restated precisely per those entries' precedent).

---

## D020 — T030G NORMALIZATION CLOSURE: TOA incident-flux normalization resolved (`I0 = 2*pi`), Blocker B006 CLOSED

Date: 2026-09-10

Status: ACCEPTED — resolves D019's residual BLOCKED item; T030G is now DONE

Question: D019 left T030G's item 5 (TOA solar-flux normalization) explicitly `EVIDENCE REQUIRED`/`EXTERNAL RESEARCH REQUIRED`, recorded as Blocker B006, because the paper's Eq. 25 (and related Eq. 17/28–30) could not be read for their literal symbolic content in this environment. The human operator has now supplied a primary-source transcription of Section 3.5. Does it resolve B006 uniquely, without inventing a convention, and is it consistent with everything D019 already implemented?

Evidence — Eq. 25 normalization (primary-source transcription, this session):

* The paper explicitly sets `I0 = 2*pi` as its TOA incident-flux normalization, stating the overall RTE scaling is arbitrary — `2*pi` is simply the value chosen for `gsit`, not a physically-derived quantity. This directly answers T030G's original instruction 5 ("Determine exactly what the paper normalizes at TOA... Do not assume `F0=1`, `pi F0=1`, or `mu0*F0=1` without evidence") with an actual transcribed value, not a guess.

Evidence — Eq. 24 → Eq. 26 algebra (independently re-derived and verified numerically in this session, not merely accepted from the transcription):

* Eq. 24's direct-beam single-scattering source contains the factor `omega0/(4*pi) * I0`. Substituting `I0=2*pi`: `omega0/(4*pi) * 2*pi = omega0 * (2*pi)/(4*pi) = omega0/2` — verified both symbolically (cancellation is exact, `2*pi/4*pi = 1/2`) and numerically in Python for `omega0 in {0, 0.3, 0.5, 1, 0.99999999}`, error `0.0` in every case (`results/runs/T030G_phase_moment_scaling_validation_20260910T140234Z/`).

Evidence — Eq. 27 moment scaling, cross-checked against D019's existing implementation:

* The paper absorbs `omega0/2` into the phase-function expansion moments: `xk_l^RT = (omega0/2) * xk_l`, with `x0_RT = omega0/2` in particular (since `xk_0 = chi_0 = 1` always, D019 level B). This is **exactly** `apply_single_scattering_albedo_scaling`'s existing formula (D019, unchanged since its own implementation) — verified by direct comparison in this session (`test_eq27_matches_production_scaling_function`): the literal `omega0/(4*pi)*I0` expression, evaluated with `TOA_INCIDENT_FLUX_I0`, matches the production function's output to `<1e-12`. **No code change to `apply_single_scattering_albedo_scaling` was needed or made** — this closure independently confirms, via a second, paper-specific derivation route (I0-based), a factor D019 had already derived correctly from standard (non-Korkin) `m=0` azimuthal-integral RT theory alone (Chandrasekhar/Liou). Two independent derivations landing on the identical formula is strong corroboration, not a coincidence requiring further investigation.

Evidence — Eq. 28–30 lower-boundary consequences (independently re-derived and verified algebraically, this session — not merely accepted from the transcription, per this task's own instruction 1):

* Eq. 28's BOA direct-beam Lambertian reflection term is given as `2*rho*mu0*exp(-tau0/mu0)` (`rho` = surface albedo). Independently reconstructed from the standard (non-Korkin) Lambertian-BRDF formula for a collimated beam reflected isotropically off a horizontal surface: `L_reflected = (rho/pi) * [mu0 * I0 * exp(-tau0/mu0)]` (flux hitting the surface, reflected with the standard `1/pi` isotropic-reflectance factor). Substituting `I0=2*pi`: `(rho/pi)*mu0*2*pi*exp(...) = 2*rho*mu0*exp(...)` — the `pi`s cancel exactly, reproducing Eq. 28's stated form precisely. Verified numerically for 12 `(rho, mu0)` combinations spanning `rho in {0, 0.3, 0.7, 1}`, `mu0 in {0.2, 0.5, 0.9}`: max error `2.78e-17`.
* Eq. 29 states azimuthal averaging converts the diffuse contribution to twice the `m=0` Fourier component — i.e. structurally the same kind of factor as this project's own `fourier_azimuthal_weight(m>0)=2.0` (the `deltm0` weight, already documented since T030B/D012), applied to the diffuse (not direct-beam) reflection term.
* Eq. 30 therefore contains factors of `2` in **both** the direct-beam term (Eq. 28, origin: `I0/pi = 2`) and the diffuse `m=0` term (Eq. 29, origin: the `deltm0` Fourier-reconstruction weight) — **numerically equal, algebraically distinct**, exactly as this task's own framing states. This is a genuine, useful cross-check: it confirms T030G's (D019) existing structural separation between level-D/E's `omega0/2` scaling and the separate `fourier_azimuthal_weight` was the *correct* design choice, not merely a defensible one — had they been conflated into one mechanism, this Eq. 28-vs-29 distinction (two same-valued but differently-sourced factors of 2 in the very same boundary condition) would have been impossible to represent correctly.
* **Not implemented here** — Eq. 28/29/30's actual reflection-term computation remains T030J's scope (this task's own instruction 8 restriction, unchanged); this entry records the algebra as evidence for T030J to build on, cross-checked, not pre-empted.

Evidence — physical-units distinction (this task's instruction 3/4 — no SI units introduced):

* `I0 = 2*pi` is confirmed, by the paper's own words ("the overall RTE scaling is arbitrary"), to be a **normalized bookkeeping constant**, not a physical solar irradiance in W/m² or any other SI unit.
* Consequence for the benchmark reference table: its "intensity" values (`data/benchmark/korkin_gsit/test_gsit_Rayleigh_Aerosol_srf.txt`) are **normalized RT intensities under this chosen incident-flux convention** — internally comparable (to each other, and to this project's own future T030 solver output computed under the identical convention) but **not** absolute SI radiances, and not directly comparable to an absolute-radiometric VIRTIS measurement without a separate, explicitly-flagged physical flux-scaling step that is not part of T030 at all. No SI unit, physical flux value, or radiometric calibration constant was invented or assumed anywhere in this closure.

Decision:

* `src/venus_rt/rt/korkin_single_layer/phase_moment_scaling.py` gains `TOA_INCIDENT_FLUX_I0 = 2*pi` (module-level constant, with an import-time self-consistency assertion `TOA_INCIDENT_FLUX_I0/(4*pi) == AZIMUTHAL_M0_ALBEDO_FACTOR`, so the two constants cannot silently diverge). **No other implementation code changed** — `apply_single_scattering_albedo_scaling`, `remove_single_scattering_albedo_scaling`, `AZIMUTHAL_M0_ALBEDO_FACTOR`, `fourier_azimuthal_weight`, and every level-B/C/D/E transformation from D019 are unchanged, now with a second confirmed derivation route documented alongside the original.
* The module docstring's "UNRESOLVED" section is replaced with a "RESOLVED" section recording the full Eq. 24–30 derivation chain; `tests/korkin/BENCHMARK_SPEC.md` Section 8 is updated in place (same section D019 added, additively revised — no other frozen content altered) from "UNRESOLVED" to "RESOLVED," recording the identical derivation for future-session reference.
* **Blocker B006 is CLOSED** (AGENT_STATE.md). **T030G is now DONE** (TASK_QUEUE.md), superseding D019's `BLOCKED` status — all of this task's original governing instructions (1–6, 9, 10) are now resolved and independently validated; no T030G blocker remains.
* T030H may now proceed using `TOA_INCIDENT_FLUX_I0` and the coefficient hierarchy to develop both its closed-form single-scattering *structure* and (within the resolved normalized-intensity convention) benchmark-comparable numerical output — the caveat TASK_QUEUE.md's T030H prerequisites note previously carried (structure-only, absolute intensities deferred) is lifted.
* V2 (VALIDATION_MATRIX.md) is **not** advanced by this task — a convention-gate closure, still no RT source-function/GSIT solver code exists.

Scientific consequence: Completes the normalization-convention foundation T030H onward depends on, with the TOA-flux ambiguity that most risked a silent, hard-to-detect absolute-scale error now closed by a directly-transcribed, algebraically-verified paper value rather than an assumption. The two-independent-derivation agreement for `omega0/2` (I0-based and standard-RT-theory-based) is itself a form of validation of D019's earlier work, not just new information.

Numerical consequence: None to any existing validated result or previously-passing test (T020 V1, T030C/D/E/F, D019's own 52 tests all still pass unchanged). Confined to new constant/tests/documentation in the T030G module.

Alternatives rejected: None applicable — this is a resolution of a previously-open evidence gap using newly-supplied primary-source evidence, not a choice among competing conventions. (D019 itself already rejected guessing `F0=1`/`pi*F0=1`/`mu0*F0=1` "without evidence," per that entry's own alternatives-rejected section — this entry supersedes that residual gap with an actual transcribed value rather than revisiting the rejected guesses.)

Required validation: `tests/korkin/test_phase_moment_scaling.py` (74 tests, was 52 — 22 new: `TOA_INCIDENT_FLUX_I0` frozen-value check, self-consistency with `AZIMUTHAL_M0_ALBEDO_FACTOR`, Eq. 24→26 algebra at 5 `omega0` values, Eq. 27-vs-production-function cross-check, Eq. 28 algebra at 12 `(rho,mu0)` combinations, Eq. 28-vs-29 distinct-origin check, no-SI-units sanity check) — all passing. `results/runs/T030G_phase_moment_scaling_validation_20260910T140234Z/` (full re-run including the new TOA-flux algebra, max observed error `8.33e-16`, final status `DONE`); the D019 artifact `results/runs/T030G_phase_moment_scaling_validation_20260910T100554Z/` (recorded when TOA-flux was still unresolved) is retained unmodified on disk as historical evidence, per this task's instruction 6. Full repository pytest suite: 1325 passed, 36 skipped, 0 failed.

Reversible?: Yes — an additive constant plus documentation; nothing depends on `TOA_INCIDENT_FLUX_I0` yet besides this task's own tests. Should the transcription later prove inexact (e.g. a future literal PDF read finds a different value), a follow-up DECISIONS.md entry would correct it the same way D015 corrected D014.

Human approval required?: Yes — performed under explicit operator instruction (T030G normalization closure, SUPERVISED, this session), triggered directly by the operator supplying the Eq. 24–30 primary-source content.

References: Korkin et al. (2022) Eq. 24–30 and Section 3.5 text, as transcribed by the human operator from the primary source this session — not independently machine-read from the archived PDF by this task's own tooling (same residual limitation as D015/D016/D019, restated precisely per those entries' precedent; this project's PDF-rendering tooling remains unavailable). Standard Lambertian-BRDF collimated-beam reflection formula (elementary radiative-transfer boundary-condition theory, same textbook status as Chandrasekhar/Liou already cited in D019 — not independently DOI-verified, elementary derivation per CLAUDE.md §20's distinction).

---

## D021 — T030H: exact single-scattering closed form, coefficient-scaling contract, and stable mu→mu0 evaluation

Date: 2026-09-10

Status: ACCEPTED

Question: T030H requires (a) the exact closed-form atmospheric (surface-excluded) single-scattering solution for upward-at-TOA and downward-at-BOA radiation, independently derived from the formal RTE integral rather than copied from the problem statement or upstream `gsit` structure; (b) a numerically stable evaluation as `mu -> mu0`, derived from floating-point conditioning rather than a benchmark-fitted epsilon; (c) an unambiguous coefficient-scaling contract making it structurally hard to double-apply `omega0`.

Evidence — formal-integral derivation, independently re-derived and matched to the given formulas (this task's instruction 1):

* Single-scattering source at depth `t`: `J(t,mu,phi) = p_rt(cosTheta) * exp(-t/mu0)`, with `p_rt` from T030F's `legendre_phase_function` on `xk_rt` (T030G level D) and `cosTheta` from T030F's `cos_scattering_angle`.
* **Upward (mu<0, `mup=-mu`) at TOA**, no boundary seed (T030H excludes any surface/BOA-reflected contribution entirely): `I(0,mu<0) = integral(0,tau0) J(t)*exp(-t/mup) dt/mup`. Evaluated in closed form: `I = p_rt/mup * [mu0*mup/(mu0+mup)] * [1-exp(-tau0*(1/mu0+1/mup))] = p_rt*mu0/(mu0+mup)*[1-exp(-tau0/mup-tau0/mu0)]` — matches the task-supplied formula exactly, worked out independently in this session (not merely accepted).
* **Downward (mu>0) at BOA**, zero incoming diffuse radiation at TOA (BENCHMARK_SPEC.md Section 1): `I(tau0,mu>0) = integral(0,tau0) J(t)*exp(-(tau0-t)/mu) dt/mu`. With `k=1/mu-1/mu0`, evaluated in closed form (`k != 0`): `I = p_rt*mu0/(mu0-mu)*[exp(-tau0/mu0)-exp(-tau0/mu)]` — matches exactly.
* **`mu->mu0` limit**: as `k->0`, `integral(0,tau0) exp(t*k) dt -> tau0` (elementary limit / L'Hopital), giving `I(tau0,mu0) = p_rt*(tau0/mu0)*exp(-tau0/mu0)` — matches exactly.
* All three independently re-derived from first principles in this session (worked algebra recorded in the module docstring, `single_scattering.py`), not merely transcribed from the task's own given formulas — the match is a genuine confirmation, not a copy.

Evidence — numerically stable `mu->mu0` evaluation (this task's instruction 2):

* The direct downward formula is a textbook cancellation hazard as `mu->mu0` (`mu0-mu -> 0` and the bracket `-> 0` simultaneously). Algebraic reformulation (worked out in this session): writing `z = tau0*(1/mu0-1/mu) = -tau0*k`, the bracket `exp(-tau0/mu0)-exp(-tau0/mu) = -exp(-tau0/mu0)*expm1(-tau0*k)`, and `mu0/(mu0-mu) = 1/(k*mu)`, combine to a **single, branch-minimal formula valid for every `mu`, including exactly `mu=mu0`**: `I = p_rt*tau0*exp(-tau0/mu0)*ratio(z)/mu`, where `ratio(z)=expm1(z)/z` for `z!=0` and `ratio(0)=1` exactly (the true analytic limit, confirmed by direct Taylor expansion `expm1(z)/z = 1+z/2+z^2/6+...`).
* The only conditional in the entire evaluation is the mathematically **exact** equality `z==0` inside `_expm1_ratio` (true iff `1/mu0==1/mu` in floating point) — not a fitted epsilon, per this task's explicit instruction ("Do not solve this with an arbitrary benchmark-fitted epsilon... If any transition criterion is still required, derive it from floating-point conditioning rather than fitting it to observed benchmark output"). `numpy.expm1` is the standard IEEE-754-aware primitive for `exp(z)-1` at small `|z|`, so `ratio(z)` remains accurate to full relative precision for every finite `z`, with no accuracy degradation as `z` shrinks.
* **Verified numerically, not merely asserted**: at `mu = mu0*(1+1e-15)`, the naive direct formula (`mu0/(mu0-mu)*[exp(-tau0/mu0)-exp(-tau0/mu)]`, computed literally) shows a relative error of `~4.5%` against the true `mu=mu0` limit — genuine catastrophic cancellation, not a minor precision loss — while the stable `expm1`-based formula remains accurate to `~1e-14` at the *same* `mu`, confirmed against the independent quadrature reference at `eps` down to `1e-15` on both sides of `mu0` (`tests/korkin/test_single_scattering.py::test_naive_formula_loses_precision_near_mu0_but_stable_formula_does_not`, `test_stable_formula_continuous_approaching_mu0_both_sides`). Case A's `1-exp(-x)` bracket similarly uses `-numpy.expm1(-x)` (relevant in the optically-thin limit, `x` small) — a uniform, no-cost precision improvement, not limited to only the specific hazard the instructions named.

Evidence — coefficient-scaling contract (this task's instruction 3):

* Both public functions accept **only `xk_rt`** (T030G level D, `xk_rt_l=(omega0/2)*xk_l`) — no function in this module accepts an `omega0` argument, so there is no parameter to which `omega0` could be applied a second time *within* this module; the only way to mis-scale is for a caller to call `phase_moment_scaling.apply_single_scattering_albedo_scaling` twice (or not at all) before invoking T030H, a user-level error outside this module's own surface, already covered by T030G's own test suite and re-demonstrated here (`test_double_omega0_application_gives_materially_different_result`, `test_physical_xk_instead_of_xk_rt_gives_materially_different_result`).
* Every parameter is explicitly named `xk_rt`, never the bare, level-ambiguous `xk` this task's instruction 3 warns against.
* `venus_rt.rt.korkin_single_layer.phase_moment_scaling` and `.legendre`/`.phase_function`/`.scattering_geometry` (T030D/F) are reused, not re-implemented — this module contains no duplicate Legendre-polynomial or geometry logic.

Evidence — independent quadrature validation (this task's instruction 4):

* `scipy.integrate.quad` (never calling the production closed-form functions — a genuinely separate code path, built directly from the formal source-function integral given in this task's instruction 4) at `epsabs=1e-13, epsrel=1e-12`, compared across the full frozen benchmark geometry grid (8 `mu` magnitudes x 5 relative azimuths x {up,down} = 80 points), 5 `tau0` values from `0.01` to `10`, the `mu->mu0` continuity sweep (14 points, `eps` to `1e-15`), and the exact `mu=mu0` case: **max observed analytic-vs-quadrature error `1.11e-16`** (`results/runs/T030H_single_scattering_validation_20260910T142305Z/`) — essentially double-precision unit roundoff, confirming the closed-form derivation is exact, not merely close.

Evidence — optically-thin limit (this task's instruction 6):

* Leading-order behaviour `I1 ~ p_rt*tau0/|mu|` (upward) / `p_rt*tau0/mu` (downward), independently derived (Taylor-expanding both closed forms to `O(tau0)`, worked out in the module docstring/D021) and verified: relative deviation from the leading-order term scales as `O(tau0)` exactly as predicted — `1.539e-3, 1.540e-4, 1.540e-5, 1.540e-6` for `tau0 = 10^-3, 10^-4, 10^-5, 10^-6` respectively, each decade of `tau0` producing almost exactly one decade of relative-deviation reduction (ratio `~0.1000x` between successive values), a clean confirmation of the expected asymptotic order, not a coincidence.

Decision:

* `src/venus_rt/rt/korkin_single_layer/single_scattering.py` implements `exact_single_scattering_toa_upward(mu, mu0, relative_azimuth, tau0, xk_rt)` and `exact_single_scattering_boa_downward(...)` per the derivations above; the downward function uses the single unified `expm1`-based stable formula for every `mu` (no separate near/far branch beyond the exact `z==0` case inside `_expm1_ratio`).
* No surface-reflection code of any kind is present — verified structurally (AST-based check for forbidden identifier substrings `lambertian`/`srfa`/`surface_albedo`/`reflect`, not merely a docstring claim) and by signature inspection (no `rho`/`albedo`/`srfa`/`surface_albedo` parameter).
* Tolerances are derived from `scipy.integrate.quad`'s own reported error estimate (`tol = max(1e-11, 30*quad_err)`), never from the Korkin benchmark radiance tolerance (this task's explicit instruction 10) — reported separately from the thin-limit truncation-error study, per instruction 10.
* V2 (VALIDATION_MATRIX.md) is **not** advanced by this task — T030H is one closed-form building block of the twelve-subtask T030 decomposition; no element-layer accumulation (T030I), surface reflection (T030J), Fourier assembly (T030K), or GSIT iteration (T030L) exists yet.

Scientific consequence: Establishes the exact single-scattering reference solution T030I's element-layer accumulation will be tested against (convergence to this closed form as layer count increases) — a genuine, independently-verified analytic anchor for that later convergence study, not merely a plausible-looking formula.

Numerical consequence: None to any existing validated result (T020 V1, T030C–G). Confined to the new `single_scattering.py` module and its own tests/artifact; `legendre.py`, `phase_function.py`, `scattering_geometry.py`, `phase_moment_scaling.py`, and `optical_depth_grid.py` are imported/read, not modified.

Alternatives rejected: Branching on an approximate `abs(mu-mu0) < epsilon` threshold with two separately-coded formulas (naive far-field + analytic limit) — rejected per this task's explicit instruction 2 ("Do not solve this with an arbitrary benchmark-fitted epsilon"); the single `expm1`-based formula is provably accurate everywhere, making a fitted-threshold branch both unnecessary and a source of exactly the kind of undocumented, unjustified numerical choice CLAUDE.md §33 flags as a stop condition ("results depend strongly on an arbitrary modelling choice"). Accepting a generic `xk` parameter and inferring its scaling level from context — rejected per this task's own instruction 3; `xk_rt` is the only name used, with no ambiguous overload.

Required validation: `tests/korkin/test_single_scattering.py` (179 tests: invalid-input rejection, `tau0=0` handling, full benchmark-grid quadrature comparison, `tau0` sweep, `mu->mu0` continuity from both sides down to `eps=1e-15`, naive-vs-stable precision demonstration, `expm1_ratio` unit identities, optically-thin-limit asymptotic checks, hard validation cases (omega0=0, zero `xk_rt`, finite/non-negative Rayleigh grid, deterministic repeatability), normalization negative controls (double-omega0, physical-vs-RT `xk`, extra-2/pi detectability, sign-reversal, wrong-geometry), and structural surface-exclusion checks) — all passing. `results/runs/T030H_single_scattering_validation_20260910T142305Z/` (full parameter matrix, continuity study, thin-limit study, negative controls, max observed error `1.11e-16`). Full repository pytest suite: 1504 passed, 36 skipped, 0 failed.

Reversible?: Yes — an isolated, additive module (imports only T030D/F/G primitives, not `optical_depth_grid.py` or `absorbing_slab.py`) with no other code depending on it yet; T030I is the first intended consumer, as the closed-form reference its element-layer accumulation converges toward.

Human approval required?: Yes — performed under explicit operator instruction (T030H, SUPERVISED, this session).

References: Standard formal-solution technique for the scalar plane-parallel RTE (elementary integrating-factor solution of a first-order linear ODE along a ray path — the same technique underlying Chandrasekhar/Liou's formal solutions already cited in D019/D020, not independently DOI-verified, elementary derivation per CLAUDE.md §20's distinction). `numpy.expm1` documentation (standard IEEE-754-aware primitive, NumPy 2.4.6, queried directly from the installed `venus-rt` environment this session).

---

## D022 — T030I: element-layer single-scattering recurrence is exact partition invariance, not a discretisation-convergence study; supersedes T030B/D012

Date: 2026-09-10

Status: ACCEPTED

Question: T030B (D012) originally described this subtask as demonstrating "convergence to T030H's closed-form solution as layer count increases," phrased as an ordinary numerical-discretisation convergence study. This task's own governing instructions explicitly warn against forcing that framing and require deriving the recurrence independently first, stopping to report any contradiction before implementing around it. Does the formal-integral derivation actually show a genuine truncation error (justifying a convergence-order study), or exact partition invariance (a qualitatively different, stronger claim)?

Evidence — derivation (this task's instruction 1, worked out from the formal RTE integral, not copied from upstream `gsit` or from T030B's original framing):

* For a layer `[tau_a, tau_b]`, `delta_tau=tau_b-tau_a`, splitting the direct-beam attenuation as `exp(-t/mu0) = exp(-tau_a/mu0)*exp(-s/mu0)` (`t=tau_a+s`) and comparing the resulting layer-local integral directly against T030H's own already-derived closed form (D021) shows the layer-local single-scattering contribution is **exactly** `exp(-tau_a/mu0)` times T030H's own downward/upward function evaluated with `tau0 -> delta_tau` — not an approximation of any kind (no linearisation, no truncated series, no assumption that `delta_tau` is small). This gives:
  - Downward: `I(tau_b,mu) = I(tau_a,mu)*exp(-delta_tau/mu) + exp(-tau_a/mu0)*exact_single_scattering_boa_downward(mu,mu0,dphi,delta_tau,xk_rt)`, `I(0,mu>0)=0`.
  - Upward: `I(tau_a,mu) = I(tau_b,mu)*exp(-delta_tau/mup) + exp(-tau_a/mu0)*exact_single_scattering_toa_upward(mu,mu0,dphi,delta_tau,xk_rt)`, `I(tau0,mu<0)=0`.
* Because each per-layer step is an *exact* closed-form evaluation of the same integral T030H itself evaluates (just over a sub-interval), summing over any partition of `[0,tau0]` reproduces `integral(0,tau0) = sum_i integral(tau_i,tau_i+1)` — an elementary property of definite integrals, true for *any* partition, with zero truncation error in exact arithmetic. **No contradiction was found; T030B's original convergence framing does not match the actual mathematics and is superseded**, per this task's own explicit instruction to report (not implement around) exactly this kind of finding.

Evidence — numerical confirmation (this task's instruction 6: "determine empirically... whether differences are only accumulated floating-point effects"):

* Full frozen-benchmark grid (8 `mu` x 5 azimuths x {up,down}) at `nlr in {1,2,5,10,100,1000}` (240 cases): max endpoint error vs. T030H's exact whole-atmosphere closed form **`6.72e-15`**, growing slowly and irregularly with `nlr` — consistent with `O(nlr*eps)` floating-point accumulation (Higham's standard recursive-computation bound, same reasoning as T030C/D/E), never approaching, let alone exceeding, the tolerance `50*nlr*eps` at any `nlr` (`results/runs/T030I_element_layer_single_scattering_validation_20260910T143713Z/`).
* **Explicit truncation-error-signature check**: `nlr=1` gives error exactly `0.0` (a single direct T030H call, no accumulation at all) and `nlr=1000` gives error `~2.6e-15` — the *opposite* of what a genuine `O(1/nlr)`-type truncation error would show (which would be *largest* at `nlr=1` and shrink toward `0` as `nlr` grows). This is the concrete, falsifiable signature this task's instruction 6 asks for, and it falsifies the truncation-error hypothesis cleanly.
* `nlr=1` (this task's instruction 5, "especially important"): the single-layer recurrence reduces algebraically to `I(tau0,mu) = 0*exp(-tau0/mu) + exp(-0/mu0)*exact_single_scattering_..._(...,tau0,...) = exact_single_scattering_..._(...,tau0,...)` exactly — confirmed numerically to `0.0` difference (not merely small), for every benchmark geometry combination tested.

Evidence — intermediate-boundary validation (this task's instruction 7, "should catch recurrence/indexing errors that could cancel at the final boundary"):

* For interior interfaces `tau_j` (`nlr=100`, `j` at 10%, 25%, 50%, 75%, 90% of the path), two independent references were used: (a) T030H's own closed form generalised to a partial path — downward: `exact_single_scattering_boa_downward(...,tau_j,...)` directly (no extra factor, since downward accumulation always starts fresh from a zero TOA boundary); upward: `exp(-tau_j/mu0) * exact_single_scattering_toa_upward(...,tau0-tau_j,...)` (the sub-atmosphere `[tau_j,tau0]`, carrying the direct beam's already-accumulated head-start attenuation to `tau_j` — the *same* structural relation as the per-layer recurrence step itself, generalised from one layer's thickness to an arbitrary sub-interval, a genuine algebraic identity not merely reused code); (b) `scipy.integrate.quad` on the raw formal integral for a subset of points, a wholly independent code path touching neither T030H nor T030I production code. **Max intermediate-boundary error `2.78e-16`** — both references agree with the recurrence to the same roundoff-level precision as the endpoints, confirming no indexing error is silently cancelling at the final boundary.

Evidence — direct-beam depth factor negative control (this task's instruction 8, "high priority"):

* A deliberately wrong recurrence omitting the `exp(-tau_a/mu0)` prefactor (treating every layer as though it begins at TOA) was constructed and shown to be **mathematically indistinguishable from the correct recurrence at `nlr=1`** (confirming why `nlr=1` alone is an insufficient test — the bug is invisible there, since the single layer's own `tau_a=0` regardless) but **clearly detectable at `nlr=10`** (relative difference `>5%`) — demonstrating both the bug class this task's instruction 8 flags and why testing multiple `nlr` values, not just `nlr=1`, is essential.

Decision:

* `src/venus_rt/rt/korkin_single_layer/element_layer_single_scattering.py` implements `element_layer_downward_boundary_intensities(mu, mu0, relative_azimuth, grid, xk_rt)` and `element_layer_upward_boundary_intensities(...)`, `grid` an existing `ElementLayerGrid` (T030E, reused directly rather than re-deriving boundaries), both directly reusing T030H's own already-numerically-stable closed forms per layer (this task's instruction 3: "Reuse or factor out T030H's stable mathematics rather than reintroducing the naive subtractive expression") — no separate near-`mu0` handling exists in this module at all, since T030H's own `expm1`-based stabilisation (D021) is inherited automatically through direct reuse.
* Coefficient contract identical to T030H (D021): both functions accept only `xk_rt` (T030G level D), no `omega0` parameter anywhere.
* Output ordering: index `0` = TOA (`tau=0`), index `grid.nlr` = BOA (`tau=tau0`), matching `grid.tau_boundaries` exactly — verified structurally, not merely documented.
* **`venus_rt.validation.convergence.richardson_observed_order` is deliberately NOT used** — this task's own instruction 6 explicitly forbids forcing it onto "an exact partition of an analytic integral," and the evidence above confirms there is no genuine discretisation truncation error for it to characterise.
* **T030B/D012's original "convergence to T030H as `nlr -> infinity`" framing is formally superseded** by this entry: the correct, stronger characterisation is exact partition invariance (agreement with T030H up to `O(nlr*eps)` floating-point accumulation only, at *every* `nlr`, not merely in a limit). TASK_QUEUE.md's T030I entry and AGENT_STATE.md are updated to state this explicitly.
* V2 (VALIDATION_MATRIX.md) is **not** advanced by this task — T030I is one closed-form/exact-recurrence building block; no surface reflection (T030J), Fourier decomposition (T030K), or GSIT iteration (T030L) exists yet.

Scientific consequence: Establishes that T030I's own correctness gate is fundamentally different in character from an ordinary numerical-method validation (which would need a convergence-order study) — it is instead an exactness proof plus a floating-point-accumulation sanity check. This distinction matters for how T030I's own trustworthiness is later described (CLAUDE.md §8/§29): it is not "validated by observed convergence," it is "validated by exact agreement with an independently-derived closed form, at every discretisation."

Numerical consequence: None to any existing validated result (T020 V1, T030C–H). Confined to the new `element_layer_single_scattering.py` module and its own tests/artifact; T030E's `ElementLayerGrid`/T030H's exact functions are imported/reused, not modified.

Alternatives rejected: Implementing T030B's original convergence-order framing as literally specified (e.g. computing `richardson_observed_order` across the `nlr` sweep and reporting a fitted convergence rate) — rejected because doing so would have been scientifically dishonest: there is no true truncation error for such an order to characterise, and reporting a spurious "convergence order" for what is actually floating-point noise would misrepresent the module's own error behaviour (exactly the class of misleading-tolerance-fitting CLAUDE.md §29/§37's spirit warns against). Reintroducing a naive, locally re-derived subtractive near-`mu0` formula inside the recurrence instead of calling T030H's own stable functions — rejected per this task's explicit instruction 3.

Required validation: `tests/korkin/test_element_layer_single_scattering.py` (643 tests: invalid-input rejection, boundary-condition exactness, `nlr=1` direct T030H agreement across the full benchmark grid, full benchmark-grid-x-`nlr` endpoint comparison, `tau0` sweep, exact `mu=mu0` case, partition-invariance matrix with explicit truncation-signature falsification, intermediate-boundary validation against both T030H-generalised and `scipy.integrate.quad` references, the direct-beam-depth-factor negative control, near-`mu0`/thin/thick/`nlr`-up-to-1000 stability stress tests, deterministic repeatability, and every normalization/sign negative control this task's instruction 10 lists) — all passing. `results/runs/T030I_element_layer_single_scattering_validation_20260910T143713Z/` (full grid matrix, partition-invariance table, intermediate-boundary results, near-`mu0` study, negative controls; max endpoint error `6.72e-15`, max intermediate-boundary error `2.78e-16`). Full repository pytest suite: 2147 passed, 36 skipped, 0 failed.

Reversible?: Yes — an isolated, additive module (imports T030E's `ElementLayerGrid` and T030H's exact functions plus two of T030H's private validators, no other T030 module) with no other code depending on it yet; T030J is the first intended consumer (adding the surface term this module explicitly excludes).

Human approval required?: Yes — performed under explicit operator instruction (T030I, SUPERVISED, this session). The supersession of T030B/D012's framing is itself flagged here for human visibility, per this task's own instruction to report rather than silently implement around any such finding.

References: Elementary property of definite integrals (additivity over a partition of the integration domain, `integral(a,c) = integral(a,b) + integral(b,c)`) — standard calculus, not independently DOI-verified, elementary mathematics per CLAUDE.md §20's distinction. Higham, *Accuracy and Stability of Numerical Algorithms* (recursive-computation floating-point error bound, same treatment as D013/D017).

---

## D023 — T030J: direct-beam Lambertian surface reflection, factor-2 provenance, and hemispheric-flux conservation

Date: 2026-09-10

Status: ACCEPTED

Question: T030J requires the direct-solar-beam Lambertian surface-reflection term at BOA, independently derived from standard Lambertian-BRDF theory (not from the paper's erratum-flagged printed Eq. 17, and not from upstream `gsit` code, per T030B/D012's original framing of this subtask), with the factor of `2` in Korkin's Eq. 28 explicitly traced to its source and distinguished from the unrelated factor of `2` in the diffuse `deltm0` Fourier weight (D019/D020).

Evidence — derivation (this task's instruction 1):

* Direct-beam intensity at optical depth `t` (from TOA): `I0*exp(-t/mu0)` (the same attenuated-beam factor T030H's own source-function derivation uses, D021). At BOA, the flux delivered to a horizontal surface is the beam intensity projected by the standard cosine factor: `E_direct_surface = mu0*I0*exp(-tau0/mu0)`.
* Standard Lambertian reflection: `I_reflected = (rho/pi)*E`. Substituting: `I_direct_surface_BOA = (rho/pi)*mu0*I0*exp(-tau0/mu0)`.
* Substituting `I0=2*pi` (T030G, D020): `(rho/pi)*mu0*(2*pi)*exp(-tau0/mu0) = rho*mu0*(2*pi/pi)*exp(-tau0/mu0) = 2*rho*mu0*exp(-tau0/mu0)` — matching Korkin Eq. 28 exactly, worked out explicitly in this task (not merely cited from D020's earlier check, though consistent with it) — verified numerically across 64 `(rho,mu0,tau0)` combinations, max error `1.11e-16` (`results/runs/T030J_direct_beam_surface_reflection_validation_20260910T145807Z/`).
* **Factor-2 provenance, explicitly distinguished** (this task's instruction 1's explicit warning): the `2` here comes entirely from the numeric choice `I0=2*pi` — it would be a different number under any other TOA-flux normalization. This is a **different** mathematical object from the `2` in `phase_moment_scaling.fourier_azimuthal_weight(m>0)` (the `deltm0` Fourier-reconstruction weight, D019), whose origin is azimuthal-integral bookkeeping independent of `I0`'s numeric value. D020 already flagged this Eq.28-vs-Eq.29/30 distinction when TOA-flux normalization was first resolved; this task re-confirms it from T030J's own, narrower vantage point and encodes it in both the module docstring and a dedicated test.

Evidence — isotropy and independent hemispheric-flux conservation (this task's instructions 5/6, "a hard normalization gate"):

* `direct_beam_lambertian_reflection_boa(rho, mu0, tau0)` accepts **no outgoing direction/azimuth parameter at all** — isotropy enforced structurally (verified by signature inspection), not merely claimed in prose.
* Flux conservation `F_up = rho*E_direct_surface` derived analytically (`integral(hemisphere) mu domega = pi` for an isotropic radiance field, a public-domain solid-angle identity) and verified **independently and numerically** via T030C's own `double_gauss_hemisphere_quadrature` (reused directly, not re-derived) integrating the degree-1 polynomial `mu` — exact for any `ng1>=1`. Tested across 80 `(rho,mu0,tau0)` combinations: max flux-conservation error `8.88e-16`. This check is explicitly capable of catching accidental factors of `pi`, `2`, `1/2`, or an erroneous outgoing-`mu` dependence, per this task's own framing — confirmed by the accompanying negative-control tests (below), all of which perturb the correct value by amounts the flux-conservation check would also have caught.

Evidence — benchmark case (this task's instruction 7, `rho=0.3, tau0=1.0, SZA=45deg`):

* Direct-beam intensity reaching surface: `1.5275474937265363`. Surface flux `E_direct_surface`: `1.080139191398549`. Reflected BOA intensity: `0.10314569492301714`. Reflected hemispheric flux: `0.32404175741956465`. **Reflected/incident flux ratio: `0.29999999999999993`**, matching `rho=0.3` to `5.55e-17` — the hard gate this task's instruction 7 requires. Explicitly **not** compared against the Korkin benchmark radiance table (which includes atmospheric scattering physics not yet implemented, T030K/L's scope) — per this task's own instruction.

Evidence — negative controls (this task's instruction 8):

* Missing factor 2, extra factor 2, accidental `pi`, accidental double-division-by-`pi`-after-simplification, missing `mu0`, missing direct-beam attenuation, wrong incoming-attenuation direction (`exp(-tau0/|mu|)` for an arbitrary outgoing `mu` in place of `exp(-tau0/mu0)`), and multiplying the isotropic BOA intensity by an outgoing `|mu|` — all constructed explicitly and shown to differ materially from the correct value (relative/absolute differences `>1e-6`, typically several percent to a factor of 2), not merely asserted as different in principle.

Decision:

* `src/venus_rt/rt/korkin_single_layer/direct_beam_surface_reflection.py` implements `direct_beam_surface_flux_down(mu0, tau0)`, `direct_beam_lambertian_reflection_boa(rho, mu0, tau0)`, and the optional `direct_beam_reflected_intensity_at_toa(rho, mu0, tau0, mu)` (pure-attenuation BOA-to-TOA propagation, no source terms added along the path, per this task's instruction 3). All three reuse `TOA_INCIDENT_FLUX_I0` (T030G) and T030H's own `mu0`/`tau0`/upward-`mu` validators directly, rather than re-deriving equivalent validation logic.
* **Direct beam only** — no diffuse-reflection term, no Fourier/associated-Legendre machinery, no Gauss-Seidel coupling exists in this module (verified structurally: AST identifier check for forbidden substrings `diffuse`/`fourier`/`deltm0`/`associated_legendre`/`gauss_seidel`), per this task's instruction 11.
* **T030I is not modified.** `element_layer_single_scattering.py` does not import this module (verified via AST import check); its own `I_up(BOA)=0` atmosphere-only boundary condition (D022) is unaffected. This module produces a separate surface-boundary seed for a later composition step (T030L or beyond) to combine explicitly, per this task's instruction 10.
* V2 (VALIDATION_MATRIX.md) is **not** advanced by this task — a single boundary-condition term, no GSIT solver exists yet.

Scientific consequence: Establishes, with an independent hemispheric-flux-conservation proof (not merely a formula match), that the direct-beam Lambertian reflection term conserves energy exactly as required (`rho` fraction reflected, by construction) before this term is ever combined with atmospheric fields in a later task — closing off an entire class of possible surface-boundary-condition errors (missing/extra factors, wrong direction-dependence) before they could propagate into T030L/N.

Numerical consequence: None to any existing validated result (T020 V1, T030C–I). Confined to the new `direct_beam_surface_reflection.py` module and its own tests/artifact; `phase_moment_scaling.py`, `single_scattering.py`, and `quadrature.py` are imported/reused, not modified.

Alternatives rejected: Deriving the reflection term from the paper's printed Eq. 17 directly — rejected per this task's own instruction 1 and the pre-existing erratum record (D010/D011: the printed Eq. 17 is known to be missing a `pi/mu_0` factor relative to what the code actually computes); an independent standard-theory re-derivation avoids inheriting that specific, already-documented defect. Accepting an outgoing-direction parameter "for API consistency" with other T030 functions — rejected per this task's instruction 2/5; Lambertian isotropy is a physical fact the API should enforce structurally, not merely happen to satisfy for a particular set of test inputs.

Required validation: `tests/korkin/test_direct_beam_surface_reflection.py` (213 tests: invalid-input rejection, the Lambertian-BRDF derivation identity across a parameter matrix, hard limiting cases, isotropy structural check, independent hemispheric-flux-conservation check across 80 combinations, the full benchmark case, every negative control this task's instruction 8 lists, T030I non-modification checks, and diffuse-term-exclusion structural checks) — all passing. `results/runs/T030J_direct_beam_surface_reflection_validation_20260910T145807Z/` (derivation matrix, benchmark case, flux-conservation matrix, limiting cases, negative controls, optional TOA-propagation results; max observed error `8.88e-16`). Full repository pytest suite: 2360 passed, 36 skipped, 0 failed.

Reversible?: Yes — an isolated, additive module (imports only `phase_moment_scaling.py`'s `TOA_INCIDENT_FLUX_I0` constant and three of `single_scattering.py`'s private validators, no other T030 module) with no other code depending on it yet; T030L is the first intended consumer, as the surface-boundary seed its own multiple-scattering composition will combine with T030I's atmospheric field.

Human approval required?: Yes — performed under explicit operator instruction (T030J, SUPERVISED, this session) — SUPERVISED precisely because this is the erratum-flagged, historically error-prone equation (D010/D011).

References: Standard Lambertian-BRDF reflection formula and the hemispheric flux-radiance identity `integral(hemisphere) mu domega = pi` (elementary radiative-transfer boundary-condition theory, same textbook status as the formal-solution technique already cited in D019-D022 — not independently DOI-verified, elementary derivation per CLAUDE.md §20's distinction).

---

## D024 — T030K: phase-function Fourier decomposition, addition-theorem/`Q_l^m` consistency, and aerosol `nm=10` resolution

Date: 2026-09-10

Status: ACCEPTED

Question: T030K requires (a) the phase-function azimuthal Fourier moments `p^m(mu,mu')`, derived independently from the Legendre addition theorem and T030D's corrected `Q_l^m` (D015/D016), with the `(2-delta_m0)` reconstruction weight kept strictly separate from `p^m`'s own definition (T030G's `fourier_azimuthal_weight`, not re-encoded); (b) an unambiguous coefficient-scaling contract (physical level-C vs. RT-scaled level-D); (c) resolution of what the frozen benchmark's aerosol `nm=10` actually means, given `K=35` — without inventing an indexing convention if the evidence is genuinely ambiguous.

Evidence — addition-theorem derivation, independently worked out and cross-checked against `Q_l^m` (this task's instruction 1):

* Standard Legendre addition theorem (public-domain, e.g. Jackson *Classical Electrodynamics*, DLMF 14.30.9 — not Korkin-specific): `P_l(cosTheta) = P_l(mu)P_l(mu') + 2*sum_{m=1}^l [(l-m)!/(l+m)!]*P_l^m(mu)*P_l^m(mu')*cos(m*delta_phi)`, with `cosTheta` given by T030F's own `cos_scattering_angle` formula (self-consistency confirmed, not a separately-invented geometry convention).
* Worked out explicitly in this session: T030D's corrected `Q_l^m(x) = (-1)^m*sqrt[(l-m)!/(l+m)!]*P_l^m(x)` satisfies `Q_l^m(mu)*Q_l^m(mu') = (-1)^(2m)*[(l-m)!/(l+m)!]*P_l^m(mu)*P_l^m(mu') = [(l-m)!/(l+m)!]*P_l^m(mu)*P_l^m(mu')` — **exactly** the addition theorem's own coefficient, with no extra factor needed anywhere. This is a genuine, independently-checked consistency result: it confirms D015/D016's correction (removing the generic-Schmidt `(2-delta_m0)` factor D014 had mistakenly included inside `Q_l^m` itself) was precisely the normalization this later use requires — had D014's incorrect convention still been in place, this identity would *not* hold cleanly, providing yet another (fourth, after D015/D016's own two and D019/D020's Fourier-weight-placement check) independent confirmation that the T030D correction was right.
* Substituting into `p(cosTheta) = sum_l xk_l*P_l(cosTheta)` (T030F/D018 level-C convention) and reordering the double sum gives, uniformly for every `m >= 0` (including `m=0`, since `Q_l^0 = P_l` exactly, T030D): `p^m(mu,mu') = sum_{l=m}^{K} xk_l * Q_l^m(mu) * Q_l^m(mu')`, `K = len(xk)-1`. `m > K` gives exactly `0.0` — an empty sum, a true mathematical fact about a degree-`K`-truncated phase function, not a degenerate case (this task's instruction 2, confirmed appropriate rather than an error condition).

Evidence — hard independent projection gates (this task's instructions 4/5/6, the primary validation target):

* Analytic `p^m` vs. an independent `scipy.integrate.quad` azimuthal projection of T030F's own `legendre_phase_function` (a genuinely separate code path — never calling `phase_fourier_moment_physical_xk`/`_rt_xk`, per this task's explicit instruction 4), across Rayleigh, a synthetic forward/backward-**asymmetric** coefficient set (`xk=[1.0,0.3,0.1,0.05]`, deliberately not labelled a physical aerosol model — this task's instruction 6), and the frozen aerosol array (for mathematical consistency only, not physical validation): max projection error `3.55e-15` (aerosol, `K=35`; `results/runs/T030K_phase_fourier_validation_20260910T203325Z/`).
* **Rayleigh hard gate**: `K=2`, so `m=0,1,2` reconstructs the *complete* phase function exactly — verified across a `5x4x5=100`-point `(mu,mu',delta_phi)` grid against T030F's direct `legendre_phase_function`, max error `2.22e-16`. Simultaneously exercises T030D `Q_l^m` sign/normalization, `l>=m` indexing, factor-2 placement, azimuth convention, T030F geometry, and `xk` semantics, exactly as this task's instruction 5 intends.
* **Synthetic asymmetric hard gate**: same 100-point grid, max error `4.44e-16`. Additionally, an explicit `mu`-sign-reversal negative control confirms this fixture (unlike Rayleigh) is sensitive to that class of bug — Rayleigh's forward/backward symmetry cannot catch a `mu` sign error that happens to preserve `cosTheta`'s magnitude-relevant structure, but the odd `l=1` term here breaks that symmetry (this task's instruction 6).

Evidence — RT-scaled consistency (this task's instruction 8, linearity):

* `p_rt^m(mu,mu') = (omega0/2)*p^m(mu,mu')` verified directly from `xk_rt` (T030G, D019) at `omega0 in {0, 0.3, 1.0, 0.99999999}` for `m=0,1,2` — max error `1.39e-17`. `omega0=0` gives all-zero RT moments; `omega0=1` gives exactly half the physical moments. `omega0` is never re-applied inside reconstruction (no `omega0` parameter exists anywhere in this module — the same "make double-application structurally impossible by omitting the parameter" design already used in T030H/I/J).

Evidence — aerosol `nm=10` resolution (this task's instruction 9 — resolved from frozen evidence, not invented; a blocker was NOT required):

* Rayleigh: `K=2` (`nk=3`), `nm=3`. Since `Q_l^m` requires `l>=m`, a degree-`K` phase function has **no** Fourier content beyond `m=K` by mathematical necessity — `nm=3=K+1` is therefore the *complete*, untruncated count of every possible nonzero order, confirmed directly: `phase_fourier_moment_physical_xk(mu,mu',K+1,xk_rayleigh) == 0.0` trivially, and `m=0,1,2` alone already reconstructs the full phase function exactly (the hard gate above).
* Aerosol: `K=35` (`nk=36`), `nm=10` — far smaller than `K+1=36`. Confirmed genuinely non-trivial: `p^9` and `p^10` are both nonzero (`>1e-6` at representative geometry), so orders `m=10..35` are **not** trivially absent from the true phase function — `nm=10` cannot mean "the complete count" here (unlike Rayleigh), it must be a deliberate truncation.
* **Resolution**: `nm` moments retained means `m = 0, 1, ..., nm-1` (0-indexed, `nm` values total) — for aerosol, `m=0..9`. This matches (a) BENCHMARK_SPEC.md's own pre-existing narrative ("truncated at `nm` moments," established T030B/D012, unchanged by this task) describing `nm` as a count, and (b) the standard 0-indexed convention already used uniformly across every T030 index (`l=0..K`, `tau_boundaries[0]=TOA`, etc.) — no new convention invented, the existing project-wide indexing pattern applied consistently. Demonstrated explicitly: reconstructing with `m_max=nm-1=9` does **not** equal the full degree-35 phase function (mismatch `1.18e-3` at a representative geometry point — non-negligible, confirming real omitted content, not a rounding artifact) while reconstructing with `m_max=K=35` (all orders) **does** match exactly (`<1e-9`) — isolating the mismatch to the deliberate truncation itself, not a bug in the reconstruction mechanism. Per this task's own instruction: "do NOT expect m=0..9 reconstruction to equal the complete degree-35 phase function at arbitrary azimuth" — confirmed as expected behaviour, not silently hoped away.

Decision:

* `src/venus_rt/rt/korkin_single_layer/phase_fourier.py` implements `phase_fourier_moment_physical_xk`/`phase_fourier_moment_rt_xk` (two explicitly-named entry points sharing a private core, per this task's instruction 1's preference for separate APIs over an ambiguous `xk`), `reconstruct_phase_function_fourier` (physical-level, `m_max`-truncatable), and the generic, domain-neutral `reconstruct_fourier_cosine_series` (deliberately never naming a parameter `I0`, avoiding confusion with `TOA_INCIDENT_FLUX_I0`, this task's instruction 10).
* The `(2-delta_m0)` reconstruction weight is consumed via T030G's `fourier_azimuthal_weight` directly, not re-encoded; it never appears inside `p^m`'s own definition (verified by a dedicated negative-control test simulating exactly that bug).
* Aerosol `nm=10` is resolved to mean **retained Fourier orders `m=0..9`** — recorded here and in `tests/korkin/BENCHMARK_SPEC.md` (additive Section 9) for future T030 subtasks (T030L+) to consume directly rather than re-deriving.
* V2 (VALIDATION_MATRIX.md) is **not** advanced by this task — phase-function Fourier machinery is a pre-RTE building block; no Gauss-Seidel/source-function/multiple-scattering code exists yet.

Scientific consequence: Establishes the phase-function azimuthal decomposition T030L's Gauss-Seidel scattering-integral matrix (`W`/`wpij`, paper Eq. 31-34) will need, with the addition-theorem/`Q_l^m` consistency check providing a fourth independent confirmation of T030D's D015/D016 correction — a normalization error here would have propagated silently into every subsequent multiple-scattering computation.

Numerical consequence: None to any existing validated result (T020 V1, T030C-J). Confined to the new `phase_fourier.py` module and its own tests/artifact; `legendre.py`, `phase_function.py`, `phase_moment_scaling.py`, and `scattering_geometry.py` are imported/reused, not modified.

Alternatives rejected: Baking the `(2-delta_m0)` factor into `p^m`'s own definition "for convenience" — rejected per this task's explicit instruction ("Do not place this factor 2 inside the definition of `p^m` itself"), and per the same D019/D020 precedent that already established keeping `omega0/2` scaling and the `deltm0` Fourier weight structurally separate. Treating aerosol `nm=10` as ambiguous and reporting a blocker — rejected as unnecessary once the Rayleigh cross-check evidence was worked through carefully: the evidence is not actually ambiguous, only the raw `nm=10` number in isolation looked potentially unclear before that cross-check.

Required validation: `tests/korkin/test_phase_fourier.py` (410 tests: invalid-input rejection, `m>K` exactness, non-mutation, scalar/array behaviour, the independent-quadrature-projection primary gate across Rayleigh/synthetic-asymmetric/aerosol, the Rayleigh and synthetic-asymmetric full-reconstruction hard gates, generic Fourier-series projection/reconstruction identities, RT-scaled consistency, the aerosol `nm=10` resolution and retained-order validation, the `phi0=0` genericity check, and every negative control this task's instruction 13 lists) — all passing. `results/runs/T030K_phase_fourier_validation_20260910T203325Z/` (projection comparisons, both hard-gate matrices, aerosol resolution evidence, RT-scaled consistency, generic identity; max algebraic error `4.44e-16`, max numerical-projection error `3.55e-15`). Full repository pytest suite: 2770 passed, 36 skipped, 0 failed.

Reversible?: Yes — an isolated, additive module (imports `legendre.py` and `phase_moment_scaling.py` only, no other T030 module) with no other code depending on it yet; T030L is the first intended consumer, for the Gauss-Seidel scattering-integral matrix.

Human approval required?: Yes — performed under explicit operator instruction (T030K, SUPERVISED, this session).

References: Legendre addition theorem (Jackson, *Classical Electrodynamics*; DLMF 14.30.9 — elementary, public-domain special-functions mathematics, not independently DOI-verified, not Korkin-specific, per CLAUDE.md §20's distinction between scientific/physical claims and textbook mathematics). Same treatment for the standard Fourier-cosine-series projection identity used throughout this task's generic tests.

---

## D025 — T030L0: Gauss-Seidel multiple-scattering algorithm freeze (derivation/specification only, no solver code)

Date: 2026-09-10

Status: ACCEPTED

Question: Before implementing T030L (Gauss-Seidel multiple-scattering iteration), eliminate every algorithmic ambiguity this task's own instructions 1–14 enumerate — the discrete unknown, the Fourier scattering-source equation, the element-layer formal solution and its source-integration rule ("one of the most important outputs... DO NOT GUESS"), single-scattering initialization, sweep ordering, the BOA Lambertian boundary, iteration semantics, and return-value bookkeeping — using only the published Korkin mathematics, the frozen T030A/B specification, T030C–K's own already-validated primitives, and the archived primary-source manuscript, explicitly *not* the upstream `korkins/gsit` GitHub repository.

**Methodological finding, worth recording on its own merits (supersedes, for Section 3.6 only, the "cannot decode embedded math/symbol font" limitation carried since D011/D015/D016/D020):**

* Every prior T030 session's stdlib-only PDF extraction attempt (D011, D015, D016, D020) concluded that the manuscript's embedded math-symbol font could not be decoded, so equations 1, 2, 17, 25–30 were known only narratively. This session re-attempted extraction specifically targeting Section 3.6 (not previously targeted) with an improved, non-backtracking (manual balanced-parenthesis scan, not a vulnerable regex) stdlib-only extractor — no new dependency, no package install, the archived manuscript (`literature/files/korkin_sayer_ibrahim_lyapustin_2022_cpc_271_108198_ntrs_manuscript.pdf`) re-verified byte-identical via SHA-256 (`1a43028584...` — exact match to `PROVENANCE_korkin_2022_cpc.md`) before and after, read-only throughout.
* **Finding**: the paper's inline mathematical *display* equations (pure Greek/subscript glyphs, e.g. isolated Eq. 1, 2, 17, 25–30, 31–37 as bare symbol blocks) remain undecodable, exactly as before — this is a font-encoding limitation, not fixed by this session. **However**, the paper's own explanatory **code listings** (Fig. 12a–12j, Fig. 15a–15b — the paper is explicitly "a practical guide to writing a radiative transfer code" and walks through its own reference implementation `gsit.py` function-by-function as figures) use a plain ASCII/monospace font, which **does** decode cleanly. Section 3.6.1 ("Multiple scattering solution at Gauss nodes and a given Fourier order m") extracted essentially completely, including the full, literal body of `gauss_seidel_iterations_m()` (91 numbered code lines) and its surrounding narrative. This is **not** an inspection of the unlicensed `korkins/gsit` GitHub repository (explicitly forbidden by this task's own instructions) — it is a primary-source reading of code the authors themselves chose to typeset and publish, in a peer-reviewed CPC article, as the paper's own explanatory content (exactly the "published Korkin mathematics" this task's own preamble authorizes as a source). Both are "the algorithm," expressed two ways (prose + code) in the *same* published, verified manuscript; the code merely happens to be the one representation this project's tooling can currently decode.
* Archived: `results/runs/T030L0_gs_algorithm_freeze_20260910T210500Z/` (extraction script, extracted Section 3.6.1–3.6.3 text, manifest with SHA-256 cross-check and method description). This evidence is treated per CLAUDE.md §5's "numerical benchmark" / primary-source-reading category — used here to **corroborate and complete** an independent derivation from standard discrete-ordinates RT theory (Chandrasekhar/Liou/Stamnes-style azimuthal Fourier decomposition), not as code to translate or copy; T030L's own future implementation must still be written independently, per items 14 and CLAUDE.md §5, with this evidence used only to verify the resulting algorithm's structure and numerical rules match the published reference.

Evidence and resolution, item by item (task instructions 1–13; items 14–15 are process, addressed under "Decision" below):

**1. Discrete unknown.** For fixed Fourier order `m`: **two** real arrays (not one combined signed array), each shape `(nlr+1, ng1)`:
`I_down^m(tau_i, mu_g_j)` (`mu_g_j = mu_hemisphere[j] > 0`, T030C) and `I_up^m(tau_i, mu_g_j)` (implicitly at `-mu_hemisphere[j] < 0`) — `i=0..nlr` TOA(`i=0`)-to-BOA(`i=nlr`) per T030E's `ElementLayerGrid`, `j=0..ng1-1` per T030C's per-hemisphere `mu_hemisphere`/`w_hemisphere`. This is a direct, deliberate match to **both** (a) the paper's own `Iup`/`Idn` array pair (Fig. 12a–12j: `Iup = np.copy(I1up)`, `Idn = np.copy(I1dn)`, each `(nb, ng1)`, confirmed from the extracted code) and (b) this project's own already-established T030H/I/J convention (`element_layer_downward_boundary_intensities`/`_upward_boundary_intensities`, `direct_beam_lambertian_reflection_boa` — all already split ascending/descending into separate signed-domain calls, never one combined array). Choosing the same shape as both is not a coincidence to paper over: it is the natural representation, independently arrived at from our own existing primitives, that the paper's own code happens to share. **Stored-field meaning, resolved**: the **accumulated (1st + 2nd + ... nth order) diffuse intensity**, not single-scattering-only and not "2nd-and-higher-only." Confirmed directly from the extracted code: `Iup`/`Idn` are initialized once to the single-scattering seed (`I1up`/`I1dn`) *before* the `itr` loop, then **redefined in place** every iteration (`Idn[ib,:] = ...` overwrites, does not append) — by `itr=0`'s own end the array already holds "single scattering... re-scattered again... the two orders of scattering approximation" (paper's own words, extracted verbatim), and the narrative explicitly states this in-place redefinition (vs. keeping per-order arrays separate) is "basically the only feature that distinguishes computational procedures of the two algorithms, GS and SO." This resolves the task's own explicit three-way question unambiguously in favour of the third option.

**2. Fourier scattering source.** Independently derived from the standard azimuthal-Fourier decomposition of the plane-parallel scattering integral (Chandrasekhar 1960 Ch.1 §12-style derivation; Liou 2002 Eq.6.4.5-style; not Korkin-specific), starting from `J_ms(tau,mu,phi) = (omega0/(4*pi)) * integral(0,2*pi) dphi' integral(-1,1) dmu' p(mu,phi;mu',phi') I(tau,mu',phi')`, substituting the addition-theorem phase-function expansion (T030K, D024: `p = p^0 + 2*sum_{m>=1} p^m*cos(m*delta_phi)`) and an analogous intensity expansion `I = I^0 + 2*sum_{m>=1} I^m*cos(m*phi)` (`phi0=0` WLOG, matching T030K's own convention), then using `integral(0,2*pi)cos(m(phi-phi'))cos(n*phi')dphi' = pi*delta_{mn}*cos(m*phi)*[2 if m=0 else 1]`-type orthogonality: **every azimuthal reconstruction-weight factor of `(2-delta_m0)` on the `p` and `I` expansions cancels exactly**, for *every* `m` including `m=0`, leaving the uniform result
`J_ms^m(tau,mu) = integral(-1,1) p_rt^m(mu,mu') * I^m(tau,mu') dmu'`
(`p_rt^m = (omega0/2)*p^m`, T030K's `phase_fourier_moment_rt_xk` — the `omega0/(4*pi)` prefactor combines with the `2*pi`/`4*pi` azimuthal-integral factors exactly as it does for the `m=0` term of the direct-beam source, BENCHMARK_SPEC.md Sec.8/D020). Discretizing the `mu'`-integral via T030C's double-Gauss quadrature (`w_full` integrates over the *full* `(-1,1)` range directly — `sum(w_full)=2`, hemisphere weights carried onto both signs, D013) gives the final discrete equation, for **every** Gauss direction `mu_a` (either sign) and every Fourier order `m >= 0`:
`J_i^m(mu_a) = p_rt^m(mu_a, mu0) * exp(-tau_i/mu0)  +  sum_{j=1}^{2*ng1} w_full[j] * p_rt^m(mu_a, mu_full[j]) * I_i^m(mu_full[j])`
— **no leftover factor of 2, pi, or 1/2 anywhere**; `omega0` enters only through `p_rt^m` (already `(omega0/2)`-scaled by T030K, never re-applied). **Independently confirmed character-for-character** by the extracted code (Fig. 12g, line 58: `wpij[ig,jg] = wg[jg]*np.dot(xk, pk[ig,:]*pk[jg,:])`, `xk` there being the caller's already-`(omega0/2)`-and-`(2k+1)`-scaled level-D array per the function's own docstring, extracted verbatim: "array xk contains the phase function expansion moments scaled by single scattering albedo omega0/2 and (2k+1)") — this is `W[i,j] = w_j*p_rt^m(mu_i,mu_j)`, exactly the derived formula, matching the paper's own "matrix-vector product" description (Eq.31–34) precisely. The `T`/`R` sub-block reorganization (`T=wpij[0:ng1,0:ng1]`, `R=wpij[0:ng1,ng1:ng2]`, exploiting `wpij`'s symmetry/reciprocity, paper Eq.33–34) is an optional computational-efficiency reuse (same physical medium seen from either direction ⇒ the same two matrices serve both sweep directions with roles swapped, `J_down=R·I_up_avg+T·I_down_avg`, `J_up=T·I_up_avg+R·I_down_avg`), not a separate physical assumption; T030L may adopt it or work directly with the full `2*ng1 x 2*ng1` form.

**3. Element-layer formal solution and source-integration rule — RESOLVED, not guessed.** For a layer `[tau_a, tau_b]`, `delta_tau=tau_b-tau_a`, mirroring T030I's own already-derived, already-validated recurrence structure exactly:
`I^m(tau_b, mu) = I^m(tau_a, mu)*exp(-delta_tau/mu)  +  I_ss,layer^m(mu)  +  (1 - exp(-delta_tau/mu)) * J_avg^m(mu)`
where `I_ss,layer^m(mu) = exp(-tau_a/mu0) * [T030H/I's own closed-form element-layer single-scattering term, evaluated with p_rt replaced by p_rt^m(mu,mu0)]` (component A+B, exact, never approximated — see item 4) and the **multiple-scattering source is approximated as constant across the (thin) element layer, equal to the arithmetic mean of the source evaluated at the layer's own two bounding interfaces**: `J_avg^m(mu) = 0.5*(J_a^m(mu) + J_b^m(mu))`, each `J^m` per item 2's formula, using the *currently available* (Gauss-Seidel-updated) `I^m` values at those two interfaces. Because `J^m = W·I^m` is linear in `I^m`, this is identical to first averaging the boundary intensities and then applying `W` once — `J_avg^m(mu_a) = sum_j w_j*p_rt^m(mu_a,mu_j)*[0.5*(I_a^m(mu_j)+I_b^m(mu_j))]` — which is exactly what the extracted code computes (`Iup05 = 0.5*(Iup[ib-1,:]+Iup[ib,:])`, `Idn05 = 0.5*(Idn[ib-1,:]+Idn[ib,:])`, `J = np.dot(R,Iup05)+np.dot(T,Idn05)`, Fig.12i lines 64–72). The constant-`J_avg` piece is then integrated **exactly** (not approximately) over the layer via the standard extinction kernel `integral(tau_a,tau_b) J_avg*exp(-(tau_b-t)/mu) dt/mu = (1-exp(-delta_tau/mu))*J_avg` — an elementary, exact integral of a genuinely-constant integrand, the *only* approximation being that `J` itself is treated as constant (≈ its boundary average) across one thin layer. The manuscript's own narrative (extracted, Eq.35–37 context) states this explicitly: *"Given [dtau] is sufficiently small, it is fair to say the intensity does not change much from one boundary to the other and can be replaced with an average value... This approximation has been widely used in GS and SO codes for dtau=0.01-0.02 [refs]"* — confirming this is a cited, established discrete-ordinates/GS-code technique (not a Korkin-only invention), appropriate specifically because the frozen benchmark's own `dtau=0.01` (`nlr=100` over `tau0=1`) is well inside that stated regime. **Single scattering is never subject to this averaging** — it always uses the exact analytic `exp(-t/mu0)`-weighted closed form (T030H/I, generalized per item 4), because that source term's exact `tau`-dependence is already known in closed form and needs no local approximation.

**4. Single-scattering initialization.** **A required primitive is confirmed missing and explicitly identified** (per this item's own instruction): T030H/I compute only the **full** (all-Fourier-orders, `p_rt(cosTheta)`-based) single-scattering closed form — there is currently no per-Fourier-order analogue. One is required to seed GS at each `m`. **Resolution, by linearity (not a guess)**: T030H/I's own derivation treats `p_rt(cosTheta(mu,mu0,phi-phi0))` purely as a `(mu,mu0)`-dependent *scalar prefactor* multiplying a `tau`-only exponential integral — it never depends on `phi` inside that integral. Since Fourier decomposition is linear and acts only on that same prefactor, **the identical closed-form algebra holds verbatim with `p_rt` replaced by `p_rt^m(mu,mu0)`** (T030K's `phase_fourier_moment_rt_xk`) for every order `m`, giving a genuine "T030H/I at Fourier order m" primitive:
`I_ss^m(tau0', mu>0) = p_rt^m(mu,mu0) * [T030H's exact expm1-stabilized downward kernel with p_rt dropped]`, and symmetrically for the upward/element-layer-accumulated forms. **This is confirmed to the letter by the extracted code** (Fig.12e/12f, lines 29–54: `I11dn[ig] = p[ng1+ig]*mu0/(mu0-mu)*(exp(-dtau/mu0)-exp(-dtau/mu))` singularity-guarded exactly as T030H's own case C, `p[...]` there being `phase_fourier_moment_rt_xk(mu_j, mu0, m, xk_rt)`'s equivalent; then accumulated layer-by-layer TOA→BOA/BOA→TOA with the identical `exp(-tau_a/mu0)`-prefactor recurrence T030I already derived and validated (D022) — line-for-line the same structure, confirming T030I's independently-derived recurrence was exactly right, not merely plausible). **This missing primitive is identified for a future implementation subtask (see item 14) — it is NOT implemented by this task.** **m=0 vs m>0**: the closed-form single-scattering formula itself is *identical* in structure for every `m` (only `p_rt^m` differs); the only place `m` changes the algorithm's *behaviour* is the BOA boundary condition (item 6): for `m=0` and `srfa>0`, the direct-beam-only Lambertian reflection term seeds `I_up^{m=0}(BOA) = 2*rho*mu0*exp(-tau0/mu0)` (T030J's own already-validated `direct_beam_lambertian_reflection_boa`, confirmed identical in the extracted code, `Fig.12f` line 47/D023) *before* the element-layer accumulation runs upward from BOA; for `m>0` (or `srfa=0`), `I_up^m(BOA)=0` exactly, matching T030I's own existing atmosphere-only boundary condition (D022) unchanged.

**5. Downward sweep.** `I_down^m(0,mu)=0` for every `m` (TOA boundary, unconditional — no diffuse radiation enters from space). Sweep `i=1..nlr` (TOA→BOA). At each `i`: `J_avg = R·I_up_avg + T·I_down_avg` (item 2/3's formula, `T`/`R` blocks as derived), `I_up_avg = 0.5*(I_up[i-1]+I_up[i])` using **values from the end of the *previous* GS iteration** (the upward sweep for the *current* iteration has not run yet), `I_down_avg = 0.5*(I_down[i-1]+I_down[i])` using `I_down[i-1]` **freshly updated earlier in this same downward sweep** and `I_down[i]` still from the previous iteration (about to be overwritten). Direction order within the downward sweep does not itself admit a choice (there is only one downward Gauss "direction set," treated as a vector via the matrix-vector product — order among the `ng1` downward directions is irrelevant, only the `i` (depth) ordering matters, confirmed by the extracted code's own vectorized `Iup05`/`Idn05`/`J` computation, no per-direction loop). **Why Gauss-Seidel, not Jacobi/pure successive-orders**: because `I_down[i-1]`'s *just-updated-this-sweep* value is used immediately to help compute `I_down[i]`, rather than deferring all updates to use only the complete previous iteration's array — the extracted narrative states this explicitly, verbatim: *"Note [the downward array] contains both scattering orders, not the second order only. In order to write a code based on the SO method, one has to store the result... in an array separate from the one that accumulates orders, instead of redefining [it]... This is basically the only feature that distinguishes computational procedures of the two algorithms, GS and SO."*

**6. BOA Lambertian boundary — complete equation, both `m=0` and `m>0`.** For `m=0` and `rho>0`, **recomputed at the start of every GS iteration** (not merely once at initialization):
`I_up^{m=0}(BOA) = 2*rho * sum_{j=1}^{ng1} w_hemisphere[j]*mu_hemisphere[j]*I_down^{m=0}(BOA, mu_hemisphere[j])  +  2*rho*mu0*exp(-tau0/mu0)`
— i.e. **diffuse term first** (a hemispheric-flux-weighted quadrature sum using the per-hemisphere `(mu_hemisphere, w_hemisphere)` pair, T030C, over the `ng1` *downward* directions only — not the combined `w_full`) **plus** T030J's already-frozen direct-beam term (D023), summed once per iteration, using the just-updated `I_down^{m=0}(BOA)` from that same iteration's downward sweep. **Both pieces added before the upward sweep begins** for that iteration — confirmed directly from the extracted code (`if m==0 and srfa>tiny: Iup[nb-1,:] = 2.0*srfa*np.dot(Idn[nb-1,:], mup*w) + 2.0*srfa*mu0*np.exp(-tau0/mu0)`, evaluated as the *first* statement inside the `itr` loop body, Fig.12j lines 75–77). **Provenance of the two factors of 2 confirmed distinct, per BENCHMARK_SPEC.md Sec.8/D020**: the direct term's `2` comes from `I0=2*pi`; the diffuse term's `2` comes from `(rho/pi)*integral(hemisphere) mu*I*dOmega = (rho/pi)*2*pi*integral(0,1) mu*I(mu)dmu` — the `2*pi` here is the ordinary azimuthal-integral factor for an isotropic-in-azimuth (`m=0`) field, algebraically distinct from `I0`'s own value (it would appear even under a different TOA-flux convention). **Why only `m=0` survives**: a Lambertian surface's reflectance is, by definition, independent of outgoing *and* incoming azimuth — its BRDF has no `cos(n*phi)` dependence for any `n>=1` — so in the azimuthal-Fourier decomposition of the surface boundary condition, only the `m=0` (azimuthally-averaged) component of the incident diffuse field couples to it at all; every `m>=1` component of a Lambertian surface's own reflectance is identically zero. **`m>0` BOA condition, established**: `I_up^m(BOA) = 0` exactly, for every iteration (never recomputed, never surface-coupled) — confirmed directly (the `if m==0 and srfa>tiny` guard in the extracted code; for `m>0` the branch is never entered, and `I_up[nb-1,:]` remains at its `zeros_like` initialization throughout).

**7. Upward sweep.** `I_up^m(BOA)` set per item 6, then sweep `i=nlr-1..0` (BOA→TOA; the BOA-adjacent interface `i=nlr-1` is a special first step using the just-set `I_up[nlr]`). At each `i`: `J_avg = T·I_up_avg + R·I_down_avg` (roles of `T`/`R` swapped relative to the downward sweep, per item 2's reciprocity argument), `I_up_avg=0.5*(I_up[i]+I_up[i+1])` using `I_up[i+1]` **freshly updated earlier in this same upward sweep** (or, for the very first step `i=nlr-1`, the item-6 BOA value just set at the top of *this same* iteration) and `I_up[i]` still from the previous iteration; `I_down_avg=0.5*(I_down[i]+I_down[i+1])` using values **both already fully updated in this same iteration's just-completed downward sweep** (a key GS property: by the time the upward sweep runs, the entire `I_down` array reflects the current iteration, not a partially-stale mix). **First iteration (`itr=0`) explicitly worked through, per this item's instruction**: `I_up`/`I_down` start as the single-scattering seed (`I1up`/`I1dn`, item 4); the downward sweep at `itr=0` already adds one re-scattering order on top of single scattering (using `I_up`'s *still-single-scattering* values in its `J`); the upward sweep at `itr=0` then uses the *already-twice-scattered* `I_down` just produced, but `I_up`'s own contribution to `J` is still only single-scattering (not yet redefined) — giving, in the extracted narrative's own words, *"two scattering orders down, but only one up"* after `itr=0`: a genuine, documented GS-specific asymmetry (not a bug) that narrows with further iterations. **In-place redefinition manifestation** (this item's explicit ask): because `I_down`/`I_up` are overwritten (not accumulated into a separate order-by-order array), each iteration's freshly-produced values become the *immediately available* input to every subsequent step within the same and later iterations — this is the entire mechanism by which "accumulated scattering orders are reused immediately," with no other bookkeeping required.

**8. Iteration semantics.** One complete GS iteration = **downward sweep → BOA boundary update (`m=0` only) → upward sweep**, confirmed as the literal, unconditional order in the extracted code (`for itr in range(nit): <downward sweep, lines 64-74> ; <BOA update, lines 75-77> ; <upward sweep, lines 78-90>`). `itr` ranges `0..nit-1` (Python-style, `nit` total complete sweep-pairs). **`nit=10` means exactly 10 full downward+BOA+upward cycles** — confirmed: the extracted code is a plain `for itr in range(nit):` loop with **no break/convergence test of any kind** inside it. **No adaptive convergence criterion exists in the published benchmark path** — confirmed, not merely assumed; per CLAUDE.md §29/this task's own instruction, T030L's own benchmark-reproduction mode must therefore also use a fixed `nit=10`, with any *optional* adaptive-convergence mode (if ever added) kept clearly separate and never substituted into the frozen-benchmark comparison. **Returned state**: the paper's own function returns `(mug, wg, Iup, Idn)` — the Gauss nodes/weights (for reuse) plus the **converged, accumulated** `I_up`/`I_down` arrays only; it does **not** separately return single-scattering-only or "2nd-and-higher-only" arrays (those are recovered downstream, item 9, from the retained *initial* single-scattering seed together with this converged result).

**9. Single-scattering bookkeeping / T030L return quantities.** To prevent the paper's own stated final-answer construction (*"exact unexpanded single scattering + Fourier-expanded second-and-higher scattering"*) from double-counting first-order scattering, T030L must retain **both**: (a) `I_converged^m(tau_i,mu_j)` — the post-`nit`-iteration accumulated field (item 1/8), and (b) `I_ss^m(tau_i,mu_j)` — the per-Fourier-order single-scattering seed used to *initialize* GS (item 4), so that a later step (T030M) can form the Fourier-truncated "second-and-higher-order" residual as `I_converged^m - I_ss^m` without recomputing or duplicating T030H/I/the-item-4-primitive's logic, and can then add the *exact* (non-Fourier-truncated) T030H/I single-scattering field (not the Fourier-truncated `I_ss^m` reconstruction) when assembling the final arbitrary-direction answer — avoiding exactly the double-counting/undercounting hazard this item warns about. **Independently confirmed as the paper's own actual mechanism**: the extracted Section-3.6.2-adjacent code literally computes `return Iup[nb-1] - I1up[nb-1]` (arbitrary-direction source-function integration, subtracting the retained single-scattering seed `I1up` from the converged `Iup` before combining with the exact single-scattering term elsewhere) — the *exact* bookkeeping pattern derived here from first principles, not an assumption.

**10–13 (validation oracle, conservation, tolerance strategy, benchmark configuration)**: addressed under "Decision" below (these are project-methodology choices, not manuscript-content questions, so are recorded as decisions rather than "evidence").

Decision:

* **Items 10 (independent linear-system oracle)**: **Feasible and recommended as a T030L hard gate.** For a minimal case (`ng1=1` or `2`, `nlr=1` or `2`, one fixed `m`), the frozen element-layer recurrence (item 3) is *linear* in the unknown vector `[I_down^m(tau_1..nlr), I_up^m(tau_0..nlr-1)]` (boundary values at every interior interface, for both directions) once the boundary conditions (items 5/6) and the exact single-scattering/direct-beam source terms (items 4/6, known constants for fixed `mu0,tau0,xk_rt,rho`) are substituted — because `J_avg` is itself linear in the same unknown vector (item 3's `W`-matrix-times-boundary-average structure). This can therefore be assembled into a genuine `A·x=b` linear system (`x`=all interior/boundary intensities at every direction and interface for the fixed `m`, `A` built from the `(1-exp(-delta_tau/mu))*0.5*W`-type coefficients plus the identity/attenuation terms, `b` from the known single-scattering+surface source terms) and solved independently via `numpy.linalg.solve`/`scipy.linalg.solve` — a genuinely different code path from the GS sweep, checking GS's `nit`-iteration fixed point against the *exact* algebraic solution of the *same* discretized system (not the continuous RTE, but at least isolating GS's own iterative-convergence error from the source-discretization error of item 3, per items 10/12's own distinction). This is recommended as **T030L5**'s primary pre-benchmark validation gate (see item 14 decomposition below).
* **Other independent checks (item 10, all feasible, none implemented yet)**: `omega0=0` (source vanishes identically, GS must reproduce the trivial `I=I_ss` seed after any number of iterations, a strong regression check reusing T030H/I directly); `rho=0` (BOA reduces to T030I's own already-validated black-surface case, and `m>0`'s BOA condition should hold for `rho=0` at `m=0` too — i.e. `m=0` with `rho=0` and `m>0` should give *identical* GS dynamics up to the single-scattering seed's own `m`-dependence, a useful cross-`m` consistency check); zero-phase-coupling (`xk` truncated to `K=0`, isotropic scattering — `p^m=0` for all `m>=1`, collapsing every `m>=1` Fourier order's GS iteration to a no-op, i.e. `I^{m>=1} ≡ I_ss^{m>=1}` unchanged by any number of iterations, directly testable); fixed-point residual (`||I^{(itr+1)}-I^{(itr)}||` should not need to be *monotonically* decreasing for GS in general, but should not diverge across `nit=10` for the frozen, conservative-but-not-supercritical `omega0=0.99999999` benchmark case — a sanity bound, not a proof of convergence); non-negativity (T010's `assert_non_negative`, physically required for both `I_ss^m`-seeded and iterated fields since every input intensity/phase-moment/quadrature-weight combination here is non-negative-preserving *for the accumulated, non-Fourier-decomposed field* — **caution flagged explicitly**: individual Fourier *components* `I^m` for `m>=1` are **not** required to be non-negative on their own, only the final reconstructed, all-orders-summed intensity is; this distinction must not be conflated in T030L's own tests); agreement of the first iteration (`itr=0`) with the "two orders down, one order up" asymmetry documented in item 7 (a specific, falsifiable structural prediction, not merely "looks reasonable").
* **Item 11 (conservation)**: a meaningful hemispheric-flux-conservation test **requires the completed solver** (both sweep directions, all Fourier orders reconstructed, T030L+M+N), not T030L alone in isolation at one Fourier order — stated here explicitly per this item's own instruction, rather than inventing a partial/invalid "single-Fourier-order intensity conservation" identity (there is no such invariant: an individual `I^m` for `m>=1` carries no standalone flux-conservation meaning, since flux involves an azimuthal integral that only the *full* reconstructed field satisfies). The eventual test (T030N or later): for `omega0=1` (exactly conservative Rayleigh, no absorption) with a **black surface** (`rho=0`) and finite direct-beam illumination, the total (single+multiple-scattering, all Fourier orders, both hemispheres) upward flux at TOA plus the atmosphere's own absorbed fraction (zero, by `omega0=1`) must equal the total downward flux at TOA (`mu0*I0`) minus whatever exits diffusely/directly at BOA into the (non-reflecting) surface — i.e. a top-to-bottom radiative-flux balance across the whole atmosphere column, not an intensity-level identity. This is recorded as a **future T030N-or-later validation item**, not attempted by T030L0 or claimed prematurely.
* **Item 12 (tolerance strategy)**: kept explicitly separated, no numbers chosen yet (correctly, since T030L doesn't exist): **(a) element/source-discretization error** — from item 3's constant-`J`-over-a-thin-layer approximation, expected `O(dtau)` or better per layer, vanishing as `nlr` increases at fixed `tau0` (a genuine, non-trivial convergence order T030L's own convergence test, item-14's decomposition, must measure honestly — unlike T030I's single-scattering recurrence, item 3's multiple-scattering source approximation is a **real** truncation, not an exact partition identity, so `richardson_observed_order` **is** an appropriate tool here, in contrast to D022's finding for T030I); **(b) GS iteration error** — from truncating at `nit` iterations rather than running to a true fixed point, expected to shrink with `nit` (rate depends on the spectral radius of the GS iteration operator, itself a function of `omega0` and phase-function anisotropy — not assumed a priori); **(c) floating-point error** — ordinary IEEE-754 accumulation, expected `O(nlr*ng1*eps)`-ish; **(d) angular-quadrature truncation** — from finite `ng1`, a T030C-level convergence question already partially exact-mathematics-testable independent of T030L; **(e) Fourier-order truncation** — from finite `nm`, already partially characterized by T030K/D024 for the frozen benchmark's own `nm` values; **(f) final Korkin benchmark discrepancy** — the author-reported tolerances (BENCHMARK_SPEC.md Sec.6), pre-registered, untouched, never to be weakened (CLAUDE.md §29). These six are **not interchangeable** and T030L's own future validation must report which category any observed discrepancy belongs to (CLAUDE.md §31) before attempting a fix.
* **Item 13 (benchmark configuration)**: **confirmed unchanged** — cross-checked against `tests/korkin/BENCHMARK_SPEC.md` Secs.2–3 and `experiments/configs/t030_korkin_single_layer_benchmark.yaml` (not re-read in full this task, only the specific parameters this item lists): Rayleigh `tau0=1, nlr=100, ng1=8, nit=10, nm=3, rho=0, omega0=0.99999999`; Aerosol `tau0=1, nlr=100, ng1=8, nit=10, nm=10, rho=0.3, omega0=0.99999999`, same 36-moment frozen `xk` transformed once to `xk_rt` via T030G's `apply_single_scattering_albedo_scaling`. **No frozen benchmark parameter was altered by this task.**
* **Item 14 (implementation decomposition)**: **decomposition recommended, not forced to a pre-specified shape** (per this item's own instruction) — the natural seams, following directly from items 1–9's own structure:
  * **T030L1** — Fourier-order scattering-source operator: `phase_fourier_moment_rt_xk`-based `W`-matrix assembly (item 2) at fixed `m`, `mu0`, `xk_rt`, over T030C's full `2*ng1`-direction set; exact-mathematics-testable in isolation (symmetry/reciprocity, `m>K` triviality, `omega0=0` triviality — all reusing existing T030C/K primitives, no new physics).
  * **T030L2** — Fourier-order single-scattering interface initialization: the item-4 missing primitive (`p_rt` → `p_rt^m` substitution into T030H/I's existing closed forms), including the `m=0`-only BOA direct-beam surface seed (T030J reuse). Testable against T030H/I directly at `m` such that `p_rt^m` reduces to a known simple case, and against the full (non-decomposed) T030H/I result when Fourier-summed across all `m` (a genuine, independent cross-check: summing `I_ss^m` over all `m=0..K` with the `(2-delta_m0)*cos(m*phi)` reconstruction weight must reproduce T030H/I's own already-validated full single-scattering field exactly, for any `phi` — a strong, free consistency gate).
  * **T030L3** — One downward+BOA-update+upward sweep (items 3, 5, 6, 7) at fixed `m`, given a starting `(I_up,I_down)` state — the core element-layer recurrence, independently testable via item-10's small-case linear-system oracle after only a *few* sweeps (not full `nit=10` convergence).
  * **T030L4** — Iterative driver (`nit`-loop, item 8) + independent linear-system validation (item 10) + the item-10/12 sanity/regression suite (`omega0=0`, `rho=0`, zero-phase-coupling, non-negativity-of-the-full-field, first-iteration asymmetry check).
  * This decomposition keeps each piece exact-mathematics- or cross-primitive-testable in isolation wherever items 1–9 identified such a test, deferring only the genuinely-irreducible GS fixed-point behaviour (T030L4) to iteration-count/linear-system-based validation — consistent with CLAUDE.md §29's TRUSTED-module ladder.
* **No T030L implementation code was written.** No production Gauss-Seidel solver, no `wpij`/`W`-matrix code, no sweep code, no BOA-update code exists as a result of this task. `src/venus_rt/rt/korkin_single_layer/` is unchanged (verified: no new/modified `.py` files under that directory this session; only `tests/korkin/BENCHMARK_SPEC.md`, `TASK_QUEUE.md`, `AGENT_STATE.md`, `DECISIONS.md`, and the new `results/runs/T030L0_.../` evidence directory were touched).
* V2 (VALIDATION_MATRIX.md) is **not** advanced — no solver exists yet; this task is a specification freeze only.

Scientific consequence: Removes every ambiguity this task's own instructions flagged as a potential BLOCKER (the element-layer source-integration rule, single-scattering-at-Fourier-order initialization, BOA boundary completeness, iteration semantics) via genuine primary-source evidence rather than invented convention — T030L's eventual implementation risk is substantially reduced from "highest-risk, most consequential subtask" (TASK_QUEUE.md's own prior framing) to "well-specified, independently cross-checkable numerical implementation of an already-fully-derived algorithm."

Numerical consequence: None to any existing validated result (T020 V1, T030C–K). No implementation code changed.

Alternatives rejected: Guessing the element-layer source-integration rule (constant vs. linear vs. analytic-source-model) from general discrete-ordinates conventions alone, without primary-source confirmation — explicitly rejected per this task's own instruction 3 ("DO NOT GUESS"); the correct choice (boundary-average, thin-layer-constant) was determined to be a genuine primary-source fact, not assumed. Declaring the manuscript's Section 3.6 permanently inaccessible and marking T030L0 wholly BLOCKED on that basis — rejected once the improved, non-backtracking extractor successfully decoded the relevant code listings; the earlier "cannot decode" finding (D011/D015/D016/D020) was correct for the inline math-symbol equations specifically and is not overturned for those, only supplemented for the separate code-listing content this session targeted.

Required validation: This is a specification/derivation task; no new automated tests were added (none of items 1–13 constitute executable code). The evidence supporting each resolution above is the extracted manuscript text itself (`results/runs/T030L0_gs_algorithm_freeze_20260910T210500Z/`), cross-checked point-by-point against T030C/D/F/G/H/I/J/K's own already-validated implementations and derivations (no contradiction found with any prior T030 decision; several independent corroborations noted inline above, e.g. the `xk` docstring's own "`omega0/2` and `(2k+1)`" phrasing matching D019/D020 exactly, `tau=np.linspace(0,tau0,nb)` matching T030E/D017's own endpoint-exact construction choice, `mug=concatenate([-mup,mup])` matching T030C/D013's ascending-block-then-descending-block ordering).

Reversible?: Yes — this is a documentation/specification-only change; no code exists to revert. If a future, higher-fidelity extraction of the manuscript's inline math equations became available and contradicted any resolution above, this decision would be revisited and superseded (following the D014→D015 correction precedent), not silently patched.

Human approval required?: Yes — performed under explicit operator instruction (T030L0, SUPERVISED per T030L's own designation carried forward; this task is itself a prerequisite gate for that SUPERVISED, LARGE-cost subtask).

References: Chandrasekhar, S., *Radiative Transfer*, Oxford/Dover, 1950/1960 — standard azimuthal-Fourier-decomposition and formal-solution technique for the scalar plane-parallel RTE (elementary, not independently DOI-verified, not Korkin-specific, per CLAUDE.md §20's textbook-mathematics distinction; same treatment already given to this technique in D021/D022). Liou, K.N., *An Introduction to Atmospheric Radiation*, 2nd ed., Academic Press, 2002 — same technique, standard textbook reference, not independently DOI-verified. Korkin, S., Sayer, A.M., Ibrahim, A., Lyapustin, A., "A practical guide to writing a radiative transfer code," *Computer Physics Communications* 271, 108198 (2022), DOI: 10.1016/j.cpc.2021.108198 — the archived NTRS manuscript (VERIFIED_PRIMARY, D010), Section 3.6.1 code listing (Fig.12a-12j) and surrounding narrative, extracted this session per the methodology above; this is the primary evidentiary source for items 1-9 above.
