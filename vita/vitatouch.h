#ifndef VITATOUCH_H
#define VITATOUCH_H

// Two-finger pinch on the front touchscreen: +1 (spread, zoom in), -1 (pinch,
// zoom out) per step, 0 otherwise. Call once per frame. Headless builds return 0.
int vita_touch_pinch_step(void);

#endif
