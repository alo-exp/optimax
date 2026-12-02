---
title: Using Optimax with Silver Bullet
summary: How Optimax and Silver Bullet share one tool manifest, which of them wires your host, and what to do when you need to override that.
order: 32
group: Context and memory
keywords: [silver bullet, coexistence, manifest, five-tool-stack, wiring, force, shared, compatibility]
---

If you also have Silver Bullet installed, the two products share one vendor-neutral record of the context and memory tools, called the `five-tool-stack/v1` manifest. They are designed to coexist. The one rule to remember is that only one of them wires your host, and when Silver Bullet is installed and enabled, that is Silver Bullet.

## How they share

- Both read and write the same manifest file, so neither reports a change on the other's output. Its location is `$FIVE_TOOL_STACK_HOME/manifest.json`, else under `$XDG_STATE_HOME/five-tool-stack/`, else `~/.local/state/five-tool-stack/`.
- The manifest still lists all five tools, including RTK and Context Mode, even though Optimax now activates only three. Silver Bullet and older readers need them, and Optimax's output is byte-compatible with 0.6.1.
- Optimax keeps its own consent and receipts under `~/.optimax/stack/` (override with `OPTIMAX_STACK_HOME`). It never writes under `~/.silver-bullet` or into Silver Bullet's configuration.

## Who wires your host

When Silver Bullet is installed and enabled:

- It owns the host wiring. Optimax's `wire` and `retire` commands refuse to run, and `status` tells you why.
- Optimax's startup reminder about tool routing stays silent.
- `verify` and `doctor` are always safe to run, and they still check the stack. A retired tool that Silver Bullet still wires is reported as a warning rather than a failure.

When Silver Bullet is absent, Optimax does the wiring.

## Making Optimax act anyway

Add `--force` to `wire` or `retire` only when you explicitly want Optimax to act even though Silver Bullet owns the wiring:

```sh
python3 -I "$S" wire --tools all --yes --force
python3 -I "$S" retire --tools rtk,context_mode --yes --force
```

Here `$S` is the path to the stack tool, as set in [context stack](context-stack.md#start-the-skill). Show the plan first with `plan` or `--dry-run`, as you would without `--force`.

## If something goes wrong

- `wire` or `retire` refused: see [troubleshooting](troubleshooting.md#verify-failures).
- You are not sure which product wired a tool: run `status` and read what it reports about ownership.
