# pigate.sh: source it; pigate waits until fewer than PIMAX (default 24) pi processes run on this Mac
# and the 1-minute load average is at most PILOAD (default 15), then exports PICAP=12 (pislot slot capacity).
# Gates from Shafqat 2026-12-16 10:01Z after OmniRoute's limits were raised (was 4 and 4).
# Load gate from the coordinator 2026-12-16 14:51Z (load ~290 on 10 cores after the restart).
piload() { sysctl -n vm.loadavg | awk '{print $2}'; }
pigate() {
  while [ "$(pgrep -x pi | wc -l | tr -d ' ')" -ge "${PIMAX:-24}" ] || awk -v l="$(piload)" -v m="${PILOAD:-15}" 'BEGIN{exit !(l>m)}'; do sleep 60; done
  export PICAP=${PICAP:-12}
}
