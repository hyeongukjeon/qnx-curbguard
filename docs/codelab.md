# Codelab: your first real-time pipeline on QNX OS 8.0 from a Windows PC

**What you build:** three QNX processes that talk over native message passing.
A periodic timer drives them. You then measure whether they meet a 10 ms
deadline while another program hogs every CPU.

**Time:** about 1.5 hours, most of it the SDP download.
**You need:** a Windows 10/11 x86_64 PC with ~10 GB free disk and 8 GB+ RAM,
plus a free myQNX account.

Everything below was done for real on a Windows 11 laptop. The raw notes,
including the dead ends, are in [setup-log.md](setup-log.md).

---

## 1. Get a license and QNX Software Center (15 min)

1. Create a myQNX account and request the free, non-commercial **QNX
   Everywhere** license for QNX SDP 8.0 (https://www.qnx.com/products/everywhere/).
2. Install **QNX Software Center** and sign in.
3. Open *Preferences > License Keys and Activation*. Your key should appear.
   **Press "Apply and Close"** even if the key already shows as *Enabled*.

> **Pitfall:** until you press *Apply and Close*, the key is not written to
> `%USERPROFILE%\.qnx\license\licenses`. Installs then fail with
> `License key is not activated`, and the command-line tool
> (`qnxsoftwarecenter_clt -listLicenseKeys`) shows no keys at all.

## 2. Install QNX SDP 8.0 (30-60 min, mostly download)

Use the GUI. The command-line installer could not resolve
`com.qnx.qnx800.target` for us, even with an activated key.

1. *Add Installation* > **QNX Software Development Platform 8.0**.
2. Installation folder: `C:\Users\<you>\qnx800`.
3. Update policy *Conservative*. Turn off *Install debug symbols* to save
   space. Target architectures: keep **x86_64** (add aarch64le only if you
   also have an ARM board).
4. *Next*, accept the license, *Finish*. Expect "Success! Packages installed
   234" at the end.

Check the toolchain in a **cmd** window:

```bat
call %USERPROFILE%\qnx800\qnxsdp-env.bat
qcc -V
```

You should see `12.2.0,gcc_ntox86_64 (default)` in the list.

## 3. Pick a target the docs support

The SDP 8.0 `mkqnximage` reference supports VMware and VirtualBox on Windows
hosts and QEMU on Ubuntu hosts. On Windows, use VirtualBox (free):

```bat
winget install --id Oracle.VirtualBox -e
```

## 4. Build and boot a QNX OS 8.0 virtual machine (5 min)

`mkqnximage` ships with the SDP. It runs under the SDP's own `bash.exe` and
finds VirtualBox on its own.

First make an ssh key for the VM. Use Git Bash or cmd, not PowerShell (see
the pitfall below):

```sh
ssh-keygen -t ed25519 -N "" -f ~/.ssh/qnx_vm_ed25519
```

Then, in the cmd window where you ran `qnxsdp-env.bat`:

```bat
mkdir %USERPROFILE%\qnx-vm\curbguard
cd %USERPROFILE%\qnx-vm\curbguard
mkqnximage --type=vbox --hostname=curbguard --cpu=2 --ram=2G ^
           --ssh-ident=C:/Users/<you>/.ssh/qnx_vm_ed25519.pub --noprompt
mkqnximage --run
mkqnximage --getip
```

`--getip` prints the VM's address on VirtualBox's host-only network, for
example `192.168.56.101`. `--run=-h` starts it without a window.

> **Pitfall:** in PowerShell, `ssh-keygen -N '""'` sets the passphrase to two
> literal quote characters. Make the key from Git Bash or cmd.

## 5. Hello, QNX

```c
/* hello/hello.c */
#include <stdio.h>
#include <sys/utsname.h>
int main(void) {
    struct utsname u;
    uname(&u);
    printf("Hello from %s %s %s (%s)\n", u.sysname, u.release, u.version, u.machine);
    return 0;
}
```

```bat
qcc -Vgcc_ntox86_64 -O2 -o hello hello\hello.c
scp -i %USERPROFILE%\.ssh\qnx_vm_ed25519 hello root@192.168.56.101:/data/home/root/
ssh -i %USERPROFILE%\.ssh\qnx_vm_ed25519 root@192.168.56.101 "uname -a; /data/home/root/hello"
```

```
QNX curbguard 8.0.0 2026/10/30-09:10:05EDT x86pc x86_64
Hello from QNX 8.0.0 2026/10/30-09:10:05EDT (x86pc)
```

If you get `Permission denied` when running it, `chmod +x` it on the target.

## 6. Three processes, one message-passing pipeline

Clone this repo and run `make`. The pieces, from smallest to most interesting:

### 6a. A server: `name_attach` + `MsgReceive` + `MsgReply` (`src/alertd.c`)

```c
name_attach_t *att = name_attach(NULL, "curbguard_alert", 0);
for (;;) {
    int rcvid = MsgReceive(att->chid, &msg, sizeof msg, NULL);
    if (rcvid == 0) { /* a pulse */ continue; }
    if (msg.type == _IO_CONNECT) { MsgReply(rcvid, EOK, NULL, 0); continue; }
    /* ... handle our message ... */
    MsgReply(rcvid, EOK, NULL, 0);
}
```

`name_attach` creates a channel and publishes it as
`/dev/name/local/curbguard_alert`. The `_IO_CONNECT` branch matters because
`name_open()` on the client side sends one first. Keep your own message type
numbers above `_IO_MAX` so the two can never be confused.

### 6b. A client: `name_open` + `MsgSend` (`src/fusiond.c` -> alertd)

```c
int coid = name_open("curbguard_alert", 0);
MsgSend(coid, &alert, sizeof alert, NULL, 0);   /* blocks until alertd replies */
```

`MsgSend` is synchronous. The client is blocked until the server replies,
so the round trip is a natural latency measurement.

### 6c. A periodic timer that sends pulses (`src/sensord.c`)

```c
int chid = ChannelCreate(0);
int self = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
struct sigevent sev;
SIGEV_PULSE_INIT(&sev, self, 200, PULSE_CODE_TICK, 0);   /* pulse priority 200 */
timer_t tid;
timer_create(CLOCK_MONOTONIC, &sev, &tid);
struct itimerspec its = { {0, 1000000}, {0, 1000000} };   /* 1 ms */
timer_settime(tid, 0, &its, NULL);
for (;;) { struct _pulse p; MsgReceive(chid, &p, sizeof p, NULL); /* tick */ }
```

### 6d. Priorities, and why the servers don't need their own

The worker thread in `sensord` is created with an explicit policy and priority:

```c
pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);
pthread_attr_setschedpolicy(&attr, SCHED_FIFO);
struct sched_param sp = { .sched_priority = 40 };
pthread_attr_setschedparam(&attr, &sp);
```

`fusiond` and `alertd` never set a priority. When the worker sends to them,
QNX runs their receiving thread at the **sender's** priority (priority
inheritance through message passing). One knob sets the priority of the
whole chain.

