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
| S3 Medium | 17 | 0 | 0 | 17 |
| S4 Low | 44 | 264 | 7 | 315 |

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

### D32. Architecture table has no `receipt.py` row (S4)

- **Source:** `r4ehi/F-P4b-3`
- **Where:** `site/content/docs/architecture.md:27-43`; `site/content/docs/contributing.md:15`
- **Problem:** The component table has no `receipt.py` row, although the contributing page lists it among the shipped scripts.
- **Why deferred:** `receipt.py` was already missing from the table in 0.7.5, and 0.7.6 does not claim to complete the table.
- **Fix:** Add a `receipt.py` row to the table. Add a doc test asserting the row.

### D33. Instruction audit tests patch no home at all (S4)

- **Source:** `r4ehi/F-PXb-2`
- **Where:** `tests/test_instruction_audit.py:22-26`; `skills/optimax/scripts/performance.py:1144`
- **Problem:** The setUp patches neither HOME nor USERPROFILE, so Windows Engine writes leave lock files in the real profile.
- **Why deferred:** The setUp with no home patch exists in 0.7.5, and 0.7.5 already locked under `Path.home()`, so it predates 0.7.6.
- **Fix:** Patch HOME and USERPROFILE to a temp home in setUp.

### D34. Wire skips a tool whose recorded off-PATH command resolves (S3)

- **Source:** `r4exh/F-P3-1`
- **Where:** `skills/context-stack/scripts/stack.py:1650`
- **Problem:** A tool with a recorded absolute command off PATH is skipped as not installed, even though that command resolves.
- **Why deferred:** The same line exists in 0.7.5, as do `cli_path` and `manifest_env`, so it predates 0.7.6.
- **Fix:** Treat a resolving recorded command as installed. Add a wire test with an off-PATH absolute manifest command.

### D35. Context-stack help omits the npm fallback for LeanCTX (S4)

- **Source:** `r4exh/F-P4b-1`
- **Where:** `site/content/help/context-stack.md:27`; `skills/context-stack/scripts/stack_install.py:751-755`
- **Problem:** The prerequisites list only Homebrew or cargo for LeanCTX. The installer also accepts npm as a last resort, and the plan shows that step.
- **Why deferred:** The help line and the npm last-resort fallback are both unchanged from 0.7.5.
- **Fix:** Name the npm fallback in the prerequisites. Add a doc test asserting it.

### D36. Home as project root is not found from a subdirectory (S3)

- **Source:** `r4emx/F-P2b-1`
- **Where:** `skills/optimax/scripts/activation.py:306-313`; `skills/optimax/references/calculator.md:70`
- **Problem:** The root walk stops at home before checking home for `.git`, so a subdirectory of a home-rooted project does not normalise to home.
- **Why deferred:** The function is identical in 0.7.5 and 0.7.6 does not claim to change it.
- **Fix:** Check home for `.git` before stopping. Add a test with home as the git root and a subdirectory as the given root.

### D37. Install clear-default command uses a relative script path (S4)

- **Source:** `r4emx/F-P4a1-2`
- **Where:** `INSTALL.md:121`; `skills/optimax/scripts/activation.py:1905`
- **Problem:** The relative path resolves against the caller working directory and fails outside the plugin tree. A wrong directory fails visibly.
- **Why deferred:** The relative path is unchanged from 0.7.5, and the quoted forms do not contradict each other.
- **Fix:** Use the installed plugin path form as the hook prints it. Add a doc test rejecting the bare relative path.

### D38. Skill and platforms edit-capable sentence lacks the review exception (S4)

- **Source:** `r4emx/F-C3-1`
- **Where:** `skills/optimax/SKILL.md:124`; `skills/optimax/references/platforms.md:34`; `skills/optimax/scripts/dispatch_guard.py:1327`
- **Problem:** Both texts say an edit-capable agent must be prepared, with no note that review is allowed for any agent type.
- **Why deferred:** The sentence is word for word in 0.7.5 in both places and is not claimed by 0.7.6, while the guard allows review for any agent type.
- **Fix:** Add the review exception to both sentences. Add doc tests asserting it in each place.

### D39. Stylesheet dims text with opacity against the design rule (S4)

- **Source:** `r5exh/F-P4b-3`
- **Where:** `site/src/styles.css:243`; `site/src/styles.css:586`; `site/DESIGN-SYSTEM.md:45`
- **Problem:** Text uses opacity for dimming, against the rule that text is never dimmed with opacity. It is cosmetic.
- **Why deferred:** The opacity uses and the design rule are unchanged from 0.7.5.
- **Fix:** Remove opacity from the text uses, or state the reveal exception in the design notes. Add a style test for text opacity.

### D40. Activation CLI tests use a HOME-only child env (S4)

- **Source:** `r5emx/F-PXb-2`
- **Where:** `tests/test_activation.py:1772`; `tests/test_activation.py:1842`; `tests/test_activation.py:1855`; `skills/optimax/scripts/activation.py:222`
- **Problem:** The child env ignores USERPROFILE for `Path.home()` on Windows, so the fixture home can be missed.
- **Why deferred:** The same HOME-only setup is in 0.7.5, so it predates 0.7.6.
- **Fix:** Set USERPROFILE alongside HOME in these envs. Assert both keys are set.

### D41. Verify hook checks pass on a corrupt hooks file (S4)

- **Source:** `r6exh/F-P3-2`
- **Where:** `skills/context-stack/scripts/stack.py:2776-2777`; `skills/context-stack/scripts/stack.py:2801-2802`; `skills/context-stack/scripts/stack.py:233-241`
- **Problem:** A corrupt settings or hooks file reads as empty, so the hook checks pass for a file they never read.
- **Why deferred:** The checks are identical in 0.7.5, the changelog line concerns the Context Mode state, and the host cannot load hooks from a corrupt file either.
- **Fix:** Report these checks as unknown when the file cannot be read. Add a verify test with a corrupt settings file.

### D42. `native_context` pair check raises before the inactive baseline (S3)

- **Source:** `r6exh/F-P5-1`
- **Where:** `skills/optimax/scripts/session_policy.py:50-51`; `skills/optimax/references/calculator.md:165`
- **Problem:** Supplying only one of the pair with `active` false raises before the baseline return, against the documented false behaviour.
- **Why deferred:** The code is unchanged from 0.7.5, as with the deferred pair-check finding it parallels.
- **Fix:** Run the pair check only when `active` is not false. Add a test that inactive with one field returns the baseline.

### D43. Verify passes when an instruction file cannot be decoded (S4)

- **Source:** `r6emx/F-P3-2`
- **Where:** `skills/context-stack/scripts/stack.py:1320-1328`; `skills/context-stack/scripts/stack.py:220-224`
- **Problem:** An undecodable instruction file reads as no block, so verify passes instead of reporting unknown.
- **Why deferred:** The behaviour is identical in 0.7.5, and the doc quotes cited concern other files.
- **Fix:** Warn unknown when an instruction file cannot be read. Add a verify test with a non-UTF-8 instruction file.

### D44. Verify duplicates check passes on corrupt Claude JSON (S4)

- **Source:** `r6emx/F-P3-3`
- **Where:** `skills/context-stack/scripts/stack.py:2740-2749`; `skills/context-stack/scripts/stack.py:233-241`
- **Problem:** Corrupt Claude registration JSON reads as empty, so duplicates passes whenever the Codex side is readable. There is no Claude unknown flag.
- **Why deferred:** The Claude side already passed that way in 0.7.5, and 0.7.6 only added the Codex unknown flag.
- **Fix:** Add a Claude unreadable unknown warning like the Codex one. Add a verify test with corrupt Claude JSON.

### D45. Help pages say Python 3 without the 3.9 floor (S4)

- **Source:** `r6emx/F-P4b-2`
- **Where:** `site/content/help/cloud-and-projects.md:62`; `site/content/help/what-is-optimax.md:42`; `skills/optimax/scripts/work_breakdown.py:6`
- **Problem:** Both pages say only a Python 3 interpreter. The controller code needs Python 3.9 for the graphlib import.
- **Why deferred:** Both sentences are unchanged from 0.7.5.
- **Fix:** Say Python 3.9 or newer on both pages. Add a doc test asserting the floor on each page.

### D46. Advisor hint beside the Executor example uses Executor steps (S4)

- **Source:** `ADV-R6/dg-1669`
- **Where:** `skills/optimax/scripts/dispatch_guard.py:1804`; `skills/optimax/scripts/dispatch_guard.py:1603-1605`
- **Problem:** The hint tells the user to use role advisor and omit tier beside the Executor example printed above it. That example can carry filled Executor steps such as Claude [0..7]. With a four rung Advisor ladder the request fails with the available_steps ladder error.
- **Why deferred:** The same pairing existed in 0.7.5, so it predates 0.7.6. The failure is an explicit error, so it stays S4.
- **Fix:** Print an Advisor example with Advisor steps beside the hint, or point the hint at the status Advisor template. Add a guard test with filled Claude steps [0..7] asserting the hinted Advisor request prepares.

### D47. Complete scan wording overlooks unreadable per-file ledgers (S4)

- **Source:** `r7ehi/F-P2b-1`
- **Where:** `skills/optimax/scripts/activation.py:1159-1160`; `skills/optimax/scripts/activation.py:1574-1577`; `skills/optimax/scripts/performance.py:4004-4005`
- **Problem:** The per-file `continue` skips an unreadable ledger without setting incomplete. The controller scan at performance.py:4004-4005 skips the same way, so hook and controller still agree. The docstring wording at activation.py:1574-1577 about a single holder from a complete scan is loose for this path.
- **Why deferred:** The trigger needs an unreadable ledger that no supported writer leaves. Both scans agree, so only the complete scan wording is loose.
- **Fix:** Mark per-file read errors incomplete at both scan sites together, or reword activation.py:1574-1577 to name this shared skip. Add a test with a readable holder and an unreadable second ledger pinning the chosen result.

### D48. Homepage routing note omits the design tier (S3)

- **Source:** `r7ehi/F-P4b-1`
- **Where:** `site/src/index.html:225`; `site/src/index.html:240`; `site/content/docs/routing-policy.md:47`
- **Problem:** Line 225 says each task is classed low, medium or high. Line 240 on the same page says visual design work has its own tier and five-run track. The routing policy table at line 47 also lists a design tier. The note therefore contradicts the design tier stated on the same page.
- **Why deferred:** The same sentence and the design tier paragraph were in the 0.7.5 homepage, so this predates 0.7.6.
- **Fix:** Say each task is classed low, medium or high, or design, with design having its own tier and track. Add a homepage test asserting the note names the design tier.

### D49. Architecture page states the `-P` flag without the 3.11 qualifier (S4)

- **Source:** `r7ehi/F-P4b-2`
- **Where:** `site/content/docs/architecture.md:93`; `site/content/docs/contributing.md:30`
- **Problem:** Architecture.md:93 states without qualification that helper scripts run under `python3 -I` and `-P`. The `-P` flag needs Python 3.11, as contributing.md:30 states. A reader on Python 3.9 is led to a flag their interpreter rejects. This is static trace only.
- **Why deferred:** The sentence is word for word in 0.7.5, and the 3.11 qualifier is already stated at contributing.md:30.
- **Fix:** Add the Python 3.11 qualifier to the `-P` clause at architecture.md:93. Add a doc test asserting that qualification in the isolated execution bullet.

### D50. Empty audit file is labelled `size_limit` when the budget is spent (S4)

- **Source:** `r7emx/F-P2b-2`
- **Where:** `skills/optimax/scripts/instruction_audit.py:223-227`
- **Problem:** When the total budget is spent, `cap` is 0. The `cap == 0` check at line 227 then labels a later 0-byte candidate as `size_limit`, with a gap saying a limit was exceeded. The file holds no bytes, so it cannot exceed any limit.
- **Why deferred:** The line is identical in 0.7.5, and it only mislabels a file with no content to scan.
- **Fix:** Do not label empty data as `size_limit` solely because `cap` is 0. Add an instruction audit test that exhausts the total budget and asserts a trailing 0-byte candidate reads as `read`.

### D51. Help epilogue omits `retire` from the `--yes` list (S4)

- **Source:** `r7emx/F-P3-1`
- **Where:** `skills/context-stack/scripts/stack.py:3436-3437`; `INSTALL.md:97`
- **Problem:** The `--help` epilogue lists install, update, wire and repair as needing `--yes` without a TTY. It omits `retire`, although the commands list on the same line includes retire and INSTALL.md:97 includes it. The no-TTY retire refusal itself says to re-run with `--yes`, so nobody takes a wrong action.
- **Why deferred:** The epilogue leaves retire out exactly as 0.7.5 did, and the retire refusal itself gives the `--yes` remedy.
- **Fix:** Add `retire` to the mutating commands list in the epilogue. Add a parser help test asserting retire appears in that list.

### D52. Help page default host rule omits the .claude.json trigger (S4)

- **Source:** `r8ehi/F-P3-2`
- **Where:** `site/content/help/context-stack.md:106`; `skills/context-stack/scripts/stack.py:669`
- **Problem:** The help sentence says every host whose folder exists is used by default. Claude is also selected when only the .claude.json file exists. The folder only sentence understates when Claude is auto-selected.
- **Why deferred:** The folder only sentence and the .claude.json rule are both the same in 0.7.5, so this predates 0.7.6.
- **Fix:** Name the .claude.json file beside the .claude folder in the help sentence. Add a doc consistency test against the host selection rule.

### D53. Install resolve clause omits the full command prefix (S4)

- **Source:** `r8ehi/F-P4a1-2`
- **Where:** `INSTALL.md:121`
- **Problem:** The resolve clause is printed as a bare activation.py command with no interpreter, flags, or path. Typed as printed it fails visibly because it is not an executable on PATH.
- **Why deferred:** The same bare clause is word for word in 0.7.5 and fails visibly if typed as printed, like the deferred clear-default clause on the same line.
- **Fix:** Give the full python3 -I -B path form for the resolve clause. Add a doc command test requiring that prefix for every activation.py invocation in INSTALL.md.

