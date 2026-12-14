# Demo video script (English, ~2:44)

Narration is Kokoro TTS (voice af_heart). Music is an original score synthesised for this film (`video/film/music_gen.py`, not in the repo). No third-party music or logos.

## 0:00.0 - 0:09.3  (s01_hook)

**On screen:** Neon LiDAR street builds up floor by floor from the roadside unit; scan line; typed hook text.

**Voice:** It's the last two metres that matter. Someone steps out between parked cars. Someone starts across just as the light changes.

## 0:09.3 - 0:19.7  (s02_rsu)

**On screen:** Camera lands on the roadside unit (RSU) on its pole; magenta light column; pinned label "ROADSIDE UNIT".

**Voice:** Cities are starting to put small computers at the curb. Roadside units that watch the crossing, and talk to the cars. But a warning only helps if it arrives on time.

## 0:19.7 - 0:30.9  (s03_question)

**On screen:** A pedestrian steps out between parked cars and is boxed in red; the approaching car is warned and turns amber; the question is typed; the CURBGUARD title slams in.

**Voice:** And that little box is never doing just one thing. So we asked one question. When the box is busy, does the warning still get out within ten milliseconds?

## 0:30.9 - 0:56.9  (s04_arch)

**On screen:** Architecture: sensord -> fusiond -> alertd boxes with MsgSend arrows and message packets; QNX API list.

**Voice:** This is CurbGuard, built on QNX OS eight. Three small processes. Sensor-D takes in pedestrian detections on a one millisecond timer. Fusion-D decides who is about to step into the lane, using time to collision. Alert-D warns the approaching cars, and asks the signal to hold the walk phase. They talk through QNX message passing, so the priority travels with every message.

## 0:56.9 - 1:20.2  (s05_sam3)

**On screen:** Our own street footage (Yongsan, Seoul) with SAM 3 masks; QNX verdicts colour each person; stats card.

**Voice:** For real input, we filmed a street ourselves, and ran SAM three on it. It outlines every person, and keeps track of who is who. We map their feet onto the road, and feed that straight into QNX. Here, someone pulling a shopping cart is walking in the lane, right next to the curb. CurbGuard flags them, every time. The person on the sidewalk, it leaves alone.

## 1:20.2 - 1:36.2  (s06_vm)

**On screen:** Real terminal output replayed from the QNX OS 8.0 VM: uname, pidin, /dev/name/local, V2X and signal lines.

**Voice:** Everything runs on QNX OS eight, in a virtual machine we built with M-K-QNX-image, on a Windows laptop. Our processes find each other by name. We replay a scenario, and the vehicle warnings and signal requests stream out.

## 1:36.2 - 1:53.5  (s07_load)

**On screen:** Real terminal output: hogd pinned to CPU 1, then sensord at RR 10 (misses everything) and at SCHED_FIFO 40 (0 misses).

**Voice:** Now the hard part. We pin a CPU hog onto the same core as the pipeline. At normal priority, every message waits in line behind the hog, and the backlog grows to seconds. Give the worker real-time priority, and it simply cuts to the front.

## 1:53.5 - 2:13.2  (s08_results)

**On screen:** Animated log-scale bar chart of p99 latency per condition with the 10 ms deadline line.

**Voice:** Over seven thousand detections per run, here is what happened. With real-time priority, under full load, every single warning made the ten millisecond deadline. The worst case was one point two milliseconds. At normal priority, every one was late, and almost sixteen hundred never got out at all.

## 2:13.2 - 2:25.9  (s09_honest)

**On screen:** Crossing with the walk phase held; "Honest notes" card about the VM clock and the workarounds.

**Voice:** One honest note. Our virtual machine's clock ticks in bursts. So we stamp each detection the moment it arrives, report the timer noise separately, and we wrote down every workaround.

## 2:25.9 - 2:44.1  (s10_close)

**On screen:** Wide street; CURBGUARD title, tagline, technology chips, repo link.

**Voice:** CurbGuard. Perception on an edge GPU, decisions on QNX, and warnings that arrive on time. Next, a Raspberry Pi, and real V-to-X messages. Built with the QNX S-D-P, and Claude Code.
