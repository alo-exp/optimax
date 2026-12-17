# Optimax backlog: review findings for later releases

These come from the 0.7.6 release review. Each finding was triaged before it could be fixed. The ones listed here are real, but 0.7.6 does not fix them, for one of two reasons:

- **Deferred:** a genuine defect, but outside 0.7.6 scope. Either the code and docs are unchanged since 0.7.5, or the fix needs a feature or design change. These should be fixed in a later release, starting with 0.7.7.
- **0.7.6 Lows:** Low findings in code or docs that 0.7.6 changed. The owner decided on 2026-12-13 that 0.7.6 fixes only Critical, High and Medium findings, so these go to 0.7.7. None leads to a wrong action or a wrong result today.
- **Could do later:** triage rejected it as a 0.7.6 defect. No supported path reaches it, or it is a test or coverage extension and not a broken guarantee. It is still worth doing as hardening.

Findings rejected as plain false positives or duplicates are not listed.

Severity is the triaged severity: S1 Critical, S2 High, S3 Medium, S4 Low. Line numbers refer to the 0.7.6 integration tree (`claude/c34-int` at `f5478e2`) and may drift.

## Summary by severity

| Severity | Deferred | 0.7.6 Lows | Could do later | Total |
|---|---|---|---|---|
| S1 Critical | 0 | 0 | 0 | 0 |
| S2 High | 1 | 0 | 0 | 1 |
| S3 Medium | 13 | 0 | 0 | 13 |
| S4 Low | 17 | 109 | 5 | 131 |

The review reported four of the five "could do later" items as Medium. They are listed as Low here because they are hardening, not live defects.

## Deferred (fix in a later release)

### D1. Codex alias fold silently drops dict sub-tables (S3)

- **Where:** `skills/context-stack/scripts/stack_hosts.py:802-803`, `:811-812`; `skills/context-stack/scripts/stack_toml.py:548`
- **Trigger:** A Codex alias table such as `[mcp_servers.lean-ctx]` has a dict-valued sub-table (for example `[mcp_servers.lean-ctx.tools.ctx_shell] approval_mode = "approve"`), and `wire` folds the alias into `leanctx`.
- **Problem:** `carry` leaves out dict values, and then `remove_server` deletes every sub-table of the alias. The user's settings are lost, while the note still says "env and options carried over". The Claude-side `_fold_entry` (`stack_hosts.py:492-493`) does carry dict values. Confirmed by replay.
- **Why deferred:** The code and note are the same in 0.7.5 (`stack_hosts.py:606,615`).
- **Fix:** Carry dict-valued sub-tables as `_fold_entry` does, or warn and reword the note when sub-tables would be dropped. Add a Codex fold test with an alias sub-table.

### D2. Plan shows a false all-additions diff for a non-UTF-8 `.env` (S3)

- **Where:** `skills/context-stack/scripts/stack.py:1579` (`before = read_text(...)`), `:165-169`, `:350`
- **Trigger:** `~/.agentmemory/.env` contains a non-UTF-8 byte (for example `BAD=\xff`), then `stack.py --platform claude plan --tools agentmemory` (or `wire`).
- **Problem:** `read_text` returns `None` on a decode error, so the plan shows `@@ -0,0 +1,N @@`, as if the file were new. The apply step does keep the original bytes (`_read_lossless`), so the user approves a change based on a misleading diff. Reproduced.
- **Why deferred:** 0.7.5 has the same strict read and the same `before` path (`stack.py:76-80,981`).
- **Fix:** Build the diff's `before` text losslessly (surrogateescape, displayed safely), or hide the diff when the file exists but is not UTF-8. Add a test with an invalid byte in `.env`.

### D3. Multi-line `execute_allowed_languages` blocks the lean-ctx opt-in (S3)

- **Where:** `skills/context-stack/scripts/stack.py:960-961` (`_set_toml_key`), `:1051-1055`; docs at `skills/context-stack/SKILL.md:87`, `site/content/docs/context-stack.md:88`
- **Trigger:** `config.toml` has a valid multi-line array (`execute_allowed_languages = [\n  "python",\n]`), then `wire --tools leanctx --yes --opt-in leanctx_execute_languages`.
- **Problem:** `_set_toml_key` refuses multi-line values, so the opt-in is blocked. The docs promise a union that keeps the existing entries and every other byte, and do not mention this limit.
- **Why deferred:** The code and docs are the same in 0.7.5 (`stack.py:434-435`, `SKILL.md:79`).
- **Fix:** Replace the multi-line array span with the single-line union literal (scan the value with `stack_toml._scan_value`, keep any trailing comment). Otherwise, document the limit and the workaround of collapsing the array to one line. Add a test with a multi-line array.

### D4. `native_context` with `active=false` and an empty pair raises instead of returning the baseline (S3)

- **Where:** `skills/optimax/scripts/session_policy.py:52-57`; docs at `skills/optimax/references/calculator.md:165`
- **Trigger:** `orchestrator_recommendation("codex", "high", {"mode": "codex-ultra", "active": False, "model_id": "", "effort": ""})`. This is also reachable through `on --native-context`.
- **Problem:** The emptiness check runs whatever `active` is, so it raises `ValueError` before the `active is False` return. The docs say `False` returns the ordinary baseline. Reproduced.
- **Why deferred:** The code and docs are the same in 0.7.5 (`calculator.md:113`). Leaving out the pair is a workaround.
- **Fix:** Run the emptiness check only when `active is not False`. Add a test that `active=False` with an empty pair returns the baseline.

### D5. `sync --push` commits without reconciling when fetch fails, and reports `push_failed` (S4)

- **Where:** `skills/optimax/scripts/performance.py:3583-3590`, `:3601-3628`, `:3638-3641`; docs at `skills/optimax/references/calculator.md:136`, `:140`
- **Trigger:** `sync --push` on a permitted branch with a changed ledger while `git fetch origin` fails, for example on a DNS or connection error.
- **Problem:** The reconcile block is skipped, but the local commit still goes ahead, and the status is `push_failed`, which the docs define only for a failed push after a commit. Reasons carry `fetch_failed`, and the next sync reconciles, so no data is lost.
- **Why deferred:** The code is the same in 0.7.5 (`performance.py:1986-2021`), and it misleads no one in practice.
- **Fix:** Refuse before the commit when `push` is set and the fetch failed (`status="refused"` with `fetch_failed`). Otherwise, keep the commit, report `fetch_failed` without `push_failed`, and document the skipped reconcile.

### D6. A malformed context-stack manifest is silently replaced, losing hand-set entries (S3)

- **Where:** `skills/context-stack/scripts/stack_runtime.py:290-295` (`_read_json`), `:546-555`, `:572` (`plan_manifest`), `:693`, `:710-715` (`ensure_manifest`)
- **Trigger:** The manifest file exists but is not valid JSON (for example after a hand edit with a trailing comma), and any command that plans or ensures the manifest runs.
- **Problem:** `_read_json` returns `{}` for a malformed file, so the planner treats it as empty and the writer replaces it. No backup copy is kept and nothing warns the user, so hand-set entries are lost.
- **Why deferred:** 0.7.5 behaves the same (`stack_runtime.py:185-191`, `:363-372`, `:513-520`), and 0.7.6 makes no claim about it.
- **Fix:** Tell "missing" apart from "malformed". On a malformed file, refuse with a clear message, or keep a timestamped copy before rewriting. Add a test with an invalid manifest.

### D7. README lists six context-stack commands; the CLI has ten (S4)

- **Where:** `README.md:131` (docs); `skills/context-stack/scripts/stack.py:51` (`COMMANDS`)
- **Problem:** The README sentence names six commands while `COMMANDS` defines ten, so readers miss the others. Nothing listed leads to a wrong action.
- **Why deferred:** The sentence and `COMMANDS` are unchanged from 0.7.5 (`README.md:120`, `stack.py:41`).
- **Fix:** List all ten, or point to `stack.py --help` instead of listing them. A doc test that compares the README list with `COMMANDS` would keep them in step.

### D8. Context-stack atomic writes do not retry `os.replace` on Windows (S4)

- **Where:** `skills/context-stack/scripts/stack_write.py:57` (`atomic_write`, reached from `stack_runtime.py:693`)
- **Problem:** A single `os.replace` with no retry can fail when another process briefly holds the target open on Windows (a virus scanner, an indexer). The failure is loud and recoverable: a failed default save is reported as `activation_default_error`.
- **Why deferred:** It matches 0.7.5's prefs writer (`activation.py:569`), and the 0.7.6 replace retry is documented only for the ledger (`CHANGELOG.md:197`).
- **Fix:** Reuse the ledger's bounded replace retry in `atomic_write`. Add a test that makes the first replace raise `PermissionError` and checks that the second succeeds.

### D9. README's site-test steps omit the Playwright browser install (S4)

- **Where:** `README.md:224`; the full sequence is at `docs/GITHUB-PAGES.md:32`
- **Trigger:** A contributor follows the README to run the site's end-to-end tests on a fresh machine.
- **Problem:** The README leaves out `npx playwright install chromium`, so the first run fails until the browser is installed.
- **Why deferred:** The sentence is the same in 0.7.5 (`README.md:211`), and 0.7.6 does not claim to fix it.
- **Fix:** Add the install step, or point to `docs/GITHUB-PAGES.md`.

### D10. `verify` warns about leftover env entries that `_decide` trimmed (S3)

- **Where:** `skills/context-stack/scripts/stack.py:2315-2319`; trimming at `stack.py:1476-1477`, `stack_hosts.py:271-278`
- **Trigger:** Running the context-stack `verify` after a wire step trimmed the host's env.
- **Problem:** `verify` compares the full env, so it can warn about entries that were deliberately trimmed.
- **Why deferred:** Both sides are unchanged from 0.7.5, so this is pre-existing behaviour.
- **Fix:** Compare against the trimmed env that `_decide` produces.

### D11. Team sync reads a clean autocrlf checkout as team-modified on Windows (S2)

- **Where:** `skills/optimax/scripts/performance.py:917`
- **Trigger:** A Git for Windows checkout with `core.autocrlf=true`, team sync on.
- **Problem:** The check compares the LF blob with the CRLF working file, so an unchanged file reads as `team_modified` and sync is silently off.
- **Why deferred:** The same comparison is in 0.7.5 (`performance.py:468`). 0.7.6 only changed the toplevel `same_path` check.
- **Fix:** Normalise line endings (or ask git with `git diff --quiet`) before comparing. Add a Windows autocrlf test.

