import json
FRESH_PROMPT="Use the bash tool to create a file notes.txt with exactly 5 lines: alpha, beta, gamma, delta, epsilon (one per line). Then use bash to count lines with wc -l notes.txt and reply with the count. How many lines are in notes.txt?"
FOLLOW="How many lines are in notes.txt? Reply with just the number."
jobs=[]
for r in (1,2):
    jobs.append({"label":f"item3_fresh_r{r}","out":f"raw/item3_fresh_r{r}.jsonl","extra":[],"prompt":FRESH_PROMPT,"session_mode":"no-session","cwd":"/Users/shafqat/projects/optimax/lane-perf/m1/work3"})
json.dump(jobs,open("scripts/manifest_item3_fresh.json","w"),indent=2)
print(jobs)
