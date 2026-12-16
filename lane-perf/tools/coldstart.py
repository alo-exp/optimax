#!/usr/bin/env python3
"""Cold start per Pi try from today's lanes: slot -> session event -> first model reply.
usage: coldstart.py FILE.events.jsonl ...   (pairs each with its .model slot line for that try)"""
import json, sys, re, os, statistics, calendar, time
def iso(s): return calendar.timegm(time.strptime(s[:19], "%Y-%m-%dT%H:%M:%S")) + (float("0"+s[19:23]) if s[19:20]=="." else 0)
rows=[]
for f in sys.argv[1:]:
    m = re.match(r"(.*)\.(try(\d+)\.)?events\.jsonl$", f)
    if not m: continue
    base, tr = m.group(1), m.group(3)
    try: model = open(base + ".model").read()
    except OSError: continue
    head = model.splitlines()[0] if model else ""
    slots = re.findall(r"try (\d+) (\S+Z)", model)
    sl = dict(slots)
    try_n = tr or (max(sl, key=int) if sl else None)
    if try_n not in sl: continue
    t_slot = iso(sl[try_n])
    t_sess = t_first = None; inp = cr = None; sysbytes = 0; tools = None
    for line in open(f, errors="replace"):
        try: d = json.loads(line)
        except ValueError: continue
        ty = d.get("type"); msg = d.get("message") or {}
        if ty == "session" and t_sess is None: t_sess = iso(d["timestamp"])
        if ty == "message_end" and msg.get("role") == "system": sysbytes = len(json.dumps(msg.get("sections") or msg.get("content")))
        if ty == "message_end" and msg.get("role") == "assistant" and t_first is None:
            u = msg.get("usage") or {}
            t_first = msg.get("timestamp", 0) / 1000.0
            inp = (u.get("input") or 0) + (u.get("cacheRead") or 0) + (u.get("cacheWrite") or 0); cr = u.get("cacheRead")
            break
    if t_sess is None: continue
    mm = re.search(r"model=(\S+)", head)
    rows.append((f, mm.group(1) if mm else "?", t_sess - t_slot, (t_first - t_sess) if t_first else None, inp, cr, sysbytes))
print("%-6s %-28s %8s %8s %8s %8s" % ("n", "model", "boot_s", "first_s", "in_tok1", "sys_b"))
by = {}
for r in rows: by.setdefault(r[1], []).append(r)
for k, v in sorted(by.items()):
    b = [r[2] for r in v]; fs = [r[3] for r in v if r[3] is not None]; it = [r[4] for r in v if r[4]]
    sb = [r[6] for r in v if r[6]]
    md = lambda x: ("%8.1f" % statistics.median(x)) if x else "%8s" % "-"
    print("%-6d %-28s %s %s %s %s" % (len(v), k[:28], md(b), md(fs), md(it), md(sb)))