### D54. Platform help text omits the .claude.json trigger (S4)

- **Source:** `r8exh/F-P3-2`
- **Where:** `skills/context-stack/scripts/stack.py:669`; `skills/context-stack/scripts/stack.py:3444`; `INSTALL.md:103`; `site/content/docs/context-stack.md:67`
- **Problem:** The help text and the site docs options line say every host whose config dir or directory exists is used. Claude is also selected when only the .claude.json file exists. Nobody is led to a wrong write, because hosts can be isolated with an explicit platform.
- **Why deferred:** The help text and the .claude.json host rule are identical in 0.7.5, so the mismatch predates 0.7.6.
- **Fix:** Name both the .claude folder and the .claude.json file in the help text and the site docs line. Add a doc consistency test against the host selection rule.

### D55. Context stack docs name only CI=true, not CI=1 (S4)

- **Source:** `r8emx/F-P3-1`
- **Where:** `skills/context-stack/scripts/stack_hosts.py:122-123`; `site/content/help/context-stack.md:106`; `skills/context-stack/SKILL.md:95`; `INSTALL.md:104`; `site/content/docs/context-stack.md:67`
- **Problem:** The code accepts CI=1 as well as CI=true. Every user facing page names only true. Status prints the ci state as true, so nobody is misled into a wrong action.
- **Why deferred:** 0.7.5 had the same accepting code and the same CI=true wording, so this predates 0.7.6.
- **Fix:** State the rule as true or 1 in each of these docs. Add a doc consistency test against the accepting code.

### D56. Migrate writes without the no TTY gate the docs promise (S4)

- **Source:** `r8emx/F-P3-2`
- **Where:** `skills/context-stack/scripts/stack.py:3195`; `skills/context-stack/SKILL.md:53`; `site/content/docs/context-stack.md:67`
- **Problem:** The migrate command writes a legacy manifest with no TTY or yes gate. The generic no TTY sentence says a mutating command refuses without one. It writes only the stack own manifest.
- **Why deferred:** 0.7.5 migrate also had no gate and the same generic sentence, so this predates 0.7.6.
- **Fix:** Gate migrate like the other mutating commands, or narrow the generic sentence to the commands that refuse. Add a no TTY migrate test pinning the chosen behaviour and that no manifest is written without consent.

### D57. Performance activation tests set HOME but not USERPROFILE (S4)

- **Source:** `r8emx/F-C1c-2`
- **Where:** `tests/test_performance_activation.py:36-44`; `skills/optimax/scripts/performance.py:1100`
- **Problem:** The setUp sets only HOME in the child env and in os.environ. On Windows a lock file is left under the real profile. This is a static trace only.
- **Why deferred:** The HOME only setUp is the same in 0.7.5, so the Windows lock file under the real profile predates 0.7.6, in the deferred Windows home family.
- **Fix:** Set USERPROFILE to the fixture home alongside HOME in both places. Assert that both keys are set.

### D58. CI has no Windows job for the host quoting suites (S4)

- **Source:** `coord/F-WINCI-1`
- **Where:** `.github/workflows/tests.yml:18`; `.github/workflows/tests.yml:86`; `tests/_hostcase.py:29-32`; `tests/test_platform_guards.py:2019-2023`; `tests/test_activation_user.py:1020`
- **Problem:** Every test job runs on ubuntu, so no CI run exercises the Windows command dialect in `tests/_hostcase.py`. The round-9 review found two Windows-only test failures this way in the host and quoting suites.
- **Why deferred:** The coordinator decided on 2026-12-23 to add the job in 0.7.7 and not in 0.7.6, because a new CI job changes the 0.7.6 release scope.
- **Fix:** Add a non-blocking windows-latest job in 0.7.7 that runs only `tests/test_platform_guards.py` and `tests/test_activation_user.py`, which split commands with `tests/_hostcase.py`. Add a workflow assertion that the job runs on windows-latest and stays non-blocking.

### D59. Human plan lines print commands without quoting (S4)

- **Source:** `r10ehi/F-P3-1`
- **Where:** `skills/context-stack/scripts/stack.py:3254`; `skills/context-stack/scripts/stack.py:3283`; `skills/context-stack/scripts/stack.py:3320`; `skills/context-stack/scripts/stack.py:3338`; `skills/context-stack/SKILL.md:18`
- **Problem:** The human `$` lines join argv with plain spaces and no quoting. A spaced path splits into extra words if copied. Action steps with no argv also print their description after `$`. The JSON argv stays exact, so this is display only.
- **Why deferred:** The same lines are in 0.7.5 and 0.7.6 did not touch them, so they predate this release.
- **Fix:** Quote argv host aware, as `stack.py:137` does for the TOML rerun, and do not print action steps as `$` commands. Add a test with a spaced bin path asserting each `$` line parses back to the JSON argv.

### D60. Pages docs claim hashed names for fixed name font files (S4)

- **Source:** `r10ehi/F-P4a1-2`
- **Where:** `docs/GITHUB-PAGES.md:36`; `site/build.js:199`
- **Problem:** The sentence says asset file names contain a hash of their content. Fonts and licence texts are copied under fixed package names with no hash. A font update at the same pinned version would not change those names.
- **Why deferred:** The hashed names sentence is unchanged from 0.7.5, and the fixed name font copies are cosmetic for authors.
- **Fix:** Limit the hashed names claim to the generated stylesheet, scripts and search indexes. Add a doc test that no fixed name asset is described as hashed.

### D61. Activation header states the owner check for all preference files (S4)

- **Source:** `r10emx/F-P2b-1`
- **Where:** `skills/optimax/scripts/activation.py:26`; `skills/optimax/scripts/activation.py:453`; `skills/optimax/references/policy.md:156`
- **Problem:** The header says preference files must be owned by the current uid. The code owner checks only the project file, and user preferences are exempt. A user file owned by another uid resolves normally, against the header.
- **Why deferred:** The same header and code are in 0.7.5, and there is no evidence above Low.
- **Fix:** Limit the header sentence to the project preference file. Add a doc test asserting the header names the project only scope.

### D62. LeanCTX instruction plan reads through a symlink that apply refuses (S4)

- **Source:** `r10emx/F-P3-1`
- **Where:** `skills/context-stack/scripts/stack_hosts.py:1357`; `skills/context-stack/scripts/stack_hosts.py:1469`; `skills/context-stack/SKILL.md:18`
- **Problem:** The plan reads a `CLAUDE.md` or `AGENTS.md` symlinked outside the home or host root. The outside lines reach the plan diff. Apply then refuses the same path as outside its host root.
- **Why deferred:** The function is byte identical to 0.7.5, and 0.7.6 does not claim to change it.
- **Fix:** Refuse an outside root target at plan stage, as apply does. Add a test with a symlinked instruction file outside the fake home asserting refusal and no outside marker in the plan.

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
- **Also found by:** round 4 XHigh rung (`r4exh/F-P2a-3`).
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
- **Also found by:** round 4 High rung (`r4ehi/F-P4a1-1`); round 5 XHigh rung (`r5exh/F-P4a1-4`).
- **Where:** `CHANGELOG.md:587`; `CHANGELOG.md:586`
- **Problem:** Lines 586 and 587 list the same context-stack verify guidance fix twice, with line 587 a fuller superset of line 586. This is cosmetic redundancy only.
- **Fix:** Delete line 586 or merge it into line 587. Add a doc test asserting no two 0.7.6 bullets share the same opening clause.

### L109. Design reuse steps omit removing the release stage badge (S4)

- **Source:** `r3emx/F-C4-2`
- **Where:** `site/src/styles.css:143`; `site/DESIGN-SYSTEM.md:10`
- **Problem:** DESIGN-SYSTEM.md:10 says nothing else changes, omitting the badge that DESIGN-SYSTEM.md:89 says to remove when the stage ends. It is a wording gap with no wrong behaviour in Optimax.
- **Fix:** List the badge and its stage wording as a per-project change to remove or rename. Add a doc test asserting the reuse list mentions badge-alpha.

### L110. Pending-run denial count omits runs outside the usable list (S4)

- **Source:** `r4e0/F-C1-1`
- **Where:** `skills/optimax/scripts/dispatch_guard.py:1639-1651`; `skills/optimax/references/platforms.md:74`
- **Problem:** The count uses only the narrowed `usable` list, so a pending run outside it is neither named nor counted. `status` still lists every run.
- **Fix:** Base the named runs and the more count on all pending runs of the session. Add a guard test with a run filtered out of `usable`.

### L111. Upgrade docs say `wire` removes overlap names without the opt-in gate (S4)

- **Source:** `r4e0/F-C3-1`
- **Where:** `INSTALL.md:99`; `README.md:145`; `skills/context-stack/scripts/stack.py:2220`
- **Problem:** Both texts say plain `wire` removes the names, but the code gates removal on `repair_tool_config`. The command in the same text already includes the opt-in.
- **Fix:** Add the `repair_tool_config` qualifier to both sentences. Add doc tests asserting the qualifier in each.

### L112. Upgrading page says rewiring removes overlap names without the opt-in gate (S4)

- **Source:** `r4el/F-C3-1`
- **Where:** `site/content/help/upgrading-from-0-6.md:50`; `site/content/help/upgrading-from-0-6.md:53`; `skills/context-stack/scripts/stack.py:2220`
- **Problem:** The sentence says plain rewiring removes the names, with no `repair_tool_config` gate. The command in the same step already includes the opt-in.
- **Fix:** Qualify the sentence with the gate. Scope a doc test to this step and assert the qualifier.

### L113. Site review-ladder doc test reads the whole file (S4)

- **Source:** `r4el/F-C3-3`
- **Where:** `tests/test_doc_commands.py:3575-3580`; `site/content/docs/review-ladder.md:33`
- **Problem:** The site half reads the whole file, unlike the scoped skill half. Moving the unavailable phrases out of the stack paragraph would still pass.
- **Fix:** Scope the site assertions to the stack paragraph. Deleting the rule there must then fail the test.

### L114. Calculator promises a pending list for a bad-label spawn that skips it (S4)

- **Source:** `r4emd/F-C3-3`
- **Where:** `skills/optimax/references/calculator.md:88`; `skills/optimax/scripts/dispatch_guard.py:1425`; `skills/optimax/scripts/dispatch_guard.py:1638`
- **Problem:** The text says a spawn with no usable name names up to four pending runs. A bad-label escape name skips the pending list and only names the label fault.
- **Fix:** Qualify the calculator sentence for bad-label names. Add a doc test asserting the qualifier.

### L115. Skill says hidden values show as `<redacted>` but diffs use `***` (S4)

- **Source:** `r4ehi/F-P3-3`
- **Where:** `skills/context-stack/scripts/stack.py:253`; `skills/context-stack/scripts/stack.py:462`; `skills/context-stack/scripts/stack.py:475`; `skills/context-stack/SKILL.md:93`
- **Problem:** `.env` and service values are masked as `***` while the skill says `<redacted>`. The values stay hidden.
- **Fix:** Use one token for these paths, in code or in the skill. Add a diff test asserting the agreed token.

### L116. Help review-ladder page omits the `unavailable` rule (S4)

- **Source:** `r4ehi/F-P4b-1`
- **Where:** `site/content/help/review-ladder.md:53`; `skills/review-ladder/SKILL.md:47`
- **Problem:** The page gives only the graph path form. It omits the rule that a tool the guard does not require says `unavailable`.
- **Fix:** Add the unavailable rule to the page. Add a doc test asserting it there.

### L117. Limits page narrows post-upgrade trust to changed hooks only (S4)

- **Source:** `r4ehi/F-P4b-2`
- **Where:** `site/content/help/limits.md:36`; `site/content/help/install.md:59`
- **Problem:** The page says to trust each changed hook. Codex also resets trust for a byte-identical hooks file after an upgrade.
- **Fix:** Say every hook needs trust again after an upgrade. Add a doc test for the byte-identical case.

### L118. Pending tests set HOME but not USERPROFILE (S4)

- **Source:** `r4ehi/F-PXb-1`
- **Where:** `tests/test_performance_pending.py:42-43`; `skills/optimax/scripts/performance.py:1144`
- **Problem:** On Windows the lock file still goes under the real profile, because `Path.home()` reads USERPROFILE. The tests still pass.
- **Fix:** Set USERPROFILE to the fixture home as well. Assert both keys are patched in setUp.

### L119. Pending-runs doc test passes from anywhere in the file (S4)

- **Source:** `r4ehi/F-PXb-3`
- **Also found by:** round 4 High rung (`r4ehi/F-C3-3`).
- **Where:** `tests/test_doc_commands.py:1026-1029`; `skills/optimax/references/platforms.md:74`
- **Problem:** The test reads each whole file and asserts the phrase anywhere. Moving the sentence out of the deny paragraph would still pass.
- **Fix:** Scope the assertion to the deny paragraph. Moving the phrase out must then fail the test.

### L120. Gated phrase count test passes by duplication elsewhere (S4)

- **Source:** `r4ehi/F-C3-4`
- **Where:** `tests/test_doc_commands.py:326-328`; `site/content/docs/context-stack.md:32`; `site/content/docs/context-stack.md:162`
- **Problem:** The test counts the phrase file-wide as two. Deleting it at one promised site and duplicating it elsewhere would still pass.
- **Fix:** Assert the phrase in each promised paragraph separately. Drop the file-wide count.

### L121. Calculator says exit 1 for `sync` only (S4)

- **Source:** `r4exh/F-P1-3`
- **Where:** `skills/optimax/references/calculator.md:110`; `skills/optimax/scripts/performance.py:4264`
- **Problem:** The doc singles out `sync` for exit 1. The code applies the same exit 1 rule to `reconcile` as well.
- **Fix:** Say exit 1 for `sync` and `reconcile`. Add a doc test asserting `reconcile` is named.

