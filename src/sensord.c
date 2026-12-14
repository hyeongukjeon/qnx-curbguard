/*
 * sensord - CurbGuard detection replayer and latency recorder.
 *
 * Replays a pedestrian-detection CSV (t_ms,track_id,x,y,speed) in real time
 * with two threads, the way a roadside unit splits sensor input from work:
 *
 *   ingest thread  (SCHED_FIFO, high priority, default 200)
 *       A periodic POSIX timer delivers a QNX pulse every tick
 *       (timer_create with SIGEV_PULSE on a private channel).  On each pulse
 *       every detection whose scenario time has come is "received" and
 *       stamped with ClockCycles() - like an interrupt handler stamping a
 *       sensor frame on arrival - then handed to the worker.
 *
 *   worker thread  (the priority under test)
 *       Sends each detection to fusiond with MsgSend().  The send blocks until
 *       fusiond has judged it and, for hazards, handed the warning to alertd.
 *       With -p N the worker runs SCHED_FIFO at priority N; otherwise it runs
 *       round-robin at priority 10, the normal user priority.  fusiond and
 *       alertd inherit the worker's priority through message passing.
 *
 * After the last detection has arrived the worker gets a grace period
 * (-g, default 10 s) to finish.  Detections still not processed then are
 * recorded as undelivered (lat_us = -1) and count as deadline misses.  A
 * starved worker therefore cannot stall the experiment.
 *
 * Recorded per event:
 *   lat_us          arrival stamp -> alert issued (MsgSend returned), -1 if undelivered
 *   ingest_late_us  arrival stamp - scheduled scenario time.  This is timer
 *                   wake-up lateness; on a virtual machine it is dominated by
 *                   the hypervisor's timer delivery, so it is reported but
 *                   kept out of lat_us.
 * SPDX-License-Identifier: MIT
 */
#include <errno.h>
#include <math.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/dispatch.h>
#include <sys/neutrino.h>
#include <sys/syspage.h>
#include "curbguard.h"

#define PULSE_CODE_TICK (_PULSE_CODE_MINAVAIL + 1)
#define DEFAULT_USER_PRIO 10

typedef struct {
    uint32_t t_ms;
    int32_t  track_id;
    float    x, y, speed;
} event_t;

typedef struct {
    uint32_t seq, t_ms;
    int32_t  track_id;
    uint8_t  hazard;
    double   lat_us;
    double   ingest_late_us;
} record_t;

/* Shared between the ingest and worker threads. */
static struct {
    pthread_mutex_t mtx;
    pthread_cond_t  cv;
    size_t          released;     /* events stamped by ingest so far */
} q = { PTHREAD_MUTEX_INITIALIZER, PTHREAD_COND_INITIALIZER, 0 };

static volatile size_t processed; /* events the worker has finished   */
static volatile int    stop_worker;

static event_t  *ev;
static size_t    n_ev, total;
static uint64_t *stamp;           /* arrival ClockCycles per event */
static record_t *rec;
static uint64_t  cps, base;
static uint32_t  loop_ms;
static int       fus = -1;

static uint64_t sched_ms_of(size_t i)
{
    return (uint64_t)(i / n_ev) * loop_ms + ev[i % n_ev].t_ms;
}

static event_t *load_csv(const char *path, size_t *n_out, uint32_t *last_ms)
{
    FILE *f = fopen(path, "r");
    if (!f) { perror(path); return NULL; }
    size_t cap = 4096, n = 0;
    event_t *e_all = malloc(cap * sizeof *e_all);
    char line[256];
    *last_ms = 0;
    while (e_all && fgets(line, sizeof line, f)) {
        event_t e;
        if (sscanf(line, "%u,%d,%f,%f,%f", &e.t_ms, &e.track_id, &e.x, &e.y, &e.speed) != 5)
            continue;                           /* header or blank line */
        if (n == cap) {
            cap *= 2;
            event_t *grown = realloc(e_all, cap * sizeof *e_all);
            if (!grown) { free(e_all); e_all = NULL; break; }
            e_all = grown;
        }
        e_all[n++] = e;
        if (e.t_ms > *last_ms) *last_ms = e.t_ms;
    }
    fclose(f);
    *n_out = n;
    return e_all;
}

static int ingest_cpu = -1, worker_cpu = -1;

/* Pin the calling thread to one CPU with a QNX runmask (cpu < 0: leave as is). */
static void pin_self(int cpu, const char *who)
{
    if (cpu < 0) return;
    if (ThreadCtl(_NTO_TCTL_RUNMASK, (void *)(uintptr_t)(1u << cpu)) == -1)
        fprintf(stderr, "sensord: pin %s to CPU %d: %s\n", who, cpu, strerror(errno));
}

