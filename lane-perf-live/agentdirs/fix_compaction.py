#!/usr/bin/env python3
"""fix_compaction.py [--dry-run] [--model KEY=WINDOW]... [--ensure-freehand PATH] AGENT_DIR...

Give every model in a Pi agent dir a compaction override, optionally for extra model keys (a custom id such as
omniroute/ember-1.1-free used without a models.json entry), and optionally make sure pi-freehand is loaded
(settings.packages gains PATH unless an entry already names pi-freehand; lanes that pass --freehand or
PI_FREEHAND=1 otherwise run without it).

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


def backup_and_write(d, s):
    sp = os.path.join(d, "settings.json")
    if not any(n.startswith("settings.json.bak-") for n in os.listdir(d)):
        with open(sp) as f, open(sp + ".bak-" + time.strftime("%Y%m%dT%H%M%S"), "w") as b: b.write(f.read())
    tmp = sp + ".tmp"
    with open(tmp, "w") as f: json.dump(s, f, indent=2); f.write("\n")
    os.replace(tmp, sp)


def ensure_freehand(d, path, dry=False):
    sp = os.path.join(d, "settings.json")
    if not os.path.exists(sp):
        return False
    with open(sp) as f: s = json.load(f)
    pk = s.get("packages") or []
    names = [p if isinstance(p, str) else str(p.get("source", "")) for p in pk]
    if any("pi-freehand" in n for n in names):
        return False
    if not dry:
        s["packages"] = pk + [path]
        backup_and_write(d, s)
    return True


def fix(d, dry=False, extra=None):
    sp, mp = os.path.join(d, "settings.json"), os.path.join(d, "models.json")
    if not (os.path.exists(sp) and os.path.exists(mp)):
        return []
    with open(sp) as f: s = json.load(f)
    with open(mp) as f: m = json.load(f)
    over = s.setdefault("compaction", {}).setdefault("modelOverrides", {})
    added = []
    for key, win in (extra or {}).items():
        if key not in over:
            over[key] = {"reserveTokens": BIG if int(win) >= 500000 else SMALL, "keepRecentTokens": KEEP}
            added.append(key)
    for prov, p in (m.get("providers") or {}).items():
        for mod in p.get("models") or []:
            key = f"{prov}/{mod.get('id')}"
            if not mod.get("id") or key in over:
                continue
            win = int(mod.get("contextWindow") or 0)
            over[key] = {"reserveTokens": BIG if win >= 500000 else SMALL, "keepRecentTokens": KEEP}
            added.append(key)
    if added and not dry:
        backup_and_write(d, s)
    return added


def main(argv):
    dry, extra, fh, dirs, i = False, {}, None, [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--dry-run": dry = True
        elif a == "--model": k, w = argv[i + 1].rsplit("=", 1); extra[k] = int(w); i += 1
        elif a == "--ensure-freehand": fh = argv[i + 1]; i += 1
        else: dirs.append(a)
        i += 1
    for d in dirs:
        added = fix(d, dry, extra)
        msg = f"{d}: {'would add' if dry else 'added'} {len(added)}: {', '.join(added) if added else '-'}"
        if fh:
            msg += f"; freehand {'would be added' if dry else 'added'}" if ensure_freehand(d, fh, dry) else "; freehand already loaded"
        print(msg)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
