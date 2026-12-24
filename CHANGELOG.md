# Changelog

## 0.7.6

Fixes what a live test of 0.7.5 on Claude Code and Codex found, and closes one gap that 0.7.5 listed as a known limit and narrows another. Helpers started by other helpers now need a marker for each. Follow-up messages are now checked: a root lead's follow-up to an assessed or abandoned helper is denied, while a follow-up to a finished helper that is not yet assessed is still allowed (see Known limits). The dispatch guard has a strict marker grammar, guards nested helpers and follow-up messages, and has a new `Stop` hook. The controller works on the primary checkout, finds your user id by itself, explains a damaged ledger, and takes requests on stdin. A live re-test of the 0.7.6 candidate on Claude Code and Codex in December 2026, and two full review sweeps after it, drove a second round of repairs to the guard, the controller, the receipt finder, the hooks and the context stack, all listed below. Both plugin manifests and the context-stack version string are 0.7.6.

0.7.6 introduces policy v7. Optimax versions before 0.7.6 cannot read a ledger that contains the v6 to v7 adoption. A ledger created by 0.7.6 starts on v7 even before any adoption row, so versions before 0.7.6 cannot read it either. Update every machine and thread that shares a synced ledger before any of them adopts v7. Python 3.9 is now enough for the kernel scripts.

Why.