### L122. README edit-capable sentence reads as if it covers review (S4)

- **Source:** `r4exh/F-P4a1-1`
- **Where:** `README.md:79`; `skills/optimax/scripts/dispatch_guard.py:1327-1328`
- **Problem:** The edit-capable sentence follows the research and native restriction, so it can read as qualifying the review escape too. The guard allows review for any agent type.
- **Fix:** State that review is allowed for any type and only research and native are restricted. Add a doc test for that reading.

### L123. Skill says startup hint reads no ledger contents, but competing roots scan does (S4)

- **Source:** `r4exh/F-P4a2-1`
- **Where:** `skills/optimax/SKILL.md:18`; `skills/optimax/scripts/activation.py:1519`
- **Problem:** On startup or clear with competing roots, the scan reads ledger bytes. The skill sentence says the status-only hint does not read ledger contents.
- **Fix:** Name the competing-roots scan exception in the skill, or avoid the scan on that path. Add a doc test for the exception.

### L124. Native dispatch guard tests set HOME but not USERPROFILE (S4)

- **Source:** `r4exh/F-PXb-1`
- **Where:** `tests/test_native_dispatch.py:483-488`; `skills/optimax/scripts/performance.py:1144`
- **Problem:** The new test class keeps the real USERPROFILE, so on Windows lock files land in the real profile.
- **Fix:** Set USERPROFILE to the fixture home as well. Assert both keys are patched.

### L125. Standing-default doc test passes from anywhere in the file (S4)

- **Source:** `r4exh/F-PXb-2`
- **Where:** `tests/test_doc_commands.py:1692-1695`; `skills/optimax/references/platforms.md:48`
- **Problem:** The pin reads the whole file, so moving the qualified phrase away from the non-interactive paragraph would still pass.
- **Fix:** Scope the pin to that paragraph. Moving the phrase out must then fail the test.

### L126. Changelog LeanCTX repair line leaves the gate unclear (S4)

- **Source:** `r4exh/F-C3-1`
- **Where:** `CHANGELOG.md:447`; `skills/context-stack/scripts/stack.py:2220`
- **Problem:** The bullet reads as the gated config repair, so it is unclear whether plain repair removes the names. The code gates removal on `repair_tool_config`.
- **Fix:** Name the gate in the bullet. Add a doc test asserting the gated wording in that bullet.

### L127. Round 4 changelog pins check the whole newest section (S4)

- **Source:** `r4exh/F-C3-3`
- **Where:** `tests/test_doc_commands.py:1559-1573`
- **Problem:** The pins check phrases anywhere in the newest section, not inside their own bullets. Relocating a phrase to another bullet would still pass.
- **Fix:** Scope each phrase to its bullet. Add bullet-scoped assertions for these pins.

### L128. Platforms says every denial names `prepare`, but the pending branch names a task (S4)

- **Source:** `r4exh/F-C3-4`
- **Where:** `skills/optimax/references/platforms.md:74`; `skills/optimax/scripts/dispatch_guard.py:1638-1652`
- **Problem:** The pending-run branch names a pending task name instead of a `prepare` command. That is still the correct action.
- **Fix:** Qualify the platforms sentence for the pending-run branch. Add a doc test asserting the qualifier.

### L129. Changelog says the deny lists the pending runs without the four-run limit (S4)

- **Source:** `r4emx/F-P4a1-1`
- **Where:** `CHANGELOG.md:79`; `skills/optimax/scripts/dispatch_guard.py:1646-1651`
- **Problem:** The bullet says the deny lists the pending runs. The code names at most four runs plus a count.
- **Fix:** Say up to four runs plus the count and the `status` pointer. Add a doc test for the qualified bullet.

### L130. Pages docs slug rule drops underscores and hyphens on paper only (S4)

- **Source:** `r4emx/F-P4a1-3`
- **Where:** `docs/GITHUB-PAGES.md:42`; `site/scripts/content.mjs:50`
- **Problem:** The docs say spaces become hyphens and punctuation is dropped. The slugger keeps underscore and hyphen and hyphenates all whitespace.
- **Fix:** Describe the kept characters and all-whitespace rule. Add a doc test for the slug sentence.

### L131. Platforms says the hook checks the first prompt only (S4)

- **Source:** `r4emx/F-P4a2-1`
- **Where:** `skills/optimax/references/platforms.md:76`; `skills/optimax/scripts/dispatch_guard.py:2336-2338`
- **Problem:** The doc scopes the check to the first prompt. The code checks every prompt carrying the review marker.
- **Fix:** Say the hook checks a prompt carrying the review marker. Add a doc test for that wording.

### L132. Marker rules doc is stricter than the guard (S4)

- **Source:** `r4emx/F-P4a2-2`
- **Where:** `skills/optimax/references/platforms.md:36`; `skills/optimax/scripts/dispatch_guard.py:407-415`
- **Problem:** The doc forbids trailing text on the marker line. The guard also accepts up to three leading spaces, trailing whitespace and wrapping backticks.
- **Fix:** Align the doc with those allowances. Add a doc test asserting them.

### L133. Activation user tests set HOME but not USERPROFILE for children (S4)

- **Source:** `r4emx/F-PXb-2`
- **Where:** `tests/test_activation_user.py:2143`; `tests/test_activation_user.py:2163`; `tests/test_activation_user.py:2185`; `tests/test_activation_user.py:2192`; `skills/optimax/scripts/performance.py:1144`
- **Problem:** On Windows the child lock files land under the real profile, because USERPROFILE is kept.
- **Fix:** Set USERPROFILE to the fixture home in each child env. Assert both keys are present.

### L134. Ledger parse tests patch no home at all (S4)

- **Source:** `r4emx/F-PXb-3`
- **Where:** `tests/test_performance_ledger_parse.py:19`; `tests/test_performance_ledger_parse.py:33`; `tests/test_performance_ledger_parse.py:50`; `skills/optimax/scripts/performance.py:1144`
- **Problem:** On Windows, Engine writes in these tests leave lock files under the real profile.
- **Fix:** Patch HOME and USERPROFILE to a fixture home. Assert no lock file is created in the real profile path logic.

### L135. Case 2 offers ordinary tiers with older-policy models against the stated rule (S4)

- **Source:** `r5e0/F-C1b-1`
- **Where:** `skills/optimax/scripts/ladder.py:216`; `skills/optimax/scripts/ladder.py:245-249`; `CHANGELOG.md:151`
- **Problem:** The fallback offers ordinary tiers from an older-policy run models, against the changelog and docstring rule. Those models cover every current family, so the template still fills.
- **Fix:** Make case 2 match the stated rule, or reword the changelog and docstring to name the exception. Add a ladder test pinning the chosen behaviour.

### L136. Calculator mapping for older-policy models omits the design offer (S4)

- **Source:** `r5emd/F-C3-2`
- **Where:** `skills/optimax/references/calculator.md:64`; `skills/optimax/scripts/ladder.py:245-249`; `CHANGELOG.md:151`
- **Problem:** The parenthetical maps design to design-run models only. The code also offers design for an older-policy Claude ordinary run, with placeholder steps.
- **Fix:** Correct the parenthetical to match the offered tiers. Add a ladder test for an older-policy Claude ordinary run.

### L137. README template summary omits the legacy exception (S4)

- **Source:** `r5ehi/F-P4a1-2`
- **Where:** `README.md:89`; `skills/optimax/scripts/performance.py:2029-2030`
- **Problem:** The summary states the on-session template rule with no legacy exception. A legacy id gets only the assess templates.
- **Fix:** Add the legacy exception to the summary. Add a doc test asserting it.

### L138. Changelog wire withdrawal bullet omits the CI qualifier (S4)

- **Source:** `r5ehi/F-P4a1-3`
- **Where:** `CHANGELOG.md:487`; `skills/context-stack/scripts/stack.py:2256-2266`
- **Problem:** The bullet states the withdrawal with no CI qualifier. The code guards it with `not ci`, so under CI the opt-in is kept.
- **Fix:** Add the CI qualifier to the bullet. Add a doc test asserting it in that bullet.

### L139. Damaged-off test checks only that `activation` has a key (S4)

- **Source:** `r5ehi/F-PXb-2`
- **Where:** `tests/test_performance_controller.py:890`; `tests/test_performance_controller.py:867`
- **Problem:** The no-prefix branch checks key membership only, while the healthy branches pin equality with `status`. A wrong activation value would pass.
- **Fix:** Assert equality with the `status` activation here too. Extend that subtest with the equality check.

### L140. Comment says any parseable row counts a legacy id, but only session rows do (S4)

- **Source:** `r5ehi/F-C1a-3`
- **Where:** `skills/optimax/scripts/performance.py:2511-2525`; `CHANGELOG.md:245`
- **Problem:** The comment overstates the scan. A parseable launch row naming the id is ignored when the session row is damaged.
- **Fix:** Reword the comment to say a parseable session row. Add a damaged session plus parseable launch case pinning the refusal.

### L141. Skill json-template promise omits the legacy exception (S4)

- **Source:** `r5ehi/F-C3-1`
- **Where:** `skills/optimax/SKILL.md:128`; `skills/optimax/scripts/performance.py:2029-2030`
- **Problem:** The bullet promises the one-line templates for an on session with no exception. A legacy id gets only the assess templates, and `prepare` is refused anyway.
- **Fix:** Add the legacy exception to the bullet. Add a doc test scoped to that bullet.

### L142. Platforms required-tool definition omits the no-manifest case (S4)

- **Source:** `r5ehi/F-C3-2`
- **Where:** `skills/optimax/references/platforms.md:76`; `skills/optimax/scripts/dispatch_guard.py:546-555`
- **Problem:** The definition omits the case with no manifest, where the guard requires nothing. Following the doc still passes.
- **Fix:** Add the missing or unusable manifest exception to the definition. Add a doc test in that paragraph.

### L143. Unverified hint names `receipt_command` for the next runs (S4)

- **Source:** `r5exh/F-P1-1`
- **Where:** `skills/optimax/scripts/performance.py:2080-2083`; `skills/optimax/scripts/performance.py:2040`; `skills/optimax/references/calculator.md:65`
- **Problem:** The hint speaks of the next runs, which need an on session. An on `status` prints `receipt_command`, so nobody is led to a wrong action.
- **Fix:** Qualify the hint to the on-session route. Add a status test for the hint wording when off.

### L144. Changelog template bullet omits the legacy exception (S4)

- **Source:** `r5exh/F-P4a1-1`
- **Where:** `CHANGELOG.md:171`; `skills/optimax/scripts/performance.py:2029-2030`; `CHANGELOG.md:245`
- **Problem:** The bullet states the on-session template rule with no legacy exception, while the legacy bullet in the same release states it.
- **Fix:** Add the legacy exception to the bullet. Add a doc test scoped to that bullet.

### L145. Install headless templates omit the legacy exception (S4)

- **Source:** `r5exh/F-P4a1-2`
- **Where:** `INSTALL.md:65`; `skills/optimax/scripts/performance.py:2029-2030`
- **Problem:** The install text names three one-line templates for an on session. A legacy id gets no prepare one-line template.
- **Fix:** Add the legacy exception to the install sentence. Add a doc test asserting it.

### L146. Changelog install bullet omits the CI qualifier (S4)

- **Source:** `r5exh/F-P4a1-3`
- **Where:** `CHANGELOG.md:486`; `skills/context-stack/scripts/stack.py:2256-2266`
- **Problem:** The bullet states the withdrawal with no CI qualifier. The code guards that outcome with `not ci`.
- **Fix:** Add the CI qualifier to the bullet. Add a doc test asserting it there.

### L147. Site build decode crash does not name the file (S4)

- **Source:** `r5exh/F-P4b-2`
- **Where:** `site/scripts/content.mjs:269`; `site/scripts/content.mjs:244`; `site/content/docs/website.md:39`
- **Problem:** A malformed escape in a link fails with a bare URI error and names neither file nor link. The website docs promise the build names the file and the problem.
- **Fix:** Catch decode errors and report them with the page and link. Add a site test with a malformed escape link.

### L148. Guard header allows `unavailable` for unconsented tools too loosely (S4)

- **Source:** `r5exh/F-PXa-2`
- **Where:** `skills/optimax/scripts/dispatch_guard.py:96`; `skills/optimax/references/platforms.md:76`
- **Problem:** The header says absent or unconsented tools may say `unavailable`. An installed tool with no consent file is required under the platforms definition.
- **Fix:** Reword the header to match the required definition. Add a doc test pinning the header wording.

### L149. Own-row-bad subtest never pins the cut (S4)

- **Source:** `r5exh/F-PXb-1`
- **Where:** `tests/test_performance_controller.py:2812-2824`
- **Problem:** The subtest pins only the response and the last row. An append-without-cut regression would pass, unlike the sibling subtest that pins the row count.
- **Fix:** Assert the repaired row count and a healthy status reload in this subtest.

### L150. Damaged-ledger helper accepts append-only for valid-prefix cases (S4)

- **Source:** `r5exh/F-PXb-2`
- **Where:** `tests/test_performance.py:146-156`; `tests/test_performance.py:1397`
- **Problem:** The no-valid-prefix fallback accepts append-only. The corrupt-launch loop has a valid prefix but passes none, so an append-only regression would pass.
- **Fix:** Pass the valid prefix for those loop cases, or require the cut branch there. Update the helper callers and assertions.

### L151. Round 5 changelog pins check the whole newest section (S4)

- **Source:** `r5exh/F-PXb-3`
- **Where:** `tests/test_doc_commands.py:1578-1601`
- **Problem:** `newest()` returns the whole section with no tie to each phrase bullet. Moving a phrase within the section would still pass.
- **Fix:** Scope each phrase to its bullet. Replace the section-wide asserts with bullet-scoped ones.

