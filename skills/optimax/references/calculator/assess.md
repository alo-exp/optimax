# Receipts, assessment and ledger durability

After the helper completes, find its receipt with the read-only finder ([where receipts live](../platforms/receipts.md#receipts)):

```sh
python3 -I -B /path/to/optimax/scripts/receipt.py claude --agent-id AGENT_ID --session-id "$CLAUDE_CODE_SESSION_ID"
python3 -I -B /path/to/optimax/scripts/receipt.py codex --parent-thread "$CODEX_THREAD_ID" --task-name /root/executor_one --since <launch timestamp minus one day, ISO 8601 UTC with Z>
```

For an Optimax run, `--task-name /root/ox_<12hex>` (the `task_name_marker`) finds the task with or without its label; if two tasks share the 12 hex the lookup is ambiguous (exit 3; pass the `agent_path`). A task name with a label must match exactly.

On exit 0 it prints, for example:

```json
{"effective_effort": "low", "effective_model_id": "gpt-6.1-terra", "execution_id": "01a237ac-986c-7a03-a1db-7372d35d4840", "host": "codex", "record_count": 1, "source_path": "/home/me/.codex/sessions/2026/12/03/rollout-2026-12-03T03-53-07-01a237ac-986c-7a03-a1db-7372d35d4840.jsonl"}
```

Any nonzero exit means there is no receipt: disclose requested-only attribution, then still `assess` the run with `verified` false and tell the user that it could not be verified. After independently reviewing the actual output, submit the returned run ID and that receipt. Copy `effective_model_id`, `effective_effort` and `execution_id` unchanged from the finder's output, for example:

```json
{
  "run_id": "RUN_ID_RETURNED_BY_PREPARE",
  "score": 5,
  "effective_model_id": "gpt-6.1-terra",
  "effective_effort": "low",
  "execution_id": "01a237ac-986c-7a03-a1db-7372d35d4840",
  "verified": true
}
```

`verified: true` attests that the Orchestrator independently checked the output and actual receipt; the controller cannot perform that review. Keep the reviewed evidence and explanation in the required user-facing report. Invalid or mismatched settings are ineligible; do not change a receipt to fit the requested rung. Stable execution IDs distinguish actual runs from cached replay. Retried submission of the same assessment must not create a second eligible result.

Both the Python `Engine.assess` API and CLI assessment request require an explicit boolean `verified`. Omitting it rejects the request before recording an assessment or changing the ledger, leaving the run available for a corrected submission. Explicit `false` records an unverified, ineligible historical outcome; use `true` only after the independent review described above.

`status` never writes the ledger. A supported schema 1 ledger remains unchanged on read; the next actual mutation atomically upgrades it to schema 2 with the explicit top-level Executor `tier` column. An idempotent on/off or repeated identical assessment/import does not force a write or upgrade. This preserves history without deriving missing role or complexity attribution.

On POSIX, successful mutations confirm the ledger directory namespace with `fsync` while holding the transaction lock and directory guard. An error after publication can leave a complete, readable ledger whose durability is unconfirmed; the controller preserves that visible history. Retrying unchanged on/off, an identical assessment, policy adoption, or a duplicate import attempts the directory sync before reporting success without rewriting rows. `status` performs no sync and is not durability confirmation. These barriers do not establish power-loss guarantees for every filesystem, and the Windows branch does not provide this POSIX directory-sync durability confirmation.

On POSIX first publication, the pending name is hard-linked to the canonical ledger, the directory is synced, and the pending name is then unlinked. Filesystem crash semantics can leave or revive a temporary `.pending` name. It initially shares the first published inode, but later canonical replacements can leave it pointing to an older, stale snapshot; it is not a second ledger authority. An interruption earlier in staging can also leave residue. The controller reads only the canonical filename. This is a possible filesystem-semantics limitation, not an observed crash outcome or a guarantee about recovery.

A fresh session is disabled unless explicitly enabled or a standing default applies, in which case the same explicit `on` path runs at session start. While off, preparation and learning stop; prior evidence and in-flight work remain. Disabling invalidates pending learning from that session generation, including pre-off work finishing after re-enable. Re-enable for newly prepared runs rather than retroactively importing suspended work. See [native-mode integration](../native-modes.md) for staged workflow operation and receipt boundaries.
