import json, glob, os, statistics, re
def median(xs):
    xs=[x for x in xs if x is not None]
    return round(statistics.median(xs),3) if xs else None
def parse_run(label):
    base=f"raw/{label}"
    meta=json.load(open(base+".meta.json")) if os.path.exists(base+".meta.json") else {}
    sys_bytes=None; sys_content_len=None; sections={}; sections_total=None; tools=None; tool_names=None
    usages=[]; first_usage=None; total_tokens=0; n_asst=0
    # system prompt bytes: content + sections (sum text values) + toolsAdded? Report transparently: sys_text_chars = len(content)+sum(len(v) for v in sections.values() if str)
    try:
        objs=[json.loads(l) for l in open(base+".jsonl") if l.strip()]
    except FileNotFoundError:
        return {"label":label,"meta":meta,"error":"no jsonl"}
    for o in objs:
        m=o.get("message") if isinstance(o.get("message"),dict) else None
        if m and m.get("role")=="system" and sys_bytes is None:
            content=m.get("content") or ""
            sec=m.get("sections") or {}
            if isinstance(sec,dict):
                sections={k:(len(v) if isinstance(v,str) else len(json.dumps(v))) for k,v in sec.items()}
                sec_total=sum(len(v) for v in sec.values() if isinstance(v,str))
            elif isinstance(sec,list):
                sections={str(i):len(json.dumps(s)) for i,s in enumerate(sec)}; sec_total=sum(len(json.dumps(s)) for s in sec)
            else: sec_total=len(json.dumps(sec)) if sec else 0
            sys_content_len=len(content) if isinstance(content,str) else len(json.dumps(content))
            sys_bytes=sys_content_len+sec_total
            sections_total=sec_total
            ta=m.get("toolsAdded")
            if isinstance(ta,list):
                tools=len(ta); tool_names=[t.get("name") for t in ta if isinstance(t,dict)]
            elif ta is None: tools=None; tool_names=None
        if m and m.get("role")=="assistant":
            n_asst+=1
            u=m.get("usage") or {}
            usages.append(u)
            if first_usage is None: first_usage=u
            total_tokens+=u.get("totalTokens",0) or 0
    return {"label":label,"wall":meta.get("wall_exit_s"),"first_asst_end":meta.get("first_assistant_message_end_s"),"first_line":meta.get("first_line_s"),"exit":meta.get("exit_code"),"sys_chars":sys_bytes,"sys_content":sys_content_len,"sections_total":sections_total,"sections":sections,"tools":tools,"tool_names":tool_names,"first_usage":first_usage,"usages":usages,"n_asst":n_asst,"total_tokens":total_tokens,"meta_file":base+".meta.json","events_file":base+".jsonl","cmd":meta.get("cmd")}

groups={
 "1a_baseline":["item1a_baseline_r1","item1a_baseline_r2","item1a_baseline_r3"],
 "1b_freehand":["item1b_freehand_r1","item1b_freehand_r2","item1b_freehand_r3"],
 "1c_nocontext":["item1c_nocontext_r1","item1c_nocontext_r2","item1c_nocontext_r3"],
 "1d_noskills":["item1d_noskills_r1","item1d_noskills_r2","item1d_noskills_r3"],
 "1e_noextensions":["item1e_noextensions_r1","item1e_noextensions_r2","item1e_noextensions_r3"],
 "1f_combo":["item1f_combo_r1","item1f_combo_r2","item1f_combo_r3"],
 "2_offline":["item2_offline_r1","item2_offline_r2","item2_offline_r3"],
 "3_create":["item3_create"],
 "3_fresh":["item3_fresh_r1","item3_fresh_r2"],
 "3_resume":["item3_resume_r1","item3_resume_r2"],
}
out={}
for g,labels in groups.items():
    out[g]=[parse_run(l) for l in labels]
    print(f"== {g} ==")
    for r in out[g]:
        fu=r.get("first_usage") or {}
        print(f"{r['label']} wall={r.get('wall')} firstAsstEnd={r.get('first_asst_end')} sysChars={r.get('sys_chars')} (content={r.get('sys_content')} secTotal={r.get('sections_total')} sec={r.get('sections')}) tools={r.get('tools')} toolNames={r.get('tool_names')} usageIn={fu.get('input')} cacheR={fu.get('cacheRead')} cacheW={fu.get('cacheWrite')} out={fu.get('output')} reasoning={fu.get('reasoning')} totalTok={fu.get('totalTokens')} nAsst={r.get('n_asst')} sumTotal={r.get('total_tokens')} exit={r.get('exit')}")
    print(f" MEDIAN wall={median([r.get('wall') for r in out[g]])} firstAsst={median([r.get('first_asst_end') for r in out[g]])} sys={median([r.get('sys_chars') for r in out[g]])}")
json.dump(out,open("raw/analysis_item123.json","w"),indent=2)
print("\n== item6 ==")
for n in (1,4,8):
    labels=[f"item6_conc{n}_i{i}" for i in range(1,n+1)]
    rs=[parse_run(l) for l in labels]
    vals=[r["first_asst_end"] for r in rs]
    print(f"conc{n} vals={vals} median={median(vals)} max={max(vals) if vals else None} walls={[r['wall'] for r in rs]}")