### D12. DESIGN-SYSTEM.md overstates slug parity (S4)

- **Where:** `site/DESIGN-SYSTEM.md:135`; `site/scripts/content.mjs:47`
- **Trigger:** Reading the design-system notes on heading anchors.
- **Problem:** The parity claim is inaccurate: the slugger also reserves layout ids. The build still catches broken anchors.
- **Why deferred:** The text is unchanged from 0.7.5, where the slugger already reserved layout ids.
- **Fix:** Reword the claim to match the slugger.

### D13. build_release.py shows tracebacks for its documented refusals (S4)

- **Where:** `build_release.py:186-190`
- **Trigger:** Any documented build refusal.
- **Problem:** `main()` lets the refusal escape as a traceback. The exit code is non-zero and the last line is actionable.
- **Why deferred:** The same unhandled `main()` and refusals exist in 0.7.5 (`build_release.py:175-179`).
- **Fix:** Catch the refusal type in `main()` and print one line.

### D14. Conflicting-hook removal runs on the opt-in alone after the wire plan returns early (S3)

- **Where:** `skills/context-stack/scripts/stack.py:1846-1848`, with the early return at `stack.py:1415-1417`; doc side `skills/context-stack/SKILL.md:18`
- **Trigger:** `remove_conflicting_hooks` is opted in and `build_wire` returns before planning the gate diffs.
- **Problem:** `execute_wire` step 4 still runs on the opt-in alone, so it acts without a planned diff.
- **Why deferred:** The same code exists in 0.7.5 (`stack.py:822-824`, `:1133`) and SKILL.md:18 is unchanged.
- **Fix:** Gate step 4 on a planned diff as well as the opt-in, and add a test for the early-return path.

### D15. The registry hint scans only the last 6 lines of output (S3)

- **Where:** `skills/context-stack/scripts/stack.py:2418`, window set at `stack.py:2415` and `stack.py:2488-2491`; doc side `skills/context-stack/SKILL.md:89`, `site/content/docs/context-stack.md:146`, `INSTALL.md:107`
- **Trigger:** An installer prints the registry error more than 6 lines before the end.
- **Problem:** REGISTRY_UNREACHABLE is missed and the generic failure shows instead.
- **Why deferred:** Unchanged from 0.7.5 (`stack.py:1542`, `:1605`); the doc sentence is also in 0.7.5.
- **Fix:** Scan the whole captured output, or a larger bounded window.

### D16. INSTALL.md omits two steps of the runtime-file search order (S4)

- **Where:** `INSTALL.md:108`; code side `skills/context-stack/scripts/stack_runtime.py:188-202`
- **Trigger:** Reading the install docs on Windows or with XDG_DATA_HOME set.
- **Problem:** The sentence leaves out the LOCALAPPDATA/APPDATA and XDG_DATA_HOME steps at `stack_runtime.py:195-201`. Migration still finds the file.
- **Why deferred:** The sentence is identical to 0.7.5 `INSTALL.md:67`.
- **Fix:** List the full search order.

### D17. site/build.js exits 0 silently when called through a symlinked directory (S4)

- **Where:** `site/build.js:204`
- **Trigger:** Running the build by absolute path through a symlinked directory.
- **Problem:** The main-module check fails, so nothing builds and the exit code is 0. `npm run build` works.
- **Why deferred:** The check is identical to 0.7.5 `site/build.js:164`. Revised from S3 to S4 in triage.
- **Fix:** Compare real paths in the main-module check.

### D18. A user-interrupted Claude helper reads as resumed, not incomplete (S3)

- **Source:** `fh/F-P2b-1`
- **Where:** `skills/optimax/scripts/receipt.py:166-176` (`_claude_is_prompt`), `:425-427`; docs at `skills/optimax/references/platforms.md:138`, `:144`
- **Trigger:** `receipt.py claude --agent-id ID --session-id SID` for a helper whose transcript holds the "[Request interrupted by user]" record Claude Code writes on an interrupt (no `isMeta`, no `origin`). Seen on Claude Code 2.1.295 to 2.1.336.
- **Problem:** The interrupt marker counts as a second prompt, so the receipt fails with `resumed` (exit 3) instead of `incomplete` (exit 5). The docs name only two ways a continuation is detected, and an interrupt is neither. Reproduced.
- **Why deferred:** `receipt.py:175` is unchanged from 0.7.5 (`receipt.py:102`), and the 0.7.6 segment rework made no claim about interrupt markers.
- **Fix:** Do not count the host's interrupt marker as a prompt, so the run falls through to `incomplete`. Add a receipt test with the marker record.

### D19. A traverse-only ancestor directory makes readable instruction files read as errors (S3)

- **Source:** `fh/F-P2b-3`
- **Where:** `skills/optimax/scripts/instruction_audit.py:71`, `:75` (`_safe_open`); docs at `skills/optimax/references/calculator.md:169`, `:171`
- **Trigger:** `instruction_audit.py` (or the audit inside every `on`) on macOS or Linux, from a working directory with an ancestor the user may traverse but not list (mode `0711` or `0311`), such as a `0711` `/home` on a shared host.
- **Problem:** Each ancestor is opened with `O_RDONLY | O_DIRECTORY`, which needs read permission, not just search permission. The open fails with `EACCES`, so every `CLAUDE.md` or `AGENTS.md` below it gets `read_status: "error"` and is never scanned, though the user can read it. The docs allow unreviewed candidates only when the platform lacks the primitives. Reproduced.
- **Why deferred:** The opens are unchanged from 0.7.5 (`instruction_audit.py:58`, `:61`).
- **Fix:** Open ancestors with `O_PATH` or `O_SEARCH` where the platform has it, or fall back to a search-only walk. Add a test, gated on a non-root uid, with a `0o311` ancestor over a readable `CLAUDE.md`.

### D20. The agentmemory `connect` step runs again on the second wire (S4)

- **Source:** `fh/F-P3-8`
- **Where:** `skills/context-stack/scripts/stack.py:1564` (receipt key), `:1557-1558`, `:623-626` (`cli_path`), `:1814`
- **Trigger:** agentmemory installed the usual npm way, where `bin/agentmemory` is a symlink to `.../dist/cli.mjs`. Run `stack.py --platform claude wire --tools agentmemory --yes` twice.
- **Problem:** The post-install receipt key is the argv string. The first wire uses the `PATH` spelling and the second uses the manifest's resolved `cli.mjs` path, so the key differs and `connect` runs once more, though host commands should run on first wiring only. Reproduced. Reported as S3; the verifier and triage set it to S4, because it repeats only once and no doc promises once-only.
- **Why deferred:** The argv-string key is the same in 0.7.5.
- **Fix:** Key the receipt on the command's resolved real path, or on the tool and step name. Add a test with a symlinked `agentmemory` on `PATH` that expects `connect` exactly once.

### D21. Two site test files crash on a CRLF checkout (S3)

- **Source:** `fh/F-P4b-1`
- **Where:** `site/tests/workflow.test.js:8` (also `:12`, `:13`, `:20`, `:21`, `:28`, `:31`); `site/tests/external-docs.test.js:230`
- **Trigger:** Windows with Git for Windows' default `core.autocrlf=true`, so `.github/workflows/pages.yml` is checked out with CRLF (the repo has no `.gitattributes`). Then `cd site && npm ci && npm test`.
- **Problem:** The regexes hard-code `\n` after a token, `match()` returns null on CRLF text, and the top-level destructuring throws, so the whole file fails before any test runs. The build itself already accepts CRLF (`site/scripts/content.mjs:97`, `:180`).
- **Why deferred:** The regexes are unchanged from 0.7.5.
- **Fix:** Use `\r?\n` in these regexes, or add a `.gitattributes` rule that pins `*.yml` to `eol=lf`. Add a test that parses a CRLF copy of `pages.yml`.

### D22. The Help sync table puts `kill_switch` and `sync_off` under "`sync_disabled` first" (S4)

- **Source:** `fh/F-P4b-3`
- **Where:** `site/content/help/troubleshooting.md:182` (rows at `:186`, `:187`); code `skills/optimax/scripts/activation.py:563-567`, `:586`; docs `skills/optimax/references/calculator.md:110`
- **Trigger:** `OPTIMAX_AUTOACTIVATE=0` or `OPTIMAX_SYNC=0` set, then `performance.py ... sync`, and the user compares the output with the "When sync is simply off" table.
- **Problem:** The code returns `kill_switch` or `sync_off` on its own. `sync_disabled` is only the fall-through reason, as `calculator.md:110` says. The table's first two rows never appear as written.
- **Why deferred:** The table is unchanged from 0.7.5.
- **Fix:** List `kill_switch` and `sync_off` as their own reasons, as `calculator.md:110` does. Add a doc test against the calculator order.

### D23. The website docs say contract breaks fail the build, but four contract rules are not checked (S4)

- **Source:** `fh/F-P4b-7`
- **Where:** `site/content/docs/website.md:39`; code `site/scripts/content.mjs:108-109`, `:200-207`, `:283`, `:306-310`; contract `site/content/CONTRACT.md:21`, `:24-26`
- **Trigger:** A contributor adds a page with two headings of the same text, an `order` outside the documented range, a fenced block with no language, or raw HTML, and relies on `npm run build` to catch it.
- **Problem:** The build passes all four, though `CONTRACT.md` states each rule as mandatory and `website.md:39` says contract breaks fail the build.
- **Why deferred:** The checks and the claim are unchanged from 0.7.5.
- **Fix:** Enforce the four rules in `content.mjs`, or say which rules the build checks. Add four must-fail fixtures to the contract test group in `content.test.js`.

### D24. Ledger docs present purpose as optional beside complexity and needed (S3)

- **Source:** `r2exh/F-C4-2`
- **Where:** `site/content/docs/ledger-and-controller.md:35`; `skills/optimax/scripts/performance.py:2744`
- **Problem:** The when-known wording presents purpose, complexity and needed as independently optional. The code refuses complexity or needed without purpose, which the site wording permits.
- **Why deferred:** The wording and the refusal are both unchanged from 0.7.5, and 0.7.6 does not claim to address them.
- **Fix:** State that complexity or needed true requires purpose. Add a doc test asserting line 35 states the requirement.

