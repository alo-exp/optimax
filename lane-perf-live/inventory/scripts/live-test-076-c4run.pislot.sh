# pislot.sh: global semaphore for every Pi run on this Mac (reviewers, verifiers, fix lanes). Source it, then pislot_acquire before pi and pislot_release after.
# PICAP slots (default 4) as lock dirs under PISLOTS; a slot whose owner pid is gone is reclaimed.
PISLOTS=${PISLOTS:-/Users/shafqat/projects/optimax/live-test-076/c4run/pislots}; PICAP=${PICAP:-4}; PISLOT=
pislot_acquire() {
  mkdir -p "$PISLOTS"
  while :; do
    for i in $(seq 1 "$PICAP"); do
      d=$PISLOTS/s$i
      if mkdir "$d" 2>/dev/null; then echo $$ > "$d/pid"; PISLOT=$d; return 0; fi
      p=$(cat "$d/pid" 2>/dev/null)
      if [ -n "$p" ] && ! kill -0 "$p" 2>/dev/null; then rm -rf "$d"; fi
    done
    sleep ${PIWAIT:-20}
  done
}
pislot_release() { [ -n "$PISLOT" ] && rm -rf "$PISLOT"; PISLOT=; }
trap pislot_release EXIT
