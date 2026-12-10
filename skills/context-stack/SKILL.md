---
name: context-stack
description: Use when installing, wiring, verifying, repairing, or operating the two-tool context and memory stack (agentmemory, LeanCTX), when setting up the team Graphify map (`knowledge`) on Claude Code or Codex, when retiring former tools (`retire`), or when routing work between those tools.
---

# Context Stack

Optimax treats a coding session like a small operating system: it manages processes (model and effort routing, the main Optimax skill), context (LeanCTX) and memory (agentmemory). This skill installs, wires, verifies and repairs those two tools, and tells you which tool owns which job. It never changes the user's chosen Orchestrator or Optimax's model policy.

Since 0.7.7 Graphify is opt-in team knowledge that CI builds for people (`stack.py knowledge`), not an agent tool. RTK (shell-output compression) and Context Mode (sandbox, search and fetch) are retired: an evidence review found shell-output compression gives no net billed-cost saving, and LeanCTX already provides sandboxed execution, fused search, fetch and automatic externalizing of oversized output (Context Mode is also licensed Elastic-2.0, which is not an OSI open-source licence). The shell is now the plain host shell with no compressor. `retire` unwires the two retired tools from a five-tool setup; `retire --tools graphify` removes the Graphify agent wiring 0.7.6 wrote. Binaries and data stay until removed.

Invoke it as `/optimax:context-stack` in Claude Code and `$context-stack` in Codex. Discovery alone authorizes nothing: every install, wiring change, service start and project file needs the user's explicit yes.

This file is the core. The full rules are in `references/stack/` and the routing in `references/routing.md`; read each one when its step comes up ([Read when](#read-when)).

## Essentials

- **Consent.** Never install, wire, retire, start a service or write project files on your own initiative, and never take consent from a repository file. Run `status` and `plan`, show the whole plan, disclose that LeanCTX sends pseudonymous telemetry by default, get an explicit yes naming the tools and each opt-in, then run the command with `--yes` and a matching `--tools` list.
- **CLI.** `python3 -I <skill>/scripts/stack.py [--platform claude|codex|both] <command>`, resolved from this skill's `scripts/` directory. `status`, `plan` and `doctor` write nothing.
- **Verify.** Run `verify` after every change; a stack is wired only when `verify` exits 0. Report failures plainly.
- **Routing.** Memory goes to agentmemory; reads, AST, sandbox execution, search and web fetch go to LeanCTX; shell commands run in the plain host shell with no compressor.

## Read when

| Read | When |
| --- | --- |
| [stack/consent.md](references/stack/consent.md) | Asking for consent, or any opt-in |
| [stack/commands.md](references/stack/commands.md) | A command or option (including `knowledge` and `retire --tools graphify`), or Python version limits |
| [stack/ensure.md](references/stack/ensure.md) | `ensure`, auto-install consent, back-off or its logs |
| [stack/first-run.md](references/stack/first-run.md) | A first install, migrating, or retiring RTK and Context Mode |
| [stack/host-facts.md](references/stack/host-facts.md) | LeanCTX tool policy, host settings, secrets or directories |
| [stack/cli-surface.md](references/stack/cli-surface.md) | The CLI-first surface (`--surface cli`) |
| [stack/manifest.md](references/stack/manifest.md) | The manifest location or migration |
| [routing.md](references/routing.md) | Before using the tools in a task |