### D25. Site docs overstate that older controllers cannot read a relocated ledger (S4)

- **Source:** `r3emd/F-C3-1`
- **Where:** `site/content/docs/ledger-and-controller.md:78`; `tests/fixtures/controller/v075/performance.py:751`
- **Problem:** The sentence at line 78 says older controllers cannot read a relocated ledger. The 0.7.5 fixture follows same-syntax relocations, so the claim overstates the limit and only makes users more cautious.
- **Why deferred:** The sentence is unchanged from 0.7.5, and overstating the limit leads nobody to a harmful action.
- **Fix:** Qualify the claim to other-system path syntax roots, as calculator.md:61 does. Extend the doc test to assert the qualification on both site pages.

### D26. Verification docs show bare python commands without the -B flags (S4)

- **Source:** `r3ehi/F-P4a1-3`
- **Where:** `docs/VERIFICATION.md:177`
- **Problem:** Lines 177 and 178 omit the -B and -I -B flags. The build script and the test bootstrap disable bytecode, so the bare commands work and write nothing.
- **Why deferred:** The lines are unchanged from 0.7.5, and the bare commands work due to the in-process flags.
- **Fix:** Show the -B test form and the -I -B build form. Extend the owned-docs test to include docs markdown or assert the flags in this file.

### D27. README stack example omits the -I and -B flags (S4)

- **Source:** `r3ehi/F-P4a1-4`
- **Where:** `README.md:140`; `skills/context-stack/scripts/stack.py:35`
- **Problem:** Line 140 omits both flags. stack.py sets sys.dont_write_bytecode itself, so nothing wrong happens on that path.
- **Why deferred:** The line is unchanged from 0.7.5 and stack.py sets sys.dont_write_bytecode itself.
- **Fix:** Change the example to the -I -B form. Add a doc test requiring -I -B for stack.py calls in README.md.

### D28. Context-stack skill command form omits the -B flag (S4)

- **Source:** `r3ehi/F-P5-3`
- **Where:** `skills/context-stack/SKILL.md:32`; `skills/optimax/SKILL.md:129`
- **Problem:** Line 32 shows python3 -I without -B. stack.py sets sys.dont_write_bytecode itself, so the mismatch with the optimax SKILL.md:129 form causes no wrong behaviour.
- **Why deferred:** The form is unchanged from 0.7.5 and stack.py sets sys.dont_write_bytecode itself.
- **Fix:** Add -B to the documented command form. Add a docs test asserting every documented python3 -I command also carries -B.

### D29. Install stack examples omit the -B flag (S4)

- **Source:** `r3exh/F-P4a1-2`
- **Where:** `INSTALL.md:88`; `skills/context-stack/scripts/stack.py:35`
- **Problem:** The INSTALL.md:88 to 93 block uses python3 -I without -B. stack.py sets sys.dont_write_bytecode itself, so nothing goes wrong.
- **Why deferred:** The lines match 0.7.5 and stack.py sets sys.dont_write_bytecode itself, the same handling as the deferred README omission.
- **Fix:** Change the block to the -I -B form. Add a doc check for variable-form stack calls requiring -I -B.

### D30. Diff headers keep a raw surrogate from a non-UTF-8 path (S3)

- **Source:** `r3exh/F-C2-1`
- **Where:** `skills/context-stack/scripts/stack.py:420`; `skills/context-stack/scripts/stack.py:427`
- **Problem:** Replay showed a raw surrogate path in the diff headers, which then fail UTF-8 encoding despite the escape promise at stack.py:432. Content lines are escaped, but the path label is not.
- **Why deferred:** 0.7.5 unified also built its label from the raw path, so this predates 0.7.6.
- **Fix:** Apply the surrogate escape to the label and headers too. Extend the unified tests with a surrogate path asserting an escaped, encodable diff.

### D31. Contributing setup omits the Python 3.9 floor (S4)

- **Source:** `r3emx/F-P5-2`
- **Where:** `site/content/docs/contributing.md:30`; `skills/optimax/scripts/work_breakdown.py:6`
- **Problem:** Line 30 says the code needs Python 3, omitting the 3.9 floor. The graphlib import already needed 3.9, so this is a pre-existing wording gap with no supported-path impact.
- **Why deferred:** The sentence is identical in 0.7.5 and graphlib already needed Python 3.9 there.
- **Fix:** Say Python 3.9 or newer in the setup section. Add a docs test asserting the floor is stated.

## 0.7.6 Lows (fix in 0.7.7)

Each was found by the 0.7.6 review in code or docs that 0.7.6 changed, and triaged as Low.

### L1. Codex dispatch docs name only `spawn_agent` (S4)

- **Where:** `README.md:70`, `INSTALL.md:123`; code `skills/optimax/scripts/dispatch_guard.py:201`
- **Problem:** The new guard also judges `collaborationspawn_agent` (CHANGELOG.md:82), but the docs name only `spawn_agent`. The unlisted spelling is still denied with guidance.
- **Fix:** Name both spellings in both files.

### L2. Pages docs omit the build's output-list file (S4)

- **Where:** `docs/GITHUB-PAGES.md:36`; code `site/build.js:109,183`
- **Problem:** Every build writes `.optimax-site-output.txt` into `site/dist`, but the documented output list leaves it out.
- **Fix:** Add the file to the list.

### L3. Pages docs say the build uploads "only site/dist" (S4)

- **Where:** `docs/GITHUB-PAGES.md:54`; `.github/workflows/pages.yml:74-81`
- **Problem:** The workflow also uploads `browser-failure-diagnostics` when a browser run fails.
- **Fix:** Mention the diagnostics artifact.

### L4. platforms.md quotes guard text the guard never prints (S4)

- **Also found by:** rung 5 (om/F-P2a-1).

- **Where:** `skills/optimax/references/platforms.md:36`; `dispatch_guard.py:1374-1375`
- **Problem:** The doc adds "or prepare a new run." to the quoted message. Preparing a new run does still work.
- **Fix:** Quote the message exactly, and give the extra advice outside the quote.

### L5. SKILL.md and policy.md list three hooks; there are four (S4)

- **Where:** `skills/optimax/SKILL.md:112`, `skills/optimax/references/policy.md:87`; `hooks/hooks.json:30-41`
- **Problem:** The fourth `UserPromptSubmit` hook is missing. The trust guidance (`platforms.md:82`, `policy.md:160`) correctly names four.
- **Fix:** List all four hooks.

### L6. Help pages still say "prerelease" (S4)

- **Where:** `site/content/help/faq.md:79`, `site/content/help/index.md:42`
- **Problem:** 0.7.6 switched `limits.md:81` to early-release wording (pinned by `tests/test_doc_commands.py:1636-1639`), but these two pages were not updated.
- **Fix:** Use the early-release wording and extend the doc test to these pages.

### L7. Contributing guide omits `run_identity.py` (S4)

- **Where:** `site/content/docs/contributing.md:15`; `build_release.py:29`
- **Problem:** The guide's list of shipped scripts leaves out the new `run_identity.py`.
- **Fix:** Add it to the list.

### L8. BOM marker scan exempts whole functions by token (S4)

- **Where:** `tests/test_bom_marker_scan.py:45-46`
- **Problem:** The exemption is a coarse heuristic. No shipped comparison evades it today.
- **Fix:** Exempt by exact expression instead of by function.

### L9. Dead `guarded()` helper and token heuristic in platform guard tests (S4)

- **Where:** `tests/test_platform_guards.py:765-770`, `:1417`
- **Problem:** `guarded()` is never called, and the inline heuristic in `offenders()` has no test showing it can be evaded. Symlinks are also covered by the AST sweep at `:1126`.
- **Fix:** Remove the dead helper, or make it the single check and test it.

### L10. Python floor loop is vacuous in a single-method run (S4)

- **Where:** `tests/test_python_floor.py:143-150`
- **Problem:** Run alone, the loop checks nothing. The full run includes the non-empty check at `:143-145`.
- **Fix:** Move the non-empty assertion into the same test as the loop.

### L11. `SpacedTemporaryPathTests` has no test method (S4)

- **Where:** `tests/test_platform_guards.py:719-738`
- **Problem:** The check only runs through `:738` in the full suite, so a direct class run reports zero tests.
- **Fix:** Give the class a `test_` method.

### L12. Resume/compact loop does not require a status line (S4)

- **Where:** `tests/test_activation_user.py:903-908`
- **Problem:** Presence is pinned elsewhere (`:863-867`, `:944`, `:960-969`), so no regression goes uncaught today.
- **Fix:** Assert the status line inside the loop.

### L13. BOM docs test skips whole paragraphs on an allowlist hit (S4)

- **Where:** `tests/test_bom_docs.py:42-43`
- **Problem:** A verifier replay found no false BOM claim hidden today, so this is a latent gap.
- **Fix:** Skip only the allowlisted sentence.

### L14. Cross-version test compares an expression with itself (S4)

- **Where:** `tests/test_performance_crossversion.py:335-336`
- **Problem:** The assertion cannot fail on content. Production is correct and the mutant is caught by another test.
- **Fix:** Compare against the expected value from the other version.

### L15. calculator.md promises hook output that is now redacted (S4)

- **Where:** `skills/optimax/references/calculator.md:134`; code `skills/optimax/scripts/performance.py:870-879`, `:3627`, `stack_redact.py:68-70`
- **Problem:** The doc says the hook's output appears in `detail`. 0.7.6 changed this to return only `<redacted>` or `EADDRINUSE`. Status and exit code are still correct.
- **Fix:** Say that `detail` holds a redacted summary.

### L16. Help pages give only one reason for the Stop block (S4)

- **Where:** `site/content/help/troubleshooting.md:86-88`, `site/content/help/limits.md:22`, `site/content/help/session-controls.md:121`; code `dispatch_guard.py:2223-2227`
- **Problem:** The pages name only the prepared-runs trigger, not the standing-default "never activated" block. That block prints the on/off commands itself, so nobody is misled.
- **Fix:** Name both triggers.

### L17. Context-stack install grants consent to every selected tool (S4)

- **Where:** `skills/context-stack/scripts/stack.py:1990-1991`, `:689`; doc `skills/context-stack/SKILL.md:46`
- **Problem:** SKILL.md (reworded in 0.7.6) says consent is granted only for a missing tool, but the code grants it to every selected tool. The grant is shown before approval.
- **Fix:** Make the doc match the code, or grant only for missing tools.