- The 0.7.5 guard accepted a marker anywhere in a line, so a list item or a sentence that mentioned `optimax-run:` could pass or fail by accident.
- On Codex, a name that merely contained `ox_unscored_review` passed, and a spawn with the right model and effort passed under any name.
- A helper could start helpers with no marker, and a finished helper could be given more work with `SendMessage`, `followup_task` or `send_message`. Neither was checked.
- `performance.py` used the directory it was given as the project root. Run from a subdirectory or a linked worktree, it wrote a second ledger that the guard never saw.
- A damaged ledger, a user mismatch, a held lock and a request file in `/tmp` each cost an agent several tool calls to diagnose.
- On the macOS system Python 3.9, `performance.py` crashed.
- A helper that was prepared but never assessed left no trace, and a stop could end the session silently.
- A helper run through the Pi coding agent and an OmniRoute gateway could silently run without the requested reasoning effort (issue #49).
- The user id had to be typed or guessed. An agent that could not find one sometimes ran `gh api` or offered the OS login name.
- On Codex the hook and the agent's shell see different environments, so the hook could announce a default or an id that the shell then refused, and Optimax stayed off.
- On resume, casual wording such as "no setup" sometimes beat the activation check.
- On Python 3.9 to 3.10 the context-stack commands that edit TOML failed half way, after they had already recorded consent or run tool commands.
- Several error paths ended in a traceback or an unhelpful message: a ledger torn mid-row, an unusual transcript, a hostile config file, a session id that starts with a dash.
- Test fixtures now quote temporary paths in fake Git scripts, so checks work when the temporary directory contains spaces.
- Diff-header and CRLF test fixtures now preserve native path spelling and exact line endings across platforms.
- Process teardown tests no longer use a signal-zero probe on Windows or risk terminating the test runner.
- Context-stack host rewrites preserve existing UTF-8 byte order marks in instruction and configuration files.
- Review-session hooks recognise mixed-case agentmemory and LeanCTX server names.
- Activation owner-check tests run on hosts without `os.getuid`.
- Instruction audit fallback tests run on hosts without `os.O_NOFOLLOW`.
- Adopt revised v7 Executor, Design and Advisor ladders with fresh track epochs on both hosts.
- The oversized-input test feeds its pipe concurrently and remains bounded on small-capacity pipes.
- Git test fixtures ignore inherited repository selectors so they cannot mutate an unrelated checkout.
- Activation refuses linked or replaced identity pins even on systems without `O_NOFOLLOW`.
- Clarified SessionStart's competing-root and recorded-off handling, and reconfirmation of legacy `Auto` defaults.
- The install guide distinguishes the active tools selected by `all` from the retired tools selected by `retire --tools all`.
- The install guide clarifies default host selection and configuration path overrides.
- The install requirements clarify that TOML-reading previews can require Python 3.11 or newer.
- The abandon summaries clarify helper target choices and target-bearing execution IDs.
- The guard switch summaries clarify that over-cap inputs can still be refused when autoactivation is disabled.
- Foreign-root ledger fixtures replace JSON-escaped paths correctly across platforms.
- Guard and controller test fixtures isolate in-process lock files from the user's home directory.
- Receipt date-scan tests verify their timezone fixture and avoid unsupported Windows timezone handling.
- Activation context-bound tests cover unsafe Windows paths and accommodate hosts without long-path support.
- Receipt command tests use the running Python interpreter, avoiding dependence on a `python3` launcher alias.
- A damaged-ledger test now requires valid history to be backed up and recovered rather than accepting append-only output.
- Instruction audit tests gate their read-dependent checks on safe traversal and assert the unreviewed fallback where it is unavailable.
- The corrupt-ledger recovery test parses the printed `doctor` and `off` commands host-aware, so it accepts the Windows-quoted remedy.
- The controller and Stop guidance for `abandon --no-helper-id` now distinguishes the hosts: Claude Code records no agent ID to block by, while a Codex token message can still be denied.
- Review graph instructions prevent automatic skill refresh and disclose query-cache writes on the authorized copy.
- Activation guidance prioritizes the hook's printed command for a Codex environment default.
- Sync guidance distinguishes primary-checkout status from a linked worktree's gate and explains read-only inspection.
- Identity guidance clarifies hook status user arguments, automatic resolution and second-user refusal.
- Dispatch denial guidance distinguishes self-tests, review stack corrections and reusable reservations from new preparation.
- Install and upgrade steps now turn Optimax on before the Codex guard self-test, which only an enabled session can run.
- A retired v6 track that cannot map into the v7 ladder (a step below its tier floor, or outside the ladder) is now refused with a one-line `cannot migrate retired v6 track ...` error instead of an uncaught `KeyError`/`IndexError` traceback, and a negative step no longer wraps to the top rung. Valid tracks migrate exactly as before.
- The site ledger page now states the 64 MiB damaged-ledger cap, runs `doctor --repair` only when the report says repair is available, and distinguishes a first row that parses but is damaged from an unreadable first CSV record, matching the controller reference.
- The site kill-switch summaries now state that a payload over the 25 MiB input cap is still denied or blocked, that `OPTIMAX_AUTOACTIVATE=0` does not lift that refusal, but `OPTIMAX_GUARD=0` does, matching the controller reference.
- The Stop reason is now bounded at 3,000 characters. With long paths and model ids it leaves out whole lines and says how many, starting with the last run's lines and working backwards, so the heading, the count line, the `assess_json_template` guidance and the closing line stay, as does every command it still prints whole. No line is ever cut.
- A Windows guard correction now also points to the `status` template when the saved model id holds an exclamation mark, as it already did for `%`, `$` and a backtick, so cmd.exe delayed expansion cannot change the printed `prepare --json` command.

Upgrading from 0.7.5 (steps, in order):

1. Update to 0.7.6. On Claude Code run `claude plugin marketplace update alo-labs`, then `claude plugin update optimax@alo-labs`, and check `claude plugin list`. On Codex run `codex plugin add optimax@alo-labs-codex`: a marketplace upgrade can say up to date while the installed plugin is old. The controller adopts `optimal-ultra-ladder-v7` and retires old track lineages.
2. On Codex, start a new session. Codex shows a "Hooks need review" prompt at startup. Trust all four Optimax hooks: `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0`, `optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0`, `optimax@alo-labs-codex:hooks/hooks.json:user_prompt_submit:0:0` (new in this release; its key and payload shapes are confirmed live on Codex CLI 0.173.0) and `optimax@alo-labs-codex:hooks/hooks.json:stop:0:0` (also new in this release). In-session `/hooks` can show a hook as Trusted while the running session still refuses it, so a new session is the check. An untrusted guard does nothing, and Codex prints no warning.
3. On Codex, run the guard self-test after `on`: spawn one helper named `ox_guard_selftest`. The guard must deny it with a message that starts `Optimax guard active (0.7.6)`. If the helper starts, check the guard switches, enabled session, project root and hook delivery before diagnosing trust.
4. In each session that is on, run `prepare` for a helper before you dispatch it, as in 0.7.5. Pass the request on stdin (`prepare - <<'EOF'`) or with `--json`, not as a file in `/tmp`. On Claude Code the brief needs one line that is exactly `optimax-run: <run_id>`. On Codex name the task `ox_<12hex>[_<label>]`. Do not send new or fix work to a finished helper: prepare a new dispatch.
5. In `claude -p` and auto mode, allow the controller scripts with the permission rule `Bash(python3 -I -B <plugin>/skills/optimax/scripts/*)`. Without it the host may deny the `on` command and Optimax stays off. The rule was run live in December 2026: it lets a single script command through, and it does not cover a call that joins commands with `;` or `&&`, uses a heredoc or runs anything else. In a headless run use one command per call, with no heredoc and no `;`, and the one-line `--json` templates that `on` and `status` print.
6. If you use the context stack on Python 3.9 or 3.10, nothing changes for Claude-only wiring, `status`, `plan`, `verify` and `doctor`. A command that must read or write TOML (Codex `config.toml`, lean-ctx's `config.toml`) now refuses before it records anything and shows how to re-run under `python3.13`, `python3.12` or `python3.11`. Run the printed command, or use the argv array with a launcher that does not invoke a shell if Windows cannot safely paste the command.

Changes.

Dispatch guard (`dispatch_guard.py`):

- A marker is a line that is exactly `optimax-run: <run_id>`. After at most three leading spaces, trailing space and one pair of wrapping backticks, nothing else may be on the line: no list mark, quote, bold, number, heading or trailing text. Only top-level string fields of the tool input are read, `description` excluded, plus `items[].text`. Lines inside a code fence are ignored. More than one distinct marker line denies with `keep exactly one optimax-run line`. A near miss gets a hint that names the exact form.
- Follow-up messages are guarded. The matcher is now `^(Agent|Task|SendMessage)$|spawn_agent$|followup_task$|send_message$|^mcp__.*([aA][^a-zA-Z0-9]*[gG][^a-zA-Z0-9]*[eE][^a-zA-Z0-9]*[nN][^a-zA-Z0-9]*[tT][^a-zA-Z0-9]*[mM][^a-zA-Z0-9]*[eE][^a-zA-Z0-9]*[mM][^a-zA-Z0-9]*[oO][^a-zA-Z0-9]*[rR][^a-zA-Z0-9]*[yY]|[lL][^a-zA-Z0-9]*[eE][^a-zA-Z0-9]*[aA][^a-zA-Z0-9]*[nN][^a-zA-Z0-9]*[cC][^a-zA-Z0-9]*[tT][^a-zA-Z0-9]*[xX])`. The last part is for review sessions: inside one, the guard denies an agentmemory call and a LeanCTX compressed view (`mode` map or signatures). In an on session, a message from the root to a helper whose run is already assessed is denied: Claude `SendMessage` by the helper's agent id, Codex `followup_task` and `send_message` by the `ox_<12hex>` task name. New or fix work is a new prepared dispatch. A running helper, an unknown target, a teammate, `/root` and a message from a helper to its parent are allowed.
- Nested helpers are guarded like the root. A helper that starts helpers needs a marker for each. A Codex lead that ran `on` and `prepare` under its own thread id has its reservations accepted. The deny text speaks to a helper and never offers `off`.
- Codex escapes are anchored. The last `/`-segment of the task name must fully match `ox_unscored_review` or `ox_unscored_research`, each with an optional `_label`, or the run's `ox_<12hex>` with an optional `_label`. `myox_unscored_review` no longer passes. `ox_unscored_research` is refused when `agent_type` is `worker`. The plaintext `unscored (...)` line is ignored on Codex.
- There is no Rule 2. A Codex spawn no longer passes on a matching model and effort. The deny text lists the pending runs and the exact name to use, for example `Name this task ox_f88eea374ffd (pending: executor low, gpt-6.1-terra low)`.
- A valid Codex task token does not excuse a mismatched model or reasoning effort on the spawn call; the denial names the settings to pass with that same token.
- `controller-error` is no longer an escape on Claude Code. A brief with `optimax-run: unscored (controller-error)` is denied, with one hint line that names the `off` and `doctor` commands. There is no `controller_error` escape on Codex either. `off` is the way out of a broken controller.
- Codex spawn tools are `spawn_agent` and `collaborationspawn_agent` exactly. An `mcp__` tool that ends in `spawn_agent` is not a dispatch.
- A marker prepared for the other platform is denied: `Marker run X was prepared for codex, not claude`.
- A Codex task name that copies another run's token says whose run it is: `Marker run <12 hex> was prepared for claude, not codex.` or `Marker run <12 hex> belongs to another session.` A Claude `Agent` call that carries its own `model` or `effort` is checked against the marker's reservation, and a mismatch is denied with the model or effort to pass, for example `Marker run <id> was prepared for <model id> <effort>, but this Agent call asks for <model>. Pass model: <family> (and effort: <effort>).`
- Dispatch denials lead with the reason and show the correction for a usable reservation instead of opening another run; controller-error recovery stays separate.
- The guard reads every ledger under `model-perf/` that holds the session, so it copes when more than one ledger holds it. The session is guarded if the latest row of any of them says on, and a marker is valid if any such ledger validates it. `OPTIMAX_USER` naming a ledger that holds the session selects it alone. The deny text names the ledger used and the others.
- A torn CSV row that names the session is handled as ledger damage, not as a session that was never activated.
- `OPTIMAX_USER=auto` in any casing asks the guard to resolve the id; a reserved id from a saved choice cannot select a ledger, and reserved filenames do not use the scan budget.
- A damaged ledger no longer hides the session or crashes the guard. The bad row is skipped, and the deny text switches to a recovery text that names `doctor` and `off`.
- Deny texts are shell-safe: paths and ids are quoted, and Windows gets double quotes and no heredoc. The `prepare` request is built from the session's own earlier launch when there is one. The text says `advisor: omit tier`, names the ledger file when a run is unknown, and ends with the exact `off` command.
- The guard's payload reader returns as soon as the input is one complete JSON object, and gives up after 2.0 seconds. Partial JSON fails open.
- The base directory is tried in a fixed order. Claude Code and unknown hosts try `CLAUDE_PROJECT_DIR`, then the payload `cwd`. Codex tries `cwd` first, because a Codex started from a Claude terminal inherits another project's `CLAUDE_PROJECT_DIR`. The first project whose ledger says the session is on wins. A nested repository stays its own project.
- A ledger scan reads named users first, then the newest files, at most 256 files and 1.5 seconds. Beyond that the guard allows the dispatch.
- Guard self-test: the task name `ox_guard_selftest` is denied in a guarded on session, with a message that starts `Optimax guard active (0.7.6)` and names the absolute path of the script that actually ran.
- A self-test denial confirms only that PreToolUse call; a helper starting does not by itself show the hooks are untrusted.
- Standing default bypass: in a session that no ledger holds, in a project whose standing default is on with a recorded user id, a spawn is denied with the `on --source ... --platform ...` and `off` commands. A session that is explicitly off is never affected.
- New Stop hook, in the same script. In an on session, the Stop hook blocks a stop once while this session holds prepared runs that are neither assessed nor abandoned. The reason lists up to four runs with exact `receipt.py`, `status` and `abandon` commands, plus guidance for `assess --json`. It never blocks when `stop_hook_active` is set, for a helper, while the payload lists a running background subagent, or for a damaged ledger. The same hook blocks once for the standing default bypass above.
- Repairs after the live re-test:
  - A session that a ledger holds but the guard could not read (a ledger over 16 MiB, a symlink, a bad header, a spent scan budget) is no longer treated as never activated. Every spawn used to be denied, even with a valid marker, and the Stop hook blocked, under a standing default. An unreadable ledger now counts as seen, and the guard allows.
  - A Codex payload no longer takes the project from an inherited `CLAUDE_PROJECT_DIR` while its own `cwd` is usable. Before, a Codex in project B could be denied because project A, which the Claude terminal had named, had a default on, and the printed command recorded the session in A's ledger.
  - The ledger header is compared exactly with the controller's (current or legacy). A byte order mark or a changed header is damage, with the recovery text, and not an ordinary deny. A ledger cut inside its last quoted field is damage too (the ledger is read with the controller's strict CSV rules), so it gets the recovery text.
  - Session and thread ids may hold letters, digits, `.`, `:`, `_` and `-`, 1 to 128 characters; an id of only dots is refused, as `receipt.py` refuses it. An id that starts with a dash is printed in the `=` form in every printed command: `--session=<id>` for the controller and `--session-id=<id>` and `--parent-thread=<id>` for `receipt.py`, so it is never read as another option.
  - A near-miss marker line in a brief that already holds a prepared Claude run gets a short hint (put the `optimax-run: <run_id>` line alone, above any code fence) instead of the whole `prepare` block again. A wrong Codex task-name label gets its own message that names the allowed characters.
  - The Stop reason prints the exact `receipt.py` command of each listed run's host, survives a run with no recorded platform, and on Codex, where the Stop payload has no running-helper key, ends with: if a helper is still running, wait for it to finish before scoring. On Claude Code it still ends with `If a helper is still running, say so and stop again.`
  - A follow-up to a finished helper whose run is not yet assessed is allowed on purpose: the payload carries no status and an unassessed run has none in the ledger, so the guard cannot tell a finished helper from a running one, and denying it would block steering a live helper. Check host completion before messaging: steer a live helper, or assess or abandon a finished one before preparing rework.
  - A denial for a follow-up to an assessed or abandoned helper tells the lead to hand the files and prior report to a newly prepared helper, without suggesting `off`. `send_message` stays in the matcher: on Codex it starts no turn for a finished child, while `followup_task` does, and matching both is harmless.
  - The same marker line written twice in a brief is allowed. Only two different markers deny.
  - Hook deadlines stay below the hook timeout, so a slow ledger scan cannot make the host time the hook out.
  - Stop guidance names the six fields for one `assess --json` command and points to `assess_json_template` in `status` instead of printing a heredoc or placeholder commands.
- A Claude review brief with conflicting markers is refused even if its ledger is off or absent, or autoactivation is disabled; repeated identical markers are still allowed.
- Review stack line (0.7.6): a Claude brief with the review escape `optimax-run: unscored (review)` must also carry exactly one line `optimax-stack: graphify=<absolute path to graph.json>; leanctx=exact; agentmemory=off`. The context-stack manifest decides what is required: a listed Graphify needs an existing `graph.json` that is not a link, a listed LeanCTX needs `exact`, and `agentmemory=off` is required whenever the line is present. A bad line is denied with the line to add. Codex hides the brief, so nothing is checked at a Codex spawn.
- Review sessions: a `UserPromptSubmit` hook blocks a prompt that carries the review marker (the line `optimax-run: unscored (review)`, or the Codex task name `ox_unscored_review` with an optional label, alone on a line) unless it has the same stack line. These checks apply whatever the session's ledger state or standing default, and `OPTIMAX_GUARD=0` switches them off. `OPTIMAX_AUTOACTIVATE=0` does not turn these checks off. Confirmed live on Codex CLI 0.173.0 (December 2026): the `UserPromptSubmit` hook fires on Codex and its block stops the turn (no model call, and the prompt is not saved). In the interactive Codex TUI the block shows as `Blocked by hook` with the reason. `codex exec` (also with `--json`) shows the reason nowhere, so check the stack line before you start a headless Codex review run. The review marker is read from the prompt that the user typed: the `AGENTS.md` and environment message that a Codex log starts with is skipped, and a log line that a child copied from its parent is skipped too.
- Inside a review session or a review subagent, the guard denies a call to an agentmemory tool and a LeanCTX view in `map` or `signatures` mode, because a review reads exact source and no remembered state. The `PreToolUse` matcher covers those MCP tools. A review is found by its marker in the first prompt of the transcript, and any doubt allows the call. On Codex 0.173.0 a deny on an agentmemory call is honoured (the tool does not run and the model sees the reason). A spawned Codex review subagent is recognised from its own log: line 0 is a `session_meta` whose `agent_path` is `/root/<task_name>`, and a task named `ox_unscored_review` with an optional label makes a review, whoever the parent is. Other children can inherit review status from the copied parent prompt or from the parent's local rollout. The first line of a Codex child's log (its `session_meta`) is read up to 1 MiB, and a longer or unreadable one allows the call.
- On Windows, which has no `O_NOFOLLOW`, the guard checks for a symlink before it opens a ledger. Its stdin read on Windows has the same 2.0 second deadline: a reader thread does the blocking read, so a host that keeps stdin open cannot hold the guard past it.
- `abandon` now records the Claude agent ID or Codex task name without changing the ledger schema, so the guard denies a follow-up to a Claude helper whose run was abandoned when its ID is known.
- The Stop reminder is compact and still appears once per Stop chain while a run is open. It offers `abandon` for any run that will not be scored, including a finished helper when the user declines scoring; this does not cancel live work.
- New `assess` submissions reject pasted placeholder values, including HTML-escaped forms. Existing ledgers still replay unchanged.
- One host rule for the guard and the activation hook: a null `transcript_path` or a `turn_id` is Codex, and a transcript under `$CODEX_HOME` or `$CLAUDE_CONFIG_DIR` names its host, as activation does. A Codex Stop under a custom Codex home no longer prints `--platform <claude|codex>`, a Codex Stop with a null transcript no longer prints `<claude|codex>` or uses an inherited `CLAUDE_PROJECT_DIR`, and a Codex tool call there is judged on its own transcript.
- The `Stop` hook's Codex receipt commands carry `--since` one day before the run's launch, so a helper launched more than a day ago is found. On Python 3.9 that `--since` reads a launch time ending in `Z`.
- The `Stop` text prints the Codex receipt command as `--task-name /root/ox_<12hex> --since ...`, with no bracketed label part, which a shell does not run as written. For Claude it prints a concrete session and run ID, so the receipt finder can use the exact initial marker.
- A review brief or first prompt longer than 256 KiB, up to 2 MiB, is now recognized as a review. The 1 MiB cap on the first line applies only to a Codex child's `session_meta` line; a Claude first prompt is read from the first 2 MiB of serialized transcript bytes (a record cut by that cap is discarded before its prompt is read, so a decoded prompt under 2 MiB whose serialized record crosses the cap is not recognised from the transcript, unlike a dispatched brief, whose 2 MiB limit counts decoded text).
- A Claude brief over 2 MiB is no longer allowed unchecked. The guard reads its first 2 MiB for the optimax-run line (and, in a review, the stack line). In an on session with no marker there, the dispatch is denied and the text says to put the optimax-run line near the top; a valid marker there is judged as usual. Outside an on session the dispatch is still allowed. Codex is unchanged.
- A Codex review name counts only on its own line with at most three leading spaces, so an indented code line never counts. The Codex review task name also counts when it is a `- ` or `* ` list item on its own line. A name inside a sentence still does not count.
- `OPTIMAX_AUTOACTIVATE=0` no longer turns off the review checks. The review stack-line check, the review-prompt check and the agentmemory and LeanCTX denials honour only `OPTIMAX_GUARD=0`. The dispatch rules, the follow-up checks and the Stop hook keep both switches for parsed events. A payload over the 25 MiB input cap is still denied or blocked; `OPTIMAX_AUTOACTIVATE=0` does not lift that refusal, but `OPTIMAX_GUARD=0` does.
- A Codex review child has no stack-line check. Codex does not fire `UserPromptSubmit` for a child's task (confirmed live on Codex CLI 0.173.0, December 2026), so a child fires only `PreToolUse`, and only the agentmemory call and the LeanCTX compressed-view denials apply to it.
- The review stack line is one distinct line (an identical repeat counts once).
- The Codex task-name label is optional: a task name is `ox_<12hex>[_<label>]`, and the label, when present, is 1 to 64 characters of letters, digits, `_` or `-`. An empty label (`ox_<12hex>_`) is refused.
- A project pin selects its session-holding ledger exclusively, even when that ledger is off and another holder is on.
- The stack-line denial prints the bad graph path in full, up to the 2 MiB text limit. It used to cut the path to 80 characters, which hid its end (the file name), and to print `<path>` for a path over 300 characters. A path with a control character still prints as `<path>`. When a graph path contains `;`, which separates the fields of the stack line, the denial says so.
- Codex Stop uses the direct parent's thread ID when a bounded rollout lookup uniquely identifies the helper. Otherwise it marks the session ID as a direct-child assumption and explains how to look up a nested helper.
- Fresh-context Codex children inherit review tool restrictions from the parent when its local rollout can be found within the guard's lookup limits.
- Review hooks accept `unavailable` for a tool the guard does not require in a partial context-stack setup; a launch definition alone no longer makes a tool required.
- The label after `ox_unscored_review` or `ox_unscored_research` is now exactly what the docs say: 1 to 64 characters of letters, digits, `_` or `-`. Before, the guard took only lowercase letters, digits and `_`, up to 48, so a hyphenated or capitalised label was denied and a review prompt or helper with such a name missed its review checks. The label denial text states the same rule.
- A session row in the ledger with no string `generation` is damage, as the controller already treats it. Before, the guard took such a row as the session's current state, read the session as off, and let a dispatch or a stop through; now the last readable state stands.
- The review stack line check no longer counts a Graphify or LeanCTX that an old `five-tool-stack/v1` manifest lists but whose command is not installed, so `graphify=unavailable` or `leanctx=unavailable` is accepted there as with the current manifest.
- A dispatch brief within 2 MiB of text is now always judged, even when JSON escaping makes the payload larger than 4 MiB. The guard now reads up to 25 MiB of stdin.
- The dispatch guard now denies a tool input over its 25 MiB stdin limit instead of allowing it unchecked; `OPTIMAX_GUARD=0` still turns it off.
- A legacy context-stack manifest now honours `consent.json` in the review stack-line check: a tool whose wire consent is not granted is not listed, so `graphify=unavailable` is accepted when only `leanctx` is wired. With no consent file both installed tools are still listed.
- The dispatch guard tests that create symlinks now skip, instead of erroring, on a host that cannot create them, such as native Windows.
- A hook payload over the guard's 25 MiB cap is now blocked in the shape of its event: `UserPromptSubmit` and `Stop` get `decision: block` instead of a `PreToolUse` deny that those events ignored, so an over-cap prompt or stop no longer passes.
- Dispatch and follow-up denials now suggest a one-line `prepare --json` template usable with the documented headless script permission rule.
- Codex follow-ups no longer mistake an assessed Claude reservation for a finished Codex helper.
- A `CODEX_HOME` or `CLAUDE_CONFIG_DIR` spelled with a leading `~` is expanded everywhere it is read (the trust probe, both receipt finders and the guard’s Codex rollout lookup), so it names the same files as its absolute spelling.

- Codex trust guidance describes SessionStart as context, not activation, and the references clarify that the guard uses an inherited project only when `cwd` is unusable.
- Codex unset-session dispatch and Stop denials explain why an environment-only default's activation command omits `--source`.
- Troubleshooting and limits guidance distinguish standing-default denials for unset root sessions from explicitly off sessions and unreadable-ledger or scan-limit cases.
- The execution boundary now describes review-tool interception and its transcript visibility limits.
- Windows guard prepare corrections identify PowerShell and protect the JSON argument from shell parsing; other shells are directed to the status template.
- Windows guard recovery commands, and the hook, controller and status commands that `activation.py` prints, use placeholders for paths containing exclamation marks, avoiding delayed expansion in cmd.exe.
- The guard's printed `prepare` example and the `status` Executor template no longer offer `design` with an ordinary run's steps, or an ordinary tier with the models or steps of a design run or an older-policy run; they offer only the tiers their printed models and steps can prepare, and the `status` Advisor template offers only the advice levels and complexities its printed steps can reach. Neither offers a tier whose own track would refuse it (current rung outside the printed steps, or a model id it already left), and no template prefills a model map `prepare` refuses. This holds over every Executor launch of the track in any session, a model id left under an older policy or by a family dropped from the stored model map, and a ledger that has not yet adopted the current policy (judged as `prepare` will see it after adopting); the `status` Advisor template judges each advice level the same way and falls back to placeholder models when no level survives.
- When a track's current rung is not among the supported steps and no higher rung is supported, `prepare`'s refusal now names that rung (its family and effort) and says to include it or a higher rung in `available_steps` if the host supports it.
- The guard's deny, follow-up and Stop commands spell `--user` as the ledger's row 1 owner does, so a ledger opened under another letter case on a case-insensitive volume no longer yields a command the controller refuses.
- When a Windows path cannot be safely quoted, the Stop hook still prints its `on`/`off`, `status` and `abandon` commands, with the placeholder and a note to use the actual paths, instead of leaving the block with no command to run.
- The guard's denial, follow-up and standing-default corrections explain Windows path placeholders, so a command that could not be safely quoted says to use the actual paths instead of showing a bare placeholder.
- When a Windows path cannot be safely quoted, the Stop hook keeps the placeholder substitution note within the 3,000-character limit instead of leaving a bare placeholder when the trimmed text is near the limit.
- Review-stack deny text pins the graph build output with `GRAPHIFY_OUT=graphify-out`, so an inherited override cannot send the graph anywhere but the path the stack line must name.
- The Codex dispatch denial that lists pending runs names the task name for up to four of them, says how many more it left out, and points to `status`, which lists every pending run's task name.

Controller (`performance.py`):

- The controller works on the primary checkout, as the guard does. `--root` at a subdirectory or a linked worktree is normalized, and the output carries `root` and, when it changed, `root_normalized_from`. If a ledger was already left at the given directory, the output carries `stray_ledger` with its path and `pending_runs`. It is not migrated. A ledger left at a subdirectory or linked worktree by an older controller does not govern the primary checkout: neither `on` nor `off` is carried over, so a session turned on or off only there is invisible at the primary checkout until it is turned on or off again there, and with a standing default on at the primary checkout it is treated as never activated there (close its leftover runs with `--exact-root --root <that path>`). `--exact-root` uses `--root` verbatim so those runs can still be assessed, and is refused for `on` and `prepare` away from the primary checkout. `sync` and `reconcile` still follow the checkout they are given, and refuse a plain subdirectory with `root_not_primary_checkout`. `assess` with an unknown run id from a subdirectory root now names the stray ledger and `--exact-root`.
- `on` and `off` refuse to record a session under a second user when another user's ledger here already holds it: `session S is recorded under user X here; rerun with --user X (or --allow-second-user)`.
- New `doctor` command. It is read-only: it names the first bad row, the rows after it and whether the committed git copy is valid, and prints the restore or repair command. `doctor --repair` copies the ledger to `<ledger>.corrupt-<time>` and keeps the longest valid prefix. It refuses for a git-tracked ledger whose committed copy is valid. A controller error about a damaged ledger names the file, row, line and reason, and ends with the `doctor` command.
- `off` works on a damaged ledger whose header is intact, subject to the limits below. When it repairs the file, it saves the original and cuts before the first row that does not validate; it appends an `off` row if needed and reports `ledger_damaged`, as the repairs below describe. Damaged-ledger `off` refuses files over 64 MiB; append-only recovery can leave the ledger damaged without a backup when the first data row fails validation.
- The project lock waits instead of failing at once. After 2 seconds it prints `waiting for the project lock...` to stderr. It gives up after 15 seconds with `project lock busy for 15s`. Set `OPTIMAX_LOCK_TIMEOUT` to change the wait (1 to 120 seconds).
- Model ids and efforts are matched to the stored spelling before storage: case, a `vendor/` prefix and surrounding whitespace are ignored. `prepare` reuses the stored id, so a respelled id starts no epoch and trips no revert refusal. `assess` does the same for the receipt, and echoes what the host said as `reported_model_id` and `reported_effort`.
- `assess` accepts a run from another session, for example after `/clear`, and says so in its output: `assessed_from_other_session: true`. Nothing new is stored.
- `off` reports `pending_runs_now_ineligible`, and a later `on` reports `stale_runs`, for runs that the change made ineligible, with a hint to assess before turning a session off.
- New `abandon <run_id> [--reason TEXT]`. It closes a run that will never be assessed with an ordinary assessment row (score 0, `verified` false, the run's own model and effort, execution id `abandoned-<run_id>:<target>` when a helper is identified, or `abandoned-<run_id>` without a target). Replay excludes it as `unverified`, so it never enters a window.
- `prepare`, `assess`, `import-history` and `relocate` read their JSON request from stdin (`-`) or from `--json '<json>'` as well as from a file. A request file or a stdin request is limited to 4 MiB each. A request file inside `model-perf/` is refused.
- `status`, `on` and `prepare` return `pending_runs`: this session's prepared runs of the current generation with no assessment, with their age and, on Codex, their `task_name_marker`. `status` and `on` of an on session also return `prepare_template`, `prepare_advisor_template` and `assess_template`: ready-to-fill commands in the stdin form.
- On Codex, `on`, `status` and `prepare` report `guard_trust` (`untrusted`, `unverified` or `unknown`), with `guard_trust_instruction` and `guard_self_test`. The controller reads `$CODEX_HOME/config.toml` for the hook entry and never recomputes Codex's trust hash, so it never reports a hook as trusted. `prepare` adds the notice unless an entry exists.
- Automatic user id. `--user` is now optional (the default is `auto`). The controller resolves the id in this order and reports it in the output fields `user` and `user_source` (and `user_note` when there is a note; all three are output only): `--user`, `OPTIMAX_USER`, the ledger that already holds the session, the project's saved id, a valid project or user activation record, then the login of the GitHub CLI (`gh`), a global git `github.user`, or the GitLab CLI (`glab`). Detected ids are lowercased, and an existing ledger's spelling wins. It never takes the id from a ledger file name because that ledger is the only one, never uses git `user.email`, `user.name` or an OS user name, and never touches the network. `on` saves the project's id in `identity.json`, in the same folder as the project default (`.git/optimax/` in a git checkout, otherwise `.optimax/`, which must be git-ignored; never committed, owner-checked). `on --pin-user` replaces a different saved id. If nothing is found, the command stops with `--user auto found no user id`, and the agent asks the user once. If the project has an un-synced ledger under another id and the login differs, it stops with `--user auto needs a choice` and asks once, then remembers the choice. New read-only `activation.py user --root R` prints the resolution. Automatic user resolution adds no ledger key or event type; the saved id is separate from the ledger.
- `assess` reports an already assessed run first: `run <id> is already assessed (score S, verified V, <time>); nothing recorded`. A missing receipt field is named with the `receipt.py` command to run. `--user auto` found no user id: it stops and says to ask the user for their Optimax user id, then prints the `on --user <your-id> --platform <claude|codex>` command.
- Every script sets `sys.dont_write_bytecode` itself, so running one as a script writes no `__pycache__` into the plugin folder, even without `-B`. Importing a shipped helper still needs `-B`, or an importer that sets the flag first, because a module's own flag comes too late for its own bytecode.
- Python 3.9 works. Two calls that need 3.10 are replaced, and a new test parses every shipped script as 3.9 and runs the main commands under a real 3.9 interpreter.
- Repairs after the live re-test and the review sweeps:
  - `off` uses the same cut point as `doctor`: it backs up and removes the damaged tail, even if the retained session was already off. `ledger_repaired` reports the repair separately from `changed`; repeat `off` writes nothing.
  - An intact schema-1 header is accepted during `off` recovery. A write upgrades the retained history to schema 2 atomically, keeping the owner's spelling.
  - Torn CSV and invalid UTF-8 in the tail are backed up byte for byte as `<ledger>.corrupt-<time>` (`ledger_backup`); `off` leaves a loadable ledger when there is a valid prefix. A CSV error in any command names its line.
  - `prepare` refuses an Executor request with `needed` before reserving a run; this Advisor-only field must be a boolean.
  - A stalled Advisor gets at most one controller-selected retry at the original consultation floor. If no eligible retry can complete, disclose the blocker and leave the dependent plan or design unfinalized.
  - A model revert (going back to an id the track already left) is refused before any transition, not only on a plain `prepare`: a raised Advisor floor and a capability fallback are checked too. Every model id in a request is validated, and a case-variant of the user id adopts the ledger's own spelling.
  - `stray_ledger` is not reported for a ledger copy that is only a prefix of the primary checkout's ledger (a linked worktree that carries the committed copy). `sync` and `reconcile` follow the supplied checkout's branch and ledger; from a linked worktree they add `linked_worktree_note` saying to rerun with `--root` at the primary checkout only when their `reasons` include `session_not_on`, `no_ledger` or `nothing_to_commit`. A foreign absolute root in a ledger is compared as text and never resolved on this machine.
  - `abandon` names the right `--user` when the run belongs to another user, and the `relocate` hint is a runnable command. A run that was closed by `abandon` is not listed as unverified. `reconcile` replays incrementally, and `status` creates no lock file on Windows. A deeply nested request or ledger row is reported as one error line, not a traceback.
  - `--user auto` and `OPTIMAX_USER=auto` mean resolve in any letter case (`AUTO`, `Auto`); they are never a user id. The commands that Optimax prints for a Windows shell quote `$`, a backtick, `"`, `%`, a doubled backslash and a trailing backslash safely or fall back to a placeholder.
  - One timestamp grammar. The calculator (`ladder.py`) and the controller's ledger parse timestamps with the same code, identical on Python 3.9 to 3.15: a date, `T` or a space, `hh:mm` with optional `:ss` and a fraction of 1 to 9 digits after a dot or comma, then `Z` or an offset `+hh`, `+hhmm` or `+hh:mm`. It is narrower than Python 3.11's `fromisoformat` on purpose: a lowercase `t`, an underscore separator, an offset with seconds and offset minutes of 60 or more are refused on every version. Every timestamp the controller wrote before 0.7.6 still parses.
  - Codex guard trust is scoped to this install. A missing `config.toml` is `untrusted` (Codex has trusted nothing), `hooks_trust` reports each of the four hooks, and when the plugin's path names its marketplace (`.../plugins/cache/<marketplace>/optimax/...`) only entries of that marketplace count, so another install's entry cannot make this one look trusted. `on` on Codex prints `required_next_step`: run the guard self-test right after `on`.
  - A nonregular Codex config, such as a named pipe, reports `unknown` without blocking the controller.
  - Codex `prepare` reports `guard_trust: unverified` when an entry exists, without the approval notice.
  - Templates are complete. `status` and `on` also print one-line `--json '<request>'` versions of the three templates (`prepare_json_template`, `prepare_advisor_json_template`, `assess_json_template`), for a headless shell that allows one command per call with no heredoc and no `;`, plus `receipt_command` (the exact `receipt.py` command for the host) and `assess_instruction`. `prepare` returns `receipt_command` for its run.
  - If a finished helper has no recoverable receipt, the controller and Stop hook say to report requested-only attribution and `abandon` with the known helper ID instead of inventing assessment fields.
  - Unverified runs are flagged. `assess` with `verified` false adds `unverified_notice`, and `status` lists the session's such runs as `unverified_runs`, `unverified_runs_count` and `unverified_runs_hint`, so a helper whose receipt was skipped is no longer lost silently. A run closed by `abandon` is not listed.
  - On Codex, an `on --source auto:env` that the agent's shell cannot back is no longer offered. The hook prints a plain `on` command and says why, and puts `--user <id>` in the printed commands when the id came from the hook's environment. The controller's error for a refused `auto:env` says that a Codex hook can see variables the shell does not.
  - The no-id question says: do not run `gh api` or any other network call, and never offer the OS login name. Once an id is known the `status` command the hook prints leaves out `--user`, so the controller finds the ledger that already holds the session.
  - The controller's `--user` help explains that an unsynced ledger can prompt a choice even when a login is detected, and that a git timeout rules out GitLab candidates.
  - A user id whose part before the first dot is a Windows device name (`con`, `aux`, `nul`, `com1`, `lpt1` and the like) is refused by the controller, the guard and the hooks, because Windows would open the ledger file as a device. The controller accepts an id that is exactly a device word, such as `aux`: its ledger file `aux-model-perf.csv` is not a device. When an older ledger already uses a dotted device-name id, the guard skips that ledger, so its deny text never prints a command the controller would refuse.
  - The dispatch guard and the hooks now accept a user id that is exactly a Windows device word, such as `aux`, like the controller: `aux-model-perf.csv` is not a device, so an on session under that id is guarded and its pending runs block Stop.
- The user id resolver now accepts a bare Windows device word such as `aux` as a detected login, like the controller does.
  - A symlinked `model-perf` folder or ledger is reported as a symlink, not as a raw open error. On a system without `O_NOFOLLOW` (Windows) the controller checks for a symlink with an explicit `lstat` before it opens a file.
  - A ledger that holds the user id in another letter case says so and names the spelling to rerun with.
  - A model list that misses a family fails and names the missing family.
  - A model revert is judged family by family, for every family the request can write.
  - A standing default that belongs to another user gives the refusal in full: the user the default belongs to, the resolved user, and the two commands that fix it.
  - A byte order mark before the ledger header is reported as such. `doctor --repair` strips the mark and keeps every row, and `off` drops it, even when the session is already off (the original is saved and every row is kept).
  - If another program holds the ledger open, the controller retries the replace for about 1.4 seconds, then stops with a message that says so. The old ledger stays as it was.
  - If `git add` fails on the merge path, the working ledger is restored.
  - `reconcile` reports a move that it appends again under the merged epoch as `replaced`.
  - The restore command printed by `doctor` and damaged-header `off` is `git -C <root> restore --source=HEAD --worktree -- <ledger>`. It restores the committed copy, not the staged one, and works from any folder.
  - Reconcile preserves the exact bytes of a schema-2 base and serializes only the replayed suffix. A schema-1 base is upgraded on write.
  - Sync restores the original worktree bytes and only the ledger path's index entry on staging or commit failure, and refuses before staging index flags it cannot restore.
  - `sync --push` does not contact the remote or update refs if there is no ledger or the session is not on, including when the merge's stage-2 ledger says it is off.
  - A rejected local commit rolls back ledger changes; a rejected push reports the successful local commit and leaves it in place.
  - The commands the controller prints quote each path by the rule the hook uses, so a Windows path with `$` or a backtick gets a placeholder instead of a broken line.
  - On Codex, the printed `prepare` command shows the `_<label>` part as optional.
- The Codex receipt command that `on`, `prepare` and assess errors print is now `--task-name /root/ox_<12hex>`, with no label part, so it runs in a shell.
  - `assess` reports every bad field in one error, not only the first.
- `prepare` refuses a model revert that only a launch row had hidden. If a non-current family's id moved in a launch, flipping back to the old id is refused unless `allow_model_revert` is set.
- A receipt whose execution id only starts with `abandoned-` is no longer treated as an abandoned run. It is flagged as unverified, like any other.
- `abandon` checks the session id like the other commands, and its note for a run from another session is `abandoned_from_other_session`.
- The Codex receipt commands that `prepare` and `assess` print carry `--since` one day before the run's launch.
- A cross-session `assess` refusal looks up the receipt in the original parent session, not the session submitting the assessment.
- `off` on a ledger whose last row is damaged reads the session state from the valid rows only. An unterminated damaged last row is cut off the file before the `off` row is appended, so the `off` survives `doctor --repair`.
- `off` no longer fails on a ledger row with a huge sequence number.
- `doctor` no longer says `discards 0 rows` for a ledger whose only fault is a byte order mark. `off` reports such a ledger, and an empty one, as repaired with `ledger_damaged: false`.
- A damaged ledger recorded under a different letter case of the user id is no longer reported as 'nothing is wrong'.
- Damaged rows that span several lines are reported at the line they start on.
- A ledger whose first row is spelled `ALICE` and a later row `alice` no longer fails with "maximum recursion depth exceeded"; `doctor` reports the damaged row.
- An explicit snapshot date is part of the model ID: a changed date starts a fresh epoch, and a receipt for a different snapshot is recorded but excluded.
- `doctor --repair` and damaged-ledger `off` keep an assessment and its required transition together or drop both.
- An identical retry of an assessment recorded by 0.7.5 returns its original outcome without writing or reclassifying it.
- `doctor` reports a mismatched project binding and the relocation remedy; repair and damaged-ledger `off` do not rewrite that ledger.
- Damaged-ledger `off` still refuses to record a session held by another user unless this ledger already holds it or `--allow-second-user` is passed.
- Concurrent `on` and `off` with `--scope project` save the standing default in the same order as the session changes.
- An identical unverified `assess` retry repeats the user-facing notice without appending an event.
- Request files inside `model-perf/` are refused even when the path uses another spelling on a case-insensitive filesystem.
- A damaged ledger row is reported with its line number even when another row has a field over the CSV size limit.
- Sync returns `no_ledger` on protected branches when there is no ledger; the team sync guide distinguishes a linked worktree's committed copy from the primary session ledger.

- Valid large ledgers can be diagnosed and synced without the damaged-ledger rewrite size cap.
- Damaged-header recovery now explains how to proceed when repair has no valid rows to keep.
- Clearing a default refuses ledger targets, including aliases, while still clearing corrupt preferences.
- Scoped defaults protect both the exact checkout's ledger and the primary checkout's ledger before changes and publication.
- Retired sync cleanup preserves and reports ambiguous sibling files instead of deleting them by name.
- Status and off can inspect and disable recorded legacy session IDs, while new sessions still require dispatch-compatible IDs; `off` names another user's ledger holding the id before checking its form; `status` prints no prepare or receipt template for a legacy id, which `prepare` and the guard do not accept; `status` keeps `assess_template` and `assess_json_template` for a legacy id; an `assess` refusal for a legacy session prints a receipt command `receipt.py` accepts.
- An `assess` refusal for an off or unset session names the missing fields and the stdin and `--json` forms instead of pointing at `status` templates it does not print.
- Clarified the size limit and backup exceptions for damaged-ledger `off` recovery.
- Damaged-ledger `off` returns `source`, `activation`, `execution_contract` and `pending_runs_excluded_by_off` like a healthy `off` (`null` when no valid prefix can be replayed or when the rows it cuts away hold this session's rows).
- Windows one-line JSON templates use PowerShell stop-parsing (`--%`) and are for PowerShell only. The Windows dispatch denial and the controller docs say so and name a request file for any other shell, instead of pointing other shells at `prepare_json_template`.
- Damaged-ledger `off` guidance now separates repair from recording: it backs up and cuts the damaged tail, and records a new off event only when the retained state needs one, so a prefix that already has the session off repairs with `changed` false and no new row while `ledger_repaired` reports the repair.
- The controller's help text qualifies its ledger-compatibility claim for v7 ledgers.
- `--help` now qualifies the identical-replay claim for ledgers whose recorded roots are in the other system's path syntax, matching the cross-OS limit for 0.7.4 and 0.7.5 readers.
- `abandon` says the owner check could not finish when the scan of other ledgers is incomplete, instead of saying the run belongs to another project or is mistyped.
- Abandoning a run that was left in a subdirectory ledger names that stray ledger and the `--exact-root` rerun, instead of saying the run belongs to another project.
- `abandon` from a subdirectory whose owner scan could not finish now keeps that refusal and names the stray ledger and the `--exact-root` rerun.
- `doctor` repair commands for a ledger whose user id differs only in letter case use the ledger's own spelling, so each repair command runs as printed.
- `off` with a user id that differs from the ledger owner only in letter case no longer reports a healthy ledger as repaired on the first `off` or as damaged on the second. `ledger_damaged: false` means the result loads under the ledger owner's id.
- The printed `relocate` remedy on Windows uses the request-file form, so the doubled backslashes of a Windows root no longer make invalid JSON in Git Bash or PowerShell.
- Windows stdin templates carry a PowerShell-only caveat that names the Git Bash heredoc alternative, as the reference does.
- On Windows the controller opens the ledger and its damaged-ledger backup in binary mode, so the backup is the original byte for byte; it no longer loses bytes after a Ctrl-Z or turns lone line feeds into CRLF.

Receipt (`receipt.py`):

- Claude receipt lookup can take a session and run ID, using one exact initial prompt marker and reporting missing or ambiguous matches instead of guessing.
- `--run-id` receipt lookup now finds the run when the Claude projects directory is a symlink.
- `receipt.py claude --run-id` no longer stops after 4,096 project folders with exit 5; it searches every project folder, as `--agent-id` does.
- A helper continued with `SendMessage` after its report is now detected on Claude Code. A coordinator message that arrives after the transcript has finished counts as a new prompt segment, and so does a second handback of the report. A steering message during the run does not. Both give exit 3 (`resumed`), and the run cannot be scored.
- A nested Codex helper is found by its task name. When no child's `agent_path` equals `/root/<child>`, the last segment is matched among the children of `--parent-thread`. Exactly one match is accepted, more than one is ambiguous, and a not-found error lists each child's `agent_path`.
- Fixes issue #49: a helper run through the Pi coding agent and an OmniRoute gateway could silently run without the requested reasoning effort. New `pi-preflight` (exit 7, `effort_not_sendable`) reads Pi's `models.json` and refuses when Pi cannot send the requested effort: the model is not a reasoning model, `compat.supportsReasoningEffort` resolves to false (the model entry wins over its provider), the level's `thinkingLevelMap` value is `null`, or `xhigh` or `max` has no map string. It lists up to ten alternatives in the same provider and warns on a remapped level, an unset `supportsReasoningEffort` and an effort-suffixed id. It never prints `apiKey` or `headers` and never opens `auth.json`.
- New `pi`: a read-only report of what a saved Pi session asked an OmniRoute gateway for. Exit 0 returns a `gateway-attested-request` with `verified: false` and no `effective_*` keys. Exit 4 means the gateway requests for the model in the session's time window carried no effort or more than one (the effort-suffixed-alias case). The gateway log is streamed, never read whole. Pi's `keepalive` `responseModel` is never read.
- Repairs: a Codex rollout whose `source.subagent` is a string (a review run), a parent or path id that is a list, and a first record nested too deep to parse no longer crash the search for every other rollout; any unexpected failure is reported as `unrecognised_format` (exit 6) JSON, never a traceback. A transcript or meta file that the host is still writing (empty, a first record cut short, even inside a multi-byte character, or a meta file that is not yet whole JSON) is `incomplete` (exit 5), and so is a Pi session file in that state. A gateway log line whose `msg` is not text is refused as `unrecognised_format` with the file and line, not a `TypeError`. A model, effort or provider that is not text (a list or an object) in a transcript or Pi message is an unknown setting (exit 4, `mixed_or_unknown_settings`), not a crash or exit 6. `--session-id` and `--parent-thread` take the same ids the guard prints (letters, digits, `.`, `:`, `_`, `-`; dots alone are refused), and the `=` form for an id that starts with a dash.
- Codex receipt lookup accepts fractional-second cutoffs and rollout timestamps on Python 3.9 as well as newer Python versions.
- A Codex helper that inherited its parent's history is refused with a message that says why and what to do: launch it with fork_turns "none".
- `receipt.py codex --task-name /root/ox_<12hex>` finds that run's task whether or not it has a label, and reports ambiguous (exit 3) when two tasks share the 12 hex. A name with a label still matches exactly, and a bare name never matches a longer name.
- Codex rollouts containing inherited session history are refused even when parent and child settings match, rather than mistaken for a receipt or a resumed child.
- Codex receipts also refuse forked rollouts and copied history marked in record metadata before counting child evidence.
- Receipt guidance now explains that copied parent history prevents assessment and recommends fresh context where supported.
- Codex receipt discovery now accepts rollouts with a leading UTF-8 byte order mark.
- Receipt guidance now says a labelled task's full `agent_path` resolves a shared-12-hex ambiguity while the unlabelled task's full path does not, because a bare `/root/ox_<12hex>` still matches any labelled twin, so that receipt cannot be selected by `--task-name` alone.
- Native-mode guidance explains that the receipt finder's output is not itself the `validate_receipt` input: add `run_id`, `epoch`, `requested_model_id` and `requested_effort` from the original reservation and take only the finder's effective pair and execution ID, inventing none of them.
- Receipt guidance now states that an explicit Claude meta `finished: false` does not block the transcript-ending fallback: a final reply or completed report handback still completes the run, as it does when the field is absent or the meta file is missing.
- Receipt validation now matches the effective model and effort by meaning rather than exact spelling, so a receipt that reports the model prepare emitted (for example without a vendor prefix) validates; the requested model and effort must still match exactly.
- Receipt guidance now states the exit-code precedence for a resumed run with mixed or unknown settings: the settings error (exit 4) is reported first, and exit 3 (`resumed`) applies only when the segments share one consistent pair.
- Gateway guidance now scopes `pi-preflight` to Pi's `models.json` configuration for the dispatching Pi client and `receipt.py pi` to a Pi session attested against OmniRoute-format gateway evidence; other clients and gateways remain requested-only unless separately verified, and a non-7 preflight result is not a clearance for such a lane.
- Status template guidance now states that `status` prints its `prepare_template`, `assess_template` and `receipt_command` templates only while the session is on, that the on-session `receipt_command` still carries placeholders for the helper, run token and Codex launch cutoff, and that a lost per-run receipt command is recovered from the `assess` refusal built from the run's own session, run token and launch time rather than by turning the session back on.
- Status guidance now also states that an off or unset `status` still reports `pending_runs` (empty) even though it prints none of the templates, `receipt_command` or `assess_instruction`.

Hooks and activation:

- `hooks/hooks.json` declares four hooks: `SessionStart`, `PreToolUse`, the new `UserPromptSubmit` and the new `Stop`. Each has a `statusMessage` ("Optimax: loading activation context", "Optimax: checking helper dispatch", "Optimax: checking review prompt" and "Optimax: checking pending helper runs"). Whether Codex shows the names in `/hooks` is not verified.
- The `SessionStart` text quotes every path, names the session in its `status` command, and says that casual wording ("quick", "no setup") does not waive Optimax and only `off` does. On resume or compaction with a standing default on and an unset session, it directs the activation flow instead of doing nothing. It takes the user id from a project or user activation record when `OPTIMAX_USER` is absent. Its payload reader has a 3.5 second limit, and the guard's is 2.0 seconds.
- On Codex the hook looks in the payload `cwd` first. A payload that is only Codex-shaped (a null `transcript_path` or a `turn_id`) with an unusable `cwd` may still use `CLAUDE_PROJECT_DIR`. The host is told from the transcript path: a path under `$CODEX_HOME` is Codex and one under `$CLAUDE_CONFIG_DIR` is Claude, then the `.claude` or `.codex` folder in the path, then the Codex shape of the payload.
- The resume and compaction text says that words such as "no setup" or "skip the bookkeeping" never waive activation, and that only the user asking to turn Optimax off does. With a standing default on, the printed `on --source` command names the default's own user id, and says so plainly when the project's saved id differs. When a ledger already holds the session under another id, the printed status and on commands take no --user, and on takes no --source, so a standing default under another id no longer sends the session to an empty ledger or into a second-user refusal. On resume or compaction without a standing default, the check is status-only and may ask for the id. The text is bounded at 3,000 characters: over that, paths become placeholders, then the context-stack line is left out, then a short fixed text sends the model to the skill's `status` check. On Codex the text tells the model to run the guard self-test right after `on`, and, for a default that exists only in the hook's environment (`OPTIMAX_DEFAULT`), to run the printed `on` command exactly, without `--source`. A Windows path with `$`, a backtick, `"`, `%`, a doubled backslash or a trailing backslash gets a placeholder instead of a quoted path. On Windows the stdin read keeps its deadline (a helper thread does the blocking read), and files are opened in binary mode so line ends are not translated.
- The `SessionStart` hook states the resolved user id and where it came from (`Optimax user id: <id> (from the GitHub CLI login). Use it as --user; do not ask the user for an id.`), or the one-time question when none is found, and drops the `<user>` placeholder from the `status` and `on` commands when an id resolves. It runs at most one short `git config --global` call (0.5 second limit) and writes nothing. The dispatch guard uses the same resolution without ever starting a process or writing, to choose which ledger to read first.
- New `scripts/identity.py` (standard library only) finds the GitHub CLI, global git `github.user` and GitLab CLI logins from their local config files. It reads at most 64 KiB per file, never reads a token, and rejects anything it cannot parse as plain block YAML.
- The controller gives `git config --global` 5 seconds to find your user id; SessionStart still gives it 0.5 seconds. If git times out, Optimax can still use a GitHub CLI id, but asks you to set `OPTIMAX_USER` or pass `--user` rather than guessing from a GitLab CLI login or its ledger.
- On Codex, the short fixed text that replaces an over-long activation message keeps the Codex self-test line and the no `--source` note.
- On Codex, the hook texts that ask the model to reconfirm, suggest or repair the setup name the skill as `$optimax`, not `/optimax:optimax`.
- A preference file named `sync.json` is never treated as a retired consent file, even when `OPTIMAX_PREFS_PATH` names it, so `off --scope user` leaves it alone.
- When the standing default belongs to a different user id than the project's saved id and no ledger holds the session yet, the printed `status` and `on` commands name the default's id. Once a ledger holds the session, they take no `--user` and the text names that ledger's id.
- The hook and controller ignore `auto-model-perf.csv` in any casing when counting session holders and applying the scan cap.
- A legacy reserved ledger does not trigger a continuity question when a login is detected; a different real user's unsynced ledger still does.
- The startup hook and controller do not follow symbolic links to find session holders, whether the link is the ledger directory or the file itself.
- The hook searches candidate ledger bytes read-only for the session ID when it needs identity continuity, not for a status-only startup hint.
- On startup or clear with a ledger and no standing default, the hook prints a `status` command with no `--user` and does not resolve the id; if `status` needs an id, the controller prints a `status` retry, not an activation command.
- A scoped `on` or `off` refuses a standing preference target in `model-perf/`, including aliases, before changing the session, and checks again before saving the preference.
- Session ownership comes from session-control events, not from session IDs mentioned in imported history.
- A different detected login skips the identity continuity question only when team sync is verified and enabled; a working-tree setting or opt-out does not suppress the question.
- `activation.py user` prints the local identity resolution without starting Git.
- SessionStart names multiple ledgers holding the session and asks which to check instead of directing activation under an unrelated standing default.
- `activation.py user` never starts Git, so it reports no id where the hook and the controller would find one from `git config github.user`. The docs now say so.
- A project default can be saved for a checkout that sits under a directory named `model-perf`. Only a preference path inside the project's own `model-perf/` is refused, also through a symlink.
- A saved project default still applies when the same checkout is reached by a path that differs only in letter case on a case-insensitive filesystem. A copied or different checkout is still refused.
- Every project-path comparison now uses one rule (`same_path` in `activation.py`: file identity when both paths exist, else the platform's case rule), so a pin, the ledger binding, the git toplevel and team.json checks, the guard's project lookup and the instruction audit treat a path that differs only in letter case on a case-insensitive volume as the same project, and still treat `Proj` and `proj` on a case-sensitive volume as two.
- The text shown when a saved project default does not apply gives the `clear-default` command with its `python3 -I -B` interpreter prefix and script path, so it runs as written. The homepage upgrade note and the context-stack routing guide now show `retire` and `wire` with the `--yes` and `--tools` they need.
- The `SessionStart` hook no longer takes a user id from a session-ledger scan that was cut short (more than 256 ledgers, the 2.5 s budget ran out, or the ledgers could not be listed), and it no longer stops there: it skips that step and the next id step applies, as the controller already did. A partial holder list proves nothing.
- Command-output tests now account for Windows quoting and parse printed commands using host-aware argument rules.
- The startup stop hint now names the winning default's scope, so a user-scope off is not presented as stopping a project default.
- The stale project-default notice now includes the host skill invocation on both replacement commands.
- SessionStart reports an incomplete holder scan instead of choosing a fallback identity when a ledger exceeds the scan's byte limit, and that is now the only case where it stops at the unknown-holder text: a scan of competing roots cut short by the count, the deadline or the listing falls through to the normal status command. The controller also reports that limit.
- With competing roots, SessionStart uses the holders listed before a listing cut, so an active session found there still wins over a standing default.
- Activation guidance now lists the `OPTIMAX_DEFAULT=on` environment default alongside an explicit `on` and a saved `on --scope` default as a way a session turns on, and states that the hook only directs the explicit `on` flow and does not itself record an `on` event.
- The SessionStart status command names the session holder's spelling in `--user` when `OPTIMAX_USER` differs from it only in letter case, so the command is not refused for letter case.
- When the `model-perf/` listing cannot be finished (more than 4,096 entries, or the time budget runs out), automatic user resolution asks once instead of quietly adopting the detected login and starting a second ledger; a ledger listed before the cut still counts.

Other scripts:

- `identity.py` reads a GitHub or GitLab CLI config past unrelated YAML tags, anchors, flow collections and block scalars. Before, a real `glab` config with `!!null` token lines never yielded the GitLab id. Such values are skipped, and the file still fails closed when a key it consumes is unreadable.
- `native_dispatch.py` carries the reservation's own markers. A prepared Claude dispatch used to be denied by the guard because its prompt did not start with `optimax-run: <run_id>`; the prompt now does. A Codex spawn takes its `task_name` from the reservation's `task_name_marker`; a static `task_name` may only add a `_label`, and a Codex schema with no `task_name` argument is refused. The executor fence now says helpers can start helpers on both hosts.
- `ladder.py` uses the shared timestamp grammar (see Controller) and its docstring names v7 as the current default and v1 to v6 as the frozen registry, as the code has it. `ladder.py` and `work_breakdown.py` report a deeply nested request as one error line, and `work_breakdown.py` names every required field, including `other_inflight`.
- `instruction_audit.py` no longer backtracks on long lines (a 5.6 KB line took about 14 seconds). Each line is read up to 4,096 characters and a longer one is reported as a coverage gap. The helper patterns cover every family in the ladder (Haiku, Sonnet, Opus, Fable, Sol, Terra, Luna, Astra) and natural phrasings such as "Use Opus for all subagents." A missing home directory skips the global candidates and reports a gap instead of failing, and a directory named like a candidate is reported as not regular.
- `session_policy.py` sets `sys.dont_write_bytecode` before its sibling import.
- `native_dispatch.py` refuses a run id that the guard's grammar refuses: letters, digits, dot, underscore and dash, up to 64 characters.
- `instruction_audit.py` splits lines on `\n` only, as grep and editors do. A candidate that vanishes during the scan is reported as missing, and a file where a directory is expected is reported as `not_directory`.
- `instruction_audit.py` follows a symbolic link to `~/.claude` or `~/.codex` like the working directory, so the global `CLAUDE.md` and `AGENTS.md` are audited. A symbolic link to a candidate file is still refused.
- `instruction_audit.py`: `codex_max_bytes` is honoured for Codex candidates above the 64 KiB file cap, within the total budget. A size gap names `codex_max_bytes`.
- `instruction_audit.py` reports refused symbolic links and read failures in plain words: `symbolic link refused: <path>` and `Could not read candidate <path>: <reason>`.
- `ladder.py` uses all accepted fractional timestamp digits to select the newest five assessments; ledger transition replay keeps its historical microsecond ordering.
- `instruction_audit.py` checks the global `CLAUDE.md` in `CLAUDE_CONFIG_DIR` when set, without claiming the host loaded it.
- `work_breakdown.py` reads its stdin request as UTF-8, with or without a byte order mark, whatever the locale code page. Before, a UTF-8 request with non-ASCII text failed on Windows and a request with a byte order mark failed everywhere; bytes that are not UTF-8 still give the one-line error object.
- `instruction_audit.py` prints its JSON with ASCII escapes, so a stdout that is not UTF-8 (such as a Windows pipe in cp1252) no longer exits 1 when an audited file has non-Latin text.
- `work_breakdown.py` refuses a write path that contains a backslash. `src\app.py` and `src/app.py` used to count as two files and could both be ready; write paths use `/` only, so the request now raises `ValueError`.
- `work_breakdown.py` also refuses a write path that starts with a Windows drive prefix (`C:/x`, `C:x`, `c:`). It used to count `C:/proj/src/app.py` as a relative path, so it and `src/app.py` could both be ready; write paths are POSIX paths, so the request now raises `ValueError`. This holds even when `..` segments would fold the prefix away during normalization, as in `C:/../proj/src/app.py`.
- `instruction_audit.py` no longer lets a refused symbolic link hide the real file it points to: with `CLAUDE.md` linked to `AGENTS.md` (or `AGENTS.override.md` linked to `AGENTS.md` on Codex), the real `AGENTS.md` is now read and checked, and the link is still refused.
- `native_dispatch.py`, `ladder.py` and `performance.py` (request file and stdin), `receipt.py pi-preflight` (`models.json`, Claude run meta file) and `activation.py` (preference, team and consent files) read JSON with or without a UTF-8 byte order mark. Before, a request or `models.json` saved by Windows PowerShell 5.1 or Notepad failed with `Unexpected UTF-8 BOM`, and a hand-edited preference or team file with a BOM was ignored as corrupt.
- Receipt JSONL transcripts now accept a leading UTF-8 byte order mark without misclassifying the first record as truncated.
- `native_dispatch.py` matches a reservation's stored model id to the supported-model member that names the same model, ignoring case, a vendor prefix and surrounding whitespace, and emits that member, so a prefixed stored spelling no longer refuses a Codex dispatch.

Context stack (`stack.py` and its modules; 0.7.6 changes the behaviour listed here):

- Human and JSON previews redact MCP settings even when the JSON or TOML key is escaped; a diff that cannot be redacted safely is withheld.
- MCP argument redaction hides URL passwords and secret-looking query values inside pair options such as `--env NAME=...` and `--env=NAME=...`.
- `wire` saves a recoverable copy of the instruction files before running tool host commands. It restores them even when saving the command receipt fails, and reports recovery and receipt failures separately.
- Installer commands and their version probes run the absolute executable selected from `PATH`, so an earlier relative entry cannot shadow it.
- With `--home`, whitespace-padded `CODEX_HOME` and `CLAUDE_CONFIG_DIR` values are checked after normalization; an outside directory is ignored.
- `wire` leaves a Claude plugin enabled if its replacement registration was not confirmed on disk, while still applying independent host edits.
- A failed `project_files` change withdraws the newly approved repository root without revoking any earlier root grants.
- `repair` reports an unreadable project `.gitignore` by path and withdraws the new project grant even when the read failed after installation.
- LeanCTX alias folding leaves unrelated launchers alone, even when one of their arguments is named `lean-ctx`.
- Retirement leaves hooks and MCP registrations that merely mention a Context Mode script alone.
- `verify` uses parsed Codex MCP registrations for registration and duplicate checks. A disabled entry fails the registration check; unreadable TOML is reported as unknown.
- An invalid root for `--opt-in project_files` is an error even when none of the selected tools is installed.
- The LeanCTX language opt-in recognizes escaped TOML keys, preserves existing languages with commas or non-ASCII characters, and validates the edit before writing.
- `wire --dry-run` and `repair --dry-run` fail when a granted LeanCTX config repair is blocked, just as apply does.
- Human previews show the full redacted diff before asking for approval.
- Plan and wiring previews show a non-UTF-8 line in a managed `.env` or `.gitignore` block as its visible escape instead of a character that cannot be written as UTF-8, so the diff can be read and copied as text.
- `verify` checks for overlapping tool names across every selected MCP server that answered, including Graphify.
- The agentmemory `.env` edit updates a BOM-prefixed managed block in place and preserves the BOM and CRLF line endings.
- The context-stack re-trust instructions list all four Codex plugin hooks, including the `UserPromptSubmit` review prompt check.
- `install`, `update`, `wire`, `repair` and `retire` require an explicit `--tools` list even with stored consent, except when only withdrawing opt-ins.
- A tool that the context stack starts only to ask something (`lean-ctx telemetry status`, `--version` checks, the `git ls-remote` tag lookup, the systemd session probe) now runs in a scratch home folder with its own config, data, state and cache folders. `plan`, `status` and `verify` no longer let it write telemetry or identity files into your real home.

- On a Python without `tomllib` (3.9 and 3.10), the commands that need TOML (writing Codex `config.toml`, reading or editing lean-ctx's `config.toml`, retiring Context Mode from Codex) refuse before any consent, manifest, tool command, `hooks.json` or consent change. One message names the reason and the Python in use and shows how to re-run under `python3.13`, `python3.12` or `python3.11` found on `PATH` (same arguments, with `-I`); the `--json` body carries `requires` and either the `rerun` command or the Windows argv fallback. Claude-only paths keep working.
- `project_files` is recorded for one git repository root and never reaches another directory; the home directory and a directory without `.git` are an error, not a note, when `--opt-in project_files` is given or was granted earlier, and a fresh opt-in there is not kept. `.gitignore` is written only when that opt-in covers the repository root. A stored opt-in from an older release applies nowhere until it is given again with `--project`. New `--opt-out <name>` on `wire` and `repair` only updates `consent.json`; it does not run wiring or undo previous configuration changes, and `--dry-run` previews the withdrawal without recording it. An empty `--tools` is a usage error, and `CODEX_HOME` and `CLAUDE_CONFIG_DIR` are honoured (a value outside `--home` is ignored). `CI` and `OPTIMAX_STACK_SKIP_HOST` also cover the agentmemory `.env`, project files and the consent that `retire` would revoke.
- A bare tool name resolves through absolute `PATH` entries only, never the working directory or a relative entry, and the same resolver is used everywhere (the Python lookups and `OPTIMAX_STACK_HOME` too). Child processes get the controller's environment as their complete environment. Atomic writes follow symlinks and keep the bytes of a file that is not UTF-8, and `CLAUDE.md` and `AGENTS.md` restore byte for byte. A child that leaves a detached descendant holding its pipes no longer hangs the handshake. Old backups and corrupt-consent copies are pruned, also after snapshots and host-file backups. systemd `PATH` entries are quoted and escaped.
- Context Mode is matched by its canonical `context-mode` key or by its program, never by any argument's basename. A `config.toml` that cannot be read is WARN (unknown) in `verify`, never PASS, and an unknown Context Mode state never shrinks lean-ctx's `disabled_tools`; `plan` and `wire` name the overlap tools kept hidden while the state is unknown. In that case `verify` warns, naming the unreadable config, instead of failing LeanCTX's own execute and search tools; the retained tools (shell, memory, graph, sessions) still fail. lean-ctx config errors say whether the file could not be read or is invalid, and an opt-in is not recorded when its write failed. The human output prints the error and returns, with no traceback. Lone surrogates are re-escaped, non-finite numbers block a rewrite, and a TOML datetime is refused. Removing a TOML table keeps the comments above the next one, and the lean-ctx edit replaces only the value. `disable_cm_plugin` needs the lean-ctx entry, an alias is never folded into a drifting canonical entry, and the `verify` trust note names all four Codex hooks.
- The context-stack `leanctx-hidden-tools` warning now names the unreadable host config (for example a malformed `~/.claude.json`) and advises Python 3.11+ only when a TOML config cannot be read for lack of `tomllib`.
- `plan` and `wire` name the LeanCTX overlap tools kept hidden while the Context Mode state is unknown, including tools an earlier wire already hid.
- Wrongly shaped consent or manifest content (a nested value, a non-object entry) reads as "not granted" or invalid and no longer raises.
- `stack` output no longer shows an MCP server's env values, header values or secret-looking command-line options. Each value shows as `<redacted>` and its name stays. Diffs show only the changed lines, with the same masking. A Codex `config.toml` diff that names MCP servers is withheld when the editor cannot redact it, and on Python 3.9 and 3.10, which have no `tomllib`.
- Drift messages hide MCP header values and secret-looking command-line options too.
- URL passwords and secret-looking query values in a server `url`, and in server arguments, are hidden in plans, drift text and diffs. The secret names now also include cookie, bearer, jwt and signature, and the whole words `pat`, `sig`, `pass`, `pwd`, `passphrase` and `creds`.
- `status`, `verify` and `doctor` show the manifest warnings, such as an `OPTIMAX_<TOOL>_COMMAND` override that Optimax does not use, in human and JSON output.
- `status` and `verify` can show `command is unavailable` as a warning for a tool that is not required and is not installed.
- The Codex hooks-trust check reports all four Optimax hooks, including `UserPromptSubmit`.
- An opt-in that a command records is withdrawn again when the change it gates did not happen, on every failure path. `verify` and `doctor` tolerate a manifest with an odd shape instead of failing.
- `--tools` checks every name, and `all` mixed with other names is refused. A bad `OPTIMAX_STACK_HANDSHAKE_TIMEOUT` is a usage error that says what a valid value is.
- `retire` keeps its consent when the write fails. `install` and `retire` carry a legacy manifest over.
- Override paths such as `CODEX_HOME=~/.codex` are expanded and resolved before the check that keeps writes inside `--home`.
- MCP handshakes run with a scratch home folder, so a tool cannot write into your real home before you consent. Every Python child that the context stack starts runs with `-B`, so it writes no bytecode.
- When no Python 3.11 or newer is on PATH, the message says to install one first, then re-run the command.
- The Python re-run line is quoted for `cmd.exe` on Windows when it can be safely pasted. Otherwise it shows an argv array for a launcher without a shell (`rerun_argv` with `--json`, and `rerun` is `null`).
- The install guide now states the Windows TOML re-run case where the arguments cannot be safely pasted into `cmd.exe`: the command is the `rerun_argv` array with `--json`, with `rerun` null.
- Quoted TOML keys and table names are matched in place. A table header or key look-alike inside a multi-line TOML string or array is not read as a header or a key.
- The note about an unreadable config stays beside the user and project findings instead of replacing them.
- In CI, or with `OPTIMAX_STACK_SKIP_HOST` set, the output says the lean-ctx config was not changed and to re-run outside CI.
- An unreadable Claude or Codex JSON file makes the Context Mode state unknown, not absent. A corrupt `receipts.json` is backed up and reported. A `projects` list that is not a list, and a null hook entry, are tolerated.
- An `OPTIMAX_<TOOL>_COMMAND` override wins over a recorded command. An existing state folder keeps its mode, and a non-string environment value falls back to the built-in one.
- Repeated sub-tables under different array elements are not duplicates, and TOML `\U` and `\u` escapes in quoted keys are read.
- Two managed `.env` blocks collapse to one, CRLF line endings are kept in `.env` and `.gitignore`, and a `.env` with a byte order mark keeps its first key.
- A symlinked `.env.bak` is replaced, not followed.
- Corrupt consent copies get unique names, and malformed consent entries are copied before they are dropped. Consent updates are locked, so two runs cannot lose each other's change.
- systemd restarts a changed or unhealthy service, not only one that was reloaded.
- A Context Mode hook matches only its exact script. A lean-ctx or Context Mode plugin is not disabled while its MCP entry drifts, and an alias fold touches only entries that really launch the tool.
- A wrapper entry whose path has spaces is written correctly.
- `plan`, `wire` and the drift output also hide secrets passed as `--header` or `-H`, as `-e` or `--env` values, and as secret-looking URL query values in MCP server arguments.
- Retired Context Mode and RTK entries carried over from an old manifest are redacted in `wire --dry-run --json`, `plan --json` and the manifest diff.
- When only a hidden value of a managed MCP entry differs, `wire --adopt` and the drift report say which key changed: `(value changed)` in the diff and `hidden values differ: env KEY` in the drift text. The value itself is never printed. An inline `env` or `headers` object in the host file still lists each changed hidden key by name, and a change to only the host of a server `url` no longer says `hidden values differ`.
- A refused or failing project `.gitignore` change now fails `wire --opt-in project_files` and withdraws the opt-in.
- `wire --dry-run` and `repair --dry-run` now list the drift and exit 1 when the real run would, so a dry run no longer says `ok` for a run that would fail.
- When two planned writes hit one host file, the plan shows them as one merged item.
- `retire` says `nothing to retire` when there is nothing to unwire.
- Starting the agentmemory server no longer leaves a ResourceWarning.
- Only the `lean-ctx` and `lean-ctx-standalone` binaries, and the `lean-ctx` and `lean-ctx-bin` npm packages with or without a version, are folded into the shared lean-ctx entry. A lean-ctx-named server that launches a different package is not.
- The Codex config scan handles a multi-line TOML string that ends with extra quotes, and an unterminated one-line string.
- A `receipts.json` with an entry that is not an object, or with a `projections` value that is not an object, is backed up as `receipts.json.corrupt-<time>` instead of crashing the planner. At most 5 `receipts.json.corrupt-*` copies are kept.
- A null `PreToolUse` list in Claude or Codex hooks is treated as empty, and Codex hooks that are not an object are refused.
- The verify warning for an empty `ctx_execute` language list reads plainly.
- `http_headers` tables in Claude MCP entries are hidden in diffs, like `env` and `headers`.
- `install` and `update` stop before running an installer if a required file cannot be backed up, and name the affected file.
- MCP previews hide secret query values even when the parameter name is percent-encoded, while keeping the original name visible.
- The agentmemory `.env` preview masks a secret on a BOM-prefixed first line even when the original file has no final newline.
- `verify` and `doctor` mask credentials in agentmemory health messages, probe errors and log excerpts.
- `repair` shows the installer commands for missing tools before approval and distinguishes stored consent from new grants.
- A wiring failure before agentmemory service startup withdraws a newly approved `service` opt-in without revoking an earlier grant.
- Agentmemory service setup backs up the existing launchd plist or systemd unit and restores it if the replacement fails.
- Wiring previews show redacted diffs for new and changed launchd plists and systemd units before approval.
- With `--home`, `XDG_CONFIG_HOME` is trimmed and resolved before checking it, and LeanCTX uses the checked directory.
- `wire` names the LeanCTX Claude plugins it will disable and does so only after confirming the selected shared replacement on disk. Only `retire` disables the Context Mode plugin.
- `verify` fails when a selected Codex MCP entry launches the wrong command or arguments, while accepting equivalent executable paths and agentmemory's native registration.
- `retire` leaves compound RTK hook commands intact and points them out for manual review.
- `retire` recognizes Context Mode hooks with quoted Windows paths, including paths with parentheses.
- Windows consent updates retry lock contention briefly and report lock failures without changing consent.
- `verify --tools` warns about unavailable unselected binaries instead of failing on them.
- LeanCTX keeps its overlap settings while Context Mode is still registered at project scope.
- A URL password that contains an unencoded `@` is hidden in full, and a change to it after that `@` is named `url` in a drift report.
- A host file whose backup cannot be written (for example an over-long file name, or a state folder that cannot be created) is reported as an error for that file and left unchanged, and the other files and their receipts are still recorded.
- A stray managed-block begin line with no end line in the agentmemory `.env` is kept as plain text, so the next run no longer deletes your own keys between it and the new block.
- `verify` points `CLAUDE_CONFIG_DIR` into its scratch folder too, so a tool it starts only to list its tools can no longer reach your real Claude config folder.
- On Windows the agentmemory start check no longer signals the process it looks for (`os.kill(pid, 0)` ends it there); it asks the system whether the process is still running.
- When a service file is already current but the manager rejects the reload, the install now tries to put the registration back instead of leaving the agent unloaded.
- A project root, home folder or state folder that is spelled in a different letter case on a case-insensitive disk (macOS, Windows) is now the same one: a repository that was granted `project_files` stays granted, is not listed twice and can be withdrawn, and a state override inside `--home` is kept.
- On Windows the agentmemory start check reads the access-denied error from a `kernel32` loaded with `use_last_error`, so a running process owned by another account is reported as running.
- The context-stack CLI and guides now identify macOS and Linux as the supported installer platforms and point Windows users to vendor installation followed by `doctor` and `wire`.
- Context-stack tests no longer require POSIX permission bits on Windows, while retaining exact checks on POSIX.
- Host wiring refuses links outside the host root and preserves original bytes in backups and rollback, including a UTF-8 byte order mark.
- `wire` now fails with a diagnostic when an explicitly named tool is not installed; `--tools all` continues to skip missing tools.
- LeanCTX repair removes retired overlap names only when recorded as added by Optimax; user names and names from older wiring without a receipt remain disabled for manual review.
- On Windows, host wiring accepts a `CODEX_HOME` on a different drive from the home directory while still refusing targets outside their host roots.
- Agentmemory environment writes refuse a target that resolves outside the home directory, and `wire` reports the refusal as an error.
- Context-stack writes and backups, activation preferences and the Windows ledger lock now stay within their authorized home, project or explicitly configured directory.
- Codex registration and duplicate checks accept a UTF-8 byte order mark, which is preserved when TOML wiring is updated.
- Concurrent manifest updates on Windows are locked through the hash check and replacement, so a stale writer reports a conflict instead of losing an update.
- LeanCTX config repair completes when its MCP handshake fails, preserving known disabled-tool ownership without claiming unknown additions.
- `verify` and `doctor` withhold unstructured agentmemory server-log text to prevent credential disclosure, retaining a safe address-in-use diagnostic.
- Context-stack guidance now explains that editing an installed plugin file, like upgrading, requires Codex hook review and a new session.
- LeanCTX config repair backs up the original config before running its command, and stops if the backup fails.
- MCP drift guidance now names the `--adopt` CLI option for overwriting an entry.
- Migration guidance now explains that only receipted overlap names are removed and unreceipted names need manual review.
- Existing agentmemory `.gitignore` blocks and LeanCTX instruction markers are recognized with a UTF-8 byte order mark, which is retained when rewriting.
- The `telemetry_off` opt-in now runs the off command when telemetry status is unknown, and reports failures without retaining a new failed opt-in.
- `install`/`update` no longer withdraw a fresh `telemetry_off` opt-in when LeanCTX telemetry is already off: the already-off state counts as done, so a leanctx-only update keeps it.
- Repair guidance now explains that approval records wire consent and, for missing tools, install consent before re-converging.
- LeanCTX verification probes an isolated copy of its configuration and reports the tools actually exposed instead of assuming configured disables were enforced.
- Systemd service previews redact stop commands and withhold continued commands that cannot be safely redacted.
- Agentmemory project ignore repair refuses ambiguous managed markers and preserves the existing file.
- LeanCTX config repair refuses paths outside the authorized home or XDG config directory before backing up or invoking LeanCTX.
- LeanCTX config repair restores the original file or its absence if the update cannot be validated, and reports any rollback failure.
- Wiring does not keep a new LeanCTX execute-languages opt-in when LeanCTX is not installed or not selected.
- `install`/`update` no longer withdraw a fresh `leanctx_execute_languages` opt-in when lean-ctx is wired and both languages are already allowed, so the post-install re-wire keeps it as `wire` does.
- Retirement treats a whitespace-only Codex config as empty, so it can remove retired hooks on Python 3.9 and 3.10 without editing the TOML.
- Agentmemory registrations with a missing absolute `npx` path are no longer accepted as native registrations.
- Claude MCP adoption replaces conflicting HTTP transport fields with the intended stdio registration, and verification flags unconverted entries.
- Codex MCP adoption removes a conflicting `url` when switching the entry to stdio.
- An agentmemory `.gitignore` block with only an opening marker still reports the missing end marker.
- Installation instructions now preview wiring after installation with the intended opt-ins before approval.
- A new repository root given with `--opt-in project_files` is listed in `consent_needed` and `consent_recorded` as `opt-in: project_files (<root>)` even when an older grant or a grant for another root exists, and a failed new-root grant made on top of such a grant is withdrawn.
- `wire` no longer keeps a fresh `telemetry_off` or `service` opt-in when lean-ctx or agentmemory is not wired in that command (not selected, or named but not installed); the gated change is reported as not kept instead of recorded as granted.
- Wiring does not keep new `repair_tool_config` or `disable_cm_plugin` opt-ins when LeanCTX is not wired (not installed or not selected).
- A drifting lean-ctx MCP entry no longer keeps a fresh `disable_cm_plugin` opt-in when the plugin is left enabled.
- A `wire` or rewire that does not select Claude no longer keeps a fresh `disable_cm_plugin` opt-in.
- Wiring no longer withdraws both host gate opt-ins when only one gate's file fails: a gate whose change actually applied is kept, and only the failing gate is withdrawn.
- `project_files` given to a wire that plans no project change (neither the agentmemory `.gitignore` block nor a Graphify index, including a blocked index plan) is withdrawn again instead of keeping the root grant.
- A fresh `project_files` opt-in is withdrawn when the `.gitignore` plan is refused and the Graphify index then fails or never runs; it is kept only when a gated project change demonstrably happened in that command (a successful index, a written or already-correct `.gitignore` block, or a reported CI skip of planned work).
- On `install`/`update`, a fresh `project_files` opt-in is kept when the post-install re-wire writes the `.gitignore` block, finds it already correct, or builds the Graphify index; it is withdrawn only when none of that gated project work happened.
- `install`/`update` no longer withdraw a fresh `project_files` opt-in when the `.gitignore` plan was refused but the Graphify index ran in the post-install rewire; the planning failure is now reported without withdrawing the fresh root grant.
- `install` and `update` no longer keep a fresh `--opt-in` when no gated change ran (a skipped tool, a failed install, or no re-wire after installing), and a failed gated step in that re-wire withdraws its opt-in too.
- `install`/`update` re-wires now judge a fresh opt-in by work that actually completed: a blocked lean-ctx rules block no longer keeps `repair_tool_config`, and a successful Graphify index keeps `project_files`.
- `wire` now also withdraws a fresh `repair_tool_config` when a blocked rules block was its only repair work.
- `update`/`install` now keep a fresh `repair_tool_config` opt-in when the lean-ctx config already matches what repair would set and no rules-block write is planned, instead of withdrawing it as if no gated work had run; a blocked config or rules-block plan, or an unverified lean-ctx handshake, still withdraws it.
- Unified diffs mask URL passwords and secret query values on every changed line, so a compact one-line JSON host file no longer prints credentials in `plan`, `doctor` or `wire` diffs.
- `install` and `update` no longer keep a fresh `--opt-in` when taking the pre-install snapshot, restoring instruction files, or re-wiring fails after consent was recorded; the fresh opt-in is withdrawn instead of staying granted although no gated change ran.
- Approval diffs for compact one-line host files no longer hide every change after a secret URL query value; only a double quote ends a hidden query value, so the diff still masks the secret and shows the later change.
- Unified diffs now mask URL passwords and secret values even on a changed line whose own text starts with `--` or `++` (which looks like a file header), so no credential is shown in `plan`, `doctor` or `wire` diffs for such a line.
- `.env` plan and wire diffs no longer show an unchanged first or last line as changed when the file has a UTF-8 BOM or no final newline, so a URL password under a name that does not look secret is neither shown as a false change nor exposed.
- `retire` records `disable_cm_plugin` only when it disables an enabled Context Mode plugin; a retire with nothing to retire leaves the opt-in unrecorded.
- The receipt of the lean-ctx disabled tools that Optimax owns lives under the stack home (`$OPTIMAX_STACK_HOME`, default `~/.optimax/stack/`) instead of beside lean-ctx's `config.toml`, so clearing that folder resets what Optimax owns. A receipt that an older version wrote beside the config is still read.
- On Windows, when no `python3.x` name is on PATH, the TOML re-run command probes the `py` launcher (`py -3.13`, `py -3.12`, `py -3.11`), so it names an interpreter that a python.org install has.
- On Windows, if neither a `python3.x` name nor `py` is found, the TOML re-run command falls back to a bare `python3.11`; the install guide and context-stack pages now say so instead of implying the `py` launcher is always used.
- The human `plan` output prints wire errors, such as a refused `project_files` root, as `ERROR:` lines, as `--json` does, instead of leaving them out.
- The agentmemory launchd service steps find `launchctl` through absolute `PATH` entries only, use that absolute path in every step, and block the plan with a clear message when it cannot be found.
- On Windows the agentmemory service resolves the npm `.cmd` or `.ps1` shim to its JavaScript entry under `node_modules` and starts that with node, blocking the plan when the entry cannot be found, instead of launching the batch shim.

Release and packaging:

- `build_release.py` runs as `python3 -I -B build_release.py` (it failed with `ModuleNotFoundError` before) and writes no bytecode into the source tree. The test bootstrap sets the no-bytecode flags before any skill script loads, and a plain unittest run leaves no `__pycache__` under `skills/`.
- The packaging tests fail unless both manifests, the newest `CHANGELOG.md` heading, the `_VERSION` constant in `dispatch_guard.py`, the `VERSION` constant in `stack.py` and the `CLIENT_INFO` version in `stack_probe.py` all carry one version. `site/content/docs/releasing.md` step 2 names each of them.
- The packaging tests check that a plain release build leaves no bytecode without relying on interpreter flags or bytecode environment settings.
- `on` and `off` now refuse, naming `--allow-second-user`, when the second-user check cannot finish (more than 256 ledgers in `model-perf/`, or the 2.5 s scan budget ran out) and the session is not already in your ledger; before, an unfinished scan read as "no other holder". `--user auto` skips the session-ledger step and says so in `user_note` when that scan is incomplete.
- Archive version checks follow the source manifests, so the documented release bump does not require editing a version literal in the packaging tests.
- Receipt and command tests accommodate Windows filenames and long temporary paths while retaining session argument coverage.
- Activation tests skip symbolic-link scenarios when links are unavailable while retaining independent write-failure coverage.
- Stack and portability tests guard symbolic-link scenarios on hosts without link privileges.

- Command tests accept safe root placeholders on long Windows paths.
- Controller command tests execute the printed commands and detect corrupted arguments.
- Work breakdown rejects drive-prefixed write paths even when normalization exposes the prefix.
- Release builds bound source member reads before rejecting oversized inputs.
- `relocate` accepts an equivalent old path spelling on Windows and saves the ledger's original spelling so it can reload.
- `doctor` and ledger recovery parse wide CSV fields without changing the calling process's CSV limit.
- Ledger errors after a wide CSV field name the damaged row, its line, and the reason.
- Standing defaults saved under the old `Auto` identity require fresh consent with an explicit user id.
- SessionStart checks competing project roots for an existing session before suggesting activation from a standing default.
- SessionStart bounds ledger directory enumeration, including entries that are not ledgers, and warns when a holder scan is incomplete.

Docs.

- `INSTALL.md` drops the 0.2.0, 0.4.0 and Claude Code 2.1.283 notes. It gives the Python floor (3.9, and 3.11 only for context-stack TOML edits), the Claude and Codex upgrade commands, the Codex trust steps for four hooks, the guard self-test, `OPTIMAX_USER` and the `claude -p` permission rule.
- The skill and its references describe the marker rule, the escapes as the code has them, the stdin form, `abandon`, the `Stop` hook, the Advisor stall policy and the Codex tool names. The README and the site match.
- The references, the README, `INSTALL.md` and the website describe the repairs above. `off` on a damaged ledger depends on the header. If it is intact, `off` can save the original and cut the file before the first row that does not validate, subject to the size and append-only exceptions above. If it is mangled, run `doctor` first. If it reports a valid committed copy, use its printed `restore_command` (`git -C <root> restore --source=HEAD --worktree -- <ledger>`), which leaves the index unchanged. Without a valid committed copy, run `doctor --repair` only if the report says repair is available. Run `off` again after recovery. A bare `git restore` reads from the index, not `HEAD`. The new output keys are documented: `linked_worktree_note`, `ledger_backup`, `hooks_trust`, `receipt_command`, `assess_instruction`, the three `*_json_template` commands, `unverified_runs` with its count and hint, `unverified_notice` and `required_next_step`. So are the `stray_ledger` prefix rule, the scoped Codex trust and the missing-config rule, the `=` forms for ids that start with a dash, the one timestamp grammar and the `claude -p` guidance (one command per call, no heredoc, no `;`, the one-line `--json` templates). `INSTALL.md` and `platforms.md` now say the headless permission rule was run live in December 2026 and what it does not cover, and that `claude plugin validate` accepts the `Stop` entry. The SKILL says: do not grep the plugin docs or your own transcript; an `on` session is the explicit skill instruction that Codex's `multi_agent_mode` requires; ask for an id with the host's own question interface; run `sync` only when the project has it enabled and at its documented cadence, never right after `on`; tell the user when `assess` returns `session_disabled_or_changed`. One marker per brief now means one distinct marker. The context-stack pages describe the TOML refusal and its `rerun` command, `--opt-out` and the per-repository `project_files`. The testing page lists every test file with its count.
- `platforms.md` has a new Gateways (Pi, OmniRoute) section: select the effort with `--thinking` on an exact model id, not an effort-suffixed alias; run the preflight before dispatch; a gateway lane is report-only and never learning-eligible; the three receipt levels; Pi's `responseModel` reads `keepalive` behind OmniRoute streaming. `SKILL.md` names the preflight before a Pi or gateway dispatch. The help pages `limits` and `troubleshooting` have an entry each.

- The team-sync setup recipe commits only `.optimax/team.json` and keeps any existing `suggest` setting and unrelated staged changes.
- The sync guides explain that a rejected push leaves a successful local ledger commit in place; local staging and commit failures roll back only changes to the ledger and its index entry.
- The Codex startup fallback points to `activation.py` inside the installed skill.
- Troubleshooting distinguishes the ledger's `session_state` from the standing default in `activation.default`.
- The public enforcement summary includes the review checks and clarifies that `OPTIMAX_AUTOACTIVATE=0` does not disable them.
- The testing guide distinguishes the bundled 0.7.5 replay fixture from the local 0.7.4 tag check and explains the Python requirement.
- The testing page now qualifies its cross-version row: only pre-v7-adoption ledgers replay under the frozen 0.7.5 controller, and a v7-adopted ledger is refused by controllers before 0.7.6.
- The Pages guides include changes to `.claude-plugin/plugin.json` as a build trigger.
- The upgrade walkthrough for 0.5 and 0.6 users points to 0.7.6, not the release that first retired the old stack tools.
- Pi troubleshooting separates preflight configuration from gateway evidence and explains when an effort mapping is required.
- The hook inventories include the `UserPromptSubmit` review prompt check and explain the Codex startup review for untrusted hooks.
- The startup documentation explains when the hook searches ledger bytes for a session ID, without replaying or writing the ledger.
- The identity guides explain why a detected login may still require a choice about unsynced history.
- The ledger recovery guides use `git -C <root> restore --source=HEAD --worktree -- <ledger>` for a validated committed copy and explain what to do when no valid row can be kept.
- The sync guides distinguish a linked worktree from a plain subdirectory and explain when sync does not contact the remote.
- `INSTALL.md` explains that `--opt-out` records a consent withdrawal without wiring anything or undoing earlier changes.
- The Codex self-test guidance checks switches, session, root and event delivery before diagnosing trust, and explains `prepare`'s `unverified` result.
- The Stop guidance points to the one-line `assess --json` template rather than a heredoc.
- Troubleshooting explains how to abandon a finished run without a recoverable receipt and why abandoning a run does not cancel a helper.
- The follow-up guidance tells the lead to check host completion before messaging a helper.
- The denial guidance explains when to reuse a reservation and that a follow-up denial calls for a new prepared dispatch, not `off`.
- The Codex dispatch guides explain which spawn settings are compared and how to correct them with the same token.
- The assessment troubleshooting guide points to the launching session for receipt lookups after a cross-session refusal.
- The public identity guides give both git timeouts and explain why a timeout rules out GitLab candidates and how to supply the ID.
- The main skill explains that a started Codex self-test helper does not establish a trust problem and lists what to check first.
- The platform reference distinguishes an inconclusive Codex self-test from a trust failure and scopes a denial to the tested call.
- The controller guide shows Codex `task_name_marker` in `task_name` and distinguishes it from Claude Code's `brief_marker`.
- The README and install guide now check the Codex guard switches, session, project root and hook delivery before diagnosing trust.
- The context-stack opt-in tables and the Claude wiring preview disclose that `remove_conflicting_hooks` also removes the obsolete Context Mode cache-heal hook.
- The installed Context Stack skill and reference link to the published Codex hook-trust steps.
- The README and changelog tell readers to use `doctor`'s printed restore command for a valid `HEAD` copy, without changing the index.
- The install and troubleshooting guides explain when an explicit `--user` overrides `OPTIMAX_USER` and distinguish the resolver's `source` from the controller's `user_source`.
- Cloud Help distinguishes the Codex hook's environment default from the controller's recorded `explicit` source and says to run the printed command as-is.
- Troubleshooting gives a LeanCTX-only wiring command after plan review and approval instead of suggesting bare `repair`.
- Changes to `README.md` and `INSTALL.md` now trigger the Pages checks on pull requests and pushes to `main`.
- The site build rejects relative links from external doc sources to missing headings in repository Markdown.
- Team sync guides and troubleshooting show how `reasons` distinguishes a missing ledger from an existing ledger with nothing to commit.
- The local site preview server (`npm run preview`) now answers a malformed percent escape, a NUL byte, a path outside `dist`, a directory and an unparseable request target with the 404 page instead of crashing, and keeps serving.
- Clarified review-marker and stack-line checks, their ledger and manifest boundaries, and the Codex child-task limitation across the guides.
- Docs and Help pages saved with a UTF-8 byte-order mark now build normally.
- The install guide explains the Windows vendor-install workaround, and the homepage upgrade command includes the opt-ins needed to restore LeanCTX tools.
- Verify distinguishes receipted LeanCTX disabled tools from names needing manual review, and the parallel execution reference explains the review prompt's missing-manifest exception.
- Docs: the context-stack page no longer promises LeanCTX's execute, search and fetch tools stay available once Context Mode is unregistered; only overlap names recorded in Optimax's ownership receipt are removed by `wire` or `repair` under `repair_tool_config`, and names without a receipt stay hidden.
- The team-sync guide distinguishes byte-preserving schema-2 reconciliation from the schema-1 upgrade on write.
- Help clarifies where linked-worktree learning is synced and distinguishes the Codex sync smoke test from untested team-gate and Windows coverage.
- Test fixtures for long graph and project paths now accommodate long temporary-directory paths.
- Damaged-header recovery guidance now directs readers to a valid committed copy or a backup instead of a repair that cannot keep any rows.
- Review enforcement guidance explains that a missing or unusable stack manifest permits omitting the stack line, while a supplied line must still be valid and disable agentmemory.
- The Pi platform guide distinguishes ordinary effort fallback from the extended-level mapping requirement and hidden levels.
- Routing guides distinguish the independent Design Ladder from ordinary Executor tiers and show the new floors and indices.
- Upgrade guides warn that older controllers cannot read a ledger after policy v7 adoption.
- Site builds refuse unsafe or unowned output directories before replacing files.
- Site heading IDs avoid sidebar group IDs, preventing duplicate anchors.
- The Pages guides document reserved layout IDs and heading collision suffixes.
- The README upgrade walkthrough explains the Context Mode plugin opt-in and manual review of project-scoped registrations.
- Controller summaries distinguish checkout-specific sync and reconcile from primary-checkout normalization and qualify the linked-worktree note.
- The review graph instructions say that a read-only graph directory passes and that `graphify=unavailable` is denied while Graphify is required (its command is installed and, when wire consent is recorded, it is wired); the skill offers `unavailable` only for a tool the guard does not require.
- The headless controller guidance names the Advisor one-line template beside the Executor and assess templates, as `on` and `status` print them.
- The headless Claude and auto-mode guidance says that under a standing default of on, a denied controller command leaves the session unset and helper dispatch is denied; the allow rule or `OPTIMAX_AUTOACTIVATE=0` is the way out.
- The install guide now states that the unset-session denial after a denied `on` needs a standing default ON with a recorded user id, matching the guard.
- The standing-default guard wording now names only a root spawn as denied; a nested or inherited-cwd dispatch is not judged against the standing default.
- The context-stack guidance explains that `verify` withholds unstructured agentmemory server-log text and keeps only a safe `EADDRINUSE` diagnostic.
- The context-stack guidance explains that `verify` withholds unstructured agentmemory server-log text, keeps only a safe `EADDRINUSE` diagnostic reduced from the `server.log` tail, and withholds other log text as `<redacted>`.
- The site's `prepare` sample lists the six v7 Codex Executor rung indices.
- The site routing policy page states that the `design` tier exists from v5 onward, including v7, as the controller policy has it.

Review ladder (`skills/review-ladder`):

- The clean-pass rule uses the skill's severity scale: S1 Critical, S2 High, S3 Medium and S4 Low. Only a confirmed blocking finding (S1, S2 or S3) resets a rung's clean streak or stops a pass from being clean. S4 findings keep their IDs and are repaired as one batch after the last rung reaches 2/2, before the final candidate review. They never reset a streak. Completion needs every confirmed finding, S4 included, closed or explicitly deferred by the user.
- A wording-only repair after the final review needs only the full required checks, not another final review. A wording-only repair changes no executable behavior, public contract, config or instruction text that a user or agent acts on.
- Pin Graphify output to the frozen copy and verify the fresh graph before assigning it to reviewers.
- Review guidance now states that invalidated earlier evidence takes precedence over a behavioral S4 repair's highest-rung scoped revisit: affected scopes and rungs are revisited and their two clean passes restored on the changed candidate, and lower rungs are reported as not re-run only for unaffected scopes.

Known limits.

- The guard checks dispatches and messages, not who does the work. It cannot stop the Orchestrator from doing a helper's work itself (root self-implementation).
- A Claude Code `Agent` payload has no model unless the call sets one, and no role or tier, so the guard cannot bind those at dispatch. It checks a `model` or `effort` that the call carries, and denies a mismatch; an absent field allows, and a model picked only through a pinned agent type is not read. The receipt that `assess` compares with the reservation is the backstop: a mismatch is excluded, never credited. On Claude Code the `general-purpose` agent type without an effort setting cannot match a reservation. Use an agent type pinned to the model and effort.
- The ledger scan is capped. Beyond 256 ledgers or 1.5 seconds the guard allows the dispatch.
- Codex needs a new session and a trust of every changed hook after each upgrade. The new `UserPromptSubmit` and `Stop` hooks are two more trusts (`optimax@alo-labs-codex:hooks/hooks.json:user_prompt_submit:0:0` and `optimax@alo-labs-codex:hooks/hooks.json:stop:0:0`). Trust from `/hooks` inside a running session can show Trusted while the runtime still refuses the hook.
- A Codex hook runs with the environment of the Codex process, and the agent's shell may not share it: `OPTIMAX_DEFAULT`, `OPTIMAX_USER`, `GH_CONFIG_DIR` and `XDG_CONFIG_HOME` can differ, and `shell_environment_policy.set` reaches only the shell, never the hooks. A default that exists only as `OPTIMAX_DEFAULT` in the hook's environment is applied with the plain `on` command the hook prints, without `--source`. Save a default with `on --scope project` or `on --scope user` to make both sides see it.
- A follow-up to a helper that has finished but is not yet assessed is allowed: the guard cannot tell a finished helper from a running one. Assess or abandon a finished helper promptly.
- The `claude -p` permission rule covers one script command per call. It does not cover a call with a heredoc, `;` or `&&`. In auto mode the host's classifier can block the reads that the instruction audit makes (a known host limit); the agent should say which reads were blocked.
- The ledger timestamp grammar is deliberately narrower than Python 3.11's `fromisoformat` (see Controller), so a hand-written timestamp that only 3.11 accepted is refused on every version.
- The Codex plugin-cache marketplace path (`.../plugins/cache/<marketplace>/optimax/<version>/`) that scopes `guard_trust` is an assumption about how Codex lays out its plugin cache, not yet verified on a live Codex install; when the path does not name a marketplace, any marketplace's entry counts as `unverified`.
- The Codex agent shell inherits the environment of the Codex app-server daemon, not of your terminal, so `OPTIMAX_USER` set in a terminal may not arrive, and the daemon may run with a different home folder than your `gh` login. Use the id the hook names, pass `--user`, or let `on` save the project's id.
- The GitLab CLI layout (`hosts.<host>.user` in `config.yml`) is not verified against a real `glab` install, and the daemon-home behaviour on Codex has had no live check yet. A user with no GitHub or GitLab login is asked for an id once.
- A standing default recorded under one user id and a saved project id for another make `on --source auto:*` refuse (`standing default belongs to a different user`); set the default again as the right user. `on --scope` and `off` do not remove the saved id; deleting `identity.json` forgets it.
- Detection may consult git even when `gh` gives an id (to match an existing spelling), which costs one short process in the hook.
- On Codex, `ox_unscored_review` and `ox_unscored_research` are not tied to read-only work, except that `research` is refused for `agent_type` `worker`. On Claude Code, `unscored (review)` passes for agent types that can edit files.
- The guard cannot tell when one run id is used for two dispatches.
- The December 2026 live re-test of the 0.7.6 candidate confirmed that Codex honours a `Stop` block (the second stop, with `stop_hook_active` set, passes), that `claude plugin validate` accepts the `Stop` entry and that the `claude -p` permission rule lets a single script command through. The repairs made after that re-test, the `Stop` text, the follow-up guard and the changed hook texts have unit tests that replay real payloads; their live re-check on Claude Code and Codex is not recorded. Whether Codex shows the hook names in `/hooks` is not confirmed. The four hooks share one content hash, so an upgrade is expected to ask you to review the hooks again on Codex; that was not tested.
- A gateway lane is a gateway-attested request at best: it shows what Pi sent and the gateway received, not what the provider applied, and it has no join key (the gateway stores no client session id and Pi's response id is a constant), so the claim is "every request for this model in this time window carried this effort". It is never learning-eligible, and it is not an effective receipt.
- Not done for gateways: reading OmniRoute's `storage.sqlite` `call_logs`; any ledger, `assess`, `status` or policy change for gateway lanes; guard or hook coverage of `pi -p` commands (the guard matches the Agent and Task tools only); other gateways (LiteLLM and similar), Pi built-in providers and `modelOverrides`, and fuzzy Pi model patterns; a level field on the existing `claude` and `codex` outputs.
- The Pi session and OmniRoute log formats and the model-over-provider `compat` precedence were observed on Pi 1.7.0 and OmniRoute on 2026-12-04, not taken from Pi's source. The 5 s window slack is a judgement, not measured.
- The README's five-tool upgrade steps and its `retire` example now show `--dry-run` and `--yes`, so they run without a TTY; without `--yes` the commands print the plan and exit 2.
- The context-stack scripts accept a UTF-8 byte order mark in a Claude or Codex config, the lean-ctx config and a hand-edited manifest. A file saved by a Windows tool is read as if the mark were absent, instead of being reported as invalid JSON or TOML.
- Host configuration and instruction rewrites preserve the byte order mark, as do managed .gitignore block rewrites.
- A manifest rewrite drops the byte order mark. Lean-ctx configuration changes are delegated to the lean-ctx command, so their byte order mark handling depends on that command.
- Help now distinguishes the released 0.4.0 Codex sync smoke test from the unrecorded Codex test of the 0.6.0 team gate and the untested Windows sync path.
- Context-stack repair preserves both instruction files byte for byte when an installer rewrites them, including on failure.
- Context-stack test helpers now detect surviving processes without Linux `/proc` and run fake tools with long or space-containing Python paths.
- Context-stack probes and installers, and ledger sync failures, no longer echo raw server or command diagnostics.
- Clarified that SessionStart may run a bounded, read-only git config lookup for identity, without performing sync operations.
- Context-stack service plan diffs hide secret-bearing command arguments in systemd units and launchd plists.
- The five-tool upgrade guidance explains that only receipted overlap names are removed automatically and how to review names left disabled.
- Make Stop hook abandon commands usable when a Claude helper is unidentified or has a matching transcript.
- The dispatch guard reports ledger recovery instead of accepting an `off` row that reuses a session generation.
- The review guard treats malformed context-stack consent as not granted; the legacy fallback still applies when the consent file is absent.
- The review guard ignores relative `PATH` entries when checking whether a context-stack tool is installed.
- Review and run markers inside Markdown list-item code fences no longer count.
- A standalone `ox_unscored_review` task name identifies a review on Codex, not on Claude Code.
- The Stop hook shares one deadline across receipt lookups and still prints recovery commands if it cannot identify a helper in time.
- The guard can identify a copied Codex reservation token in another user's project ledger without accepting it for dispatch.
- Pi receipt discovery counts each physical gateway log once, even when passed more than once or through an alias.
- Clarified search typo thresholds in the website deployment guide.
- Clarified that follow-up enforcement applies to root senders only and requires a matching assessed helper target.
- User-id summaries clarify that a unique session-holding ledger can win over the project's saved id and that a valid activation record can win over login detection.
- The review first-prompt limit is clarified as the first 2 MiB of serialized transcript bytes, with a record cut by that cap discarded.
- A ledger left at a subdirectory or linked worktree by an older controller is not migrated and does not govern the primary checkout: neither `on` nor `off` is carried over, so a session turned on or off only there is treated as never activated at the primary checkout until it is turned on or off again there. Close its leftover runs with `--exact-root --root <that path>` (`assess` or `abandon`); `--exact-root` cannot record a new `on` or `prepare` away from the primary checkout.
- The references describe the guard denial's `prepare` command as it is printed: a one-line `prepare --json` command, or a pointer to `status` and its `prepare_json_template` when a Windows request cannot be quoted safely. Manual stdin input (`prepare -`) still works and is not what the denial prints.
- The replay compatibility claim is qualified for cross-OS root histories: a 0.7.5 controller on POSIX rejects a ledger recorded at a Windows root (and the reverse) with a binding mismatch before the git-binding check, even when a committed copy vouches for it, while 0.7.6 accepts either syntax as text. The calculator's abandon note now limits the 0.7.4 and 0.7.5 replay of abandon rows to ledgers whose recorded roots are in the reading host's own syntax.
- The controller reference no longer offers `relocate` as a way to make a cross-OS ledger readable by 0.7.4 or 0.7.5: relocation appends a row without rewriting the metadata root, so those readers still reject it; update the reader instead.
- Documentation now qualifies follow-up rejection of an assessed helper as root-sender enforcement; a nested sender remains bound by the rule without a hook check.
- Documentation clarifies that `abandon --no-helper-id` records no Claude agent ID to match, so it cannot block a follow-up by helper ID there, while a Codex root message carrying the run's reservation token can still be denied.
- The entry point now distinguishes ledger state from hook enforcement for `OPTIMAX_AUTOACTIVATE=0`: an explicit `on` can coexist with it, so `status` still reports enabled while the ordinary dispatch, follow-up and `Stop` checks allow and the review checks keep running.

## 0.7.5

Adds a read-only dispatch guard on Claude Code and Codex. In a session that is on, the guard denies a helper dispatch unless the helper carries a run marker from `prepare`: a brief line on Claude Code, or a task name on Codex, because Codex encrypts the brief for hooks. A realistic live test on both hosts drove the guard design in this release. This release also stops the startup hook from writing cache files, gives Codex the current dated model IDs with a guard against model reverts, and makes the ledger binding error name the bound project root. Both plugin manifests, the context-stack version string and its MCP client identity are 0.7.5, with no behavior change in the context stack.

Why.

- In one live test of 0.7.4 on Codex, 2 of 6 sessions skipped `prepare`, so no score was recorded for their helper runs. The guard checks for a prepared run before each helper starts.
- The startup hook could write `__pycache__` into the installed plugin cache. It now runs Python with `-B`.
- Codex sends the helper brief to hooks encrypted, so the guard cannot read a marker in a Codex brief. Codex helpers are named by task instead.
- Editing any plugin file marks both Optimax hooks modified in Codex, and Codex then silently stops running them in open sessions.
- Continuing a finished helper with `SendMessage` for fix work bypasses the guard, so rework is a new prepared dispatch.

Upgrading from 0.7.4 (steps, in order):

1. Update to 0.7.5. No ledger migration is needed, and the policy stays `optimal-ultra-ladder-v6`.
2. On Codex, open `/hooks` and trust both Optimax hooks: `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0` (the `SessionStart` hook) and `optimax@alo-labs-codex:hooks/hooks.json:pre_tool_use:0:0` (the dispatch guard). Codex resets trust on every upgrade, and editing any plugin file marks both hooks modified. An untrusted guard does nothing, and Codex prints no warning.
3. Start a new session.
4. In each session that is on, run `prepare` for a helper before you dispatch it. On Claude Code, put the `brief_marker` line from its output in the brief. On Codex, name the task with the `task_name_marker` from its output. A helper outside adaptive scoring uses an escape instead: `optimax-run: unscored (<category>)` on Claude Code, or the task name `ox_unscored_review`, `ox_unscored_research` or `ox_unscored_controller_error` on Codex. Do not continue a finished helper with `SendMessage`; rework is a new prepared dispatch.

Changes.

- `hooks/hooks.json` declares two read-only hooks. The `SessionStart` hook command now runs `python3 -I -B`, so it writes no `__pycache__` into the plugin cache.
- New `PreToolUse` dispatch guard, `skills/optimax/scripts/dispatch_guard.py`, on Claude Code and Codex. Its matcher is `^(Agent|Task)$|spawn_agent$`. In a session that is on, it denies a helper dispatch unless the helper has a prepared run marker or an escape.
  - On Claude Code, the brief needs a line `optimax-run: <run_id>` naming a run that `prepare` reserved in this session, or the escape line `optimax-run: unscored (review|research|native|controller-error)`. `research` and `native` are accepted only for read-only agent types (Explore, Plan, claude-code-guide and web-fetch). An edit-capable agent type must be prepared.
  - On Codex, the guard reads the task name instead, because the brief is encrypted to hooks. A task named `ox_` plus the first 12 hex characters of a prepared run ID (the `task_name_marker`, for example `ox_1a2b3c4d5e6f_tests`) names that run. A spawn with no marker passes only when its `model` and `reasoning_effort` match a pending prepared Codex reservation of this session. The escapes are the task names `ox_unscored_review`, `ox_unscored_research` and `ox_unscored_controller_error`. There is no `native` escape on Codex.
  - Nested helpers are allowed. The guard writes nothing and fails open: when it is unsure, it allows the dispatch.
- A denial starts with `Optimax dispatch guard: expected policy stop, not a crash.` It names the `prepare` command and gives a one-line `request.json` example. Claude Code shows it after its own `PreToolUse:Agent hook error:` prefix, which is host text.
- Rework is a new prepared dispatch. `SendMessage` is for clarifying questions only, and the guard does not check it.
- `prepare` returns `brief_marker`, the exact line a Claude Code brief must carry, and `task_name_marker`, the task name a Codex helper must carry. The markers are not stored in the ledger.
- Opt out with `OPTIMAX_GUARD=0`. The existing kill switch, `OPTIMAX_AUTOACTIVATE=0`, also turns the guard off.
- Codex model guidance uses the current dated IDs `gpt-6.1-terra`, `gpt-6.2-sol` and `gpt-6-astra`. Before `prepare`, read `status` and reuse each track's recorded `model_id`.
- `prepare` refuses to switch a track back to a model ID it already left, because that revert would start a spurious epoch. A real host rollback can set `"allow_model_revert": true` in the request.
- The ledger root-binding error names the bound root and prints the exact `relocate` command to run after a move you have verified. When the `from_root` you pass does not match, the error names the bound root and gives no relocate command.
- Docs, the website and the README describe the guard, the two verified Codex trust keys, the Codex hook-modified behavior and the current model IDs.
- Controller commands in the skill and its references run as `python3 -I -B`, so a documented call writes no `__pycache__` into the plugin folder. The developer test command is the only exception.

Known limits.

- The guard cannot tell when one run ID is used for two dispatches. On Codex, the model and effort fallback lets any number of spawns pass one pending reservation, and only one of them can be assessed.
- The guard does not check `SendMessage`. On Claude Code 2.1.335, `receipt.py` accepts some continued helpers, so continuing a finished helper for fix work bypasses the guard. Rework should be a new prepared dispatch.
- The guard does nothing on a host that has not trusted the hook. Codex trusts hooks again after every upgrade and after any edit to a plugin file.
- Two realistic live test rounds on Claude Code and Codex drove these changes and then confirmed them. Round 2, at commit 7bafd19, allowed 28 of 28 prepared helpers on Claude Code and 30 of 30 on Codex (28 by task name, 2 by the model and effort fallback). Every deny was recovered with a real prepare in one round trip, the plugin had no `__pycache__`, and resume worked.
- On Codex, `ox_unscored_*` task names are not verified: an implementation helper can be named `ox_unscored_controller_error` and pass. Codex has no agent type for the guard to check.
- On Claude Code, `unscored (review)` and `unscored (controller-error)` pass for agent types that can edit files, and the read-only types Explore and Plan still have Bash.
- On Claude Code, the `general-purpose` agent type may not hold the prepared effort (a Haiku High run ran at medium). Agent types pinned to a model and effort held it in every run.
- On a session's first dispatch the deny text shows a placeholder request.json, and Codex adds a double period after the reason.

## 0.7.4

Policy v6 merges the `business_doc` Executor tier into the `design` tier. Final PDF, Word and deck generation now runs on the Design Ladder, so Codex starts that work at Sol High instead of Sol XHigh. The ladders and lineages are unchanged, and both plugin manifests are 0.7.4.

Why.

- The `business_doc` tier was a preserved compatibility exception with its own track. The project now classifies final business-document generation as design work, so it moves onto the Design Ladder, which has its own track and five-run rule.
- Prose and code stay on the ordinary `low`, `medium` and `high` tiers. Spreadsheets and research that feed a business document stay on those tiers too.

Upgrading from 0.7.3 (steps, in order):

1. Update every machine and thread that shares a synced ledger to 0.7.4 before any of them runs `adopt-policy` or `prepare`. Optimax versions before 0.7.4 cannot read a ledger that contains the v5 to v6 adoption row, and they report `invalid policy adoption`.
2. The first `adopt-policy` or successful `prepare` appends the v6 adoption rows. Rows before adoption stay byte-identical. `status` reports `pending_migrations`, the retired tracks that the next `prepare` will move.
3. Each `business_doc` track moves to a `design` track on the next `prepare` for its platform, with reason `policy_migrated`, a fresh epoch and an empty window. A track at its old floor starts at the design floor, so Codex Sol XHigh becomes Sol High and Claude Opus Medium stays Opus Medium. A track above its old floor keeps its rung. The move is not a performance promotion.
4. If a `design` track already exists for that platform, it wins, and the `business_doc` track is dropped without migration.
5. Route final PDF, Word and deck generation through `session_policy.executor_tier(complexity, work_kind="business_doc")`, which returns `design`. `prepare` rejects `tier: business_doc` under v6. A `business_doc` run assessed after adoption is excluded as `policy_changed`, even if it was prepared before the upgrade.

Changes.

- Policy `optimal-ultra-ladder-v6`. The v1 to v5 registries stay frozen, so historical events replay unchanged. `business_doc` is rejected under v6 with a `ValueError` that names `design`.
- Design Ladder: final PDF, Word, PowerPoint, Google Docs and Slides generation is a `design` assignment, alongside UI, web pages, slides and decks as visuals, images, illustrations and design systems. Claude starts at Opus Medium and Codex at Sol High.
- Migration: `business_doc` tracks retire into `design` as described in step 3. A v4 to v5 retirement that no prepare has consumed yet survives the v5 to v6 adoption, so a ledger that adopts v4 through v6 in one prepare still migrates its Claude tracks.
- Exclusion: a `business_doc` run assessed after adoption is excluded as `policy_changed`. Other v5 runs of the same lineage stay eligible.
- Status: `pending_migrations` lists the retired tracks that the next `prepare` will migrate, with platform, role, tier, previous epoch and step.
- Routing helper: `session_policy.executor_tier(complexity, work_kind="business_doc")` returns `design`. `work_kind` still accepts `general`, `visual_design` and `business_doc`.
- Lineages are unchanged: Claude `executor-v5` and `advisor-v5`, and Codex `executor-v2` and `advisor-v3`. Every track except `business_doc` keeps its epochs and windows.
- Forward incompatibility: Optimax versions before 0.7.4 cannot read a ledger that contains the v5 to v6 adoption row. Upgrade every machine and thread that shares a synced ledger together.
- Docs, the website and the README describe policy v6 and the merged Design Ladder. Both plugin manifests, the context-stack version string and its MCP client identity are 0.7.4, with no behavior change in the context stack.

## 0.7.3

Optimax now owns its context-stack manifest. It has its own schema and path, its own record of the three active tools, and an automatic, read-only migration from the 0.5 to 0.7.2 manifest. Optimax no longer checks whether another plugin is installed before it wires or retires tools.

Why. The context-stack manifest was shared with another product. Optimax could not change its file without affecting that product, and it had to detect that product's plugin to decide who owned the host wiring. Optimax now keeps its own manifest and reads the old one only as a migration input.

Migrating from 0.7.2 or earlier (steps, in order):

1. Update to 0.7.3. Nothing else is required. The next `install`, `update`, `wire`, `retire` or `stack.py migrate` writes the new manifest to `$OPTIMAX_STACK_HOME/manifest.json` (default `~/.optimax/stack/manifest.json`).
2. Optional: run `stack.py migrate --dry-run` to see the result, then `stack.py migrate`. It is idempotent and reports `changed`.
3. `status`, `plan`, `verify` and any `--dry-run` write nothing. Until migration they report `manifest.source` as `legacy` and `migration_pending: true`.
4. If you set `FIVE_TOOL_STACK_HOME` to move the manifest, set `OPTIMAX_STACK_HOME` instead. If you set a per-tool command override, rename it from `FIVE_TOOL_<TOOL>_COMMAND` to `OPTIMAX_<TOOL>_COMMAND`. The old name is still read until 1.0.
5. Run `stack.py verify`. Expect exit 0 once the stack is clean.

Changes.

- Manifest: schema `optimax-context-stack/v1`, at `$OPTIMAX_STACK_HOME/manifest.json` on every OS. It holds `tools` for the three active tools (Graphify, agentmemory and LeanCTX), the `hosts` block, a `coordination` block, an optional `retired` object with informational entries for RTK and Context Mode, and an optional `migration` record.
- Automatic migration: when the new manifest is absent, the 0.5 to 0.7.2 manifest (`five-tool-stack/v1`) is read and its three active tool entries are carried over. The old file is never changed or deleted. Other software that reads the old file will see it frozen at its last state.
- New `stack.py migrate [--dry-run]`.
- Plugin-ownership detection is removed. `wire` and `retire` no longer refuse because another plugin is installed. `status` has no ownership field. `verify` no longer downgrades retired-wiring to a warning for that reason. The SessionStart reminder no longer goes silent for that reason.
- `--force` is accepted but does nothing. It will be removed in a later release.
- agentmemory `.env` managed block: the marker is now `# === optimax context-stack managed block ===`. An old `optimax five-tool` block is renamed in place. Any other tool's managed block that sets the same keys is left untouched, and those keys are reported as differing instead of being overwritten.
- Per-tool command override renamed to `OPTIMAX_<TOOL>_COMMAND`. The old `FIVE_TOOL_<TOOL>_COMMAND` is still read until 1.0.
- SessionStart reminder reads the new manifest and falls back to the old one until migration.
- `docs/review-ladder-comparison.md` is removed.

### Breaking changes

- The manifest moved. Its path is now `$OPTIMAX_STACK_HOME/manifest.json` and its schema is `optimax-context-stack/v1`. Optimax no longer writes `five-tool-stack/v1`, and no longer writes to `$FIVE_TOOL_STACK_HOME` or the XDG and LOCALAPPDATA locations.
- The ownership field is removed from `status` output. Scripts that read it must stop.
- `--force` is inert. Commands that relied on it to act while another plugin owned the wiring now act without it, and it has no other effect.

## 0.7.2

Live acceptance on Claude Code and Codex of 0.7.0 and 0.7.1 found five gaps. This release fixes them in two pull requests: the receipt finder and trusted-ids guidance (#32), and upgrade hygiene with an opt-in for `ctx_execute` (the second pull request). The routing policy stays `optimal-ultra-ladder-v5`, the ledger format and CSV schema are unchanged, and both plugin manifests are 0.7.2.

Why.

- Sessions never located the effective-model receipt for a helper they had dispatched, so no run could be assessed and learning never started. Claude Code writes the receipt under the parent session's `subagents/` directory and Codex writes it as a child rollout, and nothing told the session where to look.
- Sessions invented session and user ids (for example a made-up `claude-session-...` string or an OS user name), which applied `on` to a phantom session and started a second ledger file.
- Codex silently drops trust in Optimax's `SessionStart` hook after every Optimax upgrade, even when `hooks/hooks.json` is byte-identical, so Optimax stopped activating with no warning. The docs said earlier trust stayed valid, which was wrong.
- `ctx_execute` with `language=python` or `language=javascript` always returned `[BLOCKED]`, because LeanCTX asks for approval through an MCP prompt that neither Claude Code nor Codex can show.
- `stack.py verify` said "no lean-ctx rewrite/observe hooks" without saying that the `redirect` and `read-dedup` hooks stay by design, and its Codex note did not name the Optimax hook to re-trust.

Upgrading from 0.7.1 (steps, in order):

1. Update the plugin on each host, then start a new session.
2. Codex only: open Codex, run `/hooks`, and trust the Optimax `SessionStart` hook again under the key `optimax@alo-labs-codex:hooks/hooks.json:session_start:0:0` (for a plugin from another marketplace the key is `optimax@<marketplace>:hooks/hooks.json:session_start:0:0`). Codex keys the trust to the plugin version as well as the content, so every Optimax upgrade resets it. Until you do, Optimax does not auto-activate and `codex exec` prints no warning. Claude Code needs no re-trust.
3. Optional: allow `ctx_execute` to run Python and JavaScript with `python3 -I "$S" wire --tools leanctx --yes --opt-in leanctx_execute_languages`, where `$S` is the path to `skills/context-stack/scripts/stack.py`. Run `plan` first to see the diff. The tradeoff is real. With the languages allowed, code the model writes for `ctx_execute` runs as you, with your files and network, outside the host's permission prompt and without a per-call approval. It is off by default, and `language=shell` keeps working without it. Start a new session afterwards.
4. Run `stack.py verify`. It now reports the `leanctx-execute-languages` check, which warns while the opt-in is off. That warning is expected if you decline step 3.

No policy adoption, ledger or schema step is needed, and ledgers written by 0.7.1 are read unchanged.

Changes.

- Receipt finder (#32). New read-only `skills/optimax/scripts/receipt.py` (stdlib only, shipped in the plugin archive). `receipt.py claude --agent-id ID --session-id SID` reads the subagent transcript under `~/.claude/projects/<cwd-slug>/<session id>/subagents/`, and `receipt.py codex --parent-thread ID [--task-name NAME]` scans the Codex session rollouts for a direct child of that thread. On success it prints `{effective_model_id, effective_effort, execution_id, source_path, host, record_count}` and exits 0. Otherwise it prints a JSON error on stderr and exits 1 (invalid argument), 2 (not found), 3 (ambiguous, or a resumed run), 4 (mixed or unknown model or effort), 5 (incomplete) or 6 (unrecognised record format). A nonzero exit means no receipt, so the session discloses requested-only attribution and does not assess. It is local host evidence, not provider authentication.
- Trusted ids (#32). The Optimax skill and `references/platforms.md` name the trusted ids: the session id is `$CLAUDE_CODE_SESSION_ID` on Claude Code and `$CODEX_THREAD_ID` on Codex, and the user id is `$OPTIMAX_USER`, else the stable id already in the project's ledger file name or the hook context. A session never invents an id and never falls back to `id -un` or another OS user name. If none can be established, it asks.
- Advisor-only consultation context (#32). `references/calculator.md` now says `purpose`, `complexity` and `needed` apply to Advisor preparation only. Executor preparation rejects them with `consultation context is Advisor-only` and carries its routing `tier` instead. The controller's behavior is unchanged; this corrects the documentation.
- Hook command. `hooks/hooks.json` runs the `SessionStart` hook as `python3 -I -B`, so the hook no longer writes `__pycache__` into the installed plugin cache.
- Verify wording. `stack.py verify` now says the `redirect` and `read-dedup` lean-ctx hooks stay on Claude Code by design and lists them when present, and its Codex note names the key to re-trust after an Optimax upgrade.
- Opt-in `leanctx_execute_languages`. `stack.py wire --tools leanctx --yes --opt-in leanctx_execute_languages` adds `python` and `javascript` to `execute_allowed_languages` in `~/.config/lean-ctx/config.toml`, keeping any languages already listed, backing the file up and doing nothing when both are present. `plan` shows the diff only once the opt-in is requested. A config that is not valid TOML is left untouched and reported as blocked. `verify` adds `leanctx-execute-languages` (pass when both are allowed, warn otherwise). The context-stack skill, its routing table and INSTALL explain the `[BLOCKED]` message as LeanCTX's approval gate, not a tool failure, and tell sessions not to retry the same call.
- Docs. INSTALL gains an "Upgrading" section for the Codex re-trust and corrects the statement that Optimax's hook trust survives an upgrade. The website and the README carry the same corrections, list the new opt-in and check, and describe the receipt finder and trusted ids. Both plugin manifests, the context-stack version string and its MCP client identity are 0.7.2.

## 0.7.1

Policy v5 adds the Fable rungs to both Claude ladders, removes Opus High and Opus Max, and adds a Design Ladder for visual design work. The Codex ladders and the context stack are unchanged. Both plugin manifests are 0.7.1.

Why. Claude Fable 5.2 joins the Claude ladders as a new family. Its rungs sit between Opus Medium and Opus XHigh, and above Opus XHigh as Fable High. Visual design work is judged differently from code and documents, so it gets its own tier and its own five-run track, which keeps its scores from mixing with other results.

Migrating from 0.7.0 or earlier (steps, in order):

1. Update every machine and thread that shares a synced ledger to 0.7.1 before any of them runs `adopt-policy` or `prepare`. Optimax versions before 0.7.1 cannot read a ledger that contains the v4 to v5 adoption row, and they report `invalid policy adoption`.
2. The first `adopt-policy` or successful `prepare` appends the v5 adoption rows. `status` only reports the policy. Rows before adoption stay byte-identical.
3. Each Claude Executor tier that has a track, and the Claude Advisor track, migrates on its next prepare. Each starts a fresh epoch with reason `policy_migrated` at the nearest v5 rung at or above its old rung. Opus High moves to Opus XHigh for the Executor. For the Advisor, Opus High moves to Opus XHigh and Opus Max moves to Fable High. The new window is empty, and this is not a performance promotion.
4. Codex tracks, epochs and windows continue unchanged. No Codex step is needed.
5. Optional: route visual design work to the `design` tier, which starts at Claude Opus Medium or Codex Sol High. It is a new tier, so its first track starts with reason `initial`.

Changes.

- Policy `optimal-ultra-ladder-v5`. The v1 to v4 registries stay frozen so historical events replay unchanged. The `design` tier is rejected under v1 to v4 with a `ValueError`.
- Claude Executor ladder: Haiku High, Haiku XHigh, Haiku Max, Sonnet High, Opus Medium, Fable Medium, Opus XHigh, Fable High. Opus High is removed. Tier starts are unchanged: `low` at Haiku High, `medium` at Haiku Max, `high` at Sonnet High, and `business_doc` at Opus Medium.
- Claude Advisor ladder: Opus Medium, Fable Medium, Opus XHigh, Fable High. Opus High and Opus Max are removed. Context floors keep their rung indices: Medium is rung 0 (Opus Medium), High is rung 1 (Fable Medium), and Super High is rung 2 (Opus XHigh). Fable High is the escalation rung.
- Fable family: the logical `fable` family, with the current target Claude Fable 5.2, API identifier `claude-fable-5-2`, and Agent-tool alias `fable`.
- Design Ladder: a new `design` Executor tier for visual design work. That covers UI and screen design, web pages and landing pages, slides and decks as visual artifacts, images, illustrations, visual diagrams, design systems and visual styling. It is its own track. Its rungs are the suffix of the host ladder from its floor: Claude Opus Medium, Fable Medium, Opus XHigh, Fable High, and Codex Sol High, Sol XHigh, Sol Max. Prose, copy, non-visual code and architecture documents are not design, and a mixed task is split.
- Routing helper: `session_policy.executor_tier(complexity, work_kind="general")`. `work_kind` accepts `general`, `visual_design` (always `design`) and `business_doc`. A `work_breakdown.readiness` item accepts the same optional `work_kind`, validated and defaulting to `general`. Other values raise `ValueError`.
- Migration: Claude Executor and Advisor tracks retire and start a fresh lineage (`executor-v5` and `advisor-v5`). A v4 Claude run assessed after adoption is excluded with `policy_changed`. Codex lineage stays `executor-v2` and `advisor-v3`.
- Cost: Fable 5.2 is about twice Opus 5.5 per token ($8 and $40 per million input and output tokens, against $4 and $20). High-context Claude Advisor consultations now start at Fable Medium.
- Native advisor caveat: Claude Code's native advisor (`/advisor`, `advisorModel`, `--advisor`) runs on the Claude API advisor tool, where a Fable 5.2 executor accepts only `claude-fable-5-2` or `claude-mythos-5-2` as its advisor and any other advisor returns HTTP 400. Claude Code does not attach a lower-ranked advisor and resends a refused pairing without one, so a Fable rung under an Opus `advisorModel` runs without advisor calls instead of failing. Optimax's own Advisor is a separate subagent invocation and is not affected. Only callers that use the API advisor tool directly must treat an unpaired Fable rung as unavailable, so the capability rule moves up.
- Forward incompatibility: Optimax versions before 0.7.1 cannot read a ledger that contains the v5 adoption row. Upgrade every machine and thread that shares a synced ledger together.
- Docs, the website and the README describe the v5 ladders and the Design Ladder. Both plugin manifests are 0.7.1. The context-stack version string and its MCP client identity are 0.7.1 as well, with no behavior change.

## 0.7.0

The context and memory stack goes from five tools to three: Graphify, agentmemory and LeanCTX. RTK and Context Mode are retired.

Why. An ultradeep evidence review found that shell-output compression gives no net billed-cost saving (pooled +2.7% cost, interval -0.9% to +6.3%, across 8 independent studies), and that hidden exit codes and raw re-runs of compressed commands remain unresolved. Context Mode is licensed Elastic-2.0 (source-available, not OSI open source), while LeanCTX already provides sandboxed execution that returns only stdout (`ctx_execute`), fused search (`ctx_search`), URL fetch (`ctx_url_read`) and automatic externalizing of oversized output. The shell is now the plain host shell with no compressor; LeanCTX's own shell tools stay disabled.

Migrating from 0.5.x or 0.6.x (steps, in order):

1. `stack.py plan --tools all` and `stack.py retire --tools rtk,context_mode --dry-run` show every host file diff first. Nothing changes without `--yes`.
2. `stack.py retire --tools rtk,context_mode --yes` (add `--opt-in disable_cm_plugin` if a Context Mode Claude plugin is enabled). Each touched file is backed up under `~/.optimax/stack/backups/`.
3. `stack.py wire --tools all --yes --opt-in remove_conflicting_hooks,repair_tool_config` converges LeanCTX: it removes the `disabled_tools` names the old policy added only for Context Mode, so `ctx_execute`, `ctx_search` and `ctx_url_read` become available again. Add `--opt-in telemetry_off` to turn LeanCTX telemetry off.
4. `stack.py verify` exits 0 when the stack is clean.
5. In Codex, run `/hooks` and trust the changed `~/.codex/hooks.json` (hooks are trusted by content hash). Start a new Claude Code or Codex session.
6. Optional: uninstall what is no longer used. `retire` keeps the binaries and data and prints how: `npm uninstall -g context-mode`, `brew uninstall rtk` or `cargo uninstall rtk`, and the `~/.context-mode` data directory.

Changes.

- New `stack.py retire --tools rtk,context_mode [--yes|--dry-run] [--opt-in disable_cm_plugin] [--force]`. It plans with diffs, then removes only the retired tools' entries and leaves every sibling alone: `rtk hook claude` (the hook entry, not its group's other hooks), `rtk hook codex`, the six `node .../context-mode/hook.mjs --agent codex` hooks that `context-mode setup` registers, Context Mode's obsolete Claude cache-heal hook, and Context Mode's MCP registrations in `~/.claude.json`, Claude `settings.json` and Codex `config.toml` (the canonical `context-mode` key, the native `server.mjs` entry and the `user-context-mode` alias). It backs up every file, forgets the recorded MCP projections in `receipts.json`, revokes the retired tools' install and wire consent, and is idempotent. A Context Mode Claude plugin that is enabled stays enabled unless `disable_cm_plugin` is given; a disabled one stays disabled; project-scope registrations are reported, never edited. It keeps binaries and data (and reports how to remove them), and refuses while another plugin owns the wiring unless `--force`.
- `ACTIVE_TOOLS` is Graphify, agentmemory and LeanCTX; `--tools all`, consent-driven tool selection, the post-update re-wire, `install`, `update`, `wire`, `repair`, `plan`, `doctor` and `verify` use only those. Naming `rtk` or `context_mode` to any of them is refused (exit 2) with a pointer to `retire`, and recorded consent for them is ignored, so they are never re-wired. `status` still reports all five manifest tools.
- The shared `five-tool-stack/v1` manifest is unchanged byte for byte from 0.6.1: all five tool entries, the `five_tool_routed` profile and the `rtk_rewrite` and Context Mode coordination rules stay, because another plugin shares the file and Optimax's own readers still validate it. Optimax now only treats RTK and Context Mode as retired. A byte-compatibility test pins the 0.6.1 output (`tests/fixtures/manifest-v0.6.1.json`), and `verify` no longer requires a retired tool's binary to exist.
- LeanCTX config: `excluded_commands` is no longer required or planned (an existing value is left alone), and the `leanctx-excluded-rtk` check is removed. `disabled_tools` keeps shell, memory, knowledge, session and graph tools disabled (plain host shell; agentmemory; Graphify) while Context Mode's collision rule stays live as long as Context Mode is registered with any host; once it is not, `repair_tool_config` removes only the execute, search, fetch, url_read and index names the old policy added for Context Mode (user-added names are kept). Rules injection stays off.
- `verify`: FAIL when a retired tool is still wired by Optimax (`retired-wiring`; WARN when another plugin owns the wiring or the registration is project-scoped); FAIL when any LeanCTX shell tool is exposed (`leanctx-no-shell`); WARN when host-level settings still hide LeanCTX's execute, search or fetch tools (`leanctx-hidden-tools`: config `disabled_tools`, Claude `disabledTools`, Codex `disabled_tools`, `LEAN_CTX_DISABLED_TOOLS`, `LEANCTX_DISABLE_SANDBOX_MCP`, `LEANCTX_DISABLE_FETCH_MCP`, `LEANCTX_DISABLE_FTS`, `LEANCTX_PRIMARY_FTS=context_mode`); WARN while LeanCTX telemetry is on (`leanctx-telemetry`). New opt-in `telemetry_off` runs `lean-ctx telemetry off` under its own consent.
- `wire` no longer runs `context-mode setup`, never adds `rtk hook`, and no longer folds a `user-context-mode` alias (it only folds aliases of the entries it projects). Plans no longer disclose Context Mode's licence or RTK's, and disclose LeanCTX's telemetry default.
- `SessionStart` hook: the reminder routes graph to Graphify, memory to agentmemory, reads, AST, sandbox, search and web fetch (`ctx_url_read`) to LeanCTX, and shell to the plain host shell with no compressor; it appears only for a valid manifest plus wire consent for Graphify, agentmemory or LeanCTX (consent for a retired tool alone no longer counts), and nothing is emitted while the other plugin that wires this stack is enabled. It stays read-only. `hooks/hooks.json` is unchanged, so Codex hook trust is unaffected.
- Docs: SKILL.md (its description still names RTK and Context Mode so the retire path can be found), the routing table, README, INSTALL and the skill's agent card describe the three-tool stack and the migration. The development log of the red and green runs is `docs/dev/three-tool-tdd-log.md`. Both plugin manifests are 0.7.0.

## 0.6.1

- Plugin manifests, LICENSE, README and website now credit Ālo Labs as author and copyright holder, with no personal name. Both plugin manifests are 0.6.1.
- README rewritten to match the new site.
- No runtime or behavior change.

## 0.6.0

- Ledger git sync is now enabled per project, never per person: it runs only in repositories that commit a team.json setting asking for it. `PROJECTROOT/.optimax/team.json` may contain `"sync": "on"` (for example `{"schema":1,"sync":"on"}`, with `"suggest"` optional). It enables `performance.py sync [--push]` and `reconcile` only when the file is committed in git `HEAD` (`git ls-tree HEAD -- .optimax/team.json` lists a regular file) and its blob equals the working file byte for byte. Neither the file nor `.optimax` may be a symbolic link, and `PROJECTROOT` must be the git toplevel. An uncommitted, staged-only or locally modified file is refused (`team_not_committed`, `team_modified`, `team_symlink`, `team_unverified`). `"sync": "off"` is an explicit project-level off, equivalent to absent (`team_sync_off`). The schema is strict: `schema` 1 plus at least one of `suggest` and `sync`, each `"on"` or `"off"`, and no other key; anything else has no effect (`corrupt_team`).
- Gate precedence: kill switch `OPTIMAX_AUTOACTIVATE=0`, then `OPTIMAX_SYNC=0` (a personal opt-out that beats team.json), then the committed team setting (source `team`), otherwise `sync_disabled`. `SYNC_DEFAULT` is removed; the gate lives in `activation.sync_state`, and `performance.sync_gate` now returns `(enabled, reason, details)`. A disabled `sync` or `reconcile` reports `sync_disabled` followed by its details; an enabled one reports details as `sync_notes`.
- The gate verifies the checkout being synced, not its primary checkout: `.optimax/team.json` is read from the `--root` given to `sync`/`reconcile`, and `ls-tree HEAD` runs there, so a linked worktree follows its own branch's setting in both directions. That root must be its git toplevel, so a subdirectory of a repository with a committed team.json gets `team_unverified`. Activation and `suggest` still use the primary checkout. "Committed in HEAD" includes local, unpushed commits: it stops accidental, uncommitted edits, not deliberate local ones; `OPTIMAX_SYNC=0` is the personal opt-out.
- `sync` and `reconcile` act only for an on session: unless `--session` has `session_state` `on` in the ledger they refuse with `session_not_on` before any fetch or write. During a merge of the default branch the session is read from our side of the conflicted ledger, so the merge-resolution flow still works for the on session.
- Retired personal enablers: `OPTIMAX_SYNC=1` alone no longer enables sync (`sync_disabled` with `team_sync_required`). `on --scope project|user --sync` is refused before any write, with a message pointing to team.json (`Engine.set_enabled(sync=True)` raises the same). Consent files saved by 0.4.0 or 0.5.0 (`sync.local.json`, `sync.json`) are ignored and reported (`sync_consent_ignored`), never deleted automatically; `off --scope` and `clear-default` still remove them. `activation.write_sync` is removed.
- Activation is unchanged: team.json still never enables Optimax; it only suggests, and its sync setting matters only in sessions that are already on. `resolve` (and so `status`'s `activation`) adds `team_sync`, `sync` (bool), `sync_source` (`team` or `null`) and `sync_reasons`. The HEAD check runs read-only git queries with timeouts in `performance.py`; `activation.py` still never imports `subprocess`, so its own `resolve` command and the hook report a team `"sync": "on"` as `team_unverified`. A symlinked team.json or `.optimax` no longer yields a suggestion either (`team_symlink`).
- `SessionStart` hook: stays read-only and never runs git. At startup, when a default is on or the project has a `model-perf/` directory, and the working team.json asks for sync, it adds one fixed line saying the ledger will be committed and pushed and that the first sync's `publication_notice` must be shown. The `publication_notice` on first sync is unchanged.
- Older readers: the 0.3.0-0.5.0 resolver (checked against bf4df04) accepts only `{"schema":1,"suggest":...}`, so a team.json with a `sync` key reads to it as `corrupt_team`: no suggestion line, but default, source and user id are unchanged, so activation is unaffected. Older sync gates never read team.json, so the team setting never makes an older controller sync.
- Docs: SKILL.md, the policy (team.json never enables activation but may enable ledger sync; why; everyone's ledger in that repository gets committed), the controller reference, INSTALL (cloud: commit `.optimax/team.json` with `"sync":"on"` instead of `OPTIMAX_SYNC=1`) and README. Both plugin manifests are 0.6.0.

## 0.5.0

- Add the `context-stack` skill (`/optimax:context-stack`, Codex `$context-stack`) and its CLI, `skills/context-stack/scripts/stack.py`, for installing, wiring, verifying and repairing the five-tool context and memory stack: Graphify and agentmemory (memory), RTK, Context Mode and LeanCTX (context). Commands: `status`, `plan`, `install`, `update`, `wire`, `verify`, `doctor`, `repair`, with `--platform claude|codex|both`, `--tools`, `--yes`, `--dry-run`, `--accept-license`, `--opt-in`, `--force`, `--adopt`, `--home` and `--json`. Without a TTY and without `--yes` a mutating command prints the plan and exits 2; verification exits nonzero on any failed check.
- Consent: nothing is installed, wired, started or written to a project without a recorded yes. Consent lives per user in `~/.optimax/stack/consent.json` (override `OPTIMAX_STACK_HOME`), never in a repository file. Per tool `install` and `wire`; separate opt-ins `service`, `disable_cm_plugin`, `remove_conflicting_hooks`, `repair_tool_config` and `project_files`; Context Mode's Elastic-2.0 licence must be accepted with `--accept-license context-mode=Elastic-2.0`. Plans disclose that Graphify documentation indexing may call an LLM API. Install commands come only from a built-in table; no `curl | sh`, and Node for Context Mode (>= 24.15) is provisioned with SHA-256 verification when the default node is older.
- Shared manifest: Optimax reads and writes the same `five-tool-stack/v1` manifest as another plugin (same path, same bytes, compare-and-swap writes), so either reports no change on the other's output. When that other plugin is installed it owns host wiring and `wire` refuses unless `--force`. Optimax never writes under that plugin's home folder or its config.
- Host wiring: structural, backed-up, re-validated edits of `~/.claude.json`, `~/.claude/settings.json`, `~/.codex/config.toml` and `~/.codex/hooks.json` (MCP entries only when absent or still equal to what Optimax wrote; RTK first in Claude's Bash `PreToolUse`; `rtk hook codex` appended for Codex; only the built-in lean-ctx hook removal list; skipped under `CI` or `OPTIMAX_STACK_SKIP_HOST=1`). LeanCTX `disabled_tools` is computed from live MCP handshakes against Context Mode and agentmemory, and applied with `lean-ctx config set`, falling back to a structural edit of `config.toml`. After a Codex hooks change, re-trust the hooks with `/hooks`.
- `verify` checks the manifest, binaries and versions, RTK identity (`rtk gain --help`), an MCP handshake with tool count for every MCP tool, overlapping tool names, duplicate registrations, RTK-first Claude hook order, absence of lean-ctx rewrite and observe hooks, the Codex RTK hook, agentmemory health, and `rtk` in lean-ctx `excluded_commands`.
- `SessionStart` hook: adds one routing-reminder line (Graphify first, memory/shell/sandbox/read ownership, re-read before editing) only when the shared manifest validates and wire consent is recorded for at least one tool. Bounded file reads only: no subprocess, no network, no writes. `hooks/hooks.json` is unchanged, so Codex hook trust is unaffected.
- Live-verified host facts: Context Mode 2.x is projected as `context-mode server --agent claude-code|codex` in host entries only (the shared manifest keeps `args: []`; 1.x keeps no args), and on Codex `context-mode setup --agents codex --yes --no-input` runs first and its native entry is accepted. Optimax never runs `rtk init --codex` and touches `AGENTS.md` or `CLAUDE.md` only to remove lean-ctx's marked rules block under `repair_tool_config`. Duplicate MCP keys (`lean-ctx`, `lean-ctx-standalone`, `user-context-mode`) fold into the canonical keys with env preserved, and an enabled `lean-ctx@*` plugin is disabled under `disable_cm_plugin`. `update` snapshots host and instruction files, restores `CLAUDE.md` and `AGENTS.md` byte for byte after an updater, and re-wires under stored consent. `verify` adds an agentmemory bridge `watchdog` warning, the `server.log` tail on a failed health check, and an obsolete cache-heal hook warning. The prototype manifest at `~/.local/state/optimax/toolstack/manifest.json` is read once as a migration source and never written.
- Packaging: `build_release.py` bundles the skill (`CONTEXT_STACK_FILES`) in `optimax-plugin.zip`; both plugin manifests are 0.5.0. README gains "Context and memory: the five-tool stack"; INSTALL gains stack installation, verification and coexistence with the other plugin.
- LeanCTX rules block: under `repair_tool_config`, `wire`/`repair` set lean-ctx `rules_injection = "off"` and `setup.auto_inject_rules = false` and remove its balanced `<!-- lean-ctx -->` block from `CLAUDE.md` and `AGENTS.md` (backed up; unbalanced markers are reported and left alone). `verify` FAILs (`leanctx-rules-injection`) until both settings are set and WARNs (`instruction-leanctx-block`) while a block remains.
- Instruction files are safe across tool commands: `wire` snapshots `~/.claude/CLAUDE.md` and `~/.codex/AGENTS.md` before host tool commands such as `graphify install` and restores them byte for byte in a `finally` block, so a failed or aborted command can no longer leave them truncated; `install`/`update` restore in a `finally` block too.
- The agentmemory service is restarted only when its launchd plist or systemd unit changes or the server is not healthy; re-running `wire` leaves a healthy, unchanged service running.

## 0.4.0

- Ledger binding: a git-tracked ledger is bound to its repository, not its path. A ledger whose recorded root differs from `PROJECTROOT` now loads when the git toplevel equals `PROJECTROOT` and the exact ledger path is committed in `HEAD` (or in `MERGE_HEAD` during a merge). That committed copy must validate for the same `user_id`, share the working metadata row, and its rows must be a prefix of the working rows. An index entry alone, or a copied or forged file at a tracked path, never binds. The check uses read-only `git` subprocesses with timeouts. No relocation row is written and the metadata row format is unchanged, so older controllers keep the path-only binding (they still refuse such a clone, as before). Untracked, non-git and below-toplevel ledgers still fail closed.
- Add opt-in ledger git sync so model-perf learning survives across fresh cloud containers and parallel threads: `performance.py sync [--push]`, `performance.py reconcile`, and `Engine.sync` / `Engine.reconcile`. Sync is enabled by `OPTIMAX_SYNC=1` or by consent saved with `on --scope project|user --sync`. `OPTIMAX_SYNC=0` and `OPTIMAX_AUTOACTIVATE=0` make it a reported no-op, and without opt-in it reports `sync_disabled`. The default policy is the single constant `SYNC_DEFAULT = "opt-in"`. Sync refuses detached HEAD, `main`/`master`/`trunk`/`release/*` and `OPTIMAX_SYNC_PROTECTED` globs. It also refuses the default branch, whether named by the local `origin/HEAD` or, with `--push`, by the remote itself (`ls-remote --symref`). An unset `origin/HEAD` refuses commit-only sync with `default_branch_unknown`. Sync validates the ledger under its lock. It then commits only the exact ledger path (`git add -f`, `git commit --only` with `:(literal)` pathspecs), leaves other staged changes staged, and restores the ledger and its index entry if a later step fails. It never bypasses hooks. Environment `core.hooksPath`, `include.*` and `includeIf.*` entries are removed. Sync refuses with `hooks_overridden` when `core.hooksPath` still comes from command-scope configuration or from an inherited custom `GIT_CONFIG_GLOBAL`. The branch name comes from `symbolic-ref HEAD` without `--short`, so a same-named tag cannot hide `main` or corrupt the push refspec. `--push` fetches the remote's default branch, reconciles, and pushes `HEAD` to the current branch without force. It retries only network-looking failures on git's own error lines (2, 4, 8 and 16 seconds), never rejections, hook refusals, HTTP 4xx or a timed-out push. The first sync of a ledger returns a fixed `publication_notice`: user id, session ids, model ids and scores become git history.
- Reconcile ("main wins, replay ours"): when the default branch's ledger is not a prefix of ours, main's rows are kept first and our rows after the common prefix are replayed through the controller's own validation. Completed pairs go in, re-anchored to main's current epoch when only the epoch differs (same rung, exact model, model map and effort, for example both threads starting the same track). Re-anchoring also requires an epoch unknown to main and the same previous epoch, so an earlier visit to a rung never joins a later one. Their assessments are re-recorded through the normal path, so eligibility, exclusions and transitions are recomputed. True mismatches, such as another rung after a promotion on main or another model, are dropped and counted. Every session's on/off rows that validate are kept, so earlier sessions' runs replay, and the current session's in-flight reservations are kept. A ledger conflict while merging the default branch into a thread branch is resolved by `sync`, which stages the ledger. Conclude the merge with `git commit --no-edit` and run `sync --push` again.
- Activation: the activation-v1 consent record is unchanged. `on --scope project|user --sync` stores sync consent in a separate file that 0.3.x readers never open: `sync.local.json` beside the project preference, or `sync.json` beside `$OPTIMAX_PREFS_PATH` or in `~/.optimax/`. Older resolvers therefore give the same result for every layer. `off --scope` and `clear-default` remove it. `resolve` adds `sync`.
- Contract: when sync is enabled, the Orchestrator runs `sync` after each successful assessment and `sync --push` once before its final reply or its own push. Hooks stay read-only, with no git side effects. Cloud guidance adds `OPTIMAX_SYNC=1` alongside `OPTIMAX_DEFAULT` and `OPTIMAX_USER`.

## 0.3.1

- Fix: Codex ignored the Optimax `SessionStart` hook. When a plugin has a root `plugin.json` (the agent-plugins.org portable manifest), Codex uses that file and ignores both `hooks/hooks.json` and any `hooks` field in `.codex-plugin/plugin.json`, so the hook never loaded (observed on Codex CLI 0.172.0). The root agent-plugins.org manifest is removed, `.codex-plugin/plugin.json` now declares `"hooks": "./hooks/hooks.json"` explicitly, and `build_release.py` refuses to build if a root `plugin.json` exists. The Claude manifest is unchanged apart from the version; Claude Code auto-discovers `hooks/hooks.json`, so it declares no `hooks` field (a duplicate declaration could double-load).
- Codex users must trust the Optimax hook once with `/hooks` after install or update; Codex skips untrusted plugin hooks silently.
- The 0.3.1 package itself has not yet been live-tested in Codex; see [Codex acceptance](docs/CODEX-ACCEPTANCE.md).

## 0.3.0 (prerelease)

- Add standing activation defaults. `on --scope project|user` and `off --scope project|user` save a per-user default (project: `.git/optimax/activation.local.json` inside the primary checkout's real `.git` directory, which git never transmits, or `.optimax/activation.local.json` with a `.gitignore` for a project root without one; user: `~/.optimax/activation.json` or `$OPTIMAX_PREFS_PATH`). Precedence is kill switch (`OPTIMAX_AUTOACTIVATE=0`), then project preference, then `OPTIMAX_DEFAULT`, then user preference. A saved default is consent to run the explicit activation flow, not an active session; an older activation policy version requires reconfirmation. A committed `.optimax/team.json` can only suggest a default and never enables Optimax.
- Add a read-only `SessionStart` hook (`hooks/hooks.json`, `skills/optimax/scripts/activation.py hook`). It writes nothing, never reads ledger contents, always exits 0, and emits fixed-template context. On startup/clear with a default on it tells the model to load the Optimax skill and run `on --source auto:<source>`; on resume/compact it emits a reminder to re-apply the enabled-session execution contract (see issue #2 below).
- Add `on --source explicit|auto:project|auto:env|auto:user`; `auto:*` is refused unless the resolved default is on and matches the requested source. Session events record the activation `source`, and `status` now reports `session_state`, `source` and the resolved `activation` default.
- Fix [issue #3](https://github.com/alo-exp/optimax/issues/3): the controller scripts (`performance.py`, `work_breakdown.py`) no longer rely on the script directory being on `sys.path` and run under `python3 -I` and `-P` (including `--help`).
- Fix release-build rollback when a replaced archive reuses its predecessor's inode: promotion now compares identity plus content digest before restoring a backup.
- Mitigate (not enforce) [issue #2](https://github.com/alo-exp/optimax/issues/2): on resume and compact the hook emits a reminder to check `status` and re-apply the enabled-session execution contract. It fires when a standing default is on or when the project has an Optimax ledger directory (`PROJECTROOT/model-perf/` exists; existence check only, never listed or read), even if the user ID is unknown (the command then uses a `<user>` placeholder). It is conditional context, not enforcement; compliance depends on the model following it. No Executor/Advisor checkpoint wording changed.
- Review fixes: project preferences now record the canonical primary `root` and are ignored (`foreign_pref`) when copied from another checkout, lack `root`, or (POSIX) are not owned by the current uid. The owner check applies to project preferences only, because user preferences may live on mounts such as `/mnt/project-files` that another uid owns. An existing but invalid project preference blocks lower layers instead of falling through (a valid project `off` still wins), and the hook never emits the activation and reconfirmation paragraphs together. The kill switch also suppresses the reconfirmation notice. The resolved `user_id` comes from the winning layer only.
- Review fixes: `on --source auto:*` is refused (no ledger write) when the session already has an `on` or `off` state; the Codex `AGENTS.md` fallback now activates only if `status` shows session_state unset. `.optimax` symlinks or non-directories are refused for writes and clears, an existing `.gitignore` keeps its mode when appended, and an un-ensurable `.gitignore` line is reported as `gitignore_warning`.
- Preference location and binding: a project with a real `.git` directory keeps its preference at `.git/optimax/activation.local.json` (worktrees use the primary's `.git`), so a committed or cloned file can never supply one and a `.optimax/activation.local.json` file never applies there. A project root without `.git` keeps `.optimax/activation.local.json` (git-ignored) and additionally binds the root directory's device and inode (`root_id`), so a forged file with the expected path is `foreign_pref`. A symlinked `.git/optimax` is refused like `.optimax`. After a write, `write_default` re-resolves and reports `default_not_applied_warning` (with the resolve reasons) when the saved record is not the one that applies. `team.json` stays in `.optimax/`.
- A stale, copied, moved or corrupt project preference still blocks all defaults (fail safe), but the startup/clear hook now says so in one fixed line and names `on|off --scope project` and `clear-default`.
- Review fixes: `on|off --scope` validates the preference target before taking the ledger lock, so a bad target changes nothing; a write failure after the commit returns exit 0 with `activation_default_error`. The activation text now names `--platform <claude|codex>`, marks `--complexity` (`low|medium|high|super_high`) and `--instruction-context` (a JSON object, normally omitted) as optional, and tells the model to run the check before answering the first request; a non-JSON `--instruction-context`/`--native-context` now fails with `--... must be a JSON object` instead of the raw parser message. The stop hint for `auto:env` names unsetting `OPTIMAX_DEFAULT`, `OPTIMAX_AUTOACTIVATE=0`, or `off --scope project`.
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
