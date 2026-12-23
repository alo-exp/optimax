#!/bin/bash
# test-workflow.sh: text checks that .github/workflows/pirun.yml meets its contract.
# Plain bash plus python3; no pip installs. Exits non-zero on any failure.
HERE=$(cd "$(dirname "$0")" && pwd -P)
WF=${PIRUN_WORKFLOW:-"$HERE/../../.github/workflows/pirun.yml"}
pass=0; fail=0
check() { if eval "$2"; then pass=$((pass+1)); echo "ok   $1"; else fail=$((fail+1)); echo "FAIL $1 :: $2"; fi; }

check "workflow exists" '[ -f "$WF" ]'
if [ ! -f "$WF" ]; then echo "pass=$pass fail=$fail"; exit 1; fi

py() { python3 -I -B -c "$1" "$WF" 2>/dev/null; }

check "push trigger" "py 'import sys; t=open(sys.argv[1]).read(); print(1 if \"push:\" in t else 0)' | grep -qx 1"
check "pull_request trigger" "grep -q '^  pull_request:' \"\$WF\""
check "workflow_dispatch trigger" "grep -q 'workflow_dispatch' \"\$WF\""
check "push paths include tools/pirun" "python3 -I -B -c 'import sys,re; t=open(sys.argv[1]).read(); m=re.search(r\"(?ms)^  push:.*?^  pull_request:\", t); print(1 if m and \"tools/pirun/**\" in m.group(0) else 0)' \"\$WF\" | grep -qx 1"
check "push paths include workflow file" "python3 -I -B -c 'import sys,re; t=open(sys.argv[1]).read(); m=re.search(r\"(?ms)^  push:.*?^  pull_request:\", t); print(1 if m and \".github/workflows/pirun.yml\" in m.group(0) else 0)' \"\$WF\" | grep -qx 1"
check "pull_request paths include tools/pirun" "python3 -I -B -c 'import sys,re; t=open(sys.argv[1]).read(); m=re.search(r\"(?ms)^  pull_request:.*?^\S\", t); print(1 if m and \"tools/pirun/**\" in m.group(0) else 0)' \"\$WF\" | grep -qx 1"
check "pull_request paths include workflow file" "python3 -I -B -c 'import sys,re; t=open(sys.argv[1]).read(); m=re.search(r\"(?ms)^  pull_request:.*?^\S\", t); print(1 if m and \".github/workflows/pirun.yml\" in m.group(0) else 0)' \"\$WF\" | grep -qx 1"
check "top-level permissions contents read" "python3 -I -B -c 'import sys; lines=open(sys.argv[1]).read().splitlines(); idx=[i for i,l in enumerate(lines) if l.startswith(\"permissions:\")]; ok=any(lines[i+1].strip()==\"contents: read\" for i in idx if i+1<len(lines)); print(1 if ok else 0)' \"\$WF\" | grep -qx 1"
check "concurrency cancel-in-progress false" "grep -q 'cancel-in-progress: false' \"\$WF\""
check "concurrency group present" "grep -q '^concurrency:' \"\$WF\" && grep -q 'group:' \"\$WF\""
check "runs-on macos-15 pinned" "grep -q 'runs-on: macos-15' \"\$WF\""
check "never macos-latest" "! grep -q 'macos-latest' \"\$WF\""
check "job timeout-minutes" "grep -q 'timeout-minutes:' \"\$WF\""
check "checkout pinned v6" "grep -q 'uses: actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6' \"\$WF\""
check "checkout persist-credentials false" "grep -q 'persist-credentials: false' \"\$WF\""
check "every step has timeout-minutes" "python3 -I -B -c '
import sys,re
t=open(sys.argv[1]).read()
# split steps blocks: each \"      - name:\" starts a step (6-space indent in this workflow)
parts=re.split(r\"(?m)^(?=      - name:)\", t)
steps=[p for p in parts if p.startswith(\"      - name:\")]
ok = len(steps)>=5 and all(\"timeout-minutes:\" in s.split(\"      - name:\")[0]+s[:s.find(\"      - name:\",1) if s.find(\"      - name:\",1)>0 else len(s)] or \"timeout-minutes:\" in s for s in steps)
# stricter: timeout must appear before next step / end within this block and before run/uses completes is hard; require presence in block
ok = len(steps)>=5 and all(\"timeout-minutes:\" in s for s in steps)
print(1 if ok else 0)
' \"\$WF\" | grep -qx 1"
check "preflight logs sw_vers" "grep -q 'sw_vers' \"\$WF\""
check "preflight logs ImageOS ImageVersion" "grep -q 'ImageOS' \"\$WF\" && grep -q 'ImageVersion' \"\$WF\""
check "preflight checks timeout sandbox-exec python3" "grep -q 'command -v timeout' \"\$WF\" && grep -q 'sandbox-exec' \"\$WF\" && grep -q 'command -v python3' \"\$WF\""
check "preflight checks date +%s.%N digits dot" "grep -q 'date +%s.%N' \"\$WF\""
check "preflight installs coreutils before check when timeout missing" "python3 -I -B -c '
import sys,re
t=open(sys.argv[1]).read()
bi=t.find(\"brew install coreutils\"); ci=t.find(\"command -v timeout\")
guard = bool(re.search(r\"if[^|]*command -v timeout\", t))
# the bare fail-if-missing checks must come after the conditional install block
bare = t.rfind(\"command -v sandbox-exec\")
print(1 if bi>=0 and ci>=0 and guard and bi<bare else 0)
' \"\$WF\" | grep -qx 1"
check "preflight prepends gnubin to GITHUB_PATH" "grep -q 'libexec/gnubin' \"\$WF\" && grep -q 'GITHUB_PATH' \"\$WF\""
check "nothing else installed" "python3 -I -B -c '
import sys,re
t=open(sys.argv[1]).read()
bad=[l for l in t.splitlines() if re.search(r\"brew install (?!coreutils)|pip install|pip3 install|npm install|apt-get install\", l)]
print(1 if not bad else 0)
' \"\$WF\" | grep -qx 1"
check "step runs test-workflow.sh" "grep -q 'tools/pirun/test-workflow.sh' \"\$WF\""
check "separate step runs test-fixes.sh" "python3 -I -B -c '
import sys,re
t=open(sys.argv[1]).read(); parts=re.split(r\"(?m)^(?=      - name:)\", t)
print(1 if any(\"tools/pirun/test-fixes.sh\" in p and \"test-pirun.sh\" not in p and \"test-workflow.sh\" not in p for p in parts if p.startswith(\"      - name:\")) else 0)
' \"\$WF\" | grep -qx 1"
check "separate step runs test-pirun.sh" "python3 -I -B -c '
import sys,re
t=open(sys.argv[1]).read(); parts=re.split(r\"(?m)^(?=      - name:)\", t)
print(1 if any(\"tools/pirun/test-pirun.sh\" in p and \"test-fixes.sh\" not in p and \"test-workflow.sh\" not in p for p in parts if p.startswith(\"      - name:\")) else 0)
' \"\$WF\" | grep -qx 1"
check "timing x3 step needs all three" "python3 -I -B -c '
import sys
t=open(sys.argv[1]).read()
n=t.count(\"test-fixes.sh -k \x27*_timing_*\x27\")
print(1 if n==3 else 0)
' \"\$WF\" | grep -qx 1"
check "timing three joined with &&" "python3 -I -B -c '
import sys,re
t=open(sys.argv[1]).read()
m=[l for l in t.splitlines() if \"*_timing_*\" in l]
print(1 if m and m[0].count(\"&&\")>=2 else 0)
' \"\$WF\" | grep -qx 1"
check "timing x3 step timeout-minutes at least 30" "python3 -I -B -c '
import sys,re
t=open(sys.argv[1]).read()
parts=re.split(r\"(?m)^(?=      - name:)\", t)
steps=[p for p in parts if p.startswith(\"      - name:\")]
target=[s for s in steps if any(l.lstrip().startswith(\"run:\") and \"test-fixes.sh -k \x27*_timing_*\x27\" in l for l in s.splitlines())]
v=None
if target:
    m=re.search(r\"(?m)^\s*timeout-minutes:\s*(\d+)(?![\d.])\", target[0])
    if m: v=int(m.group(1))
if v is None: print(\"timing x3 step timeout-minutes not found\", file=sys.stderr)
elif v<30: print(\"timing x3 step timeout-minutes found=%d\" % v, file=sys.stderr)
print(1 if v is not None and v>=30 else 0)
' \"\$WF\" | grep -qx 1"
check "upload on failure" "grep -q 'if: failure()' \"\$WF\""
check "upload-artifact pinned v7.0.2" "grep -q 'uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2' \"\$WF\""
check "PIRUN_KEEP set for case dirs" "grep -q 'PIRUN_KEEP' \"\$WF\""
check "no continue-on-error" "! grep -q 'continue-on-error' \"\$WF\""
check "mutant gate step exists with exact run and timeout 5" "python3 -I -B -c 'import sys,re
t=open(sys.argv[1]).read()
parts=re.split(r\"(?m)^(?=      - name:)\", t)
steps=[s for s in parts if s.startswith(\"      - name:\")]
idx=[i for i,s in enumerate(steps) if s.splitlines()[0].strip()==\"- name: Test mutant gate\"]
v=None; run=None
if idx:
    s=steps[idx[0]]
    m=re.search(r\"(?m)^\\s*timeout-minutes:\\s*(\\d+)(?![\\d.])\", s)
    if m: v=int(m.group(1))
    for l in s.splitlines():
        if l.lstrip().startswith(\"run:\"):
            run=l.lstrip()[4:].strip(); break
ok = bool(idx) and v==5 and run==\"tools/pirun/test-mutants.sh\"
if not (bool(idx) and run==\"tools/pirun/test-mutants.sh\"):
    print(\"mutant gate step/run wrong: idx=%d run=%r\" % (len(idx), run), file=sys.stderr)
elif v!=5:
    print(\"mutant gate step timeout-minutes=%r want 5\" % v, file=sys.stderr)
print(1 if ok else 0)
' \"\$WF\" | grep -qx 1"
check "job timeout-minutes exactly 90" "python3 -I -B -c 'import sys,re
t=open(sys.argv[1]).read()
m=re.search(r\"(?m)^jobs:.*?^    timeout-minutes:\\s*(\\d+)(?![\\d.])\", t, re.S)
v=int(m.group(1)) if m else None
if v!=90: print(\"job timeout-minutes=%r want 90\" % v, file=sys.stderr)
print(1 if v==90 else 0)
' \"\$WF\" | grep -qx 1"
check "focused fixes timeout-minutes exactly 30" "python3 -I -B -c 'import sys,re
t=open(sys.argv[1]).read()
parts=re.split(r\"(?m)^(?=      - name:)\", t)
steps=[s for s in parts if s.startswith(\"      - name:\")]
target=[s for s in steps if s.splitlines()[0].strip()==\"- name: Run focused fixes\"]
v=None
if target:
    m=re.search(r\"(?m)^\\s*timeout-minutes:\\s*(\\d+)(?![\\d.])\", target[0])
    if m: v=int(m.group(1))
if v!=30: print(\"focused fixes timeout-minutes=%r want 30\" % v, file=sys.stderr)
print(1 if v==30 else 0)
' \"\$WF\" | grep -qx 1"
check "no secrets" "! grep -q 'secrets\\.' \"\$WF\""


check "pirun job steps pinned by equality" "python3 -I -B -c '
import sys, re
t = open(sys.argv[1]).read()
parts = re.split(r\"(?m)^(?=      - name:)\", t)
steps = [p for p in parts if p.startswith(\"      - name:\")]
def parse(s):
    lines = s.splitlines()
    name = lines[0].strip()[2:].strip()
    if name.startswith(\"name:\"):
        name = name[5:].strip()
    keys = {}
    order = []
    i = 1
    while i < len(lines):
        l = lines[i]
        m = re.match(r\"^        ([A-Za-z0-9_-]+):(.*)$\", l)
        if not m:
            i = i + 1
            continue
        k = m.group(1); rest = m.group(2).strip()
        order.append(k)
        if k in (\"env\", \"with\"):
            sub = {}
            i = i + 1
            while i < len(lines):
                m2 = re.match(r\"^          ([A-Za-z0-9_-]+):(.*)$\", lines[i])
                if not m2:
                    break
                sub[m2.group(1)] = m2.group(2).strip()
                i = i + 1
            keys[k] = sub
            continue
        if k == \"run\" and rest == \"|\":
            block = []
            i = i + 1
            while i < len(lines) and (lines[i].strip() == \"\" or lines[i].startswith(\"          \")):
                block.append(lines[i][10:] if lines[i].startswith(\"          \") else lines[i])
                i = i + 1
            keys[k] = \"|\\n\" + \"\\n\".join(block)
            continue
        keys[k] = rest
        i = i + 1
    return (name, order, keys)
got = [parse(s) for s in steps]
PRE = \"|\\nsw_vers\\necho \\\"ImageOS=\$ImageOS ImageVersion=\$ImageVersion\\\"\\nif command -v timeout >/dev/null 2>&1; then\\n  :\\nelse\\n  brew install coreutils\\n  echo \\\"\$(brew --prefix coreutils)/libexec/gnubin\\\" >> \\\"\$GITHUB_PATH\\\"\\n  export PATH=\\\"\$(brew --prefix coreutils)/libexec/gnubin:\$PATH\\\"\\nfi\\ncommand -v timeout\\ncommand -v sandbox-exec\\ncommand -v python3\\nv=\$(date +%s.%N)\\ncase \$v in *[!0-9.]*|\\x27\\x27) echo \\\"date +%s.%N not numeric: \$v\\\" >&2; exit 1;; esac\\ncase \$v in *.*) :;; *) echo \\\"date +%s.%N missing dot: \$v\\\" >&2; exit 1;; esac\\necho \\\"date +%s.%N=\$v\\\"\"
KEEP = {\"PIRUN_KEEP\": \"\${{ github.workspace }}/pirun-kept-cases\"}
expected = [
    (\"Check out source\", [\"timeout-minutes\", \"uses\", \"with\"], {\"timeout-minutes\": \"10\", \"uses\": \"actions/checkout@d23441a48e516b6c34aea4fa41551a30e30af803 # v6\", \"with\": {\"persist-credentials\": \"false\"}}),
    (\"Preflight tools\", [\"timeout-minutes\", \"env\", \"run\"], {\"timeout-minutes\": \"10\", \"env\": dict(KEEP), \"run\": PRE}),
    (\"Test workflow contract\", [\"timeout-minutes\", \"run\"], {\"timeout-minutes\": \"5\", \"run\": \"tools/pirun/test-workflow.sh\"}),
    (\"Test mutant gate\", [\"timeout-minutes\", \"run\"], {\"timeout-minutes\": \"5\", \"run\": \"tools/pirun/test-mutants.sh\"}),
    (\"Run focused fixes\", [\"timeout-minutes\", \"env\", \"run\"], {\"timeout-minutes\": \"30\", \"env\": dict(KEEP), \"run\": \"tools/pirun/test-fixes.sh\"}),
    (\"Run focused fixes timing three times\", [\"timeout-minutes\", \"env\", \"run\"], {\"timeout-minutes\": \"35\", \"env\": dict(KEEP), \"run\": \"tools/pirun/test-fixes.sh -k \\x27*_timing_*\\x27 && tools/pirun/test-fixes.sh -k \\x27*_timing_*\\x27 && tools/pirun/test-fixes.sh -k \\x27*_timing_*\\x27\"}),
    (\"Run pirun test suite\", [\"timeout-minutes\", \"run\"], {\"timeout-minutes\": \"30\", \"run\": \"tools/pirun/test-pirun.sh\"}),
    (\"Upload kept case dirs on failure\", [\"if\", \"timeout-minutes\", \"uses\", \"with\"], {\"if\": \"failure()\", \"timeout-minutes\": \"5\", \"uses\": \"actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7.0.2\", \"with\": {\"name\": \"pirun-kept-cases\", \"path\": \"pirun-kept-cases/\", \"retention-days\": \"1\", \"if-no-files-found\": \"ignore\"}}),
]
def flat_keys(d):
    out = []
    for k in sorted(d):
        v = d[k]
        if isinstance(v, dict):
            for sk in sorted(v):
                out.append(k + \".\" + sk)
        else:
            out.append(k)
    return out
def step_label(g):
    return g[0] if g else \"<missing step>\"
if got != expected:
    print(\"steps mismatch\", file=sys.stderr)
    if len(got) != len(expected):
        print(\"step count got=%d want=%d\" % (len(got), len(expected)), file=sys.stderr)
    for idx in range(max(len(got), len(expected))):
        g = got[idx] if idx < len(got) else None
        e = expected[idx] if idx < len(expected) else None
        if g == e:
            continue
        if g is None or e is None:
            print(\"step %d: got=%r want=%r\" % (idx, step_label(g) if g else None, step_label(e) if e else None), file=sys.stderr)
            continue
        if g[0] != e[0]:
            print(\"step %s: name got=%r want=%r\" % (e[0], g[0], e[0]), file=sys.stderr)
        if g[1] != e[1]:
            print(\"step %s: key order/set got=%r want=%r\" % (e[0], g[1], e[1]), file=sys.stderr)
        gk = set(flat_keys(g[2])); ek = set(flat_keys(e[2]))
        for k in sorted(ek - gk):
            print(\"step %s: missing key %s\" % (e[0], k), file=sys.stderr)
        for k in sorted(gk - ek):
            print(\"step %s: extra key %s\" % (e[0], k), file=sys.stderr)
        for k in sorted(gk & ek):
            if \".\" in k:
                top, sub = k.split(\".\", 1)
                gv = g[2][top][sub]; ev = e[2][top][sub]
            else:
                gv = g[2][k]; ev = e[2][k]
            if gv != ev:
                print(\"step %s: key %s got=%r want=%r\" % (e[0], k, gv, ev), file=sys.stderr)
print(1 if got == expected else 0)
' \"\$WF\" | grep -qx 1"

# --- Self-check: step mutations must be caught (only when PIRUN_WORKFLOW unset) ---
if [ -z "${PIRUN_WORKFLOW:-}" ]; then
  self_root=$(mktemp -d /private/tmp/fx-wfeq.XXXXXX) || self_root=
  if [ -n "$self_root" ]; then
    self_root=$(cd "$self_root" && pwd -P)
  fi
  if [ -z "$self_root" ]; then
    fail=$((fail+1)); echo "FAIL self-check mktemp :: could not create /private/tmp/fx-wfeq.* dir"
  else
    cleanup_self() { case "${self_root:-}" in /private/tmp/fx-wfeq.*) rm -rf "${self_root:?}";; esac; }
    trap cleanup_self EXIT
    cat > "$self_root/mutate.py" <<'PYEOF'
import sys
mut, src, dst = sys.argv[1], sys.argv[2], sys.argv[3]
timing_line = "        run: tools/pirun/test-fixes.sh -k '*_timing_*' && tools/pirun/test-fixes.sh -k '*_timing_*' && tools/pirun/test-fixes.sh -k '*_timing_*'\n"
focused_block = ("      - name: Run focused fixes\n"
    "        timeout-minutes: 30\n"
    "        env:\n"
    "          PIRUN_KEEP: ${{ github.workspace }}/pirun-kept-cases\n"
    "        run: tools/pirun/test-fixes.sh\n")
timing_block = ("      - name: Run focused fixes timing three times\n"
    "        timeout-minutes: 35\n"
    "        env:\n"
    "          PIRUN_KEEP: ${{ github.workspace }}/pirun-kept-cases\n"
    + timing_line)
contract_block = ("      - name: Test workflow contract\n"
    "        timeout-minutes: 5\n"
    "        run: tools/pirun/test-workflow.sh\n")
muts = {
    "a": (timing_line, timing_line[:-1] + " || true\n"),
    "b": ("        run: tools/pirun/test-fixes.sh\n", "        run: tools/pirun/test-fixes.sh || exit 0\n"),
    "c": ("        run: tools/pirun/test-pirun.sh\n", "        run: tools/pirun/test-pirun.sh; true\n"),
    "d": ("      - name: Run pirun test suite\n        timeout-minutes: 30\n", "      - name: Run pirun test suite\n        timeout-minutes: 31\n"),
    "e": ("        run: tools/pirun/test-mutants.sh\n", "        run: tools/pirun/test-mutants.sh || true\n"),
    "f": (contract_block, ""),
    "g": (focused_block + timing_block, timing_block + focused_block),
    "h": ("        run: tools/pirun/test-pirun.sh\n", "        continue-on-error: true\n        run: tools/pirun/test-pirun.sh\n"),
    "i": ("        run: tools/pirun/test-fixes.sh\n", "        if: false\n        run: tools/pirun/test-fixes.sh\n"),
}
assert mut in muts, "unknown mutation %r" % mut
old, new = muts[mut]
t = open(src).read()
n = t.count(old)
assert n == 1, "mutation %s: old text occurs %d times, want exactly 1: %r" % (mut, n, old[:120])
open(dst, "w").write(t.replace(old, new))
PYEOF
    for mut in a b c d e f g h i; do
      mut_file="$self_root/mut-$mut.yml"
      mut_out="$self_root/mut-$mut.out"
      if ! python3 -I -B "$self_root/mutate.py" "$mut" "$WF" "$mut_file" >"$self_root/mutate-$mut.log" 2>&1; then
        fail=$((fail+1)); echo "FAIL self-check mutation $mut setup :: mutate.py failed"; cat "$self_root/mutate-$mut.log"
        continue
      fi
      PIRUN_WORKFLOW="$mut_file" bash "$0" >"$mut_out" 2>&1; mut_rc=$?
      check "self-check mutation $mut caught" '[ "$mut_rc" -ne 0 ]'
    done
    cp "$WF" "$self_root/clean.yml"
    PIRUN_WORKFLOW="$self_root/clean.yml" bash "$0" >"$self_root/clean.out" 2>&1; mut_rc=$?
    check "self-check unmutated copy passes" '[ "$mut_rc" -eq 0 ]'
  fi
fi

echo "pass=$pass fail=$fail"
[ $fail = 0 ]