### L18. README still calls only policy v1 to v5 historical (S4)

- **Where:** `README.md:203`; code `skills/optimax/scripts/ladder.py:85`, `:158-166`
- **Problem:** v7 is current, so v6 is historical too. `README.md:86` states v7 correctly.
- **Fix:** Update the sentence.

### L19. Two more docs omit the standing-default Stop block (S4)

- **Where:** `site/content/docs/ledger-and-controller.md:106`, `site/content/help/glossary.md:65`; code `dispatch_guard.py:2223-2227`
- **Problem:** Same gap as L16, in two more places (`CHANGELOG.md:97` describes the block).
- **Fix:** Fix with L16.

### L20. Troubleshooting quotes a Codex Stop line the guard doesn't print (S4)

- **Where:** `site/content/help/troubleshooting.md:94`; code `dispatch_guard.py:1900`
- **Problem:** The quoted closing line differs from the real one, which says to wait for the run to finish before scoring. The action is the same.
- **Fix:** Quote the real line.

### L21. Native dispatch compares mode names exactly (S4)

- **Where:** `skills/optimax/scripts/native_dispatch.py:213-217`; docs `references/native-modes.md:21`, `references/calculator.md:73`
- **Problem:** 0.7.6 `assess` normalises spelling, but the validator compares raw finder output exactly, so a differently spelled mode is refused. The path is narrow.
- **Fix:** Normalise before comparing.

### L22. Codex denial tells the agent to copy the run_id (S4)

- **Where:** `skills/optimax/scripts/dispatch_guard.py:1474` (reached on Codex through `:1410` and `:1593-1604`); doc `skills/optimax/references/calculator.md:88`
- **Problem:** The 0.7.6 wording says to copy the run_id, which calculator.md contradicts. The same denial then gives the correct `ox_<12hex>` / task-name-marker fix (`:1602`, `:1618`), so it is wording only.
- **Fix:** Drop the run_id instruction on the Codex path.

### L23. CHANGELOG calls the Codex upgrade re-review untested (S4)

- **Where:** `CHANGELOG.md:552`; docs `README.md:184`, `INSTALL.md:76`
- **Problem:** The 0.7.6 entry says the re-review is expected but not tested and blames one content hash, which contradicts README and INSTALL. The same entry already says to re-trust after each upgrade.
- **Fix:** Align the entry with README and INSTALL.

### L24. Off-impossible message prints a repair command that refuses (S4)

- **Where:** `skills/optimax/scripts/performance.py:2357-2358`; doc `skills/optimax/references/calculator.md:69`
- **Problem:** For a mangled header (keep<1) the printed `doctor --repair` always refuses. The same message names the working move-aside or restore remedy.
- **Fix:** Drop the repair command when it cannot work.

### L25. calculator.md omits the hook's continuity exception (S4)

- **Where:** `skills/optimax/references/calculator.md:72`; code `skills/optimax/scripts/activation.py:1542-1544`
- **Problem:** The doc says the hook uses the same resolution with team sync on, but the hook asks the continuity question as CHANGELOG.md:284 intends. Only the doc is wrong.
- **Fix:** Mention the hook exception.

### L26. Competing-roots scan opens ledgers on startup (S4)

- **Where:** `skills/optimax/scripts/activation.py:1482-1489`; docs `calculator.md:57`, `policy.md:158`, `activation.py:8-9`
- **Problem:** The docs say startup runs without opening a ledger. Output is unchanged and nothing is written.
- **Fix:** Reword the docs, or scan without opening ledgers.

### L27. SKILL.md says the guard denies LeanCTX compressed views (S4)

- **Where:** `skills/optimax/SKILL.md:112`; `dispatch_guard.py:190`, `:2168`
- **Problem:** The guard denies only map and signatures. Other docs and the deny text qualify it.
- **Fix:** Name map and signatures.

### L28. Site docs omit two new modules (S4)

- **Where:** `site/content/docs/contributing.md:15` (`run_identity.py`), `site/content/docs/architecture.md:45` (`stack_write.py`)
- **Problem:** Both are packaged at `build_release.py:29`, `:36`. releasing.md has the full list.
- **Fix:** Add both modules.

### L29. Tests leave empty lock files in the real profile on Windows (S4)

- **Where:** `tests/test_performance.py:800-805` and other 0.7.6 fixtures; `performance.py:1086`
- **Problem:** CHANGELOG.md:39 claims lock isolation. No test result is wrong.
- **Fix:** Point the lock directory at the test home.

### L30. The review-ladder skill does not say the escape is denied for an unset session under a standing default ON (S4)

- **Where:** `skills/review-ladder/SKILL.md:41` (also `:10`, `:49`); code side `skills/optimax/scripts/dispatch_guard.py:1183-1187`
- **Problem:** The behavior is documented design (`calculator.md:102`) and the deny prints the remedy, but the new skill text omits it.
- **Fix:** Add one sentence naming the deny and the remedy.

### L31. The Optimax skill says a skipped activation "stays off" (S4)

- **Where:** `skills/optimax/SKILL.md:18`; code side `dispatch_guard.py:1183-1187`, `:2223-2227`
- **Problem:** Since the 0.7.6 standing-default bypass, the guard denies spawns and Stop blocks once. The guard is stricter than the text and prints a working remedy.
- **Fix:** Describe the standing-default case.

### L32. Site docs describe the Stop hook only by open prepared runs (S4)

- **Where:** `site/content/docs/architecture.md:79`, also `architecture.md:38`, `docs/index.md:18`, `docs/routing-policy.md:130`, `docs/roadmap.md:33`, `help/index.md:42`, `help/faq.md:79`, `help/what-is-optimax.md:31`, `help/limits.md:13`, `src/index.html:310`; code side `dispatch_guard.py:2223-2227`
- **Problem:** The pages omit the one-time block for an unset standing-default session. The block message names the fix.
- **Fix:** Add the one-time block to the Stop contract on each page.

### L33. The Python floor test can pass 3.12+ syntax that breaks on 3.9 (S4)

- **Where:** `tests/test_python_floor.py:147-150`, deny-list at `:62-124`
- **Problem:** A 3.12+ parser does not enforce `feature_version` for PEP 701 and PEP 646 syntax, and the deny-list has no rule for either. CHANGELOG.md:169 claims the floor test. Nothing breaks today, and the /usr/bin/python3 checklist catches it.
- **Fix:** Add deny rules for PEP 701 f-strings and PEP 646 star expressions, or parse on a 3.9 interpreter in CI.

### L34. test_path_identity leaves lock files in the real profile on Windows (S4)

- **Where:** `tests/test_path_identity.py:148-149` (also `:166`, `:173`, `:178`); `Respelled.setUp` at `:39-53`
- **Problem:** setUp never patches HOME or USERPROFILE, so Engine writes leave a lock file under the real profile (`performance.py:1085-1086`). Results stay correct.
- **Fix:** Patch HOME and USERPROFILE to a temp dir in setUp.

### L35. The agentmemory `.env` backup is not where INSTALL.md says (S4)

- **Source:** `fh/F-P3-10`
- **Where:** `skills/context-stack/scripts/stack_install.py:1492`; docs `INSTALL.md:104`; `stack.py:1839-1844`
- **Problem:** The old `.env` goes to a single `~/.agentmemory/.env.bak`, overwritten on each write and not listed in `result["backups"]`, while INSTALL.md says every edit is backed up under `~/.optimax/stack/backups/`.
- **Fix:** Back the `.env` up under `backups/<stamp>/` and list it, or name `.env.bak` in INSTALL.md.

### L36. README says the guard allows everything outside an on session, but a standing default denies (S4)

- **Source:** `fh/F-P4a1-1`
- **Where:** `README.md:72` (sibling `CHANGELOG.md:122`); code `skills/optimax/scripts/dispatch_guard.py:1183-1187`, `:2223-2227`
- **Problem:** With a standing default on and a session that never ran `on`, the guard denies `Agent` dispatches and blocks `Stop`. README never mentions this, INSTALL.md mentions it only for a stray ledger (`INSTALL.md:80`), and `CHANGELOG.md:122` still says the dispatch is allowed outside an on session. Reported as S3; the verifier set it to S4. L30 is the same gap in the review-ladder skill.
- **Fix:** Qualify the README sentence for a standing default, matching the deny text.

### L37. CHANGELOG quotes deny text that the guard never prints (S4)

- **Source:** `fh/F-P4a1-2`
- **Where:** `CHANGELOG.md:90`; code `skills/optimax/scripts/dispatch_guard.py:1622`
- **Problem:** The changelog quotes `advisor: omit tier` as deny text. The guard prints `For an advisor run use "role":"advisor" and omit "tier".`, and the quoted string appears nowhere else.
- **Fix:** Quote the real text. Add a doc test that each backticked deny literal in the newest entry is a substring of `dispatch_guard.py`.

### L38. The 0.7.6 known limits say the guard matches only Agent and Task (S4)

- **Source:** `fh/F-P4a1-3`
- **Where:** `CHANGELOG.md:554`; code `hooks/hooks.json:19`, `skills/optimax/scripts/dispatch_guard.py:325-338`
- **Problem:** The matcher also covers `SendMessage`, `spawn_agent`, `followup_task`, `send_message` and MCP names, as `CHANGELOG.md:76` in the same entry says.
- **Fix:** Reword the parenthetical to match `hooks/hooks.json`.

### L39. README's verification summary omits the December 2026 live re-test (S4)

- **Source:** `fh/F-P4a1-4`
- **Where:** `README.md:209`; contradicting `CHANGELOG.md:552`, `README.md:76`
- **Problem:** README says the live re-check of the 0.7.6 guard and `Stop` hook "is not yet recorded", while the changelog records it. The `docs/` records it points to stop at v0.6.0.
- **Fix:** Name the re-test in README and add a 0.7.6 section to `docs/VERIFICATION.md`.

### L40. The stack-line denial prints a Graphify build command without `GRAPHIFY_NO_AUTO_REFRESH=1` (S4)

- **Source:** `fh/F-P4a2-2`
- **Where:** `skills/optimax/scripts/dispatch_guard.py:691-693` (`_stack_reason`); docs `skills/review-ladder/SKILL.md:43`
- **Problem:** The review-ladder skill requires the variable for every Graphify build and update. Run verbatim, the printed command can refresh stale user-scope Graphify skill copies. Only Graphify's own skill files are at stake.
- **Fix:** Prefix the printed command with `GRAPHIFY_NO_AUTO_REFRESH=1`. Add a `_stack_reason` test.

