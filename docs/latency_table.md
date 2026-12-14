| condition | events | p50 (us) | p99 (us) | max (us) | misses > deadline | hazard p99 (us) | VM timer lateness p99 (us) |
|---|---:|---:|---:|---:|---:|---:|---:|
| idle, default priority | 7108 | 276 | 897 | 1728 | 0 | 939 | 10316 |
| idle, SCHED_FIFO 40 | 7108 | 297 | 873 | 1260 | 0 | 876 | 9622 |
| CPU hog on the same core, SCHED_FIFO 40 | 7108 | 175 | 665 | 1207 | 0 | 689 | 1327 |
| CPU hog on the same core, default priority | 7108 | 16818901 | undelivered | undelivered | 7108 (1595 undelivered) | 28087222 | 1405 |