static void *worker(void *arg)
{
    (void)arg;
    pin_self(worker_cpu, "worker");
    for (size_t i = 0; i < total && !stop_worker; i++) {
        pthread_mutex_lock(&q.mtx);
        while (q.released <= i)
            pthread_cond_wait(&q.cv, &q.mtx);
        pthread_mutex_unlock(&q.mtx);

        const event_t *e = &ev[i % n_ev];
        cg_detection_t d = { CG_MSG_DETECTION, 0, (uint32_t)i, e->t_ms,
                             e->track_id, e->x, e->y, e->speed };
        cg_verdict_t v = { 0 };
        if (MsgSend(fus, &d, sizeof d, &v, sizeof v) == -1) {
            perror("sensord: MsgSend");
            exit(1);
        }
        uint64_t done = ClockCycles();
        if (stop_worker) break;            /* grace period over: main owns rec[] now */
        uint64_t sched_cyc = base + sched_ms_of(i) * cps / 1000u;

        record_t *r = &rec[i];
        r->seq = (uint32_t)i;
        r->t_ms = e->t_ms;
        r->track_id = e->track_id;
        r->hazard = v.hazard;
        r->lat_us = (double)(done - stamp[i]) * 1e6 / (double)cps;
        r->ingest_late_us = stamp[i] > sched_cyc
            ? (double)(stamp[i] - sched_cyc) * 1e6 / (double)cps : 0.0;
        processed = i + 1;
    }
    return NULL;
}

