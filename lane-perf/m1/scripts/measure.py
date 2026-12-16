import sys, os, time, json, threading, subprocess, argparse
PI="/opt/homebrew/bin/pi"
AGENT="/Users/shafqat/projects/optimax/lane-perf/run/agent"
BASE_CWD="/Users/shafqat/projects/optimax/lane-perf/m1"

def build_cmd(job):
    cmd=[PI,"-p","--mode","json","--agent-dir",AGENT,"--model",job.get("model","omniroute/ember-1.1-free"),"--thinking",job.get("thinking","max")]
    sm=job.get("session_mode","no-session")
    if sm=="no-session":
        cmd+=["--no-session"]
    cmd+=job.get("extra",[])
    cmd+=[job["prompt"]]
    return cmd

def run_job(job):
    label=job["label"]; out=job["out"]
    meta_path=out.rsplit(".",1)[0]+".meta.json" if "." in os.path.basename(out) else out+".meta.json"
    # ensure .meta.json naming: strip .jsonl/.json suffix properly
    for suf in (".jsonl",".json"):
        if out.endswith(suf):
            meta_path=out[:-len(suf)]+".meta.json"; break
    err_path=meta_path[:-len(".meta.json")]+".stderr.txt"
    for p in (out,meta_path,err_path):
        d=os.path.dirname(p)
        if d: os.makedirs(d,exist_ok=True)
    cmd=build_cmd(job)
    wrap=job.get("wrap",[])
    full=list(wrap)+cmd if wrap else cmd
    start_wall=time.time(); start_mono=time.monotonic()
    records=[]; first_asst_end=None; first_any_end=None; first_line=None
    proc=None; exit_code=None; err_thread=None
    try:
        proc=subprocess.Popen(full, cwd=job.get("cwd",BASE_CWD), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)
    except Exception as e:
        meta={"label":label,"cmd":full,"start_epoch":start_wall,"error":repr(e),"records":records}
        open(meta_path,"w").write(json.dumps(meta,indent=2))
        print(label,"SPAWN-ERROR",e,flush=True); return meta
    job["_pid"]=proc.pid; job["_proc"]=proc
    def drain_err():
        try:
            with open(err_path,"w") as ef:
                for l in proc.stderr:
                    ef.write(l)
        except Exception: pass
    err_thread=threading.Thread(target=drain_err,daemon=True); err_thread.start()
    try:
        with open(out,"w") as f:
            for line in proc.stdout:
                off=time.monotonic()-start_mono
                if first_line is None: first_line=off
                f.write(line); f.flush()
                typ=None; role=None
                try:
                    obj=json.loads(line)
                    if isinstance(obj,dict):
                        typ=obj.get("type") or obj.get("event")
                        msg=obj.get("message") if isinstance(obj.get("message"),dict) else None
                        if msg: role=msg.get("role")
                        if role is None and typ in ("message_start","message_end","message_update"):
                            role=msg.get("role") if msg else None
                except Exception:
                    pass
                records.append({"t":round(off,3),"type":typ,"role":role})
                if first_any_end is None and typ=="message_end": first_any_end=off
                if first_asst_end is None and typ=="message_end" and role=="assistant": first_asst_end=off
        exit_code=proc.wait()
    except Exception as e:
        records.append({"t":round(time.monotonic()-start_mono,3),"type":"runner_error:"+repr(e)})
        try: exit_code=proc.poll()
        except Exception: pass
    end_mono=time.monotonic(); end_wall=time.time()
    if err_thread: err_thread.join(timeout=2)
    if first_asst_end is None and first_any_end is not None:
        # fallback flag: any message_end (parser may miss role nesting)
        pass
    meta={"label":label,"cmd":full,"prompt":job["prompt"],"start_epoch":start_wall,"end_epoch":end_wall,
          "wall_exit_s":round(end_mono-start_mono,3),"first_line_s":(round(first_line,3) if first_line is not None else None),
          "first_assistant_message_end_s":(round(first_asst_end,3) if first_asst_end is not None else None),
          "first_any_message_end_s":(round(first_any_end,3) if first_any_end is not None else None),
          "exit_code":exit_code,"pid":proc.pid,"cwd":job.get("cwd",BASE_CWD),
          "events_file":out,"stderr_file":err_path,"records":records}
    open(meta_path,"w").write(json.dumps(meta,indent=2))
    print(f"{label} pid={proc.pid} exit={exit_code} wall={meta['wall_exit_s']} first_asst_end={meta['first_assistant_message_end_s']} first_any_end={meta['first_any_message_end_s']}",flush=True)
    return meta

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--manifest",required=True)
    ap.add_argument("--concurrent",action="store_true")
    ap.add_argument("--only",default=None,help="substring label filter")
    ap.add_argument("--exclude",default=None,help="substring label exclude")
    a=ap.parse_args()
    jobs=json.load(open(a.manifest))
    if a.only: jobs=[j for j in jobs if a.only in j["label"]]
    if a.exclude: jobs=[j for j in jobs if a.exclude not in j["label"]]
    print(f"jobs={len(jobs)} {[j['label'] for j in jobs]}",flush=True)
    if a.concurrent:
        ths=[]; results=[None]*len(jobs)
        def wrap_run(i,job):
            results[i]=run_job(job)
        for i,job in enumerate(jobs):
            t=threading.Thread(target=wrap_run,args=(i,job)); t.start(); ths.append(t)
        for t in ths: t.join()
    else:
        for job in jobs: run_job(job)
if __name__=="__main__": main()
