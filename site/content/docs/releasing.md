---
title: Releasing
summary: How the deterministic plugin archive is built and validated, what the manifests and changelog must agree on, and how releases and the marketplace catalog relate.
order: 42
group: Contributing
keywords: [release, build_release.py, plugin archive, manifest, version, marketplace, catalog, agent-plugins, github release, allowlist]
---

A release has three separate parts, and they are separate gates: the archive built from this repository, the GitHub release that carries it, and the marketplace catalog entry that lets a host install it. The install guide says so directly: catalog publication and host installation are separate steps, so inspect the installed version afterwards. This page covers what the repository itself builds and checks. The catalog lives in another repository and is described only as far as the sources here record it.

## The archive

```sh
python3 -I -B build_release.py --output dist
```

[`build_release.py`](https://github.com/alo-exp/optimax/blob/main/build_release.py) writes a single file, `optimax-plugin.zip`, into the output directory. The default output is `dist/`, which is gitignored. If the directory already contains the obsolete `optimax-skill.zip`, the builder refuses, so use a fresh directory. Use one under your exclusive control, because a concurrent non-cooperating replacement of the archive can be overwritten and a normal rebuild intentionally replaces it.

The archive is an allowlist, not a directory copy. It holds 118 files in this checkout:

| Group | Files |
| --- | --- |
| Root | `LICENSE`, `.claude-plugin/plugin.json`, `.codex-plugin/plugin.json`, `hooks/hooks.json` |
| `agents/` | The five Optimax role agents beside `skills/`: `optimax-executor.md`, `optimax-executor-haiku.md`, `optimax-reviewer.md`, `optimax-reviewer-haiku.md`, `optimax-advisor.md`. The dispatch guard looks for these files next to its own `skills/` folder. |
| `skills/optimax/` | `SKILL.md`, `agents/openai.yaml`, five reference indexes with their 42 topic files, the 12 rule topics under `references/rules/`, and twelve scripts (`ladder.py`, `performance.py`, `session_policy.py`, `native_dispatch.py`, `work_breakdown.py`, `instruction_audit.py`, `activation.py`, `identity.py`, `dispatch_guard.py`, `receipt.py`, `usage_cost.py`, `settings_check.py`) |
| `skills/review-ladder/` | `SKILL.md`, `agents/openai.yaml`, `references/report-template.md`, the nine sweep topics under `references/sweep/`, and `scripts/review_run.py` (the review-run tools and the `PostToolUse` capture hook) |
| `skills/context-stack/` | `SKILL.md`, `agents/openai.yaml`, `references/routing.md` with its two topic files, the seven topics under `references/stack/`, and the `scripts/` package (`__init__.py`, `stack.py`, `stack_runtime.py`, `stack_toml.py`, `stack_hosts.py`, `stack_probe.py`, `stack_install.py`, `stack_redact.py`, `stack_pins.py`, `stack_cli_surface.py`, `stack_ensure.py`) |

It excludes project ledgers, caches, tests and session reports. A new runtime file is not shipped until it is added to the matching tuple in the builder, and tests check that each skill's list is exact and covers every file on disk, topic files included.

What the builder guarantees:

- **Determinism.** Entries are sorted, timestamps are fixed to 1980-01-01, modes are `0100644`, and compression is deflate at level 9. Two builds from the same tree produce byte-identical archives, which a test also checks.
- **Input safety.** It refuses a symlink anywhere in a release path, a missing file, a path that is absolute or contains `..`, any member over 1 MiB, or a total over 8 MiB. Each `SKILL.md` must start with frontmatter holding a unique plain `name` and a plain single-line `description`, and the name must match the skill.
- **No root `plugin.json`.** It refuses to build if one exists, because Codex would prefer it and then ignore the hook. See [hosts and native modes](hosts-and-native-modes.md).
- **Safe promotion.** It writes to a staging directory, re-reads and compares every member of the staged archive to its source bytes, backs up any existing archive, then promotes with an atomic rename. If promotion fails or is interrupted it restores the previous archive, and if rollback itself fails it keeps the recovery files and says where they are. A foreign file in the output directory is preserved.

`release_validation.py` holds the frontmatter and entry validators. The archive is built from the working tree, so build from a clean, committed state when producing something you will publish.

## Manifests and versions

Both manifests carry the product version, currently 0.7.7, and the tests require it to match the newest `## x.y.z` heading in `CHANGELOG.md`:

| File | Notable fields |
| --- | --- |
| `.claude-plugin/plugin.json` | `name`, `version`, `description`, `author` (Ālo Labs), `homepage`, `repository`, `license`. No `hooks` field, because Claude Code auto-discovers `hooks/hooks.json` and a duplicate declaration could double-load. |
| `.codex-plugin/plugin.json` | `name`, `version`, `description`, `author`, `"skills": "./skills/"` and `"hooks": "./hooks/hooks.json"` |

The packaging tests also require that both manifests credit Ālo Labs as author, that neither the manifests nor the README name a person, and that the Claude manifest's `homepage` equals `https://alo-exp.github.io/optimax/`. That address is the GitHub Pages project URL, which redirects to `https://optimax.alolabs.dev/`. A test also checks that the manifests inside the archive are byte-identical to the source files.

## A release, step by step

This is the sequence the repository's own checks imply. Maintainers publish the release and the catalog entry outside this repository.

1. Make the change test first and run the full suite. See [contributing](contributing.md).
2. Bump `version` in both manifests, the `_VERSION` constant in `skills/optimax/scripts/dispatch_guard.py`, the `VERSION` constant in `skills/context-stack/scripts/stack.py` and the `CLIENT_INFO` version in `skills/context-stack/scripts/stack_probe.py`, and add a new top `## x.y.z` section to `CHANGELOG.md`. The file must start with `# Changelog`. Describe migration steps, behavior changes and known limits, as the 0.7.7 entry does. The packaging tests fail until every one of these carries the same version as the new heading.
3. Update the README, `INSTALL.md` and the skill text that describe the behavior. Record dated live evidence in `docs/VERIFICATION.md` or the host acceptance files, and keep claims scoped to what was run.
4. Build into a fresh directory and compare the archive with the source. The packaging tests already assert that every archive member equals its source file and that the runtime reports `enabled: false` for a fresh ledger.
5. Create the GitHub release for the tag with the archive attached.
6. Update the marketplace catalog. The Codex acceptance record shows the shape of the result: `codex plugin add optimax@alo-labs-codex` installed 0.4.0 from git ref `v0.4.0`, commit `4349fae`, through the `alo-labs/agent-plugins` catalog at catalog commit `287fbc6`, and the installed files were byte-identical to the release zip. The catalog entry therefore pins a ref and a commit, and it also carries the version. The catalog's file format and its own tests are in that repository, not this one.
7. Check the installed version on each host. After a Codex update, the user must trust all six hooks again at the "Hooks need review" prompt and start a new session, even when the hook file is unchanged.

## Install commands

The commands users run are the public contract and the website's tests check them against the README and install guide:

```text
/plugin marketplace add alo-labs/agent-plugins
/plugin install optimax@alo-labs
```

```sh
codex plugin marketplace add alo-labs/agent-plugins
codex plugin add optimax@alo-labs-codex
codex plugin list --json
```

These need marketplace support in the client. Avoid loading a second standalone copy of Optimax alongside the plugin.

## Limits

- Building and testing locally does not establish catalog resolution, persistent host installation or live behavior. Those are acceptance gates recorded separately in [testing and verification](testing-and-verification.md).
- The repository has no workflow that builds or publishes the archive. The release and catalog steps are manual.
- Planned changes to packaging, such as checksums, signed releases and a root Agent Plugins manifest, are described on the [roadmap](roadmap.md) and are not shipped.
