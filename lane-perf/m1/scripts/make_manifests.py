import json, os
PROMPT="Reply with the single word OK."
def job(label,extra,prompt=PROMPT,session_mode="no-session",cwd=None,out=None):
    j={"label":label,"out":out or f"raw/{label}.jsonl","extra":extra,"prompt":prompt,"session_mode":session_mode}
    if cwd: j["cwd"]=cwd
    return j
sets=[
 ("item1a_baseline",[]),
 ("item1b_freehand",["--freehand"]),
 ("item1c_nocontext",["--no-context-files"]),
 ("item1d_noskills",["--no-skills"]),
 ("item1e_noextensions",["--no-extensions"]),
 ("item1f_combo",["--freehand","--no-context-files","--no-skills"]),
]
jobs=[]
for name,extra in sets:
    for r in (1,2,3): jobs.append(job(f"{name}_r{r}",extra))
json.dump(jobs,open("scripts/manifest_item1.json","w"),indent=2)
jobs2=[job(f"item2_offline_r{r}",["--offline"]) for r in (1,2,3)]
json.dump(jobs2,open("scripts/manifest_item2.json","w"),indent=2)
# item6 groups
for n in (1,4,8):
    gj=[job(f"item6_conc{n}_i{i}",[],) for i in range(1,n+1)]
    json.dump(gj,open(f"scripts/manifest_item6_conc{n}.json","w"),indent=2)
print("manifests written")
for f in ["scripts/manifest_item1.json","scripts/manifest_item2.json"]:
    print(f, len(json.load(open(f))))
