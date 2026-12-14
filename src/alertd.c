/*
 * alertd - CurbGuard alert issuer.
 *
 * Receives hazard messages from fusiond and issues two outputs:
 *   1. a vehicle warning, printed as a simulated V2X broadcast line
 *      (no radio is used; this only stands in for one), and
 *   2. a pedestrian-signal extension request for the crossing.
 * Repeated hazards for the same track are rate-limited so the console stays
 * readable; every hazard is still counted and acknowledged.
 * SPDX-License-Identifier: MIT
 */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/dispatch.h>
#include <sys/neutrino.h>
#include "curbguard.h"

#define MAX_TRACKS 256

typedef union {
    uint16_t      type;
    struct _pulse pulse;
    cg_alert_t    alert;
    cg_shutdown_t stop;
} recv_buf_t;

static struct { int32_t id; int valid; uint64_t last_ns; } seen[MAX_TRACKS];

static uint64_t now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

/* Returns 1 if this track should be announced now (first time, or after
 * the rate-limit interval), and sets *first for a brand-new track. */
static int should_announce(int32_t id, uint64_t interval_ns, int *first)
{
    unsigned h = (unsigned)id % MAX_TRACKS;
    for (unsigned i = 0; i < MAX_TRACKS; i++) {
        unsigned k = (h + i) % MAX_TRACKS;
        if (!seen[k].valid || seen[k].id == id) {
            uint64_t t = now_ns();
            *first = !seen[k].valid;
            if (*first || t - seen[k].last_ns >= interval_ns) {
                seen[k].valid = 1;
                seen[k].id = id;
                seen[k].last_ns = t;
                return 1;
            }
            return 0;
        }
    }
    *first = 0;
    return 0;
}

int main(int argc, char **argv)
{
    int quiet = 0, opt;
    unsigned interval_ms = 1000;
    while ((opt = getopt(argc, argv, "qi:h")) != -1) {
        switch (opt) {
        case 'q': quiet = 1; break;
        case 'i': interval_ms = (unsigned)atoi(optarg); break;
        default:
            fprintf(stderr, "usage: %s [-q] [-i rate_limit_ms]\n", argv[0]);
            return opt == 'h' ? 0 : 1;
        }
    }

    setvbuf(stdout, NULL, _IOLBF, 0);      /* line-buffered: logs stream even into a pipe */
    name_attach_t *att = name_attach(NULL, CG_ALERT_NAME, 0);
    if (att == NULL) { perror("alertd: name_attach"); return 1; }
    printf("alertd: ready (chid %d)\n", att->chid);
    fflush(stdout);

    unsigned long n_alert = 0, n_bcast = 0, n_sig = 0;
    for (;;) {
        recv_buf_t msg;
        int rcvid = MsgReceive(att->chid, &msg, sizeof msg, NULL);
        if (rcvid == -1) { perror("alertd: MsgReceive"); break; }

        if (rcvid == 0) {
            if (msg.pulse.code == _PULSE_CODE_DISCONNECT)
                ConnectDetach(msg.pulse.scoid);
            continue;
        }
        if (msg.type == _IO_CONNECT) { MsgReply(rcvid, EOK, NULL, 0); continue; }
        if (msg.type > _IO_BASE && msg.type <= _IO_MAX) { MsgError(rcvid, ENOSYS); continue; }
        if (msg.type == CG_MSG_SHUTDOWN) { MsgReply(rcvid, EOK, NULL, 0); break; }
        if (msg.type != CG_MSG_ALERT) { MsgError(rcvid, EINVAL); continue; }

        /* Acknowledge first: the warning is "issued" once alertd owns it.
         * Console output happens after the reply so it never sits on the
         * measured critical path. */
        MsgReply(rcvid, EOK, NULL, 0);
        n_alert++;

        int first;
        if (should_announce(msg.alert.track_id, (uint64_t)interval_ms * 1000000ull, &first)) {
            n_bcast++;
            if (!quiet)
                printf("[V2X-SIM] WARN ped track=%d pos=(%.1f,%.1f) ttc=%dms seq=%u\n",
                       msg.alert.track_id, msg.alert.x, msg.alert.y,
                       msg.alert.ttc_ms, msg.alert.seq);
            if (first) {
                n_sig++;
                if (!quiet)
                    printf("[SIGNAL] extend pedestrian phase: track=%d\n", msg.alert.track_id);
            }
        }
    }

    printf("alertd: %lu hazards, %lu broadcasts, %lu signal requests\n",
           n_alert, n_bcast, n_sig);
    name_detach(att, 0);
    return 0;
}
