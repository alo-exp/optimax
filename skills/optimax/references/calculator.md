# Persistent controller and read-only calculator

This reference is split by topic. Read only the file the current step needs; never read the whole folder.

- [controller-internals](calculator/controller-internals.md): read when a controller command fails on locking, the CSV fallback, the write ceiling or `import_history`.
- [commands](calculator/commands.md): read when you need the full list of session and controller commands or the standing-default (`default on|off|unset`) commands.
- [controller-input](calculator/controller-input.md): read when a request arrives on stdin, a run is pending, stale or unverified, or you use `abandon`, `doctor` or `off` on a damaged ledger.
- [controller-identity](calculator/controller-identity.md): read when `--root`, `--user` or a model id or effort is refused, or `assess` is refused or run from another session.
- [controller-codex](calculator/controller-codex.md): read when `guard_trust` is not `trusted` on Codex, or the Codex hook environment, a dash-led id or the Python version is in question.
- [usage-budgets](calculator/usage-budgets.md): read when recording run usage, setting a budget or hitting the wave gate.
- [guard](calculator/guard.md): read when the dispatch guard denies a Claude Code helper or you need the `optimax-run:` marker rules.
- [guard-codex-review](calculator/guard-codex-review.md): read when the guard acts on a Codex spawn, its self-test, the review stack line or a review session.
- [guard-scope](calculator/guard-scope.md): read when the guard's ledgers, nested helpers, follow-ups, the Stop hook or the standing-default bypass are in question.
- [ledger-sync](calculator/ledger-sync.md): read when setting up or running ledger git sync.
- [ledger-reconcile](calculator/ledger-reconcile.md): read when a sync result, a reconcile or a pull-request conflict needs handling.
- [relocation](calculator/relocation.md): read when a project moved or was renamed.
- [instruction-audit](calculator/instruction-audit.md): read when `on` reports instruction-audit findings.
- [prepare](calculator/prepare.md): read when `prepare` or `adopt-policy` refuses a request or you need the request fields.
- [assess](calculator/assess.md): read when finding a receipt, recording `assess`, or checking `status` and ledger durability.
- [contract-and-limits](calculator/contract-and-limits.md): read for the execution contract, the visible checkpoint and the fixed-review and dispatch limits.
- [decision-helpers](calculator/decision-helpers.md): read when you need the `session_policy` helpers: Advisor context, the execution contract or the orchestrator recommendation.
- [calculator-request](calculator/calculator-request.md): read when using the read-only calculator and its result.
