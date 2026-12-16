import json,collections,sys
L=json.load(open(sys.argv[1]))
def grp(l):
    g=l['group']
    if g=='ladder6':
        n=l['name']
        if n.startswith('V-'): return 'ladder6 verify'
        if n.startswith('T-'): return 'ladder6 triage'
        return 'ladder6 rung'
    return g
G=collections.defaultdict(list)
for l in L: G[grp(l)].append(l)
print('group | lanes | calls | uncached in | cacheRead | hit% | first-call hit% | wall h | model h | tool h | slotwait min | retries | backoff min | tries>1 lanes')
for g,ls in sorted(G.items()):
    c=sum(l['calls'] for l in ls); i=sum(l['inp'] for l in ls); cr=sum(l['cr'] for l in ls)
    fi=sum(f[0] for l in ls for f in l['firsts']); fc=sum(f[1] for l in ls for f in l['firsts'])
    wall=sum((l['last']-l['start']) for l in ls if l['start'] and l['last'])/3600
    md=sum(l['mdur'] for l in ls)/3.6e6; td=sum(l['tdur'] for l in ls)/3.6e6
    sw=0;rt=0;bo=0;multi=0
    for l in ls:
        mf=l['mf']
        if mf:
            if mf['hdr'] and mf['slots'] and mf['slots'][0]: sw+=max(0,mf['slots'][0]-mf['hdr'])
            rt+=len(mf['retries']); bo+=sum(s for s,_ in mf['retries'])
        if l['tries']>1: multi+=1
    print(f"{g} | {len(ls)} | {c} | {i/1e6:.2f}M | {cr/1e6:.2f}M | {100*cr/max(1,i+cr):.1f} | {100*fc/max(1,fi+fc):.1f} | {wall:.1f} | {md:.1f} | {td:.2f} | {sw/60:.1f} | {rt} | {bo/60:.1f} | {multi}")
