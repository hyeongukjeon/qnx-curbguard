# Setup log: QNX SDP 8.0 on a Windows 11 host

A running record of getting from zero to "hello world on QNX OS 8.0".
Times are KST. This log is the raw material for [codelab.md](codelab.md).

## Host

| item | value |
|---|---|
| OS | Windows 11 Home (10.0.26300), x86_64 |
| RAM / free disk | 64 GB / 700+ GB |
| Virtualization | enabled in firmware; Hyper-V hypervisor present |
| WSL | not installed |
| QNX Software Center | 2.0.4 (`qnxsoftwarecenter_clt` version 2.0.4:v202501021438) |

## Choosing the target path (read the docs first)

The SDP 8.0 `mkqnximage` reference lists the supported host / VM combinations:

| VM platform | host | guest |
|---|---|---|
| VMware | Windows | x86_64 |
| VirtualBox | Windows | x86_64 |
| QEMU | Ubuntu | x86_64, AArch64 |

The QNX Everywhere "Quick Start Target Image for QEMU" also requires Ubuntu
22.04 or 24.04. Neither page mentions WSL. So on a Windows host the
documented route is a **Windows SDP + `mkqnximage --type=vbox` (or `vmware`)**;
the QEMU route means a Linux host. We follow the Windows route.

## Timeline

### 2026-12-14

- **23:24** myQNX account, QNX Everywhere (non-commercial) license, Software
  Center installed and signed in (done by hand).
- **23:30** Tried a headless install with the command-line tool:
  `qnxsoftwarecenter_clt -installBaseline com.qnx.qnx800 -destination %USERPROFILE%\qnx800`
  - **Blocker 1:** `License key is not activated`. `-listLicenseKeys` showed
    no keys on this machine even though the key was registered on the myQNX
    account. The GUI's *Preferences > License Keys and Activation* page listed
    the key as *Enabled*, but nothing was written to `~/.qnx/license/licenses`
    until **Apply and Close** was pressed. After that the CLI reported the key as
    `Activated`.
  - **Blocker 2:** with the key active, the CLI failed dependency resolution:
    `requires 'package; com.qnx.qnx800.target' but it could not be found`.
    `-mirrorBaseline com.qnx.qnx800` did not help (the mirrored metadata held
    only 19 units). We stopped fighting the CLI after ~10 minutes.
- **23:38** Installed through the GUI instead: *Add Installation* >
  *QNX Software Development Platform 8.0* > folder `%USERPROFILE%\qnx800`,
  update policy *Conservative*, debug symbols off, target architecture
  x86_64. Dependency resolution: *Success*. Download started.

**Lesson for the codelab:** on Windows, do the first SDP install from the GUI.
Press *Apply and Close* on the license page before anything else.

