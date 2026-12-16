import subprocess, time, json, os, threading
PI="/opt/homebrew/bin/pi"; AGENT="/Users/shafqat/projects/optimax/lane-perf/run/agent"
SESSDIR="/Users/shafqat/projects/optimax/lane-perf/m1/sessions/item3"
cwd="/Users/shafqat/projects/optimax/lane-perf/m1/work3"
FOLLOW="How many lines are in notes.txt? Reply with just the number."
for r in (1,2):
    out=f"raw/item3_resume_r{r}.jsonl"; err=f"raw/item3_resume_r{r}.stderr.txt"; meta_path=f"raw/item3_resume_r{r}.meta.json"
    cmd=[PI,"-p","--mode","json","--agent-dir",AGENT,"--model","omniroute/ember-1.1-free","--thinking","max","--session-dir",SESSDIR,"--continue",FOLLOW]
    print(f"RESUME r{r} CMD",cmd,flush=True)
    start=time.time(); mono=time.monotonic(); records=[]; first=None
    proc=subprocess.Popen(cmd,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
    def drain():
        with open(err,"w") as f:
            for l in proc.stderr: f.write(l)
    t=threading.Thread(target=drain,daemon=True); t.start()
    with open(out,"w") as f:
        for line in proc.stdout:
            off=time.monotonic()-mono; f.write(line); f.flush()
            typ=None; role=None
            try:
                o=json.loads(line); typ=o.get("type"); m=o.get("message") if isinstance(o.get("message"),dict) else None; role=m.get("role") if m else None
            except Exception: pass
            records.append({"t":round(off,3),"type":typ,"role":role})
            if first is None and typ=="message_end" and role=="assistant": first=off
    code=proc.wait(); wall=time.monotonic()-mono; t.join(timeout=2)
    meta={"label":f"item3_resume_r{r}","cmd":cmd,"cwd":cwd,"session_dir":SESSDIR,"wall_exit_s":round(wall,3),"first_assistant_message_end_s":(round(first,3) if first else None),"exit_code":code,"pid":proc.pid,"events_file":out,"stderr_file":err,"records":records}
    open(meta_path,"w").write(json.dumps(meta,indent=2))
    print(f"done r{r}",meta["wall_exit_s"],meta["first_assistant_message_end_s"],code,proc.pid,flush=True)
