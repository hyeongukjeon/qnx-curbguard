# Demo recording steps (3-minute video)

Record the screen at 1080p. Use one window for the VirtualBox console and one
terminal on the host. Keep the host otherwise idle while recording. VM timer
noise grows when the host is busy.

## Before recording

```bat
call %USERPROFILE%\qnx800\qnxsdp-env.bat
cd %USERPROFILE%\qnx-vm\curbguard
mkqnximage --stop
```

Have `docs/latency.png` open in an image viewer, ready to switch to.

## Shots

| # | time | on screen | command / action |
|---|---|---|---|
| 1 | 0:00-0:15 | title card: "CurbGuard: a real-time curbside pedestrian guard on QNX OS 8.0" | (slide or README header) |
| 2 | 0:15-0:35 | VM boots in the VirtualBox window | `mkqnximage --run` (with a window, without `-h`) |
| 3 | 0:35-0:50 | log in on the console as `root` (see the `mkqnximage` docs for the default users), show the OS | `uname -a` |
| 4 | 0:50-1:10 | start the pipeline and show the processes | see block A |
| 5 | 1:10-1:40 | replay the scenario: warnings and signal requests scroll by | see block B |
| 6 | 1:40-2:20 | turn the CPU hog on, rerun at normal priority and then at SCHED_FIFO | see block C |
| 7 | 2:20-2:45 | the histogram and the results table | `docs/latency.png`, README table |
| 8 | 2:45-3:00 | where QNX is used + closing | README "Where QNX is used" table |

### Block A: start the pipeline and show the processes

```sh
cd /data/home/root/curbguard
./alertd &
./fusiond &
pidin -f anpP | grep -E "alertd|fusiond"
ls /dev/name/local
```

Point out: two separate processes, found by name over QNX message passing.

### Block B: replay the scenario (15 s clip)

```sh
./sensord -f smoke.csv -l demo
```

Point out: the `[V2X-SIM] WARN` lines and the `[SIGNAL] extend pedestrian phase` lines, then
the summary line: p50 well under 1 ms and 0 deadline misses.

### Block C: CPU hog on the same core, priority off and on

```sh
slay alertd fusiond
on -C 1 ./hogd -t 2 -s 90 -x 50 &     # 2 spinning threads, pinned to CPU 1
pidin -f anpP | grep hogd
on -C 1 ./alertd -q &
on -C 1 ./fusiond &
./sensord -f smoke.csv -l load_rr10   -c 0 -w 1 -s          # worker at RR 10, same as the hog
on -C 1 ./alertd -q &
on -C 1 ./fusiond &
./sensord -f smoke.csv -l load_fifo40 -c 0 -w 1 -p 40 -s    # worker at SCHED_FIFO 40
slay hogd
```

Point out: compare the `misses=` count in the two summary lines. When we
recorded it, it was 1406 of 1406 at RR 10 (p50 1.4 s) against 0 at FIFO 40
(max 0.8 ms). `-x 50` keeps the VM's clock alive under the hog; see the
codelab, section 8.

## After recording

```bat
mkqnximage --stop
```

Upload to YouTube as **public**. No third-party music, no logos other than
your own screen.