### L152. Holder scan stops at a bad first row and misses the named holder (S4)

- **Source:** `r5exh/F-C1a-1`
- **Where:** `skills/optimax/scripts/activation.py:1092-1094`; `skills/optimax/scripts/performance.py:2657-2665`; `skills/optimax/references/calculator.md:71`
- **Problem:** The early return on a bad first row lets the grammar error surface instead of naming the other holder. The `off` is refused either way.
- **Fix:** Continue the holder scan past a bad first row, or report the holder from later rows. Add a test with a damaged first metadata row naming bob.

### L153. Skill receipt promise omits the legacy exception (S4)

- **Source:** `r5exh/F-C3-1`
- **Where:** `skills/optimax/SKILL.md:91`; `skills/optimax/scripts/performance.py:2029-2030`
- **Problem:** The skill promises an on-session `receipt_command`. A legacy id returns only the assess templates.
- **Fix:** Add the legacy exception to the skill sentence. Add a doc test asserting it.

### L154. Site template lists omit the legacy exception (S4)

- **Source:** `r5exh/F-C3-2`
- **Where:** `site/content/docs/ledger-and-controller.md:108`; `site/content/help/session-controls.md:104`; `skills/optimax/scripts/performance.py:2029-2030`
- **Problem:** Both pages list every template with only the off or unset exception. A legacy id gets only the assess templates.
- **Fix:** Add the legacy exception on both pages. Add doc tests asserting it on each page.

### L155. Changelog complete-templates bullet omits the legacy exception (S4)

- **Source:** `r5emx/F-P4a1-1`
- **Also found by:** round 5 Max rung (`r5emx/F-C3-4`).
- **Where:** `CHANGELOG.md:191`; `skills/optimax/scripts/performance.py:2029-2030`
- **Problem:** The bullet states the full on-session set with no legacy exception. A legacy id gets only the assess templates.
- **Fix:** Qualify the bullet with the legacy exception. Add a doc test scoped to that bullet.

### L156. Changelog headless step omits the legacy exception (S4)

- **Source:** `r5emx/F-P4a1-3`
- **Where:** `CHANGELOG.md:68`; `skills/optimax/scripts/performance.py:2029-2030`
- **Problem:** The step points headless runs at the one-line templates that `on` and `status` print. A legacy id gets no prepare one-line template.
- **Fix:** Qualify the step for a legacy id. Add a doc test asserting the qualifier.

### L157. Changelog keep and withdraw bullet omits the CI qualifier (S4)

- **Source:** `r5emx/F-P4a1-4`
- **Where:** `CHANGELOG.md:488`; `skills/context-stack/scripts/stack.py:2240-2257`
- **Problem:** The bullet states the keep and withdraw outcomes with no CI qualifier. The code imposes `not ci` on both outcomes.
- **Fix:** Add the CI qualifier to the bullet. Add a doc test asserting it there.

### L158. Skill names only `spawn_agent` for Codex dispatch (S4)

- **Source:** `r5emx/F-P4a2-2`
- **Where:** `skills/optimax/SKILL.md:112`; `hooks/hooks.json:19`
- **Problem:** The skill names only `spawn_agent` as the Codex dispatch. The guard also judges the flattened collaboration spawn name.
- **Fix:** Name both Codex spellings in the skill sentence. Add a doc test asserting both names there.

### L159. Platforms headless templates omit the legacy exception (S4)

- **Source:** `r5emx/F-C3-3`
- **Where:** `skills/optimax/references/platforms.md:48`; `skills/optimax/scripts/performance.py:2029-2030`
- **Problem:** The paragraph names all three one-line templates with no legacy exception. A legacy id gets no prepare one-line template.
- **Fix:** Add the legacy exception to that sentence. Add a doc test scoped to the paragraph.

### L162. Receipt folder-count test depends on scandir order (S4)

- **Source:** `r6el/F-C1a-2`
- **Where:** `tests/test_receipt.py:332-350`; `skills/optimax/scripts/receipt.py:324-334`
- **Problem:** The test creates 4,101 folders with no control over scan order. Whether the match is scanned past the old bound depends on the filesystem.
- **Fix:** Force the empty folders to be scanned before the matching folder. Make the test fail on the old count bound.

### L163. Heredoc scanner exempts a function on any `windows=` substring (S4)

- **Source:** `r6el/F-C1b-2`
- **Where:** `tests/test_platform_guards.py:1453-1462`
- **Problem:** A comment containing `windows=` can hide an unguarded POSIX heredoc assertion. No current test is affected.
- **Fix:** Require the `windows=` argument that drives the asserted template, not any substring. Add scanner cases with a comment-only mention.

### L164. Calculator off-refusal sentence is broader than the code (S4)

- **Source:** `r6el/F-C3-2`
- **Where:** `skills/optimax/references/calculator.md:65`; `skills/optimax/scripts/performance.py:3152-3164`; `CHANGELOG.md:246`
- **Problem:** The last sentence says an off or unset refusal names the fields and the forms. A receipt-field gap instead gets the receipt command.
- **Fix:** Qualify the sentence to gaps with no receipt field missing. Add a doc test asserting the qualifier in that paragraph.

### L165. Assess-refusal doc test passes if the branches swap (S4)

- **Source:** `r6el/F-C3-3`
- **Where:** `tests/test_doc_commands.py:4566-4572`; `skills/optimax/scripts/performance.py:3152-3155`
- **Problem:** The test asserts substrings across the whole file. Swapping the on and off branches would still pass.
- **Fix:** Scope the assertions to the refusal branches and their state conditions. Add branch-order assertions.

### L166. Testing page guard row omits the other-lane files (S4)

- **Source:** `r6el/F-C4-1`
- **Where:** `site/content/docs/testing-and-verification.md:27`; `tests/test_platform_guards.py:23-24`
- **Problem:** The row claims coverage for each test needing a POSIX feature. Three files are left to other lanes and are not read by this guard.
- **Fix:** Qualify the row with the other-lane exclusion. Add a doc test asserting the exclusion is named.

### L167. Damaged-ledger helper misses a launch row with a garbled event type (S4)

- **Source:** `r6emd/F-C1a-2`
- **Where:** `skills/optimax/scripts/performance.py:217-230`; `skills/optimax/references/calculator.md:66`
- **Problem:** The helper looks only at rows whose event type is exactly session or launch. A cut launch row with a garbled event type but session data is missed.
- **Fix:** Inspect discarded row data even when the event type column is garbled. Add a damaged `off` test asserting a null result.

### L169. Heredoc scanner skips helper functions (S4)

- **Source:** `r6emd/F-C1b-2`
- **Where:** `tests/test_platform_guards.py:1460-1462`; `tests/test_performance_controller.py:2151-2161`
- **Problem:** The scanner skips every function not named `test_`, `setUp`, `fake_git` or `git_returns`. A helper such as `body()` reverted to a POSIX-only assertion would pass.
- **Fix:** Scan helpers used by tests as well. Add a scanner case naming such a helper.

### L170. Legacy receipt doc test ignores the gating conditions (S4)

- **Source:** `r6emd/F-C3-4`
- **Where:** `tests/test_doc_commands.py:4595-4601`; `skills/optimax/scripts/performance.py:349`; `skills/optimax/scripts/performance.py:3159-3160`
- **Problem:** The test only checks that two strings appear anywhere in the file. Removing or inverting the legacy conditions would still pass.
- **Fix:** Scope the assertions to the receipt command builder and the refusal fallback. Assert their legacy conditions.

### L172. Unverified notice points to a `receipt_command` off status does not print (S4)

- **Source:** `r6ehi/F-P1-2`
- **Where:** `skills/optimax/scripts/performance.py:298-300`; `skills/optimax/scripts/performance.py:3113-3114`; `skills/optimax/references/calculator.md:65`
- **Problem:** The notice tells the user to use the `receipt_command` of `status`. Off or legacy status prints none, although the working route is documented.
- **Fix:** Reword the notice for those states to name the working route. Add an assess test for the off-state wording.

### L173. Startup ledger check treats a timed-out enumeration as no ledger (S4)

- **Source:** `r6ehi/F-P2b-2`
- **Where:** `skills/optimax/scripts/activation.py:990-995`; `skills/optimax/scripts/activation.py:1488-1497`; `skills/optimax/references/calculator.md:57`
- **Problem:** The enumeration cap raises TimeoutError, which the check catches as no ledger. The startup hint is then lost.
- **Fix:** Report the enumeration as incomplete instead of absent. Add a test with more entries than the cap before a ledger.

### L174. Receipt deadline test stops at the first check only (S4)

- **Source:** `r6ehi/F-PXb-4`
- **Where:** `tests/test_receipt.py:352-369`; `skills/optimax/scripts/receipt.py:319`; `skills/optimax/scripts/receipt.py:326`; `skills/optimax/scripts/receipt.py:334`
- **Problem:** The test passes an always-expired callback, so the scan stops before any folder is read. Removing the in-scan checks would still pass.
- **Fix:** Expire the callback only after some folders are scanned. Assert the mid-scan stop.

### L175. Damaged-ledger helper misses a session row whose data names no session (S4)

- **Source:** `r6ehi/F-C1a-2`
- **Where:** `skills/optimax/scripts/performance.py:224-227`; `skills/optimax/references/calculator.md:66`
- **Problem:** A discarded session or launch row with parseable dict data naming no session returns false. Damaged `off` can then report the kept-prefix list instead of null.
- **Fix:** Treat such a row as touching the session. Add a damaged `off` test asserting a null result.

### L176. Run-id scan lets a file error escape instead of skipping that folder (S4)

- **Source:** `r6exh/F-P2b-1`
- **Where:** `skills/optimax/scripts/receipt.py:332-344`; `skills/optimax/scripts/receipt.py:288`; `skills/optimax/references/platforms.md:134`
- **Problem:** An OSError from scanning, stating or opening a transcript escapes the narrow catch and exits 6. The trigger replayed was a hand-made unreadable transcript.
- **Fix:** Skip a folder or entry on OSError and keep searching. Add a run-id test with an unreadable transcript beside a complete match.

### L177. Withdraw prompt speaks of recording consent (S4)

- **Source:** `r6exh/F-P3-1`
- **Where:** `skills/context-stack/scripts/stack.py:2401`; `skills/context-stack/scripts/stack.py:1301`; `skills/context-stack/scripts/stack.py:1304`
- **Problem:** Withdrawal reuses the approve prompt and abort text, which speak of recording consent. A withdrawal records a revocation, and nothing changes on refusal.
- **Fix:** Use withdrawal wording for this prompt and abort text. Add a CLI test asserting the withdrawal wording.

### L178. Changelog assess-refusal bullet states the forms unconditionally (S4)

- **Source:** `r6exh/F-P4a1-2`
- **Where:** `CHANGELOG.md:246`; `skills/optimax/scripts/performance.py:3152-3155`; `skills/optimax/scripts/performance.py:3161-3164`
- **Problem:** The bullet says the forms are named unconditionally. The code names them only when no receipt field is missing.
- **Fix:** Qualify the bullet to that case. Add a doc test asserting the qualifier in the bullet.

### L179. Torn CSV tail is invisible to the discarded-rows check (S4)

- **Source:** `r6exh/F-PXa-2`
- **Where:** `skills/optimax/scripts/performance.py:2585-2586`; `skills/optimax/references/calculator.md:66`
- **Problem:** A torn tail never becomes a row, so the discarded slice is empty. Damaged `off` can report the kept-prefix list instead of null.
- **Fix:** Treat a torn tail in the cut region as unknown discarded rows. Add a torn-tail damaged `off` test asserting null.

### L180. Lenient-off doc test anchors pass anywhere in the file (S4)

- **Source:** `r6exh/F-PXb-3`
- **Where:** `tests/test_doc_commands.py:4439-4444`; `skills/optimax/scripts/performance.py:2584-2588`; `skills/optimax/scripts/performance.py:2608`
- **Problem:** The test asserts five anchors anywhere in the file without scoping to the lenient-off builder. Detached copies would pass.
- **Fix:** Split the source to that builder and assert the anchors inside it. Add the scoped assertions.

### L181. User tests override HOME only for subprocesses (S4)

- **Source:** `r6exh/F-PXb-4`
- **Where:** `tests/test_performance_user.py:448-449`; `tests/test_performance_user.py:466`; `skills/optimax/scripts/performance.py:1144`
- **Problem:** On Windows the subprocess lock files stay under the real USERPROFILE, because only HOME is overridden.
- **Fix:** Set USERPROFILE to the fixture directory in both envs. Assert both keys are set.

### L182. Changelog legacy bullet omits the while-on qualifier (S4)

- **Source:** `r6exh/F-C3-1`
- **Where:** `CHANGELOG.md:245`; `skills/optimax/references/calculator.md:64`; `skills/optimax/scripts/performance.py:2087-2088`
- **Problem:** The bullet omits the while-on qualifier for the kept templates. The calculator states the off case and the off refusal names the forms.
- **Fix:** Add the while-on qualifier to the bullet. Add a doc test asserting it there.

### L183. Your-data page defines the Stop hook only for an on session (S4)

- **Source:** `r6emx/F-P4b-3`
- **Where:** `site/content/help/your-data.md:61`; `skills/optimax/scripts/dispatch_guard.py:2354-2358`
- **Problem:** The page defines the Stop hook only in a session that is on. The code also blocks an unset session under a standing default.
- **Fix:** Add the unset-session block to the page. Add a doc test asserting that case is named.

### L184. Faq and glossary name only assessed helpers for follow-up denial (S4)

