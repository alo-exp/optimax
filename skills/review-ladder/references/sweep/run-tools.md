# Review-run tools

`scripts/review_run.py` keeps a review's evidence in one run directory and derives progress from it. Run it as `python3 -I -B <plugin>/skills/review-ladder/scripts/review_run.py COMMAND`. It is stdlib only and works on Claude Code, Codex and Pi. Keep the run directory outside the candidate tree, like the frozen graph copy.

| Step | Command | What it does |
| --- | --- | --- |
| Launch | `review_run.py start` | `--run-dir`, `--root` (the candidate), `--mode`, `--rungs` lowest first, optional `--charter` with signals and `--cycle-cap` (default 5). Records the start fingerprint |
| Brief | `review_run.py brief` | Prints the `optimax-review-run:` line, the known-issues list inside an `<untrusted-data>` block, the reporting rules and the `<review-result>` contract. Paste it into every reviewer brief below the marker and stack lines. `--kind verify` prints the verify brief for the fixed IDs |
| Capture | hook, or `review_run.py capture` | Stores the reviewer's result with the candidate fingerprint at capture time |
| Triage | `review_run.py triage` | Gives each observation a stable `RL-n` ID (`--decision confirmed`, `dismissed` with a reason, or `unresolved`; `--same-as` for a duplicate). It refuses a dismissal for being advisory, doc-only, a nit, non-blocking or clean for ladder purposes |
| Fix | `review_run.py fix` | Marks the IDs one fix batch closed. Each call is one batch |
| Recurring | `review_run.py guard` | Records the source fix and check for a recurring class |
| Checks | `review_run.py signals` | Runs the charter's required checks and records exit code and output hash with the fingerprint |
| Launch trouble | `review_run.py launch-failed`, `review_run.py pause` | A failed launch counts toward the skip rule; a usage-limit message (`quota` classifies it: five_hour, weekly, monthly, billing, rate_limit) pauses the run with a resume time instead |
| Progress | `review_run.py status` | Clean streaks per rung (`--fix-per-rung`) or cycles (`--fix-after-ladder`), blocking IDs, open S4s, verify results, skipped rungs, unguarded recurring classes and the cycle cap |
| Report | `review_run.py matrix` | Per-rung S1 to S4 counts, reported observations and confirmed IDs, with a TOTAL row of unique IDs |

**The result contract.** The end of every reviewer reply is one `<review-result>` JSON block: `verdict` (`clean` or `findings`), `findings` (each with `id`, `severity` S1 to S4, `file`, `line`, `summary`, `trigger`, `known_id` for a known issue with new evidence, `recurring` for a class tag) and `incomplete` (checks it could not finish). A verify reply uses `verdict: "verify"` and `checks` with `resolved` or `open` per ID. A reply without a valid block is not a result: the hook records it as a failed launch attempt.

**Capture.** The PostToolUse hook captures a Claude Code reviewer's result when its brief carries the review marker and the `optimax-review-run:` line that `brief` prints, naming a started run. It never blocks and fails open. A manual capture (Codex, Pi or any host without the hook) is recorded as not hook-attested, and `status` lists which sources a run used; say so in the report.

**Derived progress.** Progress comes from `status`, derived from captured results at one unchanged candidate fingerprint, never from the Orchestrator's own claim. A pass is complete only when every partition was captured at one fingerprint with no unfinished checks. Untriaged observations, unresolved findings and confirmed S1 to S3 findings block. A fingerprint change between two clean passes resets a streak; a candidate change inside a cycle leaves it incomplete.

**Signals.** Signals run as argv lists with no shell, from the candidate root, each with an expected exit code and a timeout. A failing signal sends the candidate back to repair.

The tool records evidence; it does not replace triage judgment, and the human-readable report still follows [the report template](../report-template.md).