### L41. The report template says the guard does not check each tool call (S4)

- **Source:** `fh/F-P4a2-4`
- **Where:** `skills/review-ladder/references/report-template.md:9`; code `skills/optimax/scripts/dispatch_guard.py:2156-2189`; compare `skills/optimax/references/calculator.md:91`
- **Problem:** Inside a recognised review the guard denies each agentmemory call and each LeanCTX `map` or `signatures` call. The template sentence is unqualified, unlike `calculator.md:91`. The opening sentence of `skills/review-ladder/SKILL.md:49` has the same wording.
- **Fix:** Scope the sentence to the stack line and point to the per-call checks.

### L42. A new site test fails on Windows accounts that cannot create symlinks (S4)

- **Source:** `fh/F-P4b-2`
- **Where:** `site/tests/output-safety.test.js:29`; rule at `site/content/docs/testing-and-verification.md:78`
- **Problem:** The test creates a directory symlink with no EPERM handling, so it fails instead of skipping, against the project's own rule for symlink tests.
- **Fix:** Skip on EPERM, or use a `'junction'` on win32.

### L43. The ledger docs say `--user auto` reads the id from an activation record (S4)

- **Source:** `fh/F-P4b-4`
- **Where:** `site/content/docs/ledger-and-controller.md:107`; code `skills/optimax/scripts/performance.py:3853-3858`, `:3979-3983`; docs `skills/optimax/references/calculator.md:72`
- **Problem:** `auto` uses the full resolve order that the same page states at line 52, and the activation record is only one step in it.
- **Fix:** Point to the resolve order at line 52.

### L44. The install help page dates team sync to 0.7.0 (S4)

- **Source:** `fh/F-P4b-5`
- **Where:** `site/content/help/install.md:92`; `CHANGELOG.md:786-788`; `site/content/help/what-is-optimax.md:59`
- **Problem:** Per-project team sync came in 0.6.0, as the changelog and the site's own version table say. The sentence was rewritten in 0.7.6.
- **Fix:** Say 0.6.0.

### L45. The site contract's example link points to a heading that no longer exists (S4)

- **Source:** `fh/F-P4b-6`
- **Where:** `site/content/CONTRACT.md:28`; code `site/scripts/content.mjs:220-223`
- **Problem:** `architecture-and-design.md#4-components` fails the build, because 0.7.6 renamed section 4 to "Kernel subsystems" (`docs/next/architecture-and-design.md:183`).
- **Fix:** Update the anchor. Add a test that resolves the contract's example links against the real sources.

### L46. Two dispatch-guard length bounds fail under a very long temp path (S4)

- **Source:** `fh/F-PXb-3`
- **Where:** `tests/test_dispatch_guard.py:890`, `:228`; `skills/optimax/scripts/dispatch_guard.py:1030-1031`
- **Problem:** On POSIX the deny text embeds the fixture root, so the absolute bounds fail once the root is about 370 characters (line 890) or 620 (line 228). The failure reports the long text truthfully.
- **Fix:** Bound the text net of the path, or run these tests from a short root as `long_root` does in `tests/test_activation_user.py:1469-1475`.

### L47. Four stack CLI tests pass vacuously on Python 3.9 and 3.10 (S4)

- **Source:** `fh/F-PXb-5`
- **Where:** `tests/test_stack_cli.py:1059`, `:2254`, `:3237`, `:4788`; decorator at `:30`; refusal at `skills/context-stack/scripts/stack.py:129`
- **Problem:** The tests run a Codex TOML write without `@needs_toml`. Without `tomllib` the command refuses with exit 2, so the assertions hold trivially. Python 3.11+ still checks the behaviour.
- **Fix:** Add `@needs_toml`, or assert the return code.

### L48. The docs call Explore and Plan read-only without saying they keep Bash (S4)

- **Source:** `rq/F-RQA-1`
- **Where:** `skills/optimax/references/calculator.md:87`; `skills/optimax/scripts/dispatch_guard.py:20-21`, `:196`
- **Problem:** `unscored (research)` and `unscored (native)` are allowed for Explore and Plan as read-only types, but those helpers keep Bash, so they can still write files unscored. 0.7.5 said so (`CHANGELOG.md:630`); no 0.7.6 doc does.
- **Fix:** Add the Bash caveat beside the read-only list in SKILL.md, calculator.md and platforms.md, and in the known limits. Add a doc test for it.

### L49. The trust docs do not say a restored plugin tree needs a re-trust (S4)

- **Source:** `rq/F-RQA-2`
- **Where:** `skills/optimax/references/platforms.md:82`; `INSTALL.md:76`
- **Problem:** Restoring a byte-identical plugin cache can still make Codex flag SessionStart as modified. The docs name only edits and upgrades as trust-loss triggers.
- **Fix:** Add one sentence: a restore, even byte-identical, may need a re-trust at the "Hooks need review" prompt and a new session. Add a doc test.

### L50. The Codex docs do not mention the second Enter that `$optimax` autocomplete needs (S4)

- **Source:** `rq/F-RQA-3`
- **Where:** `skills/optimax/references/platforms.md:82`; `INSTALL.md:18`
- **Problem:** On first use, choosing `$optimax` from autocomplete needs a second Enter before the skill runs. No doc says so; only the "Unnamed hook" half of the 0.7.5 finding was documented.
- **Fix:** Note the second Enter in the Codex activation section, next to the "Unnamed hook" note. Add a doc test.

### L51. The 0.7.6 headline says the finished-helper gap is closed, but pending helpers are still allowed (S4)

- **Source:** `rq/F-RQB-1`
- **Where:** `CHANGELOG.md:5`; residual at `CHANGELOG.md:542`; code `skills/optimax/scripts/dispatch_guard.py:1260-1266`
- **Problem:** Line 5 says 0.7.6 closes "messages sent to a finished helper". The guard denies only assessed or abandoned targets, and line 542 states that a follow-up to a finished but unassessed helper is allowed. The user-facing docs state the limit correctly.
- **Fix:** Qualify line 5 to assessed or abandoned helpers and point to the residual. Add a doc test that the two lines agree.

### L52. No test pins the Codex Sol model id in the platform docs (S4)

- **Source:** `rq/F-RQB-4`
- **Where:** `skills/optimax/references/platforms.md:58`; `tests/test_doc_commands.py`
- **Problem:** The text is correct today (`gpt-6.2-sol`), but nothing asserts it, so a regression to `gpt-6.1-sol` would pass the suite.
- **Fix:** Add a doc test that platforms.md names `gpt-6.2-sol` and the other dated ids, and not `gpt-6.1-sol`.

### L53. The first-dispatch placeholder example dropped out of the known limits (S4)

- **Source:** `rq/F-RQB-6`
- **Where:** `skills/optimax/scripts/dispatch_guard.py:1442` (pinned at `tests/test_dispatch_guard.py:811`); `CHANGELOG.md:535-586`
- **Problem:** On a session's first dispatch the deny text still shows `"<family>": "<model id>"` placeholders. 0.7.5 listed this as a known limit (`CHANGELOG.md:632`); the 0.7.6 list no longer does. The concrete example in `calculator.md:184-185` is a workaround.
- **Fix:** Fill the example from the host ladder on first dispatch, or restore the known-limit line.

### L54. Clearing the stack home does not reset ownership while a legacy receipt sits beside the config (S4)

- **Source:** `r2sl/F-C2-2`
- **Where:** `skills/context-stack/scripts/stack_hosts.py:1223`; `CHANGELOG.md:468`
- **Problem:** When the stack-home receipt is missing, the reader falls back to a legacy receipt beside the config, so clearing the stack home does not reset ownership as the changelog says. The sequence that reaches this is contrived.
- **Fix:** Say in the changelog that a legacy receipt beside the config is still read after the stack home is cleared, or stop the fallback once a stack home exists.

### L55. The calculator reference promises the graph build command whenever review tools are listed (S4)

- **Source:** `r2sl/F-C3-3`
- **Where:** `skills/optimax/references/calculator.md:91`; `skills/optimax/scripts/dispatch_guard.py:692-698`
- **Problem:** The reference says the build command is given whenever review tools are listed, but the guard emits it only when Graphify is listed. In the LeanCTX-only case the wording is wrong.
- **Fix:** Say the build command is given when Graphify is listed.

### L56. The review-ladder skill is stricter than the guard on an uninstalled Graphify (S4)

- **Source:** `r2sl/F-C3-4`
- **Where:** `skills/review-ladder/SKILL.md:43`; `skills/optimax/scripts/dispatch_guard.py:567-568`
- **Problem:** The skill says `graphify=unavailable` is denied while the manifest lists Graphify, but the guard skips manifest entries whose command is not installed. The skill only errs on the strict side.
- **Fix:** Say the denial applies when Graphify is installed and listed.

### L57. The fresh-v7 doc test does not cover the calculator reference (S4)

- **Source:** `r2sl/F-C3-5`
- **Where:** `tests/test_doc_commands.py:3195-3210`; `skills/optimax/references/calculator.md:175`
- **Problem:** The test's file tuple omits `calculator.md`, so deleting the fresh-v7 sentence at line 175 still passes because line 61 has the same words.
- **Fix:** Add `calculator.md` to the tuple and pin the sentence at its own location.

### L58. Troubleshooting overgeneralises where a guard denial sends the user (S4)

- **Source:** `r2sl/F-C4-1`
- **Where:** `site/content/help/troubleshooting.md:65`; `skills/optimax/scripts/dispatch_guard.py:1553-1561`
- **Problem:** The page says a denial always points to one route, but the guard diverts some denials to `status` or the request file. The denial prints the safe route itself, so nobody is misled.
- **Fix:** Say the denial names the route to take.

### L59. Troubleshooting omits the % fallback beside the user-id templates (S4)

- **Source:** `r2sl/F-C4-2`
- **Where:** `site/content/help/troubleshooting.md:126`, `site/content/help/install.md:107`, `site/content/docs/ledger-and-controller.md:108`; `skills/optimax/scripts/performance.py:1945-1952,1987-1991`
- **Problem:** The controller's messages already carve out the `%` fallback, but the troubleshooting page does not mention it.
- **Fix:** Add the fallback to the troubleshooting entry, matching install.md.