- **Source:** `r6emx/F-P4b-4`
- **Where:** `site/content/help/faq.md:25`; `site/content/help/glossary.md:64`; `skills/optimax/scripts/dispatch_guard.py:71`
- **Problem:** Both pages name only assessed helpers. The guard also denies messages to abandoned helpers, with the same remedy.
- **Fix:** Say assessed or abandoned on both pages. Add doc tests asserting abandoned is named beside assessed.

### L185. Legacy-template doc test anchors pass anywhere in the file (S4)

- **Source:** `r6emx/F-C3-1`
- **Where:** `tests/test_doc_commands.py:4410-4417`; `skills/optimax/scripts/performance.py:2029-2030`
- **Problem:** The test asserts three anchors over the whole file with no split to the template builder. Relocating them would defeat the pin.
- **Fix:** Scope the assertions to the legacy branch in the template builder. Add the scoped assertions.

### L186. Printed command test depends on a python3 on PATH (S4)

- **Source:** `ADV-R7/x1-python3`
- **Where:** `tests/test_performance_user.py:448`; `tests/test_performance_user.py:466`; `tests/test_performance_user.py:664`
- **Problem:** The helper runs each split printed command as written, starting with python3. It depends on a python3 on PATH and may run a different interpreter from the suite.
- **Fix:** Replace the first word of each split command with sys.executable before running it, as at line 664. Add a test asserting neither run uses a python3 from PATH.

### L187. Stop reason test splits POSIX text with the host splitter (S4)

- **Source:** `ADV-R7/dg-2895`
- **Where:** `tests/test_dispatch_guard.py:3044-3045`; `tests/test_dispatch_guard.py:3059`; `tests/test_dispatch_guard.py:3064`
- **Problem:** The test forces windows=False text, but splits it without patching is_windows. On Windows the Windows splitter gives the same words for its fixed paths, so it passes by accident.
- **Fix:** Wrap both splits with `patch.object(_hostcase, "is_windows", return_value=False)`, as the other such tests do. Add a run with is_windows patched True asserting the POSIX words are still returned.

### L188. Stored `disable_cm_plugin` failure steers install rewire withdrawal (S4)

- **Source:** `r7e0/F-C2-1`
- **Where:** `skills/context-stack/scripts/stack.py:1539-1540`; `skills/context-stack/scripts/stack.py:2204-2205`
- **Problem:** On a Codex-only rewire, a stored `disable_cm_plugin` opt-in is reported as failed. This steers line 1539 away from withdrawing the fresh set. A different fresh opt-in can be kept when no gated work finished. This is static trace only.
- **Fix:** Judge the line 1539 branch on fresh opt-ins only, or exclude stored gates from the failed list used for that branch. Add a Codex-only install or update test with stored `disable_cm_plugin` and a fresh opt-in, asserting the fresh opt-in is withdrawn when no gated work ran.

### L189. Calculator templates sentence has a detached fragment (S4)

- **Source:** `r7e0/F-C3-3`
- **Where:** `skills/optimax/references/calculator.md:64`
- **Problem:** Line 64 reads "`prepare` also returns `pending_runs`. and never a tier..." The appended clause is detached by a full stop. This is cosmetic and leads nobody to a wrong action.
- **Fix:** Join the sentence so it reads "`prepare` also returns `pending_runs` and never a tier..." Add a doc test asserting that joined phrase in the paragraph.

### L190. Changelog Codex-only disable bullet omits the CI exception (S4)

- **Source:** `r7el/F-C2-1`
- **Where:** `CHANGELOG.md:481`; `skills/context-stack/scripts/stack.py:2186`; `skills/context-stack/scripts/stack.py:2161`
- **Problem:** CHANGELOG.md:481 states the fresh `disable_cm_plugin` withdrawal for a wire that does not select Claude, with no CI exception. The gate failure loop is inside the not-skipped apply branch. Under CI the grant is kept, which is the deliberate reported-skip rule. The changelog bullet does not state that exception.
- **Fix:** Add the CI exception to the bullet at CHANGELOG.md:481. Add a doc test scoped to that bullet asserting the qualifier.

### L191. Status template anchor tests read the whole performance file (S4)

- **Source:** `r7el/F-C3-3`
- **Where:** `tests/test_doc_commands.py:4030`; `tests/test_doc_commands.py:4152`; `tests/test_doc_commands.py:4498-4500`
- **Problem:** Lines 4030 and 4152 assert the enabled templates anchor anywhere in the whole file, with no scoping to `_status`. Lines 4498 to 4500 assert the `executor_template` call and definition whole-file, with no scoping to `_templates` or `known_executor`. Relocating an anchor elsewhere would still pass while the pinned behaviour is broken.
- **Fix:** Scope the first anchors to `_status` source and the executor anchors to `_templates` and `known_executor`. Moving an anchor out of its function must then fail the test.

### L192. `glab` config lookup has no Windows branch (S4)

- **Source:** `r7ehi/F-P1-1`
- **Where:** `skills/optimax/scripts/identity.py:244-254`; `skills/optimax/scripts/identity.py:56-59`
- **Problem:** `glab_config_dir` has no platform argument and no Windows branch. It returns `~/.config/glab-cli` when no explicit or XDG directory is set. `gh_config_dir` at lines 56 to 59 does have a Windows APPDATA branch. On Windows a signed-in `glab` login can therefore be missed and detection falls through to asking the user. This is static trace only.
- **Fix:** Add a platform argument and a Windows APPDATA `glab-cli` branch before the `~/.config` fallback, matching the `gh` resolver order. Add a Windows `glab_config_dir` test with APPDATA set asserting the APPDATA path.

### L193. Changelog unwired opt-in bullets omit the CI qualifier (S4)

- **Source:** `r7ehi/F-P3-1`
- **Where:** `CHANGELOG.md:478-479`; `skills/context-stack/scripts/stack.py:2223`; `skills/context-stack/scripts/stack.py:2279`; `skills/context-stack/scripts/stack.py:2333`
- **Problem:** The bullets at CHANGELOG.md:478-479 state the fresh opt-in withdrawals for unwired tools with no CI qualifier. The code guards those marks with `not ci` at stack.py:2223, 2279 and 2333. Under CI a fresh opt-in is kept, because a CI skip is a reported skip at stack.py:2221.
- **Fix:** Add the CI qualifier to both bullets at CHANGELOG.md:478-479. Add doc tests scoped to each bullet asserting the qualifier.

### L194. Status retired tier exclusion does not match the ladder docstring (S4)

- **Source:** `r7exh/F-P1-1`
- **Where:** `skills/optimax/scripts/performance.py:2008-2009`; `skills/optimax/scripts/performance.py:2994-2999`; `skills/optimax/scripts/ladder.py:319-320`
- **Problem:** Status falls back to a retired track and builds its view like a live track. The ladder then leaves out a tier `prepare` would accept, because the retired branch at performance.py:2994-2999 has no revert check. Leaving out an unprovable tier is the documented conservative rule. The mismatch is only with the unqualified docstring claim at ladder.py:319-320.
- **Fix:** Qualify ladder.py:319-320 for live tracks and say a retired tier may be left out. Add a retired track status test pinning the chosen offer and the docstring wording.

### L195. Policy enabled-session paragraph omits abandoned helpers for follow-up denial (S4)

- **Source:** `r7exh/F-P4a2-1`
- **Where:** `skills/optimax/references/policy.md:87`; `skills/optimax/scripts/dispatch_guard.py:1813`; `skills/optimax/references/calculator.md:98`
- **Problem:** Policy.md:87 names only a helper whose run is already assessed for the follow-up deny. The guard at dispatch_guard.py:1813 also denies an abandoned helper. Calculator.md:98 states assessed or abandoned. This wording gap is static trace only.
- **Fix:** Say assessed or abandoned in the policy.md:87 follow-up sentence. Add a doc test asserting abandoned helpers are named there.

### L196. Policy session-mode paragraph omits abandoned helpers for follow-up denial (S4)

- **Source:** `r7emx/F-P1-1`
- **Where:** `skills/optimax/references/policy.md:160`; `skills/optimax/references/calculator.md:98`; `skills/optimax/scripts/dispatch_guard.py:1813`
- **Problem:** Policy.md:160 names only follow-ups to assessed helpers for the dispatch guard. The guard also denies a follow-up to an abandoned helper at dispatch_guard.py:1813. Calculator.md:98 states assessed or abandoned. This is a separate line from policy.md:87 and is static trace only.
- **Fix:** Say follow-ups to assessed or abandoned helpers at policy.md:160. Add a doc test scoped to that sentence asserting abandoned helpers are named.

### L197. Incomplete scan note omits the enumeration failure (S4)

- **Source:** `r7emx/F-P2b-3`
- **Where:** `skills/optimax/scripts/activation.py:1592-1593`; `skills/optimax/scripts/activation.py:1003-1004`; `skills/optimax/scripts/activation.py:1143`
- **Problem:** The note at activation.py:1592-1593 names only more than 256 ledgers or the time budget. The listing keeps partial names and reports incomplete on an enumeration OSError at lines 1003-1004, fed into line 1143. An enumeration failure is therefore misdescribed in the note. The pass `--user` advice that follows stays correct.
- **Fix:** Name an enumeration or listing failure in the note at activation.py:1592-1593. Add a hook test with a patched mid-listing OSError asserting the note mentions enumeration.

### L198. Testing page skip list omits the node skip (S4)

- **Source:** `r7emx/F-P4b-1`
- **Where:** `site/content/docs/testing-and-verification.md:73-77`; `tests/test_dispatch_guard.py:5394-5397`; `tests/test_dispatch_guard.py:5419`
- **Problem:** The page says the skip reasons are the ones the test files give. The tools bullet names git, FIFO and `os.getuid`, but not the node skip. The dispatch guard tests skip the JavaScript cross-check at line 5419 when node is not available. A missing item in a skip list leads nobody to a wrong action.
- **Fix:** Add the node not available reason to the tools bullet in the skip list. Extend the doc test for the skip section to require node.

### L199. Platform guard walker misses deep base classes and crashes on attribute bases (S4)

- **Source:** `r8e0/F-C1c-1`
- **Where:** `tests/test_platform_guards.py:796-805`
- **Problem:** The Name branch yields a base class without recursing into its bases, and the attribute branch passes a str where a class node is expected. The chain can miss UserSandbox and Sandbox, and base.Sandbox classes crash the walker. No current must-pass target reaches a skip through these gaps, so nothing goes unchecked today.
- **Fix:** Recurse through Name bases and pass the class node, not its name, on the attribute branch. Add hierarchy tests for a deep Name chain and for a base.Sandbox class.

### L200. Platform guard walker stops at four hops and misses setUp and module helper skips (S4)

- **Source:** `r8e0/F-C1c-2`
- **Where:** `tests/test_platform_guards.py:835-865`
- **Problem:** The walker stops after four hops, adds setUp nodes without expanding them, and never searches module level helpers. A skip reached by any of those paths is missed. No current target setUp or module level helper contains a skip, so this is a latent test gap.
- **Fix:** Follow calls until no new method is found, expand setUp and setUpClass, and include module level helpers in the search. Add synthetic must-pass targets with a deep chain, a setUp helper skip, and a module helper skip.

### L201. Templates paragraph doc test compares only the last three sentences (S4)

- **Source:** `r8e0/F-C3-1`
- **Where:** `tests/test_doc_commands.py:4675-4677`; `tests/test_doc_commands.py:4695-4697`
- **Problem:** The test compares only the last three sentences, although its comment says the paragraph is pinned whole. A broken fragment restored earlier in the paragraph still passes. This is a test weakness and changes no behaviour.
- **Fix:** Compare every sentence in the paragraph, or assert that the broken fragment is absent anywhere in it. Add a case with the fragment inserted before the final sentences.

### L202. Calculator says prepare never moves a track down, but perfect performance does (S4)

- **Source:** `r8e0/F-C3-2`
- **Where:** `skills/optimax/references/calculator.md:64`; `skills/optimax/scripts/ladder.py:841-844`; `skills/optimax/scripts/ladder.py:851-853`
- **Problem:** The sentence says prepare never moves a track down. Perfect performance moves a track down to a lower rung. The advice to list every supported rung and the refusal that names the current rung stay correct, so only the stated reason is wrong.
- **Fix:** Qualify the reason to the case the sentence addresses, such as a current rung that is unavailable. Add a doc test pinning the qualified wording.

### L203. Platform guard class decorator check misses needs and posix_only spellings (S4)

- **Source:** `r8el/F-C1c-1`
- **Where:** `tests/test_platform_guards.py:874-877`; `tests/test_platform_guards.py:886`
- **Problem:** The class decorator check looks only for skip in the segment. It misses the needs_ and posix_only spellings that the method decorator check catches. No current must-pass class carries such a decorator, so no target can skip this way today.
- **Fix:** Use the same decorator spellings in the class check as in the method check. Add a walker case with a class level needs_ or posix_only decorator.

### L204. Spaced temporary path control relabels any skip as host cannot run (S4)

- **Source:** `r8el/F-C1c-2`
- **Where:** `tests/test_platform_guards.py:752-758`; `tests/test_platform_guards.py:760-772`
- **Problem:** The control relabels any skip reason as host cannot run, although its comment promises only host limit reasons. No current spaced target is shown to skip for another reason, so nothing goes wrong today.
- **Fix:** Inspect the skip reason and skip only for the named host limits. Add a control case whose reason is not a host limit and assert that it does not skip as host cannot run.

### L205. Synthetic long root child envs set HOME but not USERPROFILE (S4)

- **Source:** `r8el/F-C1c-3`
- **Where:** `tests/test_performance_user.py:507-508`; `tests/test_performance_user.py:530-531`
- **Problem:** Both new child envs override only HOME, not USERPROFILE. On Windows a lock file is left under the real profile. There is no POSIX failure.
- **Fix:** Set USERPROFILE to the fixture directory alongside HOME in both envs. Assert that both keys are set.

### L206. Platform guard walker recognises only the literal _hostcase spelling (S4)

