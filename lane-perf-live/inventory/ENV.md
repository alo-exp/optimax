# Mac Pi environment (read-only snapshot, 2026-12-16T17:53:16Z)

## pi --version
```
1.10.0
```

## which -a pi
```
/opt/homebrew/bin/pi
/opt/homebrew/bin/pi
lrwxr-xr-x@ 1 shafqat  admin  70 Dec 16 21:54 /opt/homebrew/bin/pi -> ../lib/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js
lrwxr-xr-x@ 1 shafqat  admin  70 Dec 16 21:54 /opt/homebrew/bin/pi -> ../lib/node_modules/@earendil-works/pi-coding-agent/dist/bundle/cli.js
```

## node / npm
```
v25.6.0
/opt/homebrew/bin/node
/opt/homebrew
v25.6.0
```

## pi package (global)
```
drwxr-xr-x@ 10 shafqat  admin  320 Dec 16 21:54 /opt/homebrew/lib/node_modules/@earendil-works/pi-coding-agent
drwxr-xr-x@ 10 shafqat  admin  320 Dec 16 21:54 /opt/homebrew/lib/node_modules/@earendil-works/pi-coding-agent
1.10.0
```

## pi-freehand install
```
node_modules
package-lock.json
package.json
@seandavi
@seandavi/pi-freehand 0.2.0
```

## CPU
```
10
8
2
34359738368
```

## CPU usage (top -l 2)
```
CPU usage: 16.47% user, 27.77% sys, 55.75% idle 
CPU usage: 28.71% user, 24.84% sys, 46.43% idle 
```

## uptime / load
```
 4:53  up  3:15, 4 users, load averages: 10.53 13.25 33.17
{ 10.53 13.25 33.17 }
```

## pi processes
```
pgrep -x pi: 5
pirun launchers: 5
python total: 23 61
```

## ~/.local/state/pirun (names only)
```
slots
~/.local/state/pirun/slots/: s1 s10 s11 s12 s2 s4 s5 s6 s7 s8 s9 
```

## PICAP / PIMAX / pigate settings in shell rc and env files
```
none in shell rc
none in this shell env
```

## Defaults in live scripts
```
~/.local/bin/pirun:25:# Slots: at most PICAP (default 4) pirun runs at once per PISLOTS dir (default ~/.local/state/pirun/slots), polled
~/.local/bin/pirun:26:# every PIWAIT (default 20) seconds. Lock dirs PISLOTS/s<n> hold the owner's pid, as pislot.sh does, so both share a dir.
~/.local/bin/pirun:124:PISLOTS=${PISLOTS:-$HOME/.local/state/pirun/slots}; PICAP=${PICAP:-4}
~/.local/bin/pirun:126:  mkdir -p "$PISLOTS"
~/.local/bin/pirun:129:    while [ $i -le "$PICAP" ]; do
~/.local/bin/pirun:130:      d=$PISLOTS/s$i
~/.local/bin/pirun:135:    sleep "${PIWAIT:-20}" & BG=$!; wait $BG; BG=
ladder-pr65/pigate.sh:1:# pigate.sh: source it; pigate waits until fewer than PIMAX (default 24) pi processes run on this Mac
ladder-pr65/pigate.sh:2:# and the 1-minute load average is at most PILOAD (default 15), then exports PICAP=12 (pislot slot capacity).
ladder-pr65/pigate.sh:7:  while [ "$(pgrep -x pi | wc -l | tr -d ' ')" -ge "${PIMAX:-24}" ] || awk -v l="$(piload)" -v m="${PILOAD:-15}" 'BEGIN{exit !(l>m)}'; do sleep 60; done
ladder-pr65/pigate.sh:8:  export PICAP=${PICAP:-12}
ladder-pr65/lane-pr65.sh:22:export PISLOTS=${PISLOTS:-$C4/pislots}
lane-perf/run/runA.sh:7:while [ "$(pgrep -x pi | wc -l)" -ge "${PIMAX:-24}" ]; do sleep 60; done; export PICAP=${PICAP:-4}   # pigate; 0.7.6 first
lane-perf/run/runH.sh:7:while [ "$(pgrep -x pi | wc -l)" -ge "${PIMAX:-24}" ]; do sleep 60; done; export PICAP=${PICAP:-12}   # pigate
lane-perf/run/runL.sh:7:while [ "$(pgrep -x pi | wc -l)" -ge "${PIMAX:-24}" ]; do sleep 60; done; export PICAP=${PICAP:-12}   # pigate
lane-perf/run/runS.sh:7:while [ "$(pgrep -x pi | wc -l)" -ge "${PIMAX:-24}" ]; do sleep 60; done; export PICAP=${PICAP:-12}   # pigate
live-test-076/c4run/pislot.sh:2:# PICAP slots (default 4) as lock dirs under PISLOTS; a slot whose owner pid is gone is reclaimed.
live-test-076/c4run/pislot.sh:3:PISLOTS=${PISLOTS:-~/projects/optimax/live-test-076/c4run/pislots}; PICAP=${PICAP:-4}; PISLOT=
live-test-076/c4run/pislot.sh:5:  mkdir -p "$PISLOTS"
live-test-076/c4run/pislot.sh:7:    for i in $(seq 1 "$PICAP"); do
live-test-076/c4run/pislot.sh:8:      d=$PISLOTS/s$i
live-test-076/c4run/pislot.sh:13:    sleep ${PIWAIT:-20}
```

