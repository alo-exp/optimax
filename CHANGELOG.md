# Changelog

## 0.3.0 (prerelease)

- Add standing activation defaults. `on --scope project|user` and `off --scope project|user` save a per-user default (project: `.optimax/activation.local.json`, git-ignored; user: `~/.optimax/activation.json` or `$OPTIMAX_PREFS_PATH`). Precedence is kill switch (`OPTIMAX_AUTOACTIVATE=0`), then project preference, then `OPTIMAX_DEFAULT`, then user preference. A saved default is consent to run the explicit activation flow, not an active session; an older activation policy version requires reconfirmation. A committed `.optimax/team.json` can only suggest a default and never enables Optimax.
- Add a read-only `SessionStart` hook (`hooks/hooks.json`, `skills/optimax/scripts/activation.py hook`). It writes nothing, never reads ledger contents, always exits 0, and emits fixed-template context. On startup/clear with a default on it tells the model to load the Optimax skill and run `on --source auto:<source>`; on resume/compact it emits a reminder to re-apply the enabled-session execution contract (see issue #2 below).
- Add `on --source explicit|auto:project|auto:env|auto:user`; `auto:*` is refused unless the resolved default is on and matches the requested source. Session events record the activation `source`, and `status` now reports `session_state`, `source` and the resolved `activation` default.
- Fix [issue #3](https://github.com/alo-exp/optimax/issues/3): the controller scripts (`performance.py`, `work_breakdown.py`) no longer rely on the script directory being on `sys.path` and run under `python3 -I` and `-P` (including `--help`).
- Fix release-build rollback when a replaced archive reuses its predecessor's inode: promotion now compares identity plus content digest before restoring a backup.
- Mitigate (not enforce) [issue #2](https://github.com/alo-exp/optimax/issues/2): on resume and compact the hook emits a reminder to check `status` and re-apply the enabled-session execution contract. It fires when a standing default is on or when the project has an Optimax ledger directory (`PROJECTROOT/model-perf/` exists; existence check only, never listed or read), even if the user ID is unknown (the command then uses a `<user>` placeholder). It is conditional context, not enforcement; compliance depends on the model following it. No Executor/Advisor checkpoint wording changed.
- Review fixes: project preferences now record the canonical primary `root` and are ignored (`foreign_pref`) when copied from another checkout, lack `root`, or (POSIX) are not owned by the current uid; the owner check applies to user preferences too. An existing but invalid project preference blocks lower layers instead of falling through (a valid project `off` still wins), and the hook never emits the activation and reconfirmation paragraphs together. The kill switch also suppresses the reconfirmation notice. The resolved `user_id` comes from the winning layer only.
- Review fixes: `on --source auto:*` is refused (no ledger write) when the session already has an `on` or `off` state; the Codex `AGENTS.md` fallback now activates only if `status` shows session_state unset. `.optimax` symlinks or non-directories are refused for writes and clears, an existing `.gitignore` keeps its mode when appended, and an un-ensurable `.gitignore` line is reported as `gitignore_warning`.
- Review fixes: `on|off --scope` validates the preference target before taking the ledger lock, so a bad target changes nothing; a write failure after the commit returns exit 0 with `activation_default_error`. The activation text now names `--platform <claude|codex>` and the usual `--complexity`/`--instruction-context`, and the stop hint for `auto:env` names unsetting `OPTIMAX_DEFAULT`, `OPTIMAX_AUTOACTIVATE=0`, or `off --scope project`.
- Release archive now includes `hooks/hooks.json` and `skills/optimax/scripts/activation.py`.

## 0.2.0 (prerelease)

- Publish the plugin-only prerelease bundling Review Ladder and Optimax; remove the standalone ZIP installer and fallback. The released runtime source is `4a39c1e`.
- Add the explicit review and repair ladder, Opus Max policy, and audit corrections to the skill instructions.
- Address [issue #2](https://github.com/alo-exp/optimax/issues/2) with explicit substantive Executor ownership and readiness checkpoints before test, implementation and documentation changes; keep root acceptance independent.
- Permit dispatch when the host supports the requested model and effort controls even if effective-setting receipts are unavailable. Unknown effective settings remain ineligible for learned scores, and late recovery must report earlier unprepared work honestly rather than inventing retroactive compliance.
- Add a bounded, read-only instruction audit on explicit activation for Codex and Claude candidates. The host reviews applicability and conflicts; discovery is not proof of loading or complete coverage.
- Preserve historical local automated checks against the earlier two-archive snapshot with their original scope. Separate release qualification matched all 20 v0.2.0 archive files to release-source bytes; 15 November live checks observed installed Codex controls/direct TDD dispatch and isolated exact-archive Claude discovery, controls/resume and direct Agent TDD dispatch. See the [verification report](docs/VERIFICATION.md). Claude's main-profile marketplace installation, full Ultra/Ultracode, complete ladder execution, helper parallelism, authenticated helper effort, adaptive learning and native Windows remain outside that live coverage; catalog resolution and publication retain their separate evidence.

## 0.1.1 (prerelease)

- Add a Windows-compatible performance-controller lock path and filesystem handling while retaining POSIX directory locking.
- Keep Windows lock files in the resolved user profile cache so controllers with different temporary-directory settings share one project lock.
- Retry Windows lock acquisition only for contention; propagate permanent lock errors without retrying indefinitely.
- Add portable regression coverage for Windows lock selection, error handling, cleanup and cross-process coordination. At that historical v0.1.1 qualification, native Windows execution remained untested and Claude live acceptance remained deferred; the later bounded v0.2.0 Claude result is recorded separately above.

## 0.1.0

- Introduce Optimax branding and a single canonical skill shared by thin plugin packages.
- Provide deterministic allowlisted standalone and plugin release archives.
- Preserve historical policy identifiers, event history, and project/user ledger locations.