- **Source:** `r8emd/F-C1c-2`
- **Where:** `tests/test_platform_guards.py:900`
- **Problem:** The walker recognises only the literal _hostcase. attribute spelling. A bare imported helper or an aliased module name is ignored. No current must-pass target uses those spellings, so the gap is latent.
- **Fix:** Resolve bare imports and import aliases for _hostcase helpers before checking the call. Add walker cases for the bare and aliased spellings.

### L207. Calculator case 2 exactly tiers rule omits the revert exclusion (S4)

- **Source:** `r8emd/F-C3-1`
- **Where:** `skills/optimax/references/calculator.md:64`; `skills/optimax/scripts/ladder.py:407-413`
- **Problem:** The exactly the tiers whose full ladder they cover rule leaves out the revert exclusion in the case 2 offer check. A covered tier can be left out because its own track refuses a printed model. The next sentence qualifies the outcome, so nobody is led to a wrong action.
- **Fix:** Qualify the rule to covering tiers whose own track does not refuse them. Add a doc and parity test with a covered but revert excluded tier.

### L208. Retire message joins an empty host list with a double space (S4)

- **Source:** `r8ehi/F-P3-1`
- **Where:** `skills/context-stack/scripts/stack.py:3103-3104`
- **Problem:** The new nothing to retire message joins the detected hosts without a guard. With no host detected it reads in the configuration with a double space. This is cosmetic and leads nobody to a wrong action.
- **Fix:** Omit the host phrase or name a default configuration when no host was detected. Add a retire test against a home with no host directories asserting that no double space appears.

### L209. Calculator controller error sentence overstates the nested helper hint (S4)

- **Source:** `r8ehi/F-P4a2-2`
- **Where:** `skills/optimax/references/calculator.md:87`; `skills/optimax/scripts/dispatch_guard.py:1725-1727`
- **Problem:** The sentence says the deny names the off and doctor commands. The nested helper branch names only doctor and says to report to the lead. This is a wording gap and no wrong action follows.
- **Fix:** Qualify the sentence so the nested helper case names doctor only. Add a doc test asserting that qualification.

### L210. Ladder export tests write locks in the real profile on Windows (S4)

- **Source:** `r8ehi/F-PXb-3`
- **Where:** `tests/test_ladder.py:801-804`; `skills/optimax/scripts/performance.py:1100`
- **Problem:** These in-process Engine writes patch neither HOME nor USERPROFILE. On Windows a lock file is left under the real profile. This is a static trace only.
- **Fix:** Patch HOME and USERPROFILE to a temp home for these Engine writes. Assert that both keys are patched.

### L211. Calculator refusal sentence omits the tier floor check that runs first (S4)

- **Source:** `r8ehi/F-C3-1`
- **Where:** `skills/optimax/references/calculator.md:64`; `skills/optimax/scripts/ladder.py:806-808`; `skills/optimax/scripts/ladder.py:841-844`
- **Problem:** The sentence says a list without the current rung or a higher one is refused and the refusal names that rung. The floor check runs first when no listed step reaches the tier floor. That happens only when the host supports no rung at the tier floor, and the refusal still explains the problem.
- **Fix:** Qualify the sentence so the floor case is stated before the naming refusal. Add a doc test pinning the qualified sentence.

### L212. Retired tier view set in case 1 wrongly excludes the tier in case 2 (S4)

- **Source:** `r8exh/F-P1-1`
- **Where:** `skills/optimax/scripts/performance.py:2040-2047`; `skills/optimax/scripts/ladder.py:259-260`; `skills/optimax/references/calculator.md:64`
- **Problem:** A retired tier view set to None in case 1 is reused in case 2. That leaves out a tier that prepare would accept with every supported rung listed. No printed tier is refused by prepare, so only the offer is incomplete.
- **Fix:** Rebuild the retired tier view for case 2 without the case 1 printed steps before applying the accept check. Add a parity test with a retired low tier asserting that case 2 offers it and prepare accepts it.

### L213. Site follow-up summaries name only assessed helpers, not abandoned (S4)

- **Source:** `r8exh/F-P4b-2`
- **Where:** `site/content/help/limits.md:22`; `site/content/help/limits.md:34`; `site/content/docs/architecture.md:38`; `site/content/docs/index.md:20`; `site/content/help/what-is-optimax.md:68`; `site/content/docs/ledger-and-controller.md:105`
- **Problem:** These new site lines say only assessed where the correct wording is assessed or abandoned. The correct action is the same in both cases, so this is wording only.
- **Fix:** Say assessed or abandoned at each of these follow-up summaries. Add a doc test asserting that every site follow-up summary names abandoned beside assessed.

### L214. Long path mkdir test calls only its own fake, not production code (S4)

- **Source:** `r8exh/F-PXb-2`
- **Where:** `tests/test_performance_user.py:547`; `tests/test_performance_user.py:563`
- **Problem:** The test only calls the test-local fake it defines, so it can never fail on the production skip branch. What it covers is a test helper skip, not product behaviour, so nothing a user sees is wrong.
- **Fix:** Drive the real long root path under the simulated long path host instead of calling the fake directly. Add a test that fails if the production winerror skip branch is removed.

### L215. User template tests set no home for in-process Engine writes (S4)

- **Source:** `r8exh/F-PXb-3`
- **Where:** `tests/test_performance_user.py:569-570`; `skills/optimax/scripts/performance.py:1100`
- **Problem:** This new test writes through Engine.set_enabled with no USERPROFILE redirect. On Windows a lock file is left under the real profile. No test fails.
- **Fix:** Patch HOME and USERPROFILE to the fixture home for these Engine writes. Assert that both keys are patched.

### L216. Calculator case 1 floor bracket omits the rung and revert check (S4)

- **Source:** `r8exh/F-C3-1`
- **Where:** `skills/optimax/references/calculator.md:64`; `skills/optimax/scripts/ladder.py:346-349`
- **Problem:** The case 1 bracket defines the offered tiers by a step at or above the tier floor alone. It leaves out the rung and revert check that can refuse such a tier. The later sentence covers the outcome, so nobody is misled.
- **Fix:** Qualify the bracket to tiers those steps reach and whose own track accepts. Add a doc and parity test with a floor reached but rung excluded tier.

### L217. Four hook enumerations in calculator and policy name only three hooks (S4)

- **Source:** `r8emx/F-P4a2-1`
- **Where:** `skills/optimax/references/calculator.md:259`; `skills/optimax/references/policy.md:160`; `hooks/hooks.json:30`
- **Problem:** Both texts say the plugin ships four read-only hooks, then name only SessionStart, PreToolUse, and Stop. The fourth registered hook is UserPromptSubmit. This is wording only and leads to no wrong action.
- **Fix:** Name UserPromptSubmit in both enumerations. Add a doc test asserting that each enumeration names all four hooks.

### L218. Offer parity sweep never checks the templates printed by on (S4)

- **Source:** `r8emx/F-PXb-2`
- **Where:** `tests/test_performance_controller.py:3067`; `tests/test_performance_controller.py:3454`; `tests/test_performance_controller.py:3505`; `skills/optimax/scripts/performance.py:2886`
- **Problem:** The limits list names on among the checked template printers. The parity sweep discards every set_enabled result and checks only the direct templates call and the guard example. Production is correct today because both call sites pass the same rows.
- **Fix:** Assert the templates returned by on and set_enabled on shaped ledgers, in addition to the direct templates call and the guard. Add a shaped on parity test through the on result.

### L219. Activation user command tests set HOME but not USERPROFILE (S4)

- **Source:** `r8emx/F-PXb-3`
- **Where:** `tests/test_activation_user.py:814`; `tests/test_activation_user.py:836-841`; `skills/optimax/scripts/activation.py:222`; `skills/optimax/scripts/activation.py:2115`
- **Problem:** This new file sets HOME without USERPROFILE in the in-process patch and in the child envs. On Windows Path.home is not the fixture home, so the fixture home behaviour can pass untested. This is a static trace only.
- **Fix:** Set USERPROFILE to the fixture home alongside HOME in both envs. Assert that both keys are set.

### L220. Ladder docstring names a revert helper prepare never calls (S4)

- **Source:** `r8emx/F-C1a-1`
- **Where:** `skills/optimax/scripts/ladder.py:205`; `skills/optimax/scripts/performance.py:3056`; `skills/optimax/scripts/performance.py:3120`
- **Problem:** The docstring names performance._refuse_model_revert as the refusal prepare uses. That helper has no caller, and prepare calls ladder.accept directly. This is a stale cross-reference with no behaviour change.
- **Fix:** Point the docstring at the direct ladder.accept call that prepare makes. Add a doc anchor test asserting that every performance name referenced in ladder docstrings resolves to a called function.

### L221. Platform guard walker misses skips in tearDown and cleanup callbacks (S4)

- **Source:** `r8emx/F-C1c-1`
- **Where:** `tests/test_platform_guards.py:860-864`
- **Problem:** The reachable set adds only setUpClass and setUp nodes. A skip in tearDown, tearDownClass, a helper called only from tearDown, or an addCleanup callback escapes the walker. No must-pass class has a tearDown today, so this is latent and distinct from the setUp helper gap.
- **Fix:** Add tearDown and tearDownClass nodes and expand callbacks registered with addCleanup. Add synthetic must-pass targets that skip in tearDown and in a cleanup callback.

### L222. Calculator placeholder clause omits revert excluded covering tiers (S4)

- **Source:** `r8emx/F-C3-1`
- **Where:** `skills/optimax/references/calculator.md:64`; `skills/optimax/scripts/ladder.py:407-416`
- **Problem:** Placeholder models are printed whenever no case 2 tier passes the subset and accept checks, including when every covering tier is revert excluded. The sentence says placeholders appear only when the models cover none. Nothing printed is refused by prepare, so only the stated fallback condition is wrong.
- **Fix:** Qualify the clause to placeholder models when no tier qualifies, for covering or revert excluded reasons. Add a doc and code test with covering models whose tiers are all revert excluded.

### L223. Status tracks omit a dropped family's current model id (S4)

- **Source:** `r9el/F-C1a-1`
- **Where:** `skills/optimax/scripts/performance.py:2130`; `skills/optimax/scripts/performance.py:1641`; `skills/optimax/scripts/performance.py:1673`; `skills/optimax/scripts/ladder.py:685-688`; `CHANGELOG.md:219`
- **Problem:** Status prints the stored track and its stored `models` map. When a later row drops a family from that map, status shows no current id for that family. The revert refusal tells the user to pass the current id from status, but the refusal itself prints that id, so nobody is led to a wrong action.
- **Fix:** Build the status `tracks` models from the `track_view` current ids when rows are available, not from the stored map alone. Add a dropped-family test asserting that every current id named by a refusal appears in status `tracks[].models`.

### L224. Exact-root tests build the expected word with the quoter under test (S4)

- **Source:** `r9el/F-C1a-2`
- **Where:** `tests/test_performance_controller.py:262`; `tests/test_performance_controller.py:275`; `tests/test_performance_controller.py:303`; `skills/optimax/scripts/performance.py:4077-4078`
- **Problem:** These tests build the expected `--exact-root --root` text with `performance._shell_word`, the same function that prints it. If that function returned the path raw, both sides would change together and the tests would still pass. A spaced-root test checks the printed root independently, so no broken behaviour goes uncaught.
- **Fix:** Build the expected word independently of `_shell_word`, as the spaced-root test at `tests/test_performance_controller.py:321-349` does. Change these three assertions so a raw-returning quoter makes them fail.

### L225. Spelling match misses a family dropped from the stored models map (S4)

- **Source:** `r9ehi/F-P1-2`
- **Where:** `skills/optimax/scripts/performance.py:3086`; `skills/optimax/scripts/performance.py:3012`; `skills/optimax/references/calculator.md:73`
- **Problem:** `_known_model_ids` consults only the last stored models map. When a family was dropped from that map, a spelling variant of its current id is stored as given, with no `reported_model_ids`. This goes against the calculator rule that ids are matched to the stored spelling before storage. The replay shows no new epoch and no revert trip, so nobody is led to a wrong action.
- **Fix:** Make `_known_model_ids` consult the `track_view` current ids, as `prepare` does at `performance.py:3012`, not only the last stored map. Add a dropped-family test with a spelling variant asserting the stored id is the current id and `reported_model_ids` names the variant.

### L226. Platforms Codex follow-up lead clause omits abandoned runs (S4)

- **Source:** `r9ehi/F-P4a2-1`
- **Where:** `skills/optimax/references/platforms.md:78`; `skills/optimax/scripts/dispatch_guard.py:1408-1409`; `skills/optimax/scripts/dispatch_guard.py:1869-1870`
- **Problem:** The lead clause names only an assessed run. The guard also denies an abandoned helper's follow-up and prints the abandoned text. The second clause covers the abandoned case, so this is wording only.
- **Fix:** Say assessed or abandoned run in the lead clause at `platforms.md:78`. Add a doc test asserting that paragraph names abandoned beside assessed.

### L227. Overlong hook fallback prints a bare performance.py command (S4)

- **Source:** `r9emx/F-P2b-1`
- **Where:** `skills/optimax/scripts/activation.py:1951`; `skills/optimax/scripts/activation.py:1818`; `skills/optimax/SKILL.md:129`
- **Problem:** The overlong fallback text prints a bare `performance.py --root <project-root> --session <session> status` command, with placeholders and no `python3 -I -B` prefix or script path. It comes after an instruction to load the skill first, which says to run every script as `python3 -I -B`, so nobody is led to a wrong action.
- **Fix:** Print the full `python3 -I -B` status command with a script path, as the other hook commands do. Extend the overlong-text test at `tests/test_activation_user.py:1799` to assert the fallback contains `python3 -I -B` and a script path.

### L228. Platforms Codex hook list omits SessionStart as a registered hook (S4)