### L60. The site's review-ladder pages omit the Graphify write limits the skill requires (S4)

- **Source:** `r2sl/F-C4-4`
- **Where:** `site/content/docs/review-ladder.md:27`, `site/content/help/review-ladder.md:53`; `skills/review-ladder/SKILL.md:43`
- **Problem:** The pages leave out `GRAPHIFY_NO_AUTO_REFRESH=1` and the query-cache write limits. The skill text governs the supported path, so this is documentation only.
- **Fix:** Name both limits on the two pages, or link to the skill step.

### L61. The testing page says the doc tests only read documents (S4)

- **Source:** `r2sl/F-C4-6`
- **Where:** `site/content/docs/testing-and-verification.md:31`; `tests/test_doc_commands.py:882-885,1605-1609,1951-1964`
- **Problem:** Some doc tests run subprocesses, so "reads documents only" is not exact. The page's disclaimer about host compliance stays true.
- **Fix:** Say the doc tests read documents and run a few bundled commands.

### L62. Install page overstates standing-default denial without recorded user id (S4)

- **Source:** `r2sl/F-C4-3`
- **Where:** `skills/optimax/scripts/dispatch_guard.py:1163`; `site/content/help/install.md:107`
- **Problem:** The install page says a standing default ON denies every helper dispatch and blocks Stop. The code denies only on ON plus a safe recorded user ID, so the sentence overstates enforcement. Troubleshooting states the qualifier correctly.
- **Fix:** Qualify the install sentence to a standing default ON with a recorded user id. Add a doc test for the qualifier and a guard test with no recorded id.

### L63. Unknown Context Mode note is skipped once overlap tools are already hidden (S4)

- **Source:** `r2sl/F-C4-5`
- **Where:** `skills/context-stack/scripts/stack.py:1694`; `site/content/docs/context-stack.md:32`
- **Problem:** stack.py gates the unknown-state note on overlap names in the live list, so plan and wire print nothing once the tools are already hidden. This is contrary to the docs promise to name the unreadable config and the tools kept hidden. Behaviour stays correct and verify warns.
- **Fix:** Name the unreadable config and kept tools even when the live overlap list is empty, or qualify the website promise. Add a planning test with an unreadable host config and all overlap tools already hidden.

### L64. SYSTEMROOT substring skip can mask a scrubbed child env (S4)

- **Source:** `r2e0/F-C1-1`
- **Where:** `tests/test_platform_guards.py:1553`
- **Problem:** The scan skips a whole function if the substring SYSTEMROOT appears anywhere in its source, even in a comment or assigned to a different env dict. A scrubbed env lacking SYSTEMROOT passed to a child on Windows would be missed. Every current suite function passes SYSTEMROOT today, so no behaviour is broken.
- **Fix:** Check that SYSTEMROOT is carried into the specific env passed to the child call. Add cases for a comment-only mention and for assignment to a different dict, both of which must be flagged.

### L65. Request-file doc test passes from unrelated occurrences in the file (S4)

- **Source:** `r2e0/F-C3-1`
- **Where:** `tests/test_doc_commands.py:3346`; `skills/optimax/references/calculator.md:104`
- **Problem:** The test asserts the phrases across the whole calculator.md file. Deleting the request-file clause from the denial paragraph at line 104 still passes via occurrences elsewhere. The doc itself is correct today.
- **Fix:** Scope the test to the denial paragraph and assert both phrases there.

### L66. Lenient off backup is named from the requested spelling, not the owner (S4)

- **Source:** `r2el/F-C1-1`
- **Where:** `skills/optimax/scripts/performance.py:2498`; `skills/optimax/references/calculator.md:69`
- **Problem:** The new lenient-off path writes the backup through the requested-spelling engine instead of the owner engine, as doctor repair does. The backup name differs from the ledger name in calculator.md:69 only in letter case. ledger_backup still reports the true path.
- **Fix:** Route the lenient-off backup through checker as repair does. Add a case-variant damaged-ledger off test asserting the backup name uses the owner ledger spelling.

### L67. Py launcher doc test never checks the when-no-python3 condition (S4)

- **Source:** `r2el/F-C3-2`
- **Where:** `tests/test_doc_commands.py:353`; `skills/context-stack/SKILL.md:35`
- **Problem:** The new test asserts the launcher names file-wide and never checks the when-no-python3.x condition at SKILL.md:35. Removing that condition would still pass and leave an unconditional Windows direction.
- **Fix:** Scope the test to that sentence and assert the condition together with the launcher names.

### L68. Shell-safe doc test allows phrases detached from the shell-safe claim (S4)

- **Source:** `r2el/F-C3-3`
- **Where:** `tests/test_doc_commands.py:3354`; `skills/optimax/references/calculator.md:104`
- **Problem:** The test asserts the placeholder phrases independently over the whole file. Moving them away from the shell-safe claim in calculator.md or platforms.md would still pass.
- **Fix:** Assert both phrases occur in the same sentence or paragraph as shell-safe in each file.

### L69. Stop placeholder note can follow text with no placeholder left (S4)

- **Source:** `r2emd/F-C1-1`
- **Also found by:** round 2 XHigh rung (`r2exh/F-C3-2`).
- **Where:** `skills/optimax/scripts/dispatch_guard.py:1967`; `CHANGELOG.md:154`
- **Problem:** has_placeholder is computed from the untrimmed lines, and the note is appended after the drop loops may have removed every placeholder line. This contradicts the note semantics in CHANGELOG.md:154, where no placeholder means no substitution note.
- **Fix:** Recompute has_placeholder on the kept lines before appending the note. Add a test where placeholder lines are dropped and the note count is zero, and a case where one survives and the count is one.

### L70. Testing page credits test_session_policy with execution contract coverage (S4)

- **Source:** `r2emd/F-C4-2`
- **Where:** `site/content/docs/testing-and-verification.md:38`; `tests/test_performance.py:1049`
- **Problem:** The row edited in 0.7.6 credits test_session_policy.py with execution contract helpers it does not test. Those assertions are in test_performance.py. This is a cosmetic doc mismatch.
- **Fix:** Remove the execution contract claim from the test_session_policy.py row. Add a doc test asserting the row does not claim that coverage.

### L71. Doctor repair note names the backup from the requested spelling (S4)

- **Source:** `r2ehi/F-C1-2`
- **Where:** `skills/optimax/scripts/performance.py:2318`; `skills/optimax/scripts/performance.py:2353`
- **Problem:** Case-variant repair writes the backup under the owner spelling through checker, while the note names self.path.name, the requested spelling. The mismatch is letter case only on a case-insensitive disk, but the note names the wrong-case file.
- **Fix:** Build the note from the checker ledger name. Add a case-variant doctor repair test asserting the backup name appears in the note.

### L72. TOML rerun fallback differs from the found-on-PATH docs claim (S4)

- **Source:** `r2ehi/F-C3-1`
- **Where:** `INSTALL.md:84`; `skills/context-stack/scripts/stack.py:164`
- **Problem:** The fallback python3.11 at stack.py:164 differs from the INSTALL.md:84 claim that the rerun interpreter is found on PATH. The same refusal says to install Python 3.11 first, and running the fallback fails visibly with no side effect.
- **Fix:** Qualify the docs so the fallback is described as a name to install or probe when none is found. Add a test with an empty PATH asserting the rerun claim holds.

### L73. Ledger docs omit the abandoned exclusion from unverified_runs (S4)

- **Source:** `r2exh/F-C4-1`
- **Where:** `site/content/docs/ledger-and-controller.md:108`; `skills/optimax/scripts/performance.py:1879`
- **Problem:** Line 108, the 0.7.6 text for the new unverified_runs, omits the abandoned-run exclusion stated in performance.py:1879. It is an incomplete description that leads nobody to a wrong action.
- **Fix:** Add that an abandoned run is not listed, mirroring calculator.md:65. Add a doc test for the exclusion on this page.

### L74. Ladder docstring describes only v5 and v6 ladders, never the v7 default (S4)

- **Source:** `r2emx/F-C1-2`
- **Where:** `skills/optimax/scripts/ladder.py:36`; `skills/optimax/references/policy.md:97`
- **Problem:** The 0.7.6-edited docstring names v7 as the default, but its registry text describes only v5 and v6 ladders with design at index 4. It never describes the v7 ladders. This is incomplete docs with no wrong behaviour.
- **Fix:** Describe the v7 ladders and the design floor 0 in the docstring. Extend the ladder docstring test to assert the v7 design start.

### L75. Troubleshooting omits the abandoned exclusion from unverified_runs (S4)

- **Source:** `r2emx/F-C4-1`
- **Where:** `site/content/help/troubleshooting.md:122`; `skills/optimax/scripts/performance.py:1879`
- **Problem:** The 0.7.6-edited line 122 says every verified-false assessment is listed in unverified_runs, but abandoned runs are excluded. This is incomplete wording with no wrong behaviour.
- **Fix:** Add the abandoned-run exclusion, mirroring calculator.md:65. Add a doc test asserting the troubleshooting sentence carries it.

### L76. Escaped quote in a secret query value ends redaction and shows the tail (S4)

- **Source:** `r3e0/F-C2-1`
- **Where:** `skills/context-stack/scripts/stack_redact.py:29`; `skills/context-stack/SKILL.md:93`
- **Problem:** The quote stop at line 29 shows the tail after an escaped quote in a query value. The trigger needs a raw double quote, which is illegal unencoded in a URL query, so it is a malformed-input edge with no likely user path.
- **Fix:** Do not stop the hidden span at an escaped quote. Add a stack CLI test with an escaped-quote token asserting the tail is absent from the diff.

### L77. Plus-prefixed secret env line is left unmasked in diffs (S4)

- **Source:** `r3e0/F-C2-2`
- **Where:** `skills/context-stack/scripts/stack.py:245`; `skills/context-stack/SKILL.md:93`
- **Problem:** The secret env line pattern leaves a plus-prefixed TOKEN assignment unmasked despite the claim at stack.py:250 that no line is exempted by prefix. A plus-plus content line is not a valid dotenv assignment, so the consequence on a supported path is negligible.
- **Fix:** Allow repeated leading diff signs and a space before the secret name in the pattern. Extend the header-like content test with plus-plus and minus-space forms asserting the secret is absent.

