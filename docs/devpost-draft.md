# Devpost submission draft: CurbGuard

**Tagline:** A roadside unit that sees a pedestrian about to step off the
curb, warns approaching vehicles and holds the walk signal within 10 ms on
QNX OS 8.0, even when the CPU is saturated.

**Category:** Automotive & Mobility

---

## Inspiration

Some of the hardest moments on a street happen in the last few metres:
someone steps off the curb away from the crosswalk, or starts crossing late. Smart
intersections and V2X roadside units are being deployed to catch these
moments. A warning that arrives late, though, is no warning at all. The
roadside box also does a lot of other work (video encoding, logging,
updates), so the question that matters is not only "can it detect?" but
"does the warning still get out on time when the box is busy?"

That is a question for a real-time operating system. We wanted to answer it
with numbers rather than claims.

## What it does

CurbGuard is the software for a curbside roadside unit, running on QNX OS 8.0:

* **sensord** takes in a stream of pedestrian detections (track id,
  position, speed) on a 1 ms timer and stamps each detection on arrival.
* **fusiond** keeps a short history per pedestrian and flags a hazard when
  someone is in the approach zone and either already in the lane or will
  reach it in under 2 seconds (time-to-collision).
* **alertd** issues a simulated V2X warning to approaching vehicles and asks
  the signal to extend the pedestrian phase.
* **hogd** saturates the CPU core the pipeline runs on, to recreate a busy
  roadside box.

We then run the full 60-second scenario (7,108 detections from 60
pedestrians) under four conditions: idle and fully loaded, each with the
worker at normal priority and at SCHED_FIFO. For every detection we record
the latency from arrival to alert issued.

**Results (QNX OS 8.0, 7,108 detections per run, 10 ms deadline):** the
pipeline and a CPU hog are pinned to the same core. With the worker at
SCHED_FIFO 40, **0 of 7,108 warnings missed the deadline**: p99 0.67 ms,
worst case 1.21 ms. At normal priority, the same priority as the hog,
**all 7,108 missed**. The median was 16.8 s, and 1,595 were never delivered.

We also ran it on **real street video we filmed ourselves**. SAM 3 segments
and tracks every person on the host GPU. Their foot positions become
CurbGuard detections, which we replay on QNX, and QNX decides. Someone pulling a shopping cart in
the lane was flagged on all 86 detections. The person on the sidewalk was
never flagged.

## How we built it

All target code is C on **QNX OS 8.0**, built with **qcc** (gcc 12.2.0) from
QNX SDP 8.0. It runs in an x86_64 VirtualBox VM made with `mkqnximage`.

QNX APIs used:

* `ChannelCreate`, `ConnectAttach` (`_NTO_SIDE_CHANNEL`): a private channel for timer pulses
* `name_attach` / `name_open`: named server channels under `/dev/name/local`
* `MsgSend` / `MsgReceive` / `MsgReply` / `MsgError`: the whole pipeline is
  synchronous message passing; the round trip is the measured latency
* `timer_create` + `SIGEV_PULSE_INIT`: 1 ms periodic tick delivered as a pulse
* `SCHED_FIFO` / `SCHED_RR` thread priorities, set with `pthread_attr_*`.
  Priority inheritance through message passing carries the worker's
  priority into fusiond and alertd, so one setting controls the whole chain.
* `ClockCycles()` and `SYSPAGE_ENTRY(qtime)->cycles_per_sec` for timing
* `_syspage_ptr->num_cpu`, `ClockPeriod`
* `ThreadCtl(_NTO_TCTL_RUNMASK)` and `on -C` (processor affinity),
  `on -p` (spawn at a priority), `ThreadCtl(_NTO_TCTL_IO)` + `out8()`
* `pidin`, `slay` on the target for the demo

The host side is Python: a synthetic scenario generator, a matplotlib
latency plot, and a **SAM 3** pipeline (Hugging Face transformers on an
RTX 4070 laptop GPU). That pipeline turns our own street footage into
detections with persistent person ids.

**Use of AI:** the code, scripts and documentation were written with
**Claude Code** (Anthropic), working alongside the author.

## Challenges we ran into

* **Licensing on Windows.** The license key showed as *Enabled* in QNX
  Software Center but was not written to disk until *Apply and Close* was
  pressed, so the command-line installer kept refusing. The CLI also could
  not resolve the SDP's target packages, so we installed through the GUI.
* **A noisy virtual clock.** Our first idle run showed millisecond latencies
  with nothing else running. A small diagnostic showed `ClockCycles()` was
  calibrated correctly, but 1 ms timer pulses arrived in bursts up to 41 ms
  apart. `VBox.log` told us why: Windows' own hypervisor holds VT-x, so
  VirtualBox falls back to the Windows Hypervisor Platform. We redesigned
  the measurement the way real systems are built: a top-priority ingest
  thread stamps each detection on arrival and a worker does the processing.
  Timer lateness is still recorded and reported, not hidden.
* **A guest clock that stopped.** Under the CPU hog, arrival stamps came out up
  to 117 s late. This hypervisor does not interrupt a vCPU that spins in pure
  user code. The hog now touches I/O port 0x80 every 50 us. That traps to the
  hypervisor, so interrupts get through, while the hog still burns 100% of
  the core. We also dropped to 2 vCPUs, because 4 froze under host load.
* **Starving our own ssh session.** At normal priority the CPU hog also
  starves `sshd`, which runs at the same priority. A good demonstration of
  the problem, but awkward while you are trying to read your results.

## Accomplishments that we're proud of

* Zero to "hello world on QNX OS 8.0" in about 40 minutes on a Windows laptop.
  The full path, dead ends included, is written up as a codelab.
* A measurement we trust, because we separated the hypervisor's timer noise
  from what QNX scheduling controls.
* 0 of 7,108 deadline misses under full CPU load with SCHED_FIFO, against 7,108 of 7,108 without it.

## What we learned

* QNX message passing makes latency easy to reason about: a `MsgSend` is a
  blocking round trip, and priority travels with the message.
* Check your clock before you trust your numbers, especially in a VM.

## What's next for CurbGuard

* Run on real hardware (a Raspberry Pi 4/5 with QNX 8.0) to measure without a hypervisor.
* Go from recorded footage to a live camera, with perception on an edge GPU
  and decisions on QNX.
* Use adaptive partitioning to guarantee the pipeline a CPU budget no matter
  what else runs.
* Use real V2X message formats (SAE J2735 PSM) instead of printed warnings.

## Built with

C, QNX OS 8.0, QNX SDP 8.0 (qcc), QNX Software Center, mkqnximage,
VirtualBox, Python, matplotlib, SAM 3, Claude Code

## Links

* Code: https://github.com/hyeongukjeon/qnx-curbguard
* Video: https://youtu.be/Pin9mNwDDGM