- **Source:** `r9emx/F-P4a2-1`
- **Where:** `skills/optimax/references/platforms.md:68`; `skills/optimax/references/platforms.md:82`; `hooks/hooks.json:4`
- **Problem:** The paragraph lists three hooks the file registers: `PreToolUse`, `UserPromptSubmit` and `Stop`. It does not name `SessionStart` as registered, although the preceding sentence names `SessionStart` as a supported event. The same file says there are four hooks, so this is wording only.
- **Fix:** Name `SessionStart` among the hooks the same file registers at `platforms.md:68`. Add a doc test asserting that paragraph states all four hooks are registered.

### L229. Track view docstring says an invalid current gives an empty view (S4)

- **Source:** `r9emx/F-C1a-1`
- **Where:** `skills/optimax/scripts/ladder.py:565-567`; `skills/optimax/scripts/ladder.py:590-596`; `tests/test_ladder.py:838-842`
- **Problem:** The docstring says a `current` that is not a mapping with a string `model_id` leaves the tier out with an empty view. The code instead falls back to the last scanned row with a string family and model id. The tests pin that fallback behaviour, so this is docstring only.
- **Fix:** Reword the docstring sentence to describe the last scanned row fallback for an invalid `current`. Add a docstring assertion beside the fallback test pinning the corrected wording.

### L230. Comments call _family_model_ids the shared track-view path (S4)

- **Source:** `r9emx/F-C1a-2`
- **Where:** `skills/optimax/scripts/performance.py:1990-1991`; `skills/optimax/scripts/dispatch_guard.py:787`; `skills/optimax/scripts/performance.py:2044`; `skills/optimax/scripts/performance.py:3012`; `tests/test_performance_controller.py:3529`
- **Problem:** The comment and the guard docstring name `_family_model_ids` as the shared path. Production calls `track_view` directly in the templates and in `prepare`. The helper is called only from the test at line 3529, so this is a stale comment only.
- **Fix:** Point both comments at the direct `track_view` calls production makes. Add a scan test that fails while either comment names `_family_model_ids` as the shared path.

### L231. Dialect-mix scan misses helper, f-string and product-default text (S4)

- **Source:** `sw10/F-SW-2`
- **Also found by:** round 10 Medium rung (`r10emd/F-C1c-1`).
- **Where:** `tests/test_platform_guards.py:479-480`; `tests/test_platform_guards.py:464`; `tests/test_platform_guards.py:477-478`; `tests/test_platform_guards.py:482-490`
- **Problem:** The scan checks each function alone. Fixed-dialect text built in a helper, in an f-string, or by a product call that defaults to the host dialect is missed when the split is in another function. A function that mentions `is_windows` and `patch` anywhere is skipped whole, even for a split outside the pin. No real test file is shown using a missed shape, so this is a latent scanner gap.
- **Fix:** Track the text across functions to the split site, or scan whole files for these shapes. Scope the pin exemption to splits inside the pin. Add scanner cases for helper-built text, an f-string split, a split after the pin block, and product-default text.

### L232. `_assert_command_in` passes when the command anchor is missing (S4)

- **Source:** `sw10o/O-4`
- **Where:** `tests/test_performance_controller.py:6097-6101`; `tests/test_performance_controller.py:6107-6114`
- **Problem:** When the text has no command anchor, the helper checks only for a newline and returns without asserting. Its four callers would pass if the product dropped the command. All four callers carry a command today, so the branch is dead code. This is a static trace only.
- **Fix:** Require the anchor in `_assert_command_in` itself instead of returning when it is missing. Add a test that calls the helper with text lacking the anchor and expects failure.

### L233. Child dialect scan reports some sites more than once (S4)

- **Source:** `adv10d2/LOW-dup`
- **Where:** `tests/test_platform_guards.py:836`; `tests/test_performance_user.py:323`; `tests/test_performance_user.py:669`
- **Problem:** A constant inside a nested def is reported under both the nested function and the enclosing function. Two flag constants on one line give two identical entries. Counts in a report are inflated. No site is missed and no product text is wrong.
- **Fix:** Report a constant only under its innermost function and drop identical duplicate entries. Add scanner cases for a nested helper constant and for two flag constants on one line, each asserting one entry.

### L234. Ready command test has a vacuous Windows branch (S4)

- **Source:** `adv10d2/LOW-435`
- **Where:** `tests/test_performance_user.py:434`; `tests/test_performance_user.py:435`
- **Problem:** On the Windows branch, `assertNotIn("--session -abc", text)` at line 435 passes vacuously because the Windows printer never prints that shape. Line 434 already pins the Windows form, so nothing is unguarded.
- **Fix:** Guard the line 435 check to the branch where the space form can appear and keep line 434 as the Windows pin. Add a case that fails if a dash id is printed with a space on the branch where the check remains.

### L235. Receipt form test uses plain `split` on child output (S4)

- **Source:** `adv10d2/LOW-split`
- **Where:** `tests/test_performance_user.py:723`; `tests/test_performance_user.py:725`; `tests/test_performance_user.py:729`; `tests/test_performance_user.py:733`; `tests/_hostcase.py:25`
- **Problem:** The receipt form test parses child output with plain `_hostcase.split` at lines 723 and 729. The pairing rule for child output says to use `child_split`. The checks at lines 725 and 733 agree on real hosts today, so this is a consistency gap and not a wrong result.
- **Fix:** Use `child_split` for both parses. Add a case with `is_windows` patched against the child dialect asserting the two receipt checks still pass.

### L236. Child dialect scan stops at base classes in other files (S4)

- **Source:** `adv10d2/N3`
- **Where:** `tests/test_platform_guards.py:630-636`
- **Problem:** `bases_of` looks up base classes only in `class_by_name`, which holds classes from the same file. A `self.X()` call whose base is in another test module, such as `base.Sandbox`, `cc.ControllerCase` or `V5Base`, resolves nowhere and passes silently instead of marking the caller in scope. Following those sibling bases adds no findings today, so this is a latent reach gap.
- **Fix:** Follow base classes into sibling test modules when building ancestors, so `self` calls resolve across files. Add a synthetic case where a base in another module runs `subprocess.run` and a derived test calls it, asserting the derived test is in scope.

### L237. Child dialect scan misses aliased subprocess calls (S4)

- **Source:** `adv10d2/N4`
- **Where:** `tests/test_platform_guards.py:781-786`
- **Problem:** The scan seeds a function only when a call is spelled through the bare name `subprocess`. A call written as `from subprocess import run` or `import subprocess as sp` would not seed, so a child read could hide from the scan. There are none in `tests/` today, so this is a latent reach gap.
- **Fix:** Resolve `from subprocess import ...` and `import subprocess as ...` spellings to the same seed. Add scanner cases for both spellings with a child read.

### L238. Child dialect scan misses flags built by concatenation or f-strings (S4)

- **Source:** `adv10C/LOW-literal`
- **Where:** `tests/test_platform_guards.py:978`; `tests/test_platform_guards.py:984`
- **Problem:** The child dialect scan looks for fixed-dialect flags only in string constants, so a flag built by concatenation such as `"--user " + name` or by an f-string is never seen. A synthetic test confirms the miss. No live site in `tests/` uses either shape today, so this is a latent gap.
- **Fix:** Match flags in the joined literal text of concatenation and f-string expressions as well as in plain string constants. Add scanner cases for `"--user " + name` and for an f-string flag, each asserting the flag is found.

### L239. Child dialect scan nested lookup spreads scope too widely (S4)

- **Source:** `adv10C/LOW-prec`
- **Where:** `tests/test_platform_guards.py:863-872`
- **Problem:** `resolve()` returns every nested def of the called name before it looks at module functions. The nested lookup can spread in-scope status to more functions than the call really reaches. It only widens the scan and never narrows it. With the nested lookup forced to empty the real tree gives the same 54 unallowed findings, so this has no effect today.
- **Fix:** Return only the nested def the call actually reaches in its scope chain, then fall back to module functions. Add a scanner case with the same name nested and at module level asserting scope does not spread to the unreachable nested def.

### L240. Two child dialect allow-list reasons cite the wrong printing lines (S4)

- **Source:** `adv10C/LOW-cite`
- **Where:** `tests/test_platform_guards.py:540`; `tests/test_platform_guards.py:558`; `tests/test_activation_user.py:1059`; `skills/optimax/scripts/activation.py:1800`; `skills/optimax/scripts/performance.py:2774-2775`
- **Problem:** The reason at line 558 cites activation.py lines 1465 and 1815, but its `on --user alice` check at line 1059 is printed at activation.py:1800. The reason at line 540 says activation prints the user, but the printer is performance.py:2774-2775. Both reasons are still true because the user is printed raw, so only the citations are wrong.
- **Fix:** Add activation.py:1800 to the first reason and name performance.py:2774-2775 as the printer in the second. Add a check that each allow-list reason cites the line that prints the flag it excuses.

### L241. Printed command helper loses a command with a backtick in its path (S4)

- **Source:** `r10el/F-C1c-1`
- **Where:** `tests/_hostcase.py:106`; `skills/optimax/scripts/activation.py:1487`
- **Problem:** The span regex stops at a backtick inside a quoted path. For a root holding a backtick, `printed_commands` returns no commands. Replay observed an empty result for such a root. The product prints the path correctly inside a backtick span.
- **Fix:** Make the span extraction allow a backtick inside a quoted path. Add a test with a backtick root expecting the single full argv.

### L242. Child dialect scan skips every quoted flag value (S4)

- **Source:** `r10emd/F-C1c-2`
- **Where:** `tests/test_platform_guards.py:989`; `tests/test_performance_user.py:421`
- **Problem:** Line 989 skips any flag value that starts with a quote, single or double. A POSIX single quoted literal such as `--root '/tmp/my repo'` passes the child scan unchecked. Existing quoted literals are printer pinned, so nothing breaks today.
- **Fix:** Scan quoted flag values too, or pin them as the existing printer pinned cases are pinned. Add a scanner case with a single quoted `--root` literal in a child reading function asserting it is flagged.

### L243. Stack deny line omits the unlisted tool instead of saying unavailable (S4)

- **Source:** `r10ehi/F-P2a-2`
- **Where:** `skills/optimax/scripts/dispatch_guard.py:688`; `skills/review-ladder/SKILL.md:47`; `skills/optimax/references/calculator.md:91`
- **Problem:** With only one of graphify and leanctx listed, the printed stack line omits the other tool key. The docs say a tool the guard does not require says `unavailable`. The shorter line still passes the guard, so nothing is wrongly denied.
- **Fix:** Always print the unlisted tool with `unavailable`. Add a test for each single listed case asserting the other key says `unavailable`.

### L244. Ledger directory check folds case on a case sensitive volume (S4)

- **Source:** `r10ehi/F-P2b-1`
- **Where:** `skills/optimax/scripts/activation.py:742`; `skills/optimax/scripts/activation.py:735`
- **Problem:** The check case folds the `model-perf` segment. A prefs path under a distinct `MODEL-PERF` directory is refused on a case sensitive volume, although that directory holds no ledger. This is a conservative refusal on a contrived path, with no wrong write.
- **Fix:** Compare the segment exactly where the filesystem is case sensitive, or fold only when the names are the same directory. Add a test with a `MODEL-PERF` sibling path on a case sensitive filesystem expecting the write.

### L245. Activation test backtick spans truncate at a backtick in the path (S4)

- **Source:** `r10ehi/F-PXb-1`
- **Where:** `tests/test_activation.py:793`; `tests/test_activation.py:816`; `skills/optimax/scripts/activation.py:1487`
- **Problem:** The findall span stops at a backtick inside the quoted root. At line 793 the split raises on the unbalanced fragment. At line 816 the truncated fragment is checked instead of the real command. This needs a backtick in the checkout or temp path, with no product fault.
- **Fix:** Extract the printed command backtick safe at both sites, or reuse a shared helper. Add a case with a backtick root expecting the one full status argv.

### L246. Activation user command helper truncates at a backtick in the path (S4)

- **Source:** `r10ehi/F-PXb-2`
- **Where:** `tests/test_activation_user.py:891`; `skills/optimax/scripts/activation.py:1487`
- **Problem:** The `commands` helper returns only the fragment before a backtick in the quoted root. Callers that filter for status then fail, and callers that run the fragment run a truncated command. This needs a backtick in the checkout or temp path, with no product fault.
- **Fix:** Make the helper backtick safe. Add a test with a backtick root expecting the full command.

### L247. Dispatch guard test helper truncates at a backtick in the path (S4)

- **Source:** `r10ehi/F-PXb-3`
- **Where:** `tests/test_dispatch_guard.py:72`; `tests/test_dispatch_guard.py:1604`; `skills/optimax/scripts/activation.py:1487`
- **Problem:** Both the helper at line 72 and the direct findall at line 1604 truncate at a backtick in the project root. The two command checks then fail or never see the whole command. This needs a backtick in the root, with no product fault.
- **Fix:** Use a backtick safe extraction at both sites. Add a case with a backtick root expecting two whole commands.

### L248. Template test expects the raw script path instead of the placeholder (S4)

- **Source:** `r10ehi/F-C1a-1`
- **Where:** `tests/test_performance_controller.py:2199`; `skills/optimax/scripts/performance.py:2071`; `skills/optimax/scripts/activation.py:1482`
- **Problem:** The script needle is `_hostcase.quote(str(SCRIPT))`, which never substitutes a placeholder. The product prints `<path>` for a script path over 300 characters or unsafe on Windows. The test then fails although the printed command is correct.
- **Fix:** Build the script needle with the placeholder rule, as the root needle does through `expected_root`. Add a case with a long script path expecting the placeholder form.

### L249. Doctor command test expects the raw script path instead of the placeholder (S4)

