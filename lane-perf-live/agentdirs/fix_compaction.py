#!/usr/bin/env python3
"""fix_compaction.py [--dry-run] AGENT_DIR...: give every model in a Pi agent dir a compaction override.

Pi compacts when context passes contextWindow - reserveTokens; a model with no override uses Pi's default 16384, and
Ember had none (PLAN-077-pi V3). For each omniroute model in AGENT_DIR/models.json that has no
compaction.modelOverrides["<provider>/<id>"] in settings.json, this adds
  {"reserveTokens": 131072, "keepRecentTokens": 20000}   for a window of 500K tokens or more (keeps 128K output room)
  {"reserveTokens": 32768,  "keepRecentTokens": 20000}   for smaller windows (272K Codex: compacts at about 239K)
Existing overrides and every other setting are kept. settings.json is backed up once (settings.json.bak-<time>) and
replaced atomically. models.json is only read (never written, never printed: it holds the API key).
"""
import json, os, sys, time

BIG, SMALL, KEEP = 131072, 32768, 20000


def fix(d, dry=False):
    sp, mp = os.path.join(d, "settings.json"), os.path.join(d, "models.json")
    if not (os.path.exists(sp) and os.path.exists(mp)):
        return []
    with open(sp) as f: s = json.load(f)
    with open(mp) as f: m = json.load(f)
    over = s.setdefault("compaction", {}).setdefault("modelOverrides", {})
    added = []
    for prov, p in (m.get("providers") or {}).items():
        for mod in p.get("models") or []:
            key = f"{prov}/{mod.get('id')}"
            if not mod.get("id") or key in over:
                continue
            win = int(mod.get("contextWindow") or 0)
            over[key] = {"reserveTokens": BIG if win >= 500000 else SMALL, "keepRecentTokens": KEEP}
            added.append(key)
    if added and not dry:
        if not any(n.startswith("settings.json.bak-") for n in os.listdir(d)):
            with open(sp) as f, open(sp + ".bak-" + time.strftime("%Y%m%dT%H%M%S"), "w") as b: b.write(f.read())
        tmp = sp + ".tmp"
        with open(tmp, "w") as f: json.dump(s, f, indent=2); f.write("\n")
        os.replace(tmp, sp)
    return added


def main(argv):
    dry = "--dry-run" in argv
    for d in [a for a in argv if a != "--dry-run"]:
        added = fix(d, dry)
        print(f"{d}: {'would add' if dry else 'added'} {len(added)}: {', '.join(added) if added else '-'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
