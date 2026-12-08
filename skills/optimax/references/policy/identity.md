# Identity and the ledger

## Durable identity and ledger

Use exactly `PROJECTROOT/model-perf/<actual-user-id>-model-perf.csv` for this policy's runtime state. Resolve `PROJECTROOT` to the canonical primary project checkout, including when work is launched from a linked worktree. The ledger's first row records the root that created it. A git-tracked ledger is bound to its repository, not its path: a recorded root that differs from `PROJECTROOT` is accepted only when all of these hold:

- The git toplevel equals `PROJECTROOT`.
- The exact ledger path is committed in `HEAD` (`git ls-tree HEAD`), or in `MERGE_HEAD` while a merge is in progress. An index entry alone, for example `git add -f` without a commit, never counts.
- That committed ledger validates for the same `user_id`, its metadata row equals the working ledger's metadata row, and its rows are a prefix of the working rows.

A copied, forged or rewritten file at a tracked path is therefore refused. Otherwise a different root fails closed as before. This check runs read-only git subprocesses with timeouts. It never writes a relocation row and never changes the metadata row, so older controllers keep their path-only binding and still refuse such a clone. Helpers return evidence; one designated Orchestrator/controller serializes prepare and assessment writes. The controller also protects file updates against competing writers. Never create a second score store, state sidecar, or transition log. An activation-preference file holds only consent metadata. It never holds scores, transitions, or session state, and it is not a learning store.

Establish the actual stable user identity from a trusted authenticated host identity, or an explicit stable identity supplied by the user for this repository. Record its provenance in the launch brief. A sanitized author email, OS username, display name, or guessed account is insufficient when it could identify the wrong person or collide. The controller validates a safe single filename component; the caller establishes who it belongs to. Do not normalize two different identities into the same slug. Reject traversal, separators, unsafe names, symlink redirection, and a file belonging to another identity; resolve ambiguity before learning. Do not print authentication tokens or use them as filenames.

The schema 2 append-only CSV has these eleven columns:

```csv
schema_version,sequence,timestamp,event_type,user_id,platform,role,tier,run_id,epoch,data
```

`role` distinguishes Executor and Advisor records; the top-level `tier` is the Executor's actual complexity/routing tier. Advisor and non-track events leave the CSV tier cell blank. Advisor JSON payloads use `null`, never a complexity label. The visible column makes Executor complexity inspectable without merging it with role or parsing event payloads.

Supported schema 1 ledgers are read without modification and normalized in memory. The next actual mutation upgrades them losslessly to schema 2 through the controller's atomic write. Status and idempotent operations do not force an upgrade. Preserve sequence, timestamps, attribution, payloads, and excluded history across this schema-only upgrade; it never supplies missing attribution or makes legacy scores eligible.

`data` is compact JSON containing attributed event payloads. Events durably record trusted session controls, prepare/launch contracts, role, host, routing tier, requested model and effort, rung and epoch, capability availability, assessments, effective runtime receipt, and transitions. This is an event ledger rather than the original five-column score table. Use the controller to validate and replay it; never hand-edit rows, delete failures, or deduce state from row position alone.

Executor `(host, executor, tier)` tracks and the single Advisor `(host, advisor)` track retain their exact model/effort/rung/epoch attribution. Advisor payloads use `tier: null` internally for compatibility with the calculator schema; this is not a fourth complexity or separate user-facing tier. The ledger must restore the current step and window without requiring inaccessible chat history. A changed rung, exact model version, capability fallback, or explicitly unrecoverable attribution begins a fresh epoch. Preserve old and late results, but exclude them from the current epoch's learning. Versioned event validation, stable run IDs, assessment deduplication, and distinct execution receipts prevent replayed/cached results from inflating a window.

The prior `subagent-model-scores.csv` remains historical evidence, including its established Git history. It lacks reliable host/role/run/epoch attribution and cannot drive new runtime learning. The controller may preserve those rows losslessly as excluded legacy events, without guessing missing roles, tiers, efforts, versions, or epochs. Preserve the original historical file; importing a row as legacy evidence never makes it an eligible assessment. Likewise, any old tiered Advisor events must remain excluded historical evidence rather than being silently merged into the single Advisor window. An incompatible raw ledger fails closed; preserve its bytes and use an explicit reviewed legacy import instead of hand-editing attribution.

If the controller cannot resolve identity, validate the ledger, or persist updates, report the exact blocker and distinguish retained evidence from persisted learning. Preserve useful in-flight work. Do not silently fall back to a second CSV or claim that session-local state provides cross-session continuity.