### L78. Changelog headless bullet states denial without the root and user id limits (S4)

- **Source:** `r3e0/F-C3-2`
- **Where:** `CHANGELOG.md:583`; `skills/optimax/scripts/dispatch_guard.py:1210`
- **Problem:** CHANGELOG.md:583 says helper dispatch is denied without qualification. The next bullets at lines 584 and 585 state the recorded-user-id and root-only limits, so no reader is led to a wrong action.
- **Fix:** Qualify line 583 with from the root and with a recorded user id. Add a changelog doc test mirroring the line 585 test.

### L79. Both host gates are withdrawn when the shared settings file fails for one gate (S4)

- **Source:** `r3el/F-C2-1`
- **Where:** `skills/context-stack/scripts/stack.py:2186`; `CHANGELOG.md:475`
- **Problem:** Both gates claim settings.json and are withdrawn when apply adds it to failed_paths for a replacement missing at apply time. This needs the shared config to change mid-command. Hook removal applied, but both gates are withdrawn, contrary to CHANGELOG.md:475.
- **Fix:** Withdraw a gate on its own change outcome, not shared file membership alone. Extend the failing-gate test with a stale replacement case asserting the hook-removal gate is kept.

### L80. Triple-quoted disabled tool keeps stray quotes in the kept-tools note (S4)

- **Source:** `r3el/F-C2-2`
- **Where:** `skills/context-stack/scripts/stack.py:1189`
- **Problem:** The slice at line 1189 keeps two stray quotes on each side for a triple-quoted disabled_tools entry in the fallback added in 0.7.6. The result only feeds a note, which then lists a polluted tool name.
- **Fix:** Strip the triple quotes when slicing a multi-line string body. Add a no-tomllib test with a triple-quoted entry asserting the clean name appears in the note.

### L81. Placeholder reserve test cannot catch removal of the reserve (S4)

- **Source:** `r3emd/F-C1-1`
- **Where:** `tests/test_dispatch_guard.py:3075`; `skills/optimax/scripts/dispatch_guard.py:1979`
- **Problem:** The second shedding pass keeps the placeholder note even if the reserve at line 1979 is removed, so the assertions cannot catch that mutation. The case loses a line silently and no assertion checks it. This is static trace only.
- **Fix:** Assert the omitted-lines note in the direct case, or assert the surviving line set equals the reserved computation.

### L82. TOML literal URL secret tail leaks through the re-encoded basic string (S4)

- **Source:** `r3emd/F-C2-2`
- **Where:** `skills/context-stack/scripts/stack.py:312`; `skills/context-stack/scripts/stack_redact.py:29`
- **Problem:** The TOML view re-encodes a literal URL as a basic string, and the redactor stops the hidden value at the escaped quote, leaking the tail. This is contrary to the redactor comment and the SKILL.md:93 promise. A raw quote in a query secret is rare.
- **Fix:** Make URL masking handle the escaped quote in the re-encoded value. Add a diff redaction test with a literal-string URL containing a quote asserting the tail is absent.

### L83. Site install page omits the Windows py and bare fallback reruns (S4)

- **Source:** `r3emd/F-C3-2`
- **Where:** `site/content/help/install.md:14`; `skills/context-stack/scripts/stack.py:155`
- **Problem:** The page changed in 0.7.6 omits the Windows py launcher and bare python3.11 reruns that stack.py:155 produces. The exact rerun command is printed, so nobody is misled.
- **Fix:** Add the Windows py launcher and bare fallback sentences. Add this page to the doc test tuples for the rerun forms.

### L84. Detected login ending in -model-perf is rejected as unsafe (S4)

- **Source:** `r3ehi/F-P1-1`
- **Where:** `skills/optimax/scripts/identity.py:30`; `skills/optimax/references/calculator.md:72`
- **Problem:** identity.py:30 rejects a detected id ending in -model-perf. The result is the documented ask-for-the-id stop in calculator.md:72, and the identity test pins it as intended, so nobody is led to a wrong action. The same id works when passed explicitly.
- **Fix:** Accept the -model-perf ending in normalize, matching the explicit-id path. Add an identity test asserting detection of such a login yields a candidate.

### L85. Abandon stray-ledger message joins texts with doubled punctuation (S4)

- **Source:** `r3ehi/F-P1-2`
- **Where:** `skills/optimax/scripts/performance.py:3856`; `CHANGELOG.md:252`
- **Problem:** Line 3856 joins its text onto the abandon refusal that already ends in a full stop, giving a doubled-punctuation splice. It is a cosmetic flaw in the text CHANGELOG.md:252 claims is kept cleanly.
- **Fix:** Strip the trailing full stop from the base text before joining, or join with a full stop and space. Extend the subdirectory abandon test to assert no doubled punctuation.

### L86. Codex stack-tool and overflow denials end with a period (S4)

- **Source:** `r3ehi/F-P2a-1`
- **Where:** `skills/optimax/scripts/dispatch_guard.py:2324`; `skills/optimax/scripts/dispatch_guard.py:2401`
- **Problem:** The stack-tool denial and the overflow output, both new in 0.7.6, skip the Codex period strip in the finish helper. The text ends in a full stop that a copied last line would carry into a name.
- **Fix:** Route both outputs through the Codex period strip. Add a regression test asserting Codex PreToolUse deny reasons do not end with a full stop.

### L87. Wire dry-run refuses on an old Python before showing a plan (S4)

- **Source:** `r3ehi/F-P3-2`
- **Where:** `skills/context-stack/scripts/stack.py:2402`; `skills/context-stack/SKILL.md:53`
- **Problem:** cmd_wire calls require_toml before the dry-run branch, unlike install, so a Python 3.9 wire dry-run exits 2 with a rerun message and no plan. No wrong change is made.
- **Fix:** Skip require_toml when dry_run is set, as install does. Add a no-tomllib test asserting wire dry-run returns a plan result with items.

### L88. Bare unscored denial omits the native category (S4)

- **Source:** `r3ehi/F-P4a2-2`
- **Where:** `skills/optimax/scripts/dispatch_guard.py:1494`
- **Problem:** Line 1494 says a bare unscored marker needs a category of review or research, while the accepted pattern also allows native. Research still works for the same types, so nobody is misled.
- **Fix:** Add native to the bare-category denial text. Extend the bare-category test to require native in the deny text.

### L89. Follow-up summaries omit abandoned helpers beside assessed (S4)

- **Source:** `r3ehi/F-P4a2-3`
- **Where:** `skills/optimax/references/parallel-execution.md:39`; `skills/optimax/SKILL.md:112`; `skills/optimax/scripts/dispatch_guard.py:879`
- **Problem:** parallel-execution.md:39 changed in 0.7.6 and SKILL.md:112 say only an assessed helper, while the guard also denies abandoned targets as SKILL.md:127 states. The summary is incomplete but not misleading.
- **Fix:** Say assessed or abandoned in both summaries. Add a doc test asserting abandoned appears alongside assessed.

### L90. Native dispatch usage error drops the python3 -I -B prefix (S4)

- **Source:** `r3ehi/F-P5-2`
- **Where:** `skills/optimax/scripts/native_dispatch.py:257`
- **Problem:** Line 257 still raises a usage message without the prefix, while the help at line 253 prints the python3 -I -B form. It is a cosmetic inconsistency with no wrong behaviour.
- **Fix:** Use the same python3 -I -B usage string in the error. Add a main test asserting the no-argument stderr contains python3 -I -B.

### L91. File I/O inventory guard omits touch, rename and unlink (S4)

- **Source:** `r3ehi/F-PXb-1`
- **Where:** `tests/test_stack_hosts.py:764`
- **Problem:** The test says it inventories all file I/O sites, but the 0.7.6-added set omits unlink, rename and touch. It is a review tripwire, not a guard on product behaviour, so no wrong behaviour results.
- **Fix:** Add touch, rename and unlink to the operations set and update the expected hash. Add a mutation check proving a new such site changes the hash.

### L92. README rerun sentence omits the Windows py and bare fallback (S4)

- **Source:** `r3ehi/F-C3-2`
- **Where:** `README.md:142`; `skills/context-stack/scripts/stack.py:155`
- **Problem:** README.md:142, new in 0.7.6, gives the rerun only under python3.13, 3.12 or 3.11. It omits the Windows py launcher and bare fallback that stack.py:155 and SKILL.md:35 describe.
- **Fix:** Add the Windows py and bare fallback clauses to the README sentence. Add README.md to the doc test asserting those sentences.

### L93. Calculator user-id list omits the Windows APPDATA gh directory (S4)

- **Source:** `r3exh/F-P1-2`
- **Where:** `skills/optimax/references/calculator.md:72`; `skills/optimax/scripts/identity.py:56`
- **Problem:** calculator.md:72 lists only GH_CONFIG_DIR, XDG_CONFIG_HOME/gh, or ~/.config/gh. identity.py:56 also tries the Windows APPDATA GitHub CLI directory. Detection works, so no wrong action follows.
- **Fix:** Add the Windows APPDATA step to the calculator list in order. Add a doc test asserting it is named.

### L94. Lock timeout hint recommends ps aux on Windows too (S4)

- **Source:** `r3exh/F-P1-3`
- **Where:** `skills/optimax/scripts/performance.py:1078`
- **Problem:** The timeout text in the shared lock poll recommends a POSIX ps pipeline, which the Windows locker also uses, so the hint fails on Windows. The main remedy to retry still works.
- **Fix:** Name a platform-appropriate diagnostic, or drop the Unix command on Windows. Add a Windows lock-timeout test asserting no ps recommendation.

### L95. Planned instruction write under CI counts as finished gated work (S4)

- **Source:** `r3exh/F-P3-2`
- **Where:** `skills/context-stack/scripts/stack.py:1443`; `skills/context-stack/SKILL.md:41`
- **Problem:** Lines 1443 and 1444 count a planned instruction write as finished work even under CI, where step 5b writes nothing and completion is never recorded. A fresh opt-in is kept although no gated change ran. This is static trace only.
- **Fix:** Count only completed instruction writes as finished work. Add a CI test with a balanced rules block asserting the fresh opt-in is withdrawn.

### L96. README omits the Advisor templates from the on and status summary (S4)

