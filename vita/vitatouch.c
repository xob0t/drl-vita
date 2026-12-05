// Front touchscreen pinch detection for quick tile zoom (drlgfxio.pas StepTileZoom).
#include "vitatouch.h"

#ifdef VITA_HEADLESS

int vita_touch_pinch_step(void) { return 0; }

#else

#include <math.h>
#include <psp2/touch.h>

// Front panel reports are 1920x1088; one zoom step per 150 units of finger travel.
#define PINCH_STEP 150.0f
// SceCommonDialog (trophy setup, IME) stops touch sampling when it closes; restart
// it every couple of seconds instead of tracking every dialog.
#define RESAMPLE_INTERVAL 120u

static int s_active = 0;
static float s_anchor = 0.0f;
static unsigned int s_calls = 0;

int vita_touch_pinch_step(void) {
    if ((s_calls++ % RESAMPLE_INTERVAL) == 0u)
        sceTouchSetSamplingState(SCE_TOUCH_PORT_FRONT, SCE_TOUCH_SAMPLING_STATE_START);

    SceTouchData touch;
    if (sceTouchPeek(SCE_TOUCH_PORT_FRONT, &touch, 1) < 1 || touch.reportNum != 2) {
        s_active = 0;
        return 0;
    }

    float dx = (float)touch.report[0].x - (float)touch.report[1].x;
    float dy = (float)touch.report[0].y - (float)touch.report[1].y;
    float d = sqrtf(dx * dx + dy * dy);
    if (!s_active) {
        s_active = 1;
        s_anchor = d;
        return 0;
    }
    if (d - s_anchor >= PINCH_STEP) {
        s_anchor = d;
        return 1;
    }
    if (s_anchor - d >= PINCH_STEP) {
        s_anchor = d;
        return -1;
    }
    return 0;
}

#endif