- **23:48** GUI install finished: *Success! Packages installed 234*. Folder
  `%USERPROFILE%\qnx800` (~2.2 GB), containing `qnxsdp-env.bat`, `host\`, `target\`.
- VirtualBox 7.2.22 installed with `winget install --id Oracle.VirtualBox -e`.

- **23:49** First build. In a `cmd` window:
  ```
  call %USERPROFILE%\qnx800\qnxsdp-env.bat
  qcc -V            -> gcc 12.2.0, default target gcc_ntox86_64
  make              -> sensord, fusiond, alertd, hogd, hello  (no warnings)
  ```
- **23:50** Built a VirtualBox image with `mkqnximage` (it runs under the SDP's
  own `bash.exe` and finds `VBoxManage.exe` in the default install path):
  ```
  mkdir %USERPROFILE%\qnx-vm\curbguard && cd %USERPROFILE%\qnx-vm\curbguard
  ssh-keygen -t ed25519 -N "" -f %USERPROFILE%\.ssh\qnx_vm_ed25519
  mkqnximage --type=vbox --hostname=curbguard --cpu=4 --ram=2G ^
             --ssh-ident=C:/Users/<you>/.ssh/qnx_vm_ed25519.pub --noprompt
  mkqnximage --run=-h        (headless)
  mkqnximage --getip         -> 192.168.56.101 (VirtualBox host-only network)
  ```
  Gotcha: create the key from Git Bash or `cmd`. In PowerShell, `-N '""'` sets
  the passphrase to two quote characters.
- **23:52** **Hello world on QNX OS 8.0** (see [hello-output.txt](hello-output.txt)):
  ```
  QNX curbguard 8.0.0 2026/10/30-09:10:05EDT x86pc x86_64
  Hello from QNX 8.0.0 2026/10/30-09:10:05EDT (x86pc)
  ```
  About 30 minutes from "Software Center signed in" to this point, most of it
  download time and the two CLI blockers.

### Blocker 3: the VM's timer is noisy, not QNX

The first pipeline run showed 3.8 ms median latency with **no load at all**.
`tools/timerdiag.c` separated the causes:

| check | result |
|---|---|
| `ClockCycles()` vs `CLOCK_MONOTONIC` over 2 s | ratio 1.0000, so calibration is fine |
| gaps between 1 ms `SIGEV_PULSE` timer expiries | p50 6.3 ms, p99 22 ms, max 41 ms |
| same at `SCHED_FIFO 40` | unchanged |

`VBox.log` explained it: `HM: HMR3Init: Attempting fall back to NEM: VT-x is
not available`. Windows already runs its own hypervisor (Virtualization-Based
Security / memory integrity), so VirtualBox runs on the Windows Hypervisor
Platform ("NEM"), which delivers guest timer interrupts in bursts.

**Fix in the design, not the host:** sensord now has a high-priority
(SCHED_FIFO 200) *ingest* thread that stamps each detection when it arrives,
like an interrupt handler stamping a sensor frame. A separate *worker* thread
at the priority under test does the work. Latency is measured from arrival to
alert. Timer lateness is still recorded per event (`ingest_late_us`) and
reported next to the results, not hidden. Smoke test after the change:
idle p50 49 us, p99 1.0 ms, 0 deadline misses.

### Blocker 4: the VM froze under load (2026-12-15, ~00:10-00:40)

The first full four-condition run never finished: ssh stopped answering,
and the VM sat at 100% CPU for 15+ minutes. Two things were going on:

* With **4 vCPUs** and a busy host (SAM 3 on the GPU, two Blender
  instances), the guest hung even in an *idle* condition. We dropped the VM to
  **2 vCPUs** (`VBoxManage modifyvm curbguard --cpus 2`) and pinned
  everything under test to CPU 1 (`on -C 1`), leaving CPU 0 for the system.
* With the CPU hog running, the **guest clock itself stalled**: arrival
  stamps came out up to 117 s late. Pinning the ingest thread to the idle
  CPU 0 did not help, because the whole guest stops getting timer interrupts.

### Blocker 5: a spinning vCPU gets no interrupts

On the Windows Hypervisor Platform, a vCPU that never leaves guest code
(our hog: a tight loop) is not interrupted, so timers and IPIs wait until it
exits for some other reason. The fix was in the hog, not in CurbGuard:
`hogd -x 50` writes to I/O port 0x80 every 50 us. I/O port accesses always
trap to the hypervisor, which then delivers pending interrupts. The hog still
burns 100% of its core.

15-second check after the fix (`smoke.csv`, 1,406 detections):

| condition | p50 | p99 | max | > 10 ms |
|---|---|---|---|---|
| idle, RR 10 | 0.30 ms | 5.0 ms | 5.1 ms | 0 |
| idle, FIFO 40 | 0.26 ms | 0.78 ms | 0.94 ms | 0 |
| hog on CPU 1, FIFO 40 | 0.17 ms | 3.0 ms | 3.9 ms | 0 |
| hog on CPU 1, RR 10 | 1.1 s | 4.3 s | 4.5 s | 1,406 |

The arrival stamps were on time again: p50 0.7 ms late, max 1.5 ms.

**Lesson for the codelab:** before measuring real-time behaviour in a VM,
check the guest clock under load as well as idle.

Also: Python on Windows writes CRLF line endings by default, and the QNX
shell then fails with `syntax error: '{' unmatched`. `.gitattributes` now
forces LF for `*.sh`, `*.c`, `*.h` and the Makefile.
