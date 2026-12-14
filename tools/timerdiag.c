/*
 * timerdiag - check timer and clock behaviour on the target before trusting
 * latency numbers.  Prints:
 *   1. the kernel clock period (ClockPeriod),
 *   2. ClockCycles() rate vs CLOCK_MONOTONIC over 2 s (calibration check),
 *   3. intervals between 1 ms SIGEV_PULSE timer expiries (wake-up jitter).
 * Build: qcc -Vgcc_ntox86_64 -O2 -o timerdiag tools/timerdiag.c
 * SPDX-License-Identifier: MIT
 */
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <unistd.h>
#include <sys/neutrino.h>
#include <sys/syspage.h>

static uint64_t mono_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static int cmp(const void *a, const void *b)
{
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

int main(int argc, char **argv)
{
    int prio = argc > 1 ? atoi(argv[1]) : 0;
    if (prio > 0) {
        struct sched_param sp = { .sched_priority = prio };
        pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
    }

    struct _clockperiod cp;
    ClockPeriod(CLOCK_REALTIME, NULL, &cp, 0);
    uint64_t cps = SYSPAGE_ENTRY(qtime)->cycles_per_sec;
    printf("clock period: %lu ns, cycles_per_sec: %llu\n",
           (unsigned long)cp.nsec, (unsigned long long)cps);

    uint64_t c0 = ClockCycles(), m0 = mono_ns();
    sleep(2);
    uint64_t c1 = ClockCycles(), m1 = mono_ns();
    double by_cycles = (double)(c1 - c0) / (double)cps;
    double by_mono = (double)(m1 - m0) / 1e9;
    printf("2 s sleep: ClockCycles says %.6f s, CLOCK_MONOTONIC says %.6f s (ratio %.4f)\n",
           by_cycles, by_mono, by_cycles / by_mono);

    int chid = ChannelCreate(0);
    int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, prio > 0 ? prio : SIGEV_PULSE_PRIO_INHERIT, _PULSE_CODE_MINAVAIL, 0);
    timer_t t;
    timer_create(CLOCK_MONOTONIC, &ev, &t);
    struct itimerspec its = { { 0, 1000000 }, { 0, 1000000 } };
    timer_settime(t, 0, &its, NULL);

    enum { N = 2000 };
    static double gap_us[N];
    uint64_t prev = 0;
    for (int i = 0; i <= N; i++) {
        struct _pulse p;
        MsgReceive(chid, &p, sizeof p, NULL);
        uint64_t now = mono_ns();
        if (i > 0) gap_us[i - 1] = (double)(now - prev) / 1000.0;
        prev = now;
    }
    qsort(gap_us, N, sizeof gap_us[0], cmp);
    printf("1 ms timer, %d expiries (CLOCK_MONOTONIC): min %.0f us, p50 %.0f us, p99 %.0f us, max %.0f us\n",
           N, gap_us[0], gap_us[N / 2], gap_us[(int)(N * 0.99)], gap_us[N - 1]);
    return 0;
}
