/*
 * CurbGuard - shared message definitions for the roadside-unit pipeline.
 *
 *   sensord --MsgSend--> fusiond --MsgSend (hazard only)--> alertd
 *
 * All three processes run on QNX OS 8.0. Messages travel over QNX native
 * message passing (channels found with name_attach()/name_open()).
 * SPDX-License-Identifier: MIT
 */
#ifndef CURBGUARD_H
#define CURBGUARD_H

#include <stdint.h>
#include <sys/iomsg.h>

#define CG_FUSION_NAME "curbguard_fusion"
#define CG_ALERT_NAME  "curbguard_alert"

/* Message types must sit above the resource-manager I/O range so that the
 * _IO_CONNECT sent by name_open() is never mistaken for ours. */
enum {
    CG_MSG_DETECTION = _IO_MAX + 1,
    CG_MSG_ALERT,
    CG_MSG_SHUTDOWN
};

/* One pedestrian detection, as replayed by sensord. */
typedef struct {
    uint16_t type;          /* CG_MSG_DETECTION */
    uint16_t pad;
    uint32_t seq;           /* event sequence number */
    uint32_t t_ms;          /* scenario time of the detection */
    int32_t  track_id;
    float    x, y;          /* metres; road axis x, curb at y = 0, lane y < 0 */
    float    speed;         /* m/s as reported by the sensor */
} cg_detection_t;

/* fusiond -> sensord reply. */
typedef struct {
    uint8_t  hazard;        /* 1 if an alert was raised */
    uint8_t  pad[3];
    int32_t  ttc_ms;        /* time to collision estimate, -1 if none */
} cg_verdict_t;

/* fusiond -> alertd. */
typedef struct {
    uint16_t type;          /* CG_MSG_ALERT */
    uint16_t pad;
    uint32_t seq;
    int32_t  track_id;
    int32_t  ttc_ms;
    float    x, y;
} cg_alert_t;

typedef struct {
    uint16_t type;          /* CG_MSG_SHUTDOWN */
    uint16_t pad;
} cg_shutdown_t;

#endif /* CURBGUARD_H */
