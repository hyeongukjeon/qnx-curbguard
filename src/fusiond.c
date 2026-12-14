/*
 * fusiond - CurbGuard hazard judge.
 *
 * Receives pedestrian detections from sensord over QNX message passing,
 * keeps a small per-track history, and decides whether the pedestrian is
 * a hazard:  inside the approach zone AND (already in the lane OR the time
 * to reach the lane edge, TTC, is below the threshold).  Hazards are
 * forwarded to alertd with MsgSend() before sensord is replied to, so
 * sensord's round trip covers detection -> judgement -> alert issued.
 *
 * The receive thread has no fixed priority: QNX priority inheritance runs it
 * at the priority of whichever client sent the message.
 * SPDX-License-Identifier: MIT
 */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/dispatch.h>
#include <sys/neutrino.h>
#include "curbguard.h"

#define MAX_TRACKS 256

/* Geometry (metres). Road axis is x, the curb is y = 0, the lane is y < 0. */
static float zone_half_len = 20.0f;   /* approach zone: |x| <= this         */
static float zone_sidewalk = 4.0f;    /* approach zone: y <= this           */
static float lane_width    = 3.5f;    /* lane: -lane_width <= y < 0         */
static int   ttc_thresh_ms = 2000;
static float max_speed     = 4.0f;    /* m/s; faster "movement" is ignored  */

typedef struct {
    int32_t  id;
    int      valid;
    uint32_t t_ms;
    float    x, y;
} track_t;

static track_t tracks[MAX_TRACKS];

typedef union {
    uint16_t         type;
    struct _pulse    pulse;
    cg_detection_t   det;
    cg_shutdown_t    stop;
} recv_buf_t;

static track_t *track_slot(int32_t id)
{
    unsigned h = (unsigned)id % MAX_TRACKS;
    for (unsigned i = 0; i < MAX_TRACKS; i++) {
        track_t *t = &tracks[(h + i) % MAX_TRACKS];
        if (!t->valid || t->id == id) return t;
    }
    return &tracks[h];          /* table full: overwrite */
}

/* Returns 1 for a hazard and sets *ttc_ms. */
static int judge(const cg_detection_t *d, int32_t *ttc_ms)
{
    track_t *t = track_slot(d->track_id);
    int hazard = 0;
    *ttc_ms = -1;

    int in_zone = d->x >= -zone_half_len && d->x <= zone_half_len &&
                  d->y <= zone_sidewalk && d->y >= -lane_width;

    if (in_zone) {
        if (d->y < 0.0f) {                       /* already in the lane */
            *ttc_ms = 0;
            hazard = 1;
        } else if (t->valid && t->id == d->track_id && d->t_ms > t->t_ms) {
            float dt = (float)(d->t_ms - t->t_ms) / 1000.0f;
            float vy = (d->y - t->y) / dt;       /* < 0 means toward road */
            float vx = (d->x - t->x) / dt;
            /* A jump faster than anyone walks or runs is a tracking glitch
             * (e.g. a mask boundary change), not a pedestrian: no TTC from it. */
            int plausible = vx * vx + vy * vy <= max_speed * max_speed;
            if (plausible && vy < -0.1f) {
                int32_t ttc = (int32_t)(d->y / -vy * 1000.0f);
                *ttc_ms = ttc;
                hazard = ttc < ttc_thresh_ms;
            }
        }
    }

    t->id = d->track_id;
    t->valid = 1;
    t->t_ms = d->t_ms;
    t->x = d->x;
    t->y = d->y;
    return hazard;
}

static void usage(const char *p)
{
    fprintf(stderr, "usage: %s [-t ttc_ms] [-z zone_half_len_m]\n", p);
}

int main(int argc, char **argv)
{
    int opt;
    while ((opt = getopt(argc, argv, "t:z:h")) != -1) {
        switch (opt) {
        case 't': ttc_thresh_ms = atoi(optarg); break;
        case 'z': zone_half_len = (float)atof(optarg); break;
        default:  usage(argv[0]); return opt == 'h' ? 0 : 1;
        }
    }

    /* name_attach() creates our channel (ChannelCreate under the hood) and
     * registers it in the path namespace as /dev/name/local/curbguard_fusion. */
    setvbuf(stdout, NULL, _IOLBF, 0);      /* line-buffered: logs stream even into a pipe */
    name_attach_t *att = name_attach(NULL, CG_FUSION_NAME, 0);
    if (att == NULL) { perror("fusiond: name_attach"); return 1; }

    int alert_coid = -1;
    unsigned long n_det = 0, n_haz = 0;
    printf("fusiond: ready (chid %d, ttc threshold %d ms)\n", att->chid, ttc_thresh_ms);
    fflush(stdout);

    for (;;) {
        recv_buf_t msg;
        int rcvid = MsgReceive(att->chid, &msg, sizeof msg, NULL);
        if (rcvid == -1) { perror("fusiond: MsgReceive"); break; }

        if (rcvid == 0) {                        /* pulse */
            if (msg.pulse.code == _PULSE_CODE_DISCONNECT)
                ConnectDetach(msg.pulse.scoid);
            continue;
        }
        if (msg.type == _IO_CONNECT) {           /* from name_open() */
            MsgReply(rcvid, EOK, NULL, 0);
            continue;
        }
        if (msg.type > _IO_BASE && msg.type <= _IO_MAX) {
            MsgError(rcvid, ENOSYS);
            continue;
        }

        if (msg.type == CG_MSG_SHUTDOWN) {
            if (alert_coid != -1) {
                cg_shutdown_t s = { CG_MSG_SHUTDOWN, 0 };
                MsgSend(alert_coid, &s, sizeof s, NULL, 0);
            }
            MsgReply(rcvid, EOK, NULL, 0);
            break;
        }
        if (msg.type != CG_MSG_DETECTION) {
            MsgError(rcvid, EINVAL);
            continue;
        }

        n_det++;
        cg_verdict_t v = { 0 };
        v.hazard = (uint8_t)judge(&msg.det, &v.ttc_ms);

        if (v.hazard) {
            n_haz++;
            if (alert_coid == -1)
                alert_coid = name_open(CG_ALERT_NAME, 0);
            if (alert_coid != -1) {
                cg_alert_t a = { CG_MSG_ALERT, 0, msg.det.seq, msg.det.track_id,
                                 v.ttc_ms, msg.det.x, msg.det.y };
                if (MsgSend(alert_coid, &a, sizeof a, NULL, 0) == -1) {
                    name_close(alert_coid);
                    alert_coid = -1;
                }
            }
        }
        MsgReply(rcvid, EOK, &v, sizeof v);
    }

    printf("fusiond: %lu detections, %lu hazards\n", n_det, n_haz);
    if (alert_coid != -1) name_close(alert_coid);
    name_detach(att, 0);
    return 0;
}
