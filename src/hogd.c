/*
 * hogd - CPU load generator for the CurbGuard experiment.
 *
 * Starts N busy-looping threads at a given priority (default 10, the normal
 * user priority on QNX) with round-robin scheduling.  By default it starts
 * two threads per CPU so every core is saturated.
 *
 * -x us: every `us` microseconds of spinning, touch x86 I/O port 0x80 (the
 * classic POST/delay port).  On a virtual machine an I/O port access always
 * traps to the hypervisor, which then delivers pending timer interrupts and
 * IPIs to this vCPU.  Some hypervisors (VirtualBox on the Windows Hypervisor
 * Platform, as on our test laptop) otherwise hold interrupts back from a vCPU
 * that never leaves guest code, which stops the guest's clock.  The thread
 * still uses 100% of its CPU; on real hardware -x is not needed.
 * SPDX-License-Identifier: MIT
 */
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/neutrino.h>
#include <sys/syspage.h>
#if defined(__X86_64__) || defined(__x86_64__)
#include <x86_64/inout.h>
#define HAVE_PORT80 1
#endif

static volatile unsigned long sink;
static uint64_t exit_cycles;          /* 0: never touch the port */

static void *spin(void *arg)
{
    (void)arg;
#ifdef HAVE_PORT80
    if (exit_cycles && ThreadCtl(_NTO_TCTL_IO, 0) == -1) {
        fprintf(stderr, "hogd: no I/O privilege (%s), running without -x\n", strerror(errno));
        exit_cycles = 0;
    }
    uint64_t next = ClockCycles() + exit_cycles;
#endif
    for (;;) {
        for (unsigned long i = 0; i < 2000ul; i++) sink += i;
#ifdef HAVE_PORT80
        if (exit_cycles) {
            uint64_t now = ClockCycles();
            if (now >= next) {
                out8(0x80, 0);
                next = now + exit_cycles;
            }
        }
#endif
    }
    return NULL;
}

int main(int argc, char **argv)
{
    int threads = 0, prio = 10, seconds = 0, exit_us = 0, opt;
    while ((opt = getopt(argc, argv, "t:p:s:x:h")) != -1) {
        switch (opt) {
        case 't': threads = atoi(optarg); break;
        case 'p': prio = atoi(optarg); break;
        case 's': seconds = atoi(optarg); break;
        case 'x': exit_us = atoi(optarg); break;
        default:
            fprintf(stderr, "usage: %s [-t threads] [-p prio] [-s seconds] [-x port80_every_us]\n", argv[0]);
            return opt == 'h' ? 0 : 1;
        }
    }
    int ncpu = _syspage_ptr->num_cpu;
    if (threads <= 0) threads = 2 * ncpu;
    exit_cycles = (uint64_t)exit_us * SYSPAGE_ENTRY(qtime)->cycles_per_sec / 1000000u;

    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);
    pthread_attr_setschedpolicy(&attr, SCHED_RR);
    struct sched_param sp = { .sched_priority = prio };
    pthread_attr_setschedparam(&attr, &sp);

    for (int i = 0; i < threads; i++) {
        pthread_t t;
        int rc = pthread_create(&t, &attr, spin, NULL);
        if (rc != EOK) { fprintf(stderr, "hogd: pthread_create: %s\n", strerror(rc)); return 1; }
    }
    printf("hogd: %d spinning threads at priority %d on %d CPU(s)%s%s\n",
           threads, prio, ncpu, exit_us ? ", port 0x80 tick" : "", seconds ? "" : " (until killed)");
    fflush(stdout);

    if (seconds > 0) sleep((unsigned)seconds);
    else for (;;) pause();
    return 0;
}