- **Source:** `r10ehi/F-C1a-2`
- **Where:** `tests/test_performance_controller.py:6276`; `tests/test_performance_controller.py:6298`; `skills/optimax/scripts/performance.py:1363`
- **Problem:** The test binds the resolved script path verbatim and asserts it as the script word. The doctor printer can print `<path>` for a long or Windows unsafe script path. The test then fails although the printed command is correct. No failing run was observed.
- **Fix:** Expect the placeholder form for such a path, as the printer prints it. Add a case with a long or unsafe script path expecting `<path>`.

### L250. Child dialect scan exempts a whole function for one guarded branch (S4)

- **Source:** `r10ehi/F-C1c-2`
- **Where:** `tests/test_platform_guards.py:825`; `tests/test_platform_guards.py:974`
- **Problem:** One guarded check marks the whole function as branching. Every literal in that function is then skipped, guarded or not. A bare literal beside a guarded one goes unchecked. No current test has that shape.
- **Fix:** Exempt only the literals inside the guard, not the whole function. Add a scanner case with one guarded and one bare literal asserting the bare one is flagged.

### L251. Stack deny prints a POSIX graph command with no Windows note (S4)

- **Source:** `r10exh/F-P2a-1`
- **Where:** `skills/optimax/scripts/dispatch_guard.py:685`; `skills/optimax/scripts/dispatch_guard.py:700`; `skills/review-ladder/SKILL.md:43`
- **Problem:** `_stack_reason` takes no windows flag and prints `GRAPHIFY_OUT=graphify-out graphify update <copy> --no-cluster` on every host. On Windows PowerShell or cmd that form is parsed as a command name and fails. The docs note setting `GRAPHIFY_OUT` in the process environment on other shells.
- **Fix:** Print the Windows form, or add the process environment note from `SKILL.md:43`. Add a Windows dialect test asserting the printed command parses with `GRAPHIFY_OUT` set.

### L252. Agentmemory env plan reads through a symlink that apply refuses (S4)

- **Source:** `r10exh/F-P3-2`
- **Where:** `skills/context-stack/scripts/stack_install.py:1451`; `skills/context-stack/scripts/stack_install.py:1521`
- **Problem:** The plan reads the `.env` file through a symlink to a file outside the home. Its lines reach the plan diff. Apply then refuses the same path as outside its authorized root. The user sees only their own file, and the refusal is a handled error.
- **Fix:** Refuse a symlinked or outside root `.env` at plan stage, as apply does. Add a test with a symlinked `.env` outside the fake home asserting the plan refuses and shows no outside line.

### L253. Consent update runs unlocked when POSIX flock fails (S4)

- **Source:** `r10exh/F-P3-3`
- **Where:** `skills/context-stack/scripts/stack_install.py:185`; `skills/context-stack/scripts/stack_install.py:160`; `CHANGELOG.md:403`
- **Problem:** On POSIX a failed flock sets `fd` to None and the update runs with no lock. The Windows branch refuses instead. Two concurrent runs can overwrite each other and lose a consent change. Losing an update needs a filesystem without flock plus concurrent runs, shown only with a mocked flock.
- **Fix:** Refuse the update when the POSIX lock cannot be taken, or reword the locked claim in the changelog. Add a test that forces flock to fail asserting refusal with consent unchanged.

### L254. Codex fallback line omits the env only case (S4)

- **Source:** `r10exh/F-P4a2-1`
- **Where:** `skills/optimax/references/platforms.md:71`; `skills/optimax/references/platforms.md:84`
- **Problem:** The fallback line names only the recorded under another id exception to `--source`. It leaves out the `auto:env` case where the hook prints `on` without `--source`. A reader following the line would run `on --source auto:env`, which the shell refuses. The qualified statement at line 84 is a workaround.
- **Fix:** Add the `auto:env` branch to the fallback line at `platforms.md:71`. Add a doc test asserting that line mentions running without `--source` for `auto:env`.

### L255. Drive prefix error quotes the normalized path, not the submitted entry (S4)

- **Source:** `r10exh/F-P5-1`
- **Where:** `skills/optimax/scripts/work_breakdown.py:143`; `skills/optimax/scripts/work_breakdown.py:145`; `skills/optimax/scripts/work_breakdown.py:141`
- **Problem:** Line 143 normalizes the entry before line 145 formats it. For `src/../C:/x` the message quotes `C:/x` instead of the submitted entry. The first check at line 141 correctly quotes the original. The rejection is still correct, so this is cosmetic.
- **Fix:** Quote the original entry in the second check, as the first check does. Add a test with `src/../C:/x` asserting the message names the submitted entry.

### L256. Activation test expects the verbatim script path instead of the placeholder (S4)

- **Source:** `r10exh/F-PXb-1`
- **Where:** `tests/test_activation.py:657`; `skills/optimax/scripts/activation.py:1743`; `skills/optimax/scripts/activation.py:1482`
- **Problem:** The test asserts the verbatim script path in the hook text. The hook prints `<path-to-optimax>/performance.py` for a path over 300 characters or unsafe on Windows. The needle then cannot match correct output.
- **Fix:** Expect the placeholder form on such hosts. Add a case with a long script path expecting the placeholder.

### L257. Dispatch guard test expects the verbatim script path on Windows (S4)

- **Source:** `r10exh/F-PXb-2`
- **Where:** `tests/test_dispatch_guard.py:2564`; `skills/optimax/scripts/dispatch_guard.py:1728`; `skills/optimax/scripts/dispatch_guard.py:1177`
- **Problem:** The test expects `str(PERFORMANCE)` as the script word. On Windows the guard prints `<skill scripts dir>/performance.py` for a long or unsafe scripts path. POSIX long paths are unaffected. The test then fails although the guard output is correct.
- **Fix:** Expect the placeholder form on Windows for such a path. Add a Windows case with a long scripts path expecting the placeholder.

### L258. Receipt command test expects the verbatim script path instead of the placeholder (S4)

- **Source:** `r10exh/F-PXb-3`
- **Where:** `tests/test_performance_controller.py:1629`; `skills/optimax/scripts/performance.py:349`
- **Problem:** The needle builds the receipt script with `_hostcase.quote`, which never substitutes a placeholder. The product prints `<skill scripts dir>/receipt.py` for a long or unsafe path. The needle then cannot match correct output.
- **Fix:** Build the needle with the placeholder rule. Add a case with a long checkout path expecting the placeholder form.

### L259. Relocate test matches the raw JSON spelling instead of the printed form (S4)

- **Source:** `r10exh/F-C1a-1`
- **Where:** `tests/test_performance.py:885`; `skills/optimax/scripts/performance.py:1383`
- **Problem:** The check looks for the raw bound spelling inside the JSON text. The product prints it through `ensure_ascii` and `shlex.quote`. The needle is absent when the temp path holds a quote or a non ASCII name, although the printed command is correct.
- **Fix:** Parse the printed relocate `--json` word and load the JSON, as the controller test does. Add a case with a quote or non ASCII temp path expecting the bound root.

### L260. Dialect mix scan misses Windows double quoted text split unpinned (S4)

- **Source:** `r10exh/F-C1c-2`
- **Where:** `tests/test_platform_guards.py:465`; `tests/test_platform_guards.py:464`
- **Problem:** The pattern detects only POSIX single quoted segments. A Windows double quoted spaced path split without a pin is never flagged. No current site breaks. This is the opposite dialect half of the pattern, which the earlier scan finding does not cover.
- **Fix:** Add a Windows double quoted segment pattern beside the POSIX one. Add a scanner case with an unpinned split of a double quoted Windows path asserting it is flagged.

### L261. Activation root test builds the needle from the raw other path (S4)

- **Source:** `r10emx/F-PXb-1`
- **Where:** `tests/test_activation.py:972`; `skills/optimax/scripts/activation.py:1745`
- **Problem:** The needle quotes `str(other)` directly, which never substitutes a placeholder. The hook prints `<project-root>` for a path over 300 characters or unsafe on Windows. The needle then cannot match correct hook output.
- **Fix:** Build the needle in the form the hook prints, placeholder included. Add a case with a long other root expecting the placeholder.

### L262. Guard root needle requotes the bare Windows placeholder (S4)

- **Source:** `r10emx/F-PXb-2`
- **Where:** `tests/test_dispatch_guard.py:2685`; `tests/_hostcase.py:56`; `skills/optimax/scripts/dispatch_guard.py:1178`
- **Problem:** `expected_root` returns the bare placeholder word on Windows. Quoting it gives a quoted placeholder, but the guard prints the bare form. For a long POSIX root in activation text, `expected_root` returns the full path while the hook prints the placeholder. The needle misses in both cases.
- **Fix:** Match the printer form for each site instead of quoting `expected_root` blindly. Add cases for a Windows placeholder root and a long POSIX root expecting the printed form.

### L263. Restore command test expects the verbatim repo path instead of the placeholder (S4)

- **Source:** `r10emx/F-PXb-3`
- **Where:** `tests/test_performance_controller.py:802`; `skills/optimax/scripts/performance.py:1370`; `skills/optimax/scripts/performance.py:194`
- **Problem:** The expected restore line quotes the resolved repo path verbatim. The restore printer goes through `_shell_word`, which prints `<path>` for a long or unsafe path. The full line then cannot match correct output.
- **Fix:** Build the expected repo word with the placeholder rule. Add a case with a long repo path expecting the placeholder form.

### L264. Printed command test rejects every placeholder command (S4)

- **Source:** `r10emx/F-PXb-4`
- **Where:** `tests/test_activation_user.py:978`; `tests/test_activation_user.py:992`; `skills/optimax/scripts/activation.py:1745`
- **Problem:** Both checks reject any printed command that holds an opening angle bracket. On a long or unsafe host the hook correctly prints `<project-root>` placeholders. The test fails although the output is correct and runnable after substitution.
- **Fix:** Accept the documented placeholder forms, or skip the check when a placeholder is printed. Add a long path case asserting placeholder commands are handled as documented.

### L265. Printed root scan skips needles built from other variables (S4)

- **Source:** `r10emx/F-PXb-5`
- **Where:** `tests/test_platform_guards.py:1065`; `tests/test_activation.py:972`
- **Problem:** The gate looks only for `str(self.root)` or `str(root)` in the segment. A needle built from `str(other)` or from `expected_root(self.root)` is skipped before any check. The real site at `test_activation.py:972` is never checked. No product behaviour is wrong.
- **Fix:** Widen the gate to flag root needles from any variable, or scan every printed command assertion. Add a scanner case with a `quote(str(other))` needle asserting a violation.

### L266. Final texts bound is absolute under a long POSIX path (S4)

- **Source:** `r10emx/F-PXb-6`
- **Where:** `tests/test_dispatch_guard.py:1585`; `skills/optimax/scripts/dispatch_guard.py:1174`
- **Problem:** The test bounds the deny text at 1700 characters outright. On POSIX the guard prints full paths with no placeholder, so a long temp or checkout path pushes correct text past the bound. This is a static trace with no replay.
- **Fix:** Bound the text net of the fixture path lengths. Add a long path case asserting the bound still passes.

### L267. Remedy command test expects the verbatim root instead of the placeholder (S4)

- **Source:** `r10emx/F-C1a-1`
- **Where:** `tests/test_performance_controller.py:5029`; `tests/test_performance_controller.py:5040`; `skills/optimax/scripts/performance.py:1363`; `skills/optimax/scripts/performance.py:194`
- **Problem:** The parsed root token is compared to `str(new)` verbatim, and line 5040 rejects any placeholder on POSIX. The printer prints `<path>` for a root over 300 characters or unsafe on Windows. The test fails although the printed command is correct. This is a static trace.
- **Fix:** Accept the placeholder form for such a root. Add a case with a long temp root expecting `<path>` in place of the verbatim root.

### L268. Doctor command helper expects verbatim paths and the wrong root placeholder (S4)

- **Source:** `r10emx/F-C1a-2`
- **Where:** `tests/test_performance_controller.py:593`; `tests/test_performance_controller.py:596`; `skills/optimax/scripts/performance.py:1363`; `skills/optimax/scripts/performance.py:194`
- **Problem:** The helper quotes the resolved script path verbatim, so it never matches a printed `<path>`. For the root it quotes `expected_root`, which gives `<project-root>`, while the doctor printer prints `<path>`. Both halves miss on a long or unsafe host. This is a static trace.
- **Fix:** Build both words in the form `_script_command` prints, `<path>` included. Add a long checkout case asserting the message ends with the helper command.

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

### H6. Partial ledger listing names no other ledgers in the continuity ask (S4)

- **Source:** `ADV-R7/partial-others`
- **Where:** `skills/optimax/scripts/activation.py:1018-1019`; `skills/optimax/scripts/activation.py:1263-1265`
- **Problem:** When the listing is cut short and no listed ledger matches the detected id, resolve_user keeps others empty. The continuity ask then says the ledgers could not be listed, although some were listed before the cut.
- **Why not now:** Naming the listed ledgers is a behaviour change. No doc promises it, so it is not a defect.
- **Fix:** Pass the listed ids through as others in the incomplete no match case and name them in the ask. Add a test with a small listing limit asserting the listed ids are named.

### H7. Guard and status can pick different latest runs for a template (S4)

- **Source:** `ADV-R7/run-selection`
- **Where:** `skills/optimax/scripts/dispatch_guard.py:1393`; `skills/optimax/scripts/performance.py:1962`
- **Problem:** Status templates use every session's runs, while the guard example uses only this session's runs. The two can pick different latest runs and print different examples.
- **Why not now:** Left alone it is safe under the L rule. Making the guard session-agnostic is hardening only.
- **Fix:** Make the guard example use every session's runs as status does. Add a parity test with the latest run in another session asserting status and the guard pick the same example.

## How this list is kept

The 0.7.6 review is still running. After each review rung is triaged, new deferred findings, new 0.7.6 Lows and worthwhile rejected ones are added here. When one of these is fixed, remove it and name the release in its commit.
