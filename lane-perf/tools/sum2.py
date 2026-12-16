import json,collections,sys,datetime as dt
L=json.load(open(sys.argv[1]))
f=lambda t: dt.datetime.utcfromtimestamp(t).strftime('%H:%M:%S') if t else '-'
G=collections.defaultdict(lambda:[0,0,0,0,0])
for l in L:
    g=l['group'].split('/')[0] if not l['group'].startswith('ladder6') else 'ladder6'
    fi=sum(x[0] for x in l['firsts']); 
    G[g][0]+=fi; G[g][1]+=l['inp']; G[g][2]+=len(l['firsts']); G[g][3]+=l['cw']; G[g][4]+=l['cr']
for g,v in G.items(): print(g,'first-call uncached',v[0],'of uncached',v[1],f'{100*v[0]/max(1,v[1]):.0f}%','avg first',v[0]//max(1,v[2]),'cacheWrite',v[3])
print()
for l in sorted([l for l in L if l['group'] in('ladder6','killed')],key=lambda l:l['start'] or 0):
    mf=l['mf'] or {}; st=l['stop'] or {}
    print(f"{l['name']:28s} {str(l['model'])[-24:]:24s} hdr {f(mf.get('hdr'))} slot {f((mf.get('slots') or [None])[0])} start {f(l['start'])} last {f(l['last'])} calls {l['calls']:3d} model {l['mdur']/60000:5.1f}m wall {((l['last'] or 0)-(l['start'] or 0))/60:5.1f}m {st.get('state')} {st.get('reason')} {st.get('exit')}")
