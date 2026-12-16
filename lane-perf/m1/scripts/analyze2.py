import json, os, statistics
def med(xs):
    xs=[x for x in xs if x is not None]
    return round(statistics.median(xs),3) if xs else None
def parse(label):
    meta=json.load(open(f"raw/{label}.meta.json")) if os.path.exists(f"raw/{label}.meta.json") else {}
    objs=[]
    try: objs=[json.loads(l) for l in open(f"raw/{label}.jsonl") if l.strip()]
    except FileNotFoundError: objs=[]
    sys_chars=None; sections=None; sec_total=None; content_len=None; tools=None; tool_names=None; custom_msgs=[]
    asst_ends=[]  # only message_end role assistant
    for o in objs:
        m=o.get("message") if isinstance(o.get("message"),dict) else None
        if not m: continue
        if m.get("role")=="system" and sys_chars is None and o.get("type")=="message_start":
            content=m.get("content") or ""
            sec=m.get("sections") or {}
            if isinstance(sec,dict):
                sections={k:len(v) for k,v in sec.items() if isinstance(v,str)}
                sec_total=sum(sections.values())
            else: sections={}; sec_total=0
            content_len=len(content) if isinstance(content,str) else len(json.dumps(content))
            sys_chars=content_len+sec_total
            ta=m.get("toolsAdded")
            if isinstance(ta,list): tools=len(ta); tool_names=[t.get("name") for t in ta if isinstance(t,dict)]
        if m.get("role")=="custom" and o.get("type")=="message_end":
            custom_msgs.append(m.get("customType"))
        if m.get("role")=="assistant" and o.get("type")=="message_end":
            asst_ends.append(m)
    first=asst_ends[0] if asst_ends else None
    fu=(first or {}).get("usage") or {}
    # total tokens sum over message_end assistant usages
    tot=sum((a.get("usage") or {}).get("totalTokens",0) or 0 for a in asst_ends)
    tot_in=sum((a.get("usage") or {}).get("input",0) or 0 for a in asst_ends)
    tot_cr=sum((a.get("usage") or {}).get("cacheRead",0) or 0 for a in asst_ends)
    tot_out=sum((a.get("usage") or {}).get("output",0) or 0 for a in asst_ends)
    return {"label":label,"wall":meta.get("wall_exit_s"),"first_end":meta.get("first_assistant_message_end_s"),"first_line":meta.get("first_line_s"),"exit":meta.get("exit_code"),"sys_chars":sys_chars,"content_len":content_len,"sec_total":sec_total,"sections":sections,"tools":tools,"tool_names":tool_names,"custom":custom_msgs,"n_asst_end":len(asst_ends),"first_usage":fu,"first_stop":(first or {}).get("stopReason"),"sum_totalTokens":tot,"sum_input":tot_in,"sum_cacheRead":tot_cr,"sum_output":tot_out,"usages":[(a.get("usage") or {}) for a in asst_ends],"stops":[(a.get("stopReason")) for a in asst_ends]}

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
 "6_conc1":["item6_conc1_i1"],
 "6_conc4":[f"item6_conc4_i{i}" for i in range(1,5)],
 "6_conc8":[f"item6_conc8_i{i}" for i in range(1,9)],
}
out={}
for g,labels in groups.items():
    out[g]=[parse(l) for l in labels]
    print(f"=={g}==")
    for r in out[g]:
        fu=r["first_usage"]
        print(f"{r['label']} wall={r['wall']} firstEnd={r['first_end']} sys={r['sys_chars']}(c={r['content_len']},sec={r['sec_total']},{r['sections']}) tools={r['tools']}{r['tool_names']} custom={r['custom']} nEnd={r['n_asst_end']} stops={r['stops']} FIRST in={fu.get('input')} cR={fu.get('cacheRead')} cW={fu.get('cacheWrite')} out={fu.get('output')} reas={fu.get('reasoning')} tot={fu.get('totalTokens')} SUM tot={r['sum_totalTokens']} in={r['sum_input']} cR={r['sum_cacheRead']} out={r['sum_output']}")
    print(f" MED wall={med([r['wall'] for r in out[g]])} firstEnd={med([r['first_end'] for r in out[g]])} sys={med([r['sys_chars'] for r in out[g]])} firstIn={med([r['first_usage'].get('input') for r in out[g]])} firstTot={med([r['first_usage'].get('totalTokens') for r in out[g]])} sumTot={med([r['sum_totalTokens'] for r in out[g]])}")
json.dump(out,open("raw/analysis2.json","w"),indent=2)
