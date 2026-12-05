// Always-on lightweight performance lines for jhc.log (see vitaperf.c).
#ifndef VITA_PERF_H
#define VITA_PERF_H

#include <stdint.h>

// Once a frame from vita_gl_swap: process time (us) right before and right after vglSwapBuffers.
void vita_perf_frame(uint64_t swap_start, uint64_t swap_end);
// A new scene starts (a level, "Menu"), even under the same name as the last. Copied; the next frame is its entry.
void vita_perf_set_scene(const char *name);
// The current scene's [LEVELPERF] line, from _haltproc.
void vita_perf_term(void);

#endif // VITA_PERF_H