### 6e. Measuring with `ClockCycles()`

```c
uint64_t cps = SYSPAGE_ENTRY(qtime)->cycles_per_sec;
uint64_t t0 = ClockCycles();
MsgSend(...);
double us = (double)(ClockCycles() - t0) * 1e6 / cps;
```

## 7. Run the experiment

```bat
scp -i %USERPROFILE%\.ssh\qnx_vm_ed25519 build/x86_64/* data/scenario.csv scripts/run_experiment.sh root@192.168.56.101:/data/home/root/curbguard/
ssh -i %USERPROFILE%\.ssh\qnx_vm_ed25519 root@192.168.56.101 sh /data/home/root/curbguard/run_experiment.sh
```

The script runs four 60-second passes: idle and loaded, each at normal
priority and at SCHED_FIFO 40. Two QNX tricks make the comparison fair.

* **Processor affinity.** The worker thread, fusiond, alertd and the hog are
  all pinned to CPU 1, so they really compete for one core:

  ```sh
  on -C 1 ./fusiond &           # spawn with a runmask
  ```
  ```c
  ThreadCtl(_NTO_TCTL_RUNMASK, (void *)(uintptr_t)(1u << cpu));   /* pin a thread */
  ```

  The ingest thread stays on CPU 0, so arrival stamps stay accurate.
* **Spawning at a priority.** The script re-runs itself with `on -p 30` so
  the hog can never starve the shell that starts and stops things.

While the hog runs, `sshd` (priority 10) may still be starved, so your ssh
session can freeze for a minute. That is the experiment working, not a hang.

Copy the results back and plot them:

```bat
mkdir results
scp -i %USERPROFILE%\.ssh\qnx_vm_ed25519 root@192.168.56.101:/data/home/root/curbguard/lat_*.csv results/
python tools/plot_latency.py results/
```

## 8. Check your clock before you trust your numbers

Run `tools/timerdiag.c` on the target before trusting any latency number.
On our Windows laptop, a 1 ms timer fired in bursts (p50 gap 6.3 ms, max
41 ms). The reason was in `VBox.log`: `fall back to NEM: VT-x is not
available`. Windows' own hypervisor (memory integrity / VBS) holds VT-x, so
VirtualBox runs on the Windows Hypervisor Platform, and guest timer
interrupts arrive late and in batches.

We kept the experiment honest by separating two kinds of delay:

* **arrival -> alert**: measured from a FIFO 200 ingest thread's stamp. This
  is what our code and QNX scheduling control.
* **timer lateness**: how late each tick arrived. This is the hypervisor's
  doing. It is recorded per event and reported next to the results.

On real hardware, or a host with VT-x free, the two collapse into one number.

Check the clock **under load** too. Our first loaded runs stamped arrivals up
to 117 s late. A vCPU that spins in pure user code gets no timer interrupts
from this hypervisor, so the whole guest clock stalls. The fix was in the
load generator: `hogd -x 50` touches I/O port 0x80 every 50 us, which traps
to the hypervisor and lets interrupts through. The hog still uses 100% of the
core.

```c
ThreadCtl(_NTO_TCTL_IO, 0);   /* I/O privilege for this thread */
out8(0x80, 0);                /* traps to the hypervisor        */
```

## Where to go next

* Put the binaries into the image instead of copying them (README,
  "Putting the binaries into the image").
* Try `procnto` adaptive partitioning to cap the hog's CPU budget.
* Replace the synthetic scenario with real detections (see `tools/`).
