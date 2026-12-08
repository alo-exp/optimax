# Policy versions

## Policy versions and adoption

Current policy is `optimal-ultra-ladder-v6`. Frozen v1, v2, v3, v4, and v5 registries validate historical events against the policies that actually produced them. V2 adopted the Executor ladders; v3 adopted expanded Advisor ladders and consultation floors; v4 added Claude Opus Max as the fourth Advisor rung; v5 adds the Fable rungs, removes Opus High from the Claude Executor ladder, removes Opus High and Opus Max from the Claude Advisor ladder, and adds the `design` tier. v6 merges the `business_doc` tier into `design`, so `business_doc` is rejected under v6. A schema version describes CSV shape; a policy version describes ladder semantics. Do not reinterpret an old rung index using the new ladder. The `design` tier exists only under v5 and v6: earlier registries reject it with a `ValueError`.

`adopt-policy` records explicit policy-adoption events without fabricating a launch; an older v1 store adopts in order through v2, v3, v4, v5, and then v6. The first successful preparation also adopts atomically when needed. `status` reports the active policy version and `pending_migrations`, the retired tracks that the next preparation will migrate. Repeated adoption is idempotent. Adoption preserves historical attribution rather than rewriting outcomes to fit new pairs.

For v2 → v3, unchanged compatible Executor lineage, epochs, and windows are preserved. Advisor history remains auditable, but v3 starts fresh Advisor epochs/windows because its ladder and context floors changed. Pre-adoption outcomes from a changed role are retained and excluded from the new role lineage. V1 → v2 previously restarted Executor windows while preserving compatible unchanged Advisor history; do not apply that older migration rule to v2 → v3. Incomplete or formerly tiered Advisor records never gain eligibility through migration.

For v3 → v4, compatible Executor and Codex Advisor selections, epochs, and windows are preserved. Claude Advisor history remains auditable, but its changed lineage starts a fresh selection and epoch at the next consultation's floor; late v3 Claude Advisor receipts remain historical and are excluded from the v4 lineage. Historical v3 contexts remain valid; do not rewrite or delete events. For adaptive selection, resolve available rungs on the host and skip unsupported rungs upward under the normal capability rules; unsupported fixed-review rungs block without substitution.

For v4 → v5, compatible Codex Executor and Advisor lineage, epochs and windows are preserved; Codex lineage stays `executor-v2` and `advisor-v3`. The Claude Executor and Claude Advisor tracks are retired and start a fresh lineage (`executor-v5` and `advisor-v5`). On the next prepare for a retired (platform, role, tier), the controller starts a fresh epoch with reason `policy_migrated`, at the v5 rung nearest at or above the retired rung's quality, and never below the tier floor or the consultation's context floor:

| Track | v4 rung | v5 rung |
| --- | --- | --- |
| Claude Executor | 0 Haiku High | 0 Haiku High |
| Claude Executor | 1 Haiku XHigh | 1 Haiku XHigh |
| Claude Executor | 2 Haiku Max | 2 Haiku Max |
| Claude Executor | 3 Sonnet High | 3 Sonnet High |
| Claude Executor | 4 Opus Medium | 4 Opus Medium |
| Claude Executor | 5 Opus High | 6 Opus XHigh |
| Claude Advisor | 0 Opus Medium | 0 Opus Medium |
| Claude Advisor | 1 Opus High | 2 Opus XHigh |
| Claude Advisor | 2 Opus XHigh | 2 Opus XHigh |
| Claude Advisor | 3 Opus Max | 3 Fable High |

If the mapped rung is unavailable, the normal capability rule moves up to the next supported rung, still with reason `policy_migrated`. It never moves down. `policy_migrated` is not a performance promotion: the new window is empty, and `previous_epoch` is the retired track's epoch. A tier with no retired track starts with reason `initial` at its floor, as before. A `design` track starts with `initial` unless a `business_doc` track migrated into it under v6, in which case it starts with `policy_migrated`. A v4 Claude run assessed after adoption is excluded with `policy_changed`. A v4 Codex run stays eligible. Historical v4 events are preserved, not rewritten.

Forward incompatibility: Optimax versions before 0.7.1 cannot read a ledger that contains the v4 → v5 adoption row, and they report `invalid policy adoption`. Upgrade every machine and thread that shares a synced ledger together, before any of them adopts v5.

For v5 → v6, every track except the `business_doc` tracks is kept, with its epochs and windows untouched, and every ladder and lineage is unchanged. Pending retirements from v4 → v5 that no prepare has consumed yet survive this adoption, so a ledger that adopts v4 through v6 in one prepare still migrates its Claude tracks. For each platform, the `business_doc` source is the live `business_doc` track if one exists, or otherwise a pending retired `business_doc` entry. If a live `design` track already exists for that platform, the source is dropped and nothing migrates. Otherwise the source becomes a pending `design` migration, and the `business_doc` track is removed. The next prepare for that platform starts the `design` track with reason `policy_migrated`, with `previous_epoch` set to the `business_doc` epoch and an empty window. A source at its old floor starts at the `design` floor, so Codex Sol XHigh moves to Sol High. A source above its old floor keeps its rung; a v4 Claude source is first mapped through the v4 to v5 rung table. The migration is never a performance promotion. A `business_doc` run assessed after adoption is excluded with `policy_changed`, because its tier no longer exists, and other v5 runs of the same lineage stay eligible. Under v6, `prepare` rejects `tier: business_doc` with a `ValueError` that names `design`. Optimax versions before 0.7.4 cannot read a ledger that contains the v5 → v6 adoption row, and they report `invalid policy adoption`. Upgrade every machine and thread that shares a synced ledger together before any of them adopts v6.

New transition, launch, and assessment-attribution payloads identify `policy_version` explicitly. Advisor launch provenance also records its `advice_level` and minimum rung, without adding a score track or CSV complexity tier. CSV schema 2 remains unchanged. Read [controller usage](../calculator.md) for adoption and preparation commands.