static int cmp_double(const void *a, const void *b)
{
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

static void summarize(const char *label, const char *what, size_t n,
                      int field, int hazards_only, double deadline_us)
{
    double *v = malloc((n ? n : 1) * sizeof *v);
    size_t k = 0, miss = 0;
    for (size_t i = 0; i < n; i++) {
        if (hazards_only && !rec[i].hazard) continue;
        double x = field ? rec[i].ingest_late_us : rec[i].lat_us;
        if (!field && x < 0.0) x = INFINITY;   /* undelivered */
        v[k++] = x;
        if (x > deadline_us) miss++;
    }
    if (k == 0) { printf("%s %-11s n=0\n", label, what); free(v); return; }
    qsort(v, k, sizeof *v, cmp_double);
    printf("%s %-11s n=%zu p50=%.1fus p99=%.1fus max=%.1fus", label, what, k,
           v[k / 2], v[(size_t)((double)(k - 1) * 0.99)], v[k - 1]);
    if (!field) printf(" deadline=%.0fus misses=%zu", deadline_us, miss);
    printf("\n");
    free(v);
}

static int set_self_fifo(int prio)
{
    struct sched_param sp = { .sched_priority = prio };
    return pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
}

static void usage(const char *p)
{
    fprintf(stderr,
        "usage: %s -f scenario.csv [-o latency.csv] [-l label] [-p prio]\n"
        "          [-P ingest_prio] [-d deadline_us] [-n loops] [-k tick_us] [-g grace_s] [-s]\n"
        "  -g s     grace period after the last detection (default 10 s)\n"
        "  -c cpu   pin the ingest thread to this CPU (QNX runmask)\n"
        "  -w cpu   pin the worker thread to this CPU\n"
        "  -p prio  worker runs SCHED_FIFO at this priority\n"
        "           (omit: round-robin at priority %d, the normal user priority)\n"
        "  -P prio  ingest thread priority, SCHED_FIFO (default 200)\n"
        "  -s       shut fusiond and alertd down when finished\n", p, DEFAULT_USER_PRIO);
}

int main(int argc, char **argv)
{
    const char *in = NULL, *out = NULL, *label = "run";
    int prio = 0, ingest_prio = 200, loops = 1, shutdown_after = 0, opt;
    long tick_us = 1000;
    double deadline_us = 10000.0, grace_s = 10.0;

    while ((opt = getopt(argc, argv, "f:o:l:p:P:d:n:k:g:c:w:sh")) != -1) {
        switch (opt) {
        case 'f': in = optarg; break;
        case 'o': out = optarg; break;
        case 'l': label = optarg; break;
        case 'p': prio = atoi(optarg); break;
        case 'P': ingest_prio = atoi(optarg); break;
        case 'd': deadline_us = atof(optarg); break;
        case 'n': loops = atoi(optarg); break;
        case 'k': tick_us = atol(optarg); break;
        case 'g': grace_s = atof(optarg); break;
        case 'c': ingest_cpu = atoi(optarg); break;
        case 'w': worker_cpu = atoi(optarg); break;
        case 's': shutdown_after = 1; break;
        default:  usage(argv[0]); return opt == 'h' ? 0 : 1;
        }
    }
    if (!in || loops < 1 || tick_us < 100) { usage(argv[0]); return 1; }

    uint32_t last_ms;
    ev = load_csv(in, &n_ev, &last_ms);
    if (!ev || n_ev == 0) { fprintf(stderr, "sensord: no events in %s\n", in); return 1; }
    total = n_ev * (size_t)loops;
    loop_ms = last_ms + 100;
    stamp = calloc(total, sizeof *stamp);
    rec = calloc(total, sizeof *rec);
    if (!stamp || !rec) { fprintf(stderr, "sensord: out of memory\n"); return 1; }
    cps = SYSPAGE_ENTRY(qtime)->cycles_per_sec;

    for (int i = 0; i < 50 && fus == -1; i++) {
        fus = name_open(CG_FUSION_NAME, 0);
        if (fus == -1) usleep(100000);
    }
    if (fus == -1) { perror("sensord: name_open " CG_FUSION_NAME); return 1; }

    /* This (main) thread becomes the high-priority ingest thread. */
    pin_self(ingest_cpu, "ingest");
    int rc = set_self_fifo(ingest_prio);
    if (rc != EOK) { fprintf(stderr, "sensord: ingest prio %d: %s\n", ingest_prio, strerror(rc)); return 1; }

    /* Worker thread at the priority under test. */
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);
    struct sched_param wsp = { .sched_priority = prio > 0 ? prio : DEFAULT_USER_PRIO };
    pthread_attr_setschedpolicy(&attr, prio > 0 ? SCHED_FIFO : SCHED_RR);
    pthread_attr_setschedparam(&attr, &wsp);
    pthread_t wt;
    rc = pthread_create(&wt, &attr, worker, NULL);
    if (rc != EOK) { fprintf(stderr, "sensord: worker: %s\n", strerror(rc)); return 1; }

    /* Private channel + side-channel connection to receive our own timer pulses. */
    int chid = ChannelCreate(0);
    if (chid == -1) { perror("sensord: ChannelCreate"); return 1; }
    int self = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (self == -1) { perror("sensord: ConnectAttach"); return 1; }

    struct sigevent sev;
    SIGEV_PULSE_INIT(&sev, self, ingest_prio, PULSE_CODE_TICK, 0);
    timer_t tid;
    if (timer_create(CLOCK_MONOTONIC, &sev, &tid) == -1) { perror("sensord: timer_create"); return 1; }

    printf("sensord: %zu events x %d loops, tick %ld us, ingest FIFO %d, worker %s %d, deadline %.0f us\n",
           n_ev, loops, tick_us, ingest_prio, prio > 0 ? "FIFO" : "RR",
           prio > 0 ? prio : DEFAULT_USER_PRIO, deadline_us);
    fflush(stdout);

    struct itimerspec its = {
        .it_value    = { 0, tick_us * 1000 },
        .it_interval = { 0, tick_us * 1000 },
    };
    base = ClockCycles();
    if (timer_settime(tid, 0, &its, NULL) == -1) { perror("sensord: timer_settime"); return 1; }

    size_t released = 0;
    while (released < total) {
        struct _pulse p;
        if (MsgReceive(chid, &p, sizeof p, NULL) == -1) {
            if (errno == EINTR) continue;
            perror("sensord: MsgReceive"); break;
        }
        if (p.code != PULSE_CODE_TICK) continue;

        uint64_t now = ClockCycles();
        uint64_t elapsed_ms = (now - base) * 1000u / cps;
        size_t before = released;
        while (released < total && sched_ms_of(released) <= elapsed_ms)
            stamp[released++] = now;
        if (released != before) {
            pthread_mutex_lock(&q.mtx);
            q.released = released;
            pthread_cond_signal(&q.cv);
            pthread_mutex_unlock(&q.mtx);
        }
    }
    timer_delete(tid);

    /* Grace period for the worker, then everything unfinished is undelivered. */
    uint64_t grace_end = ClockCycles() + (uint64_t)(grace_s * (double)cps);
    while (processed < total && ClockCycles() < grace_end)
        usleep(20000);
    size_t n_done = processed;
    if (n_done < total) {
        stop_worker = 1;
        for (size_t i = n_done; i < total; i++) {
            const event_t *e = &ev[i % n_ev];
            rec[i] = (record_t){ (uint32_t)i, e->t_ms, e->track_id, 0, -1.0, 0.0 };
        }
        printf("sensord: %zu of %zu detections undelivered after %.0f s grace\n",
               total - n_done, total, grace_s);
    } else {
        pthread_join(wt, NULL);
    }

    summarize(label, "all", total, 0, 0, deadline_us);
    summarize(label, "hazards", total, 0, 1, deadline_us);
    summarize(label, "ingest_late", total, 1, 0, deadline_us);

    if (out) {
        FILE *f = fopen(out, "w");
        if (!f) { perror(out); }
        else {
            fprintf(f, "label,seq,t_ms,track_id,hazard,lat_us,ingest_late_us\n");
            for (size_t i = 0; i < total; i++)
                fprintf(f, "%s,%u,%u,%d,%u,%.2f,%.2f\n", label, rec[i].seq, rec[i].t_ms,
                        rec[i].track_id, rec[i].hazard, rec[i].lat_us, rec[i].ingest_late_us);
            fclose(f);
            printf("sensord: wrote %s\n", out);
        }
    }

    if (shutdown_after) {
        cg_shutdown_t s = { CG_MSG_SHUTDOWN, 0 };
        MsgSend(fus, &s, sizeof s, NULL, 0);
    }
    name_close(fus);
    ConnectDetach(self);
    ChannelDestroy(chid);
    return 0;
}
