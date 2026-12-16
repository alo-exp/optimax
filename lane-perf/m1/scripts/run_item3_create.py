import subprocess, time, json, os, threading
PI="/opt/homebrew/bin/pi"; AGENT="/Users/shafqat/projects/optimax/lane-perf/run/agent"
SESSDIR="/Users/shafqat/projects/optimax/lane-perf/m1/sessions/item3"
os.makedirs(SESSDIR,exist_ok=True); os.makedirs("sessions/item3",exist_ok=True)
cwd="/Users/shafqat/projects/optimax/lane-perf/m1/work3"
os.makedirs(cwd,exist_ok=True)
# clean notes if present from prior? only our work3
prompt="Use the bash tool to create a file notes.txt with exactly 5 lines: alpha, beta, gamma, delta, epsilon (one per line). Then use bash to count lines with wc -l notes.txt and reply with the count."
out="raw/item3_create.jsonl"; err="raw/item3_create.stderr.txt"; meta_path="raw/item3_create.meta.json"
cmd=[PI,"-p","--mode","json","--agent-dir",AGENT,"--model","omniroute/ember-1.1-free","--thinking","max","--session-dir",SESSDIR,prompt]
print("CMD",cmd,flush=True)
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
meta={"label":"item3_create","cmd":cmd,"cwd":cwd,"session_dir":SESSDIR,"wall_exit_s":round(wall,3),"first_assistant_message_end_s":(round(first,3) if first else None),"exit_code":code,"pid":proc.pid,"events_file":out,"stderr_file":err,"records":records}
open(meta_path,"w").write(json.dumps(meta,indent=2))
print("done",meta["wall_exit_s"],"first",meta["first_assistant_message_end_s"],"exit",code,"pid",proc.pid)
# list session files (names only, sizes)
for root,dirs,files in os.walk(SESSDIR):
    for fn in files:
        p=os.path.join(root,fn); print("SESSFILE",p,os.path.getsize(p))