- **Source:** `r3exh/F-P4a1-1`
- **Where:** `README.md:89`; `skills/optimax/scripts/performance.py:1973`
- **Problem:** README.md:89, new 0.7.6 text, names only the executor templates and their two JSON forms. The code also prints the Advisor templates, and INSTALL.md names them, so this is an omission in a summary only.
- **Fix:** Name prepare_advisor_template and prepare_advisor_json_template in the README summary. Extend the doc test expectation to all three templates.

### L97. Platforms follow-up summary omits abandoned helpers (S4)

- **Source:** `r3exh/F-P4a2-1`
- **Where:** `skills/optimax/references/platforms.md:34`; `skills/optimax/scripts/dispatch_guard.py:1683`
- **Problem:** platforms.md:34 says the guard denies a SendMessage only to an already assessed helper, while the guard also denies an abandoned one. No wrong action follows.
- **Fix:** Say assessed or abandoned in the platforms summary. Add a doc test asserting abandoned appears alongside assessed.

### L98. Escape pointers omit the native category they accept (S4)

- **Source:** `r3exh/F-P4a2-2`
- **Where:** `skills/optimax/scripts/dispatch_guard.py:1631`; `skills/optimax/scripts/dispatch_guard.py:1665`
- **Problem:** The escape pointers list review or research only, although native is accepted for read-only types. Research works for the same types, so no wrong action follows. These are different strings from the bare-category line and need their own edit.
- **Fix:** Add native to both escape pointer strings. Extend the guard tests to require native in the escape pointers.

### L99. Session controls define unverified runs by no receipt alone (S4)

- **Source:** `r3exh/F-P4b-2`
- **Where:** `site/content/help/session-controls.md:104`; `skills/optimax/references/calculator.md:65`
- **Problem:** Line 104, new in 0.7.6, defines unverified_runs as runs assessed without a receipt. calculator.md:65 requires verified false and excludes abandoned runs. This is static trace only.
- **Fix:** Define the list by verified false and state that an abandoned run is not listed. Add a doc test mirroring calculator.md:65.

### L100. Abandon doc test passes via a phrase elsewhere in the calculator file (S4)

- **Source:** `r3exh/F-PXb-1`
- **Where:** `tests/test_doc_commands.py:3392`; `skills/optimax/references/calculator.md:61`
- **Problem:** The assertion is also satisfied by binding mismatch at calculator.md:68, so the test passes when the abandon paragraph at line 61 loses the qualifier. A mutation replay observed this.
- **Fix:** Assert each phrase in the abandon paragraph only, dropping the whole-file operand.

### L101. Relocated ledger doc test passes from a later occurrence in the same file (S4)

- **Source:** `r3exh/F-PXb-2`
- **Where:** `tests/test_doc_commands.py:3417`; `site/content/help/troubleshooting.md:252`
- **Problem:** The test checks the whole file, and troubleshooting.md:283 also contains the relocated ledger phrase. Removing it from the relocate paragraph at line 252 would still pass.
- **Fix:** Scope the assertion to the relocate paragraph. Deleting the phrase there must then fail the test.

### L102. Changelog says project_files is withdrawn only when no gated work happened (S4)

- **Source:** `r3exh/F-C3-1`
- **Where:** `CHANGELOG.md:478`; `skills/context-stack/scripts/stack.py:842`
- **Problem:** CHANGELOG.md:478 says the fresh grant is withdrawn only when none of the gated project work happened. After a written .gitignore, an execute-time index failure is never excused, so the grant is withdrawn. The impact is a re-opt-in.
- **Fix:** Excuse an execute-time index failure when the .gitignore was written, matching the changelog claim. Add a stack test with a written .gitignore plus a failing index asserting the grant is kept.

### L103. Abandon validates the session grammar for a legacy session label (S4)

- **Source:** `r3emx/F-P1-2`
- **Where:** `skills/optimax/scripts/performance.py:3080`; `skills/optimax/references/calculator.md:67`
- **Problem:** Line 3080 refuses a legacy session label on abandon, new in 0.7.6, but the session is only an output label and a substitute session closes the run with a mislabelled note. Nobody is led to a wrong ledger state.
- **Fix:** Do not grammar-validate the session on abandon, letting the run's own legacy session close it. Add a test seeding a legacy session run asserting abandon succeeds without the other-session note.

### L104. Changelog credits INSTALL with a plugin validate statement it lacks (S4)

- **Source:** `r3emx/F-P4a1-1`
- **Where:** `CHANGELOG.md:522`; `INSTALL.md:59`
- **Problem:** CHANGELOG.md:522 says INSTALL.md states that claude plugin validate accepts the Stop entry, but only platforms.md says so and INSTALL.md:59 to 65 has no such sentence. This is a doc nit.
- **Fix:** Add the validate sentence to the INSTALL headless section, or correct the changelog attribution. Add a doc test requiring the phrase in INSTALL.md.

### L105. Hook matcher test passes with no PreToolUse entry exercised (S4)

- **Source:** `r3emx/F-PXb-2`
- **Where:** `tests/test_dispatch_guard.py:5186`
- **Problem:** The new HookMatcherTests never asserts that cases or entries are non-empty, so it passes with no PreToolUse matcher, or with no node for the cross-check. This is static trace only.
- **Fix:** Assert cases are non-empty and skip explicitly when node is missing. Deleting the PreToolUse entry must then fail the test.

### L106. Hook matcher names omit plain send_message (S4)

- **Source:** `r3emx/F-C1-2`
- **Where:** `tests/test_dispatch_guard.py:5189`; `hooks/hooks.json:19`
- **Problem:** The names list has only host_send_message and not the plain send_message the matcher must reach. A prefixed-only matcher regression would pass. This is static trace only.
- **Fix:** Add plain send_message to the names list, so a prefixed-only matcher fails the reachability assertion.

### L107. Space in a secret query value ends redaction early (S4)

- **Source:** `r3emx/F-C2-2`
- **Where:** `skills/context-stack/scripts/stack_redact.py:29`; `CHANGELOG.md:485`
- **Problem:** The whitespace stop in the query value pattern contradicts CHANGELOG.md:485, which says only a double quote ends a hidden query value. The trigger needs a literal space inside a URL, and no evidence line was given.
- **Fix:** Remove the whitespace stop so only structural terminators end the hidden value, matching the changelog claim. Extend the redaction test with a space token asserting the tail is absent.

### L108. Changelog lists the same verify guidance fix twice (S4)

- **Source:** `r3emx/F-C3-1`
- **Where:** `CHANGELOG.md:587`; `CHANGELOG.md:586`
- **Problem:** Lines 586 and 587 list the same context-stack verify guidance fix twice, with line 587 a fuller superset of line 586. This is cosmetic redundancy only.
- **Fix:** Delete line 586 or merge it into line 587. Add a doc test asserting no two 0.7.6 bullets share the same opening clause.

### L109. Design reuse steps omit removing the release stage badge (S4)

- **Source:** `r3emx/F-C4-2`
- **Where:** `site/src/styles.css:143`; `site/DESIGN-SYSTEM.md:10`
- **Problem:** DESIGN-SYSTEM.md:10 says nothing else changes, omitting the badge that DESIGN-SYSTEM.md:89 says to remove when the stage ends. It is a wording gap with no wrong behaviour in Optimax.
- **Fix:** List the badge and its stage wording as a per-project change to remove or rename. Add a doc test asserting the reuse list mentions badge-alpha.

## Could do later (hardening and test coverage)

### H1. Dispatch guard accepts a whitespace-only session generation (S4, reported S3)

- **Where:** `skills/optimax/scripts/dispatch_guard.py:830-831`, `:891-892`; compare `skills/optimax/scripts/performance.py:181-183`, `:1574`
- **Problem:** The guard checks only `isinstance(generation, str)`. The controller also requires a non-blank value. With a hand-damaged ledger row, the guard shows the ordinary stale text naming `prepare` instead of the recovery text naming `doctor`/`off`.
- **Why not now:** No supported controller writes a blank generation. Only hand edits can.
- **Fix:** Also require `generation.strip()` at both sites, matching `_string`. Add a blank-generation regression test next to the no-generation test.

### H2. Codex `thread_settings_applied` with a single key is compared as a full pair (S4)

- **Where:** `skills/optimax/scripts/receipt.py:639-647`
- **Problem:** A settings event that carries only `model` or only `reasoning_effort` fills the missing key with `None`, so a valid child is refused with exit 4.
- **Why not now:** No supported Codex version is known to emit a one-key event. `platforms.md:146` says both keys are repeated, and all fixtures carry both. The code is unchanged from 0.7.5.
- **Fix:** Compare only the keys the event carries, or require both keys before comparing. Add a partial-record test.

### H3. A pidfile holding 0 or a negative number counts as "already running" (S4)

- **Where:** `skills/context-stack/scripts/stack_install.py:545-555` (`_pid_alive`), `:1197-1202` (`spawn_background`)
- **Problem:** `os.kill(0, 0)` and `os.kill(-N, 0)` address a process group and succeed, so agentmemory is never started, and the health check fails later with no clear cause.
- **Why not now:** Every writer stores a positive `proc.pid`, so only a hand-edited or truncated file triggers it.
- **Fix:** Treat `pid <= 0` as not running. Add a test that writes `0` and checks that the spawn happens.

### H4. The exact-session-match test asserts nothing (S4)

- **Where:** `tests/test_performance_controller.py:381-385`
- **Problem:** `test_session_id_is_matched_exactly_not_as_a_substring` makes two `set_enabled` calls with no assertion. A silent no-op `set_enabled` would still pass. The main regression it targets does fail today, because a substring match raises through `_refuse_second_user`.
- **Fix:** Assert that alice `session-10` and bob `session-1` are both `on` via `status`, and that each ledger holds only its own session.

### H5. The Python 3.9 smoke tests never find a Windows `py -3.9` (S4)

- **Where:** `tests/test_python_floor.py:127-139`, `:204`
- **Problem:** `find_python39()` probes only `/usr/bin/python3`, `python3.9` and `python3`. On Windows with only the `py` launcher, the whole `Python39SmokeTests` class is skipped. It skips with an accurate reason; it does not pass falsely.
- **Fix:** Also probe `py -3.9` (and check the version of `python`) on Windows.

## How this list is kept

The 0.7.6 review is still running. After each review rung is triaged, new deferred findings, new 0.7.6 Lows and worthwhile rejected ones are added here. When one of these is fixed, remove it and name the release in its commit.
