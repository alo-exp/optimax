import subprocess, time, json, os, signal, threading
PI="/opt/homebrew/bin/pi"; AGENT="/Users/shafqat/projects/optimax/lane-perf/run/agent"
BASE=["-p","--mode","json","--agent-dir",AGENT,"--no-session","--model","omniroute/ember-1.1-free","--thinking","max","Use the bash tool to run: sleep 300; then reply DONE"]
CWD="/Users/shafqat/projects/optimax/lane-perf/m1"
def ps_snapshot(label):
    # ps -eo pid,ppid,command ; filter later in python, write full small snapshot to raw file
    out=subprocess.run(["ps","-eo","pid,ppid,command"],capture_output=True,text=True)
    path=f"raw/item5_{label}_ps.txt"
    open(path,"w").write(out.stdout)
    lines=[l for l in out.stdout.splitlines() if "sleep 300" in l]
    return lines, path

def wait_bash_started(path, timeout=40):
    t0=time.time()
    while time.time()-t0<timeout:
        try:
            txt=open(path).read()
            if "sleep 300" in txt and ("tool" in txt.lower() or "bash" in txt.lower()):
                return True, time.time()-t0, txt[-2000:]
        except FileNotFoundError: pass
        time.sleep(0.3)
    return False, time.time()-t0, ""

def run_case(case):
    # case A: timeout wrapper, SIGTERM to timeout pid. case B: SIGTERM directly to pi pid
    ev=f"raw/item5_{case}.jsonl"; err=f"raw/item5_{case}.stderr.txt"; meta_path=f"raw/item5_{case}.meta.json"
    details={"case":case,"events_file":ev,"stderr_file":err}
    procs_to_kill=[]  # our pids only
    if case=="timeout_sigterm":
        cmd=["timeout","-k","5","25",PI]+BASE
        details["cmd"]=cmd
        proc=subprocess.Popen(cmd,cwd=CWD,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
    else:
        cmd=[PI]+BASE
        details["cmd"]=cmd
        proc=subprocess.Popen(cmd,cwd=CWD,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
    details["outer_pid"]=proc.pid; procs_to_kill.append(proc.pid)
    t0=time.time()
    # reader thread tails file
    def drain_err():
        with open(err,"w") as ef:
            for l in proc.stderr: ef.write(l); ef.flush()
    et=threading.Thread(target=drain_err,daemon=True); et.start()
    f=open(ev,"w")
    def reader():
        for line in proc.stdout:
            f.write(line); f.flush()
    rt=threading.Thread(target=reader,daemon=True); rt.start()
    ok,waited,tail=wait_bash_started(ev,timeout=45)
    details["bash_started_seen"]=ok; details["wait_s"]=round(waited,2)
    # snapshot before signal
    bl,psp=ps_snapshot(f"{case}_before")
    details["sleep_before_signal"]=bl; details["ps_before_file"]=psp
    # find pi pid if timeout case: child of timeout
    pi_pid=None
    psout=subprocess.run(["ps","-eo","pid,ppid,command"],capture_output=True,text=True).stdout
    details["ps_before_signal_full_filtered"]=[l for l in psout.splitlines() if str(proc.pid) in l.split()[:2] or "sleep 300" in l or ("pi" in l and "ember" in l)]
    for l in psout.splitlines():
        parts=l.strip().split(None,2)
        if len(parts)>=2 and parts[1]==str(proc.pid):
            pi_pid=int(parts[0]); break
    details["pi_pid_child"]=pi_pid
    t_sig=time.time()
    if case=="timeout_sigterm":
        target=proc.pid; details["sigterm_target"]="timeout"
    else:
        target=proc.pid; details["sigterm_target"]="pi"
    try:
        os.kill(target, signal.SIGTERM); details["sigterm_sent_to"]=target
    except Exception as e:
        details["sigterm_error"]=repr(e)
    # wait up to 12s for outer exit
    try:
        code=proc.wait(timeout=12); details["outer_exit_code"]=code; details["outer_exited_within_12s"]=True
    except subprocess.TimeoutExpired:
        details["outer_exit_code"]=None; details["outer_exited_within_12s"]=False
    details["seconds_to_outer_exit"]=round(time.time()-t_sig,2) if details["outer_exited_within_12s"] else None
    # wait remaining to 10s after signal
    elapsed=time.time()-t_sig
    if elapsed<10: time.sleep(10-elapsed)
    bl2,psp2=ps_snapshot(f"{case}_after10s")
    details["sleep_after_10s"]=bl2; details["ps_after_file"]=psp2
    # parse survivors with ppid chain: collect pids
    surv=[]
    for l in bl2:
        parts=l.strip().split(None,2)
        surv.append({"pid":int(parts[0]) if parts and parts[0].isdigit() else None,"ppid":int(parts[1]) if len(parts)>1 and parts[1].isdigit() else None,"command":l.strip()})
    details["survivors"]=surv
    # cleanup ONLY our leftovers: kill survivor sleep pids by exact pid + any pi/timeout pids we started still alive
    killed=[]
    for s in surv:
        if s["pid"]:
            try: os.kill(s["pid"], signal.SIGKILL); killed.append(s["pid"])
            except Exception as e: details.setdefault("kill_errors",[]).append(f"{s['pid']}:{e}")
    details["killed_own_survivor_pids"]=killed
    # also if outer still alive kill it (ours)
    try:
        if proc.poll() is None:
            proc.kill(); proc.wait(timeout=5); details["outer_killed_by_us"]=True
        else: details["outer_killed_by_us"]=False
    except Exception as e: details["outer_kill_error"]=repr(e)
    if pi_pid:
        try: os.kill(pi_pid, signal.SIGKILL); details["pi_child_killed"]=pi_pid
        except ProcessLookupError: details["pi_child_killed"]=None
        except Exception as e: details["pi_child_kill_error"]=repr(e)
    time.sleep(1)
    bl3,_=ps_snapshot(f"{case}_postcleanup")
    details["sleep_after_cleanup"]=bl3
    f.close()
    json.dump(details,open(meta_path,"w"),indent=2)
    print(f"CASE {case} outer={proc.pid} pi_child={pi_pid} bash_seen={ok} wait={waited:.1f} exit={details.get('outer_exit_code')} surv={surv} killed={killed}",flush=True)
    return details

for case in ["timeout_sigterm","direct_sigterm"]:
    run_case(case)
