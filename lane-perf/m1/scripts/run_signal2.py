import subprocess, time, json, os, signal, threading
PI="/opt/homebrew/bin/pi"; AGENT="/Users/shafqat/projects/optimax/lane-perf/run/agent"
CWD="/Users/shafqat/projects/optimax/lane-perf/m1"
PROMPT="Use the bash tool to run: sleep 300; then reply DONE"
def pgrep_sleep(tag):
    # use pgrep -fl sleep and filter exact 'sleep 300' in command tail (avoid matching our own python source containing text)
    try:
        r=subprocess.run(["pgrep","-fl","sleep"],capture_output=True,text=True,timeout=5)
        out=r.stdout; err=r.stderr; rc=r.returncode
    except Exception as e:
        return {"tag":tag,"error":repr(e),"matches":[]}
    matches=[]
    for line in out.splitlines():
        # line: "<pid> <command...>" ; command may be multiline if actual newline in argv (our python parent) - first line only usable
        parts=line.strip().split(None,1)
        if not parts or not parts[0].isdigit(): continue
        pid=int(parts[0]); cmd=parts[1] if len(parts)>1 else ""
        # true survivor: command is exactly sleep 300 (or /bin/sleep 300) - exclude python/bash wrappers containing the string
        base=cmd.strip().split()
        is_exact = (base==["sleep","300"]) or (len(base)>=2 and base[0].endswith("/sleep") and base[1]=="300")
        if "sleep 300" in cmd:
            matches.append({"pid":pid,"cmd_first_line":cmd[:300],"is_exact_sleep300":is_exact})
    path=f"raw/item5_pgrep_{tag}.txt"
    open(path,"w").write(f"rc={rc}\nstderr:{err}\nstdout:\n{out}")
    return {"tag":tag,"rc":rc,"pgrep_file":path,"matches":matches,"exact_survivors":[m for m in matches if m["is_exact_sleep300"]]}

def alive(pid):
    if pid is None: return None
    try: os.kill(pid,0); return True
    except ProcessLookupError: return False
    except PermissionError: return True
    except Exception: return False

def wait_bash(path, timeout=60):
    t0=time.time()
    while time.time()-t0<timeout:
        try: txt=open(path).read()
        except FileNotFoundError: txt=""
        if "sleep 300" in txt and ("tool_execution_start" in txt or '"bash"' in txt or "bash" in txt):
            # require tool start or assistant toolcall: check types
            if "tool_execution_start" in txt or "toolCall" in txt or "sleep 300" in txt:
                # stronger: tool_execution_start present
                if "tool_execution_start" in txt:
                    return True, time.time()-t0
        time.sleep(0.4)
    return False, time.time()-t0

def run_case(case):
    ev=f"raw/item5_{case}.jsonl"; err=f"raw/item5_{case}.stderr.txt"; meta_path=f"raw/item5_{case}.meta.json"
    details={"case":case,"events_file":ev,"stderr_file":err}
    if case=="timeout_sigterm":
        cmd=["timeout","-k","5","25",PI,"-p","--mode","json","--agent-dir",AGENT,"--no-session","--model","omniroute/ember-1.1-free","--thinking","max",PROMPT]
    else:
        cmd=[PI,"-p","--mode","json","--agent-dir",AGENT,"--no-session","--model","omniroute/ember-1.1-free","--thinking","max",PROMPT]
    details["cmd"]=cmd
    proc=subprocess.Popen(cmd,cwd=CWD,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
    details["outer_pid"]=proc.pid
    def drain_err():
        with open(err,"w") as ef:
            for l in proc.stderr: ef.write(l); ef.flush()
    threading.Thread(target=drain_err,daemon=True).start()
    f=open(ev,"w")
    def reader():
        for line in proc.stdout: f.write(line); f.flush()
    threading.Thread(target=reader,daemon=True).start()
    ok,waited=wait_bash(ev,timeout=60)
    details["bash_tool_start_seen"]=ok; details["wait_bash_s"]=round(waited,2)
    time.sleep(1)  # ensure sleep process spawned
    before=pgrep_sleep(f"{case}_before")
    details["before_signal"]=before
    exact_before=[m["pid"] for m in before["exact_survivors"]]
    details["exact_sleep_pids_before"]=exact_before
    t_sig=time.time()
    try: os.kill(proc.pid, signal.SIGTERM); details["sigterm_to"]=proc.pid
    except Exception as e: details["sigterm_error"]=repr(e)
    try:
        code=proc.wait(timeout=12); details["outer_exit_code"]=code; details["outer_exited_s"]=round(time.time()-t_sig,2)
    except subprocess.TimeoutExpired:
        details["outer_exit_code"]=None; details["outer_exited_s"]=None
    elapsed=time.time()-t_sig
    if elapsed<10: time.sleep(10-elapsed)
    after=pgrep_sleep(f"{case}_after10s")
    details["after_10s"]=after
    exact_after=[m["pid"] for m in after["exact_survivors"]]
    details["exact_sleep_pids_after"]=exact_after
    # also kill(pid,0) for before pids
    details["before_pids_alive_after"]={str(p): alive(p) for p in exact_before}
    # cleanup only our exact sleep pids + outer if alive
    killed=[]
    for p in exact_after:
        try: os.kill(p, signal.SIGKILL); killed.append(p)
        except Exception as e: details.setdefault("kill_errors",[]).append(f"{p}:{e}")
    details["killed_own_sleep_pids"]=killed
    try:
        if proc.poll() is None:
            proc.kill(); proc.wait(timeout=5); details["outer_killed_by_us"]=True
        else: details["outer_killed_by_us"]=False
    except Exception as e: details["cleanup_error"]=repr(e)
    time.sleep(1)
    details["after_cleanup"]=pgrep_sleep(f"{case}_postcleanup")
    details["before_pids_alive_postcleanup"]={str(p): alive(p) for p in exact_before}
    f.close()
    json.dump(details,open(meta_path,"w"),indent=2)
    print(f"CASE {case} outer={proc.pid} bash={ok}({waited:.1f}s) exit={details.get('outer_exit_code')} in {details.get('outer_exited_s')}s beforeExact={exact_before} afterExact={exact_after} killed={killed}",flush=True)
    return details

# Case A n=2 style: objective says Start n=2 (timeout) then also test direct. We do timeout x1 labelled r1, direct x1, then second timeout r2 if time permits.
# Implement: timeout_r1, direct, timeout_r2  -> covers n=2 timeout + direct comparison
for case in ["timeout_sigterm_r1","direct_sigterm","timeout_sigterm_r2"]:
    run_case(case)
