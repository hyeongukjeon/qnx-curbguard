#!/bin/sh
# CurbGuard load experiment - run ON THE QNX TARGET.
#
#   usage: sh run_experiment.sh [dir] [scenario.csv]
#
# dir must hold sensord, fusiond, alertd, hogd and the scenario
# (default: /data/home/root/curbguard, scenario.csv).  Writes lat_<label>.csv
# files and results.txt there.  Four conditions, one scenario pass each:
#   idle_default   no load,   worker at normal priority (RR 10)
#   idle_fifo      no load,   worker SCHED_FIFO 40
#   load_default   CPU hog,   worker at normal priority (same as the hog)
#   load_fifo      CPU hog,   worker SCHED_FIFO 40      (above the hog)
#
# The pipeline under test (sensord's worker thread, fusiond, alertd) and the
# hog are pinned to CPU 1 with QNX runmasks (`on -C 1`, ThreadCtl), so they
# really compete for one core.  sensord's ingest thread is pinned to CPU 0,
# which stays free: it receives the timer pulses and stamps arrivals on time.
# The script itself runs at priority 30 so the hog cannot starve it.

if [ -z "$CG_REEXEC" ]; then
    CG_REEXEC=1 exec on -p 30 sh "$0" "$@"
fi

D=${1:-/data/home/root/curbguard}
SCEN=${2:-scenario.csv}
CPU=${CPU:-1}
cd "$D" || exit 1
DEADLINE=${DEADLINE:-10000}
PRIO=${PRIO:-40}
: > results.txt

start_pipeline() {
    on -C "$CPU" "$D/alertd" -q > "$D/alertd.log" 2>&1 &
    on -C "$CPU" "$D/fusiond" > "$D/fusiond.log" 2>&1 &
    sleep 1
}

run() {   # label, extra sensord args
    label=$1; shift
    echo "=== $label" >> results.txt
    "$D/sensord" -f "$D/$SCEN" -l "$label" -d "$DEADLINE" -c 0 -w "$CPU" \
        -o "$D/lat_$label.csv" -s "$@" >> results.txt 2>&1
    sleep 1
}

start_pipeline; run idle_default
start_pipeline; run idle_fifo -p "$PRIO"

# Two spinning threads at priority 10 on the same CPU. hogd stops by itself
# after 240 s even if this script is interrupted.
on -C "$CPU" "$D/hogd" -t 2 -s 240 -x 50 > "$D/hogd.log" 2>&1 &
HOG=$!
sleep 1
start_pipeline; run load_fifo -p "$PRIO"
start_pipeline; run load_default
kill $HOG 2>/dev/null

cat results.txt