## Scripts that mention PICAP (*.sh, first 40)
```
~/projects/optimax/lane-perf/tools/replay084.sh
~/projects/optimax/lane-perf/run/runA.sh
~/projects/optimax/lane-perf/pirun-next/pirun.sh
~/projects/optimax/lane-perf/pirun-next/test-pirun.sh
~/projects/optimax/lane-perf/run/runS.sh
~/projects/optimax/lane-perf/run/runH.sh
~/projects/optimax/lane-perf/run/runL.sh
~/projects/optimax/live-test-076/c4run/pislot.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c17-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c26-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c32-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c35-t6-p2a.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c20-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c27-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c35-t2.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c35-t6.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c35-claude.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c35-t7.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c35-t3.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c35-t.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c35-t4.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c29-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c18-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c28-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c35-t5.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c19-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c17-p1-resume.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c30-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c25-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c22-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c34-ember.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c35-ember.sh
~/projects/optimax/live-test-076/c4run/ladder6/launchq.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c24-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c31-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/old-c21/go-c21-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/tests-guard/test-t7.sh
~/projects/optimax/live-test-076/c4run/ladder6/tests-guard/test-launchq.sh
~/projects/optimax/live-test-076/c4run/tests/test-pirun.sh
(63 files in all; first 40 shown)
```

## Scripts that set PICAP=4 (*.sh, outside fix*/ copies)
```
~/projects/optimax/lane-perf/tools/replay084.sh
~/projects/optimax/lane-perf/pirun-next/pirun.sh
~/projects/optimax/lane-perf/run/runA.sh
~/projects/optimax/live-test-076/c4run/pislot.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c17-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c26-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c32-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c35-t6-p2a.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c20-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c27-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c29-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c18-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c28-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c19-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c17-p1-resume.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c30-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c25-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c22-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c24-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/go-c31-terralow1.sh
~/projects/optimax/live-test-076/c4run/ladder6/old-c21/go-c21-terralow1.sh
~/projects/optimax/.wt-pilive/lane-perf-live/inventory/scripts/live-test-076-c4run.pislot.sh
~/projects/optimax/.wt-pilive/lane-perf-live/inventory/scripts/live.pirun.sh
~/projects/optimax/.wt-pilive/lane-perf-live/inventory/scripts/lane-perf-run.runA.sh
~/projects/optimax/ladder-pr65/r1-frozen/tools/pirun/pirun.sh
~/projects/optimax/ladder-pr65/ref/pislot.sh
~/projects/optimax/ladder-pr65/r1-graph/tools/pirun/pirun.sh
~/projects/optimax/pirun-wt/tools/pirun/pirun.sh
```

## Running launchers (script names only)
```
53426 04:19 /bin/bash ./go-r1e.sh 
53447 04:19 /bin/bash ./rung.sh 1
```

## Autoupgrade launchd
```
-	0	com.omniroute.autoupgrade
{"Hour":4,"Minute":15}
```

## live pirun symlink
```
lrwxr-xr-x@ 1 shafqat  staff  61 Dec 13 05:31 ~/.local/bin/pirun -> ~/projects/optimax/pirun-wt/tools/pirun/pirun.sh
6edc273b tools/pirun: add a README
ca645e1b tools: add pirun, the shared Pi launcher, with its test
b99b1fde docs(next): kernel research deltas K1-K10 (D38) (#57)
claude/project-thread-nhbnrh
```

