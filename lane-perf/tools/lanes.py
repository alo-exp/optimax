import json,glob,os,re,sys,datetime as dt
ROOT=os.path.expanduser('~/projects/optimax')
def ts(s):
    s=s.replace('Z','+00:00')
    return dt.datetime.fromisoformat(s).timestamp()
def ev_stats(path):
    r=dict(calls=0,inp=0,cr=0,cw=0,out=0,mdur=0,tdur=0,first=None,start=None,last=None,model=None,cold=None)
    try: fh=open(path)
    except: return r
    for l in fh:
        try:e=json.loads(l)
        except: continue
        t=e.get('type')
        if t=='session': r['start']=ts(e['timestamp'])
        if t=='message_end':
            m=e.get('message',{})
            if m.get('timestamp'): r['last']=m['timestamp']/1000
            if m.get('role')=='assistant':
                u=m.get('usage',{}); r['calls']+=1
                r['inp']+=u.get('input',0); r['cr']+=u.get('cacheRead',0); r['cw']+=u.get('cacheWrite',0); r['out']+=u.get('output',0)
                r['mdur']+=m.get('durationMs',0) or 0; r['model']=m.get('model')
                if r['first'] is None: r['first']=(u.get('input',0),u.get('cacheRead',0))
        if t=='tool_execution_end': r['tdur']+=e.get('durationMs',0) or 0
    return r
def model_file(path):
    hdr=None; slots=[]; retries=[]
    try: lines=open(path).read().splitlines()
    except: return None
    for ln in lines:
        m=re.search(r'(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ)\s*$',ln)
        if ln.startswith('slot '):
            slots.append(ts(m.group(1)) if m else None)
        elif 'retry in' in ln:
            s=int(re.search(r'retry in (\d+)s',ln).group(1)); retries.append((s,ln))
        elif hdr is None and m: hdr=ts(m.group(1))
    return dict(hdr=hdr,slots=slots,retries=retries)
lanes=[]
def add(name,evfiles,modelf,stopf,group):
    tot=dict(calls=0,inp=0,cr=0,cw=0,out=0,mdur=0,tdur=0); firsts=[];model=None;start=None;last=None
    for f in evfiles:
        s=ev_stats(f)
        for k in tot: tot[k]+=s[k]
        if s['first']: firsts.append(s['first'])
        model=s['model'] or model
        if s['start'] and (start is None or s['start']<start): start=s['start']
        if s['last'] and (last is None or s['last']>last): last=s['last']
    mf=model_file(modelf) if modelf else None
    st=None
    try: st=json.load(open(stopf))
    except: pass
    lanes.append(dict(name=name,group=group,model=model,tries=len(evfiles),firsts=firsts,start=start,last=last,mf=mf,stop=st,**tot))
# ladder6 lanes modified today
L6=ROOT+'/live-test-076/c4run/ladder6'
for f in sorted(glob.glob(L6+'/*.events.jsonl')):
    if '.try' in f: continue
    if os.path.getmtime(f)<ts('2026-12-16T00:00:00Z'): continue
    p=f[:-len('.events.jsonl')]
    tries=sorted(glob.glob(p+'.try*.events.jsonl'))
    add(os.path.basename(p),tries+[f],p+'.model',p+'.stop','ladder6')
f=ROOT+'/ladder-pr65/killed-hh/PR65-r1-hh.events.jsonl'
if os.path.exists(f):
    p=f[:-len('.events.jsonl')]; add('killed-hh',[f],p+'.model',p+'.stop','killed')
for b in glob.glob(ROOT+'/sessions/kr-pi/lanes/enrichment-labels-batch-*'):
    for d in sorted(glob.glob(b+'/lane-*'))+sorted(glob.glob(b+'/attempts/lane-*')):
        f=d+'/pi.events.jsonl'
        if not os.path.exists(f): continue
        if os.path.getmtime(f)<ts('2026-12-16T00:00:00Z'): continue
        tries=sorted(glob.glob(d+'/pi.try*.events.jsonl'))
        g=os.path.basename(b)+('/attempts' if '/attempts/' in d else '')
        add(os.path.basename(d),tries+[f],d+'/pi.model',d+'/pi.stop',g)
json.dump(lanes,open(sys.argv[1],'w'),default=str)
print(len(lanes))
