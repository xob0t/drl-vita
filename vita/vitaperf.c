// Always-on performance lines for jhc.log, so a player's log shows where and how the game slowed down
// (modeled on katana-vita's perf_log.c):
//  - [BOOT] once, on the first presented game frame: time since launch, clocks, free memory.
//  - [LEVELPERF] once per scene (a DRL level, or "Menu"), when it's left and at a clean exit: time there, fps, work
//    (everything between two swaps: DRL, Lua, GL command submission) and swap (GPU wait + vsync) ms per frame, worst
//    frame, frames over 20/40/100 ms, the scene's entry frame (its loading), heap and free memory, CPU clock.
//  - [SLOWFRAME] each frame shown over SLOWFRAME_US after the previous one (not a scene's entry frame), with its work
//    and swap time. At most SLOWFRAME_MAX a scene.
//  - [SLOW] every SLOW_WINDOW_US while the game ran under SLOW_FPS.
// The per-frame cost is two sceKernelGetProcessTimeWide calls in vita_gl_swap and a few additions; no allocations and
// no I/O, lines are only formatted on these events (and written by vitalog.c's thread). A frame interval over GAP_US
// (the Vita suspended, a system dialog, a freeze) is logged as [PERF] and left out of the numbers, except a scene's
// entry frame, which is always its loading.
#include <malloc.h>
#include <stdint.h>
#include <string.h>
#include <psp2/kernel/clib.h>
#include <psp2/kernel/sysmem.h>
#include <psp2/power.h>
#include "vitalog.h"
#include "vitaperf.h"

#define SLOWFRAME_US 50000
#define SLOWFRAME_MAX 20
#define SLOW_WINDOW_US 10000000
#define SLOW_FPS 57.0f
#define GAP_US 5000000
#define SCENE_NAME_MAX 64

typedef struct {
    uint32_t frames, over20, over40, over100;
    uint64_t shown_us, work_us, swap_us, worst_us;
} span;

static void span_add(span *s, uint64_t interval, uint64_t work, uint64_t swap) {
    s->frames++;
    s->shown_us += interval;
    s->work_us += work;
    s->swap_us += swap;
    if (interval > s->worst_us) s->worst_us = interval;
    s->over20 += interval > 20000;
    s->over40 += interval > 40000;
    s->over100 += interval > 100000;
}

static float span_fps(const span *s) {
    return s->shown_us ? s->frames * 1000000.0f / s->shown_us : 0.0f;
}

static float per_frame_ms(uint64_t total_us, uint32_t frames) {
    return frames ? total_us / 1000.0f / frames : 0.0f;
}

static char scene[SCENE_NAME_MAX] = "Menu";
static char pending_scene[SCENE_NAME_MAX] = "Menu";
static int scene_changed;
static int started;
static span scene_span, window;
static uint64_t scene_entry_us, window_begin, last_swap;
static uint32_t scene_slowframes;

void vita_perf_set_scene(const char *name) {
    if (!name || !*name) name = "?";
    strncpy(pending_scene, name, SCENE_NAME_MAX - 1);
    pending_scene[SCENE_NAME_MAX - 1] = 0;
    scene_changed = 1;
}

static void free_memory(SceKernelFreeMemorySizeInfo *mem) {
    sceClibMemset(mem, 0, sizeof(*mem));
    mem->size = sizeof(*mem);
    sceKernelGetFreeMemorySize(mem);
}

static void boot_report(uint64_t now) {
    SceKernelFreeMemorySizeInfo mem;
    free_memory(&mem);
    struct mallinfo mi = mallinfo();
    vita_log_printf("[BOOT] first frame after %.2f s | cpu %d, bus %d, gpu %d, xbar %d MHz | free user/cdram/phycont "
        "%d/%d/%d KB | newlib heap %d KB used, %d KB free\n", now / 1000000.0f, scePowerGetArmClockFrequency(),
        scePowerGetBusClockFrequency(), scePowerGetGpuClockFrequency(), scePowerGetGpuXbarClockFrequency(),
        mem.size_user / 1024, mem.size_cdram / 1024, mem.size_phycont / 1024, mi.uordblks / 1024, mi.fordblks / 1024);
}

static void scene_report(void) {
    const span *s = &scene_span;
    if (!s->frames) {
        vita_log_printf("[LEVELPERF] %s: entry %.1f ms, no other frames\n", scene, scene_entry_us / 1000.0f);
        return;
    }
    SceKernelFreeMemorySizeInfo mem;
    free_memory(&mem);
    struct mallinfo mi = mallinfo();
    vita_log_printf("[LEVELPERF] %s: %.1f s, %.1f fps | work %.2f ms, swap %.2f ms | worst %.1f ms, over 20/40/100 ms: "
        "%u/%u/%u%s | entry %.1f ms | heap %d/%d KB, free user/cdram/phy %d/%d/%d KB | %d MHz\n",
        scene, s->shown_us / 1000000.0f, span_fps(s), per_frame_ms(s->work_us, s->frames),
        per_frame_ms(s->swap_us, s->frames), s->worst_us / 1000.0f, s->over20, s->over40, s->over100,
        scene_slowframes > SLOWFRAME_MAX ? " (some [SLOWFRAME] lines left out)" : "", scene_entry_us / 1000.0f,
        mi.uordblks / 1024, mi.arena / 1024, mem.size_user / 1024, mem.size_cdram / 1024, mem.size_phycont / 1024,
        scePowerGetArmClockFrequency());
}

static void scene_begin(uint64_t entry_us, uint64_t now) {
    strcpy(scene, pending_scene);
    scene_span = (span){0};
    scene_slowframes = 0;
    scene_entry_us = entry_us;
    window = (span){0};
    window_begin = now;
}

void vita_perf_frame(uint64_t swap_start, uint64_t swap_end) {
    if (!started) {
        started = 1;
        last_swap = swap_end;
        scene_changed = 0;
        boot_report(swap_end);
        scene_begin(swap_end - swap_start, swap_end);
        return;
    }
    uint64_t interval = swap_end - last_swap;
    uint64_t work = swap_start > last_swap ? swap_start - last_swap : 0;
    uint64_t swap = swap_end - swap_start;
    last_swap = swap_end;

    // A scene change first, however long its frame took: that frame is the new scene's loading
    if (scene_changed) {
        scene_changed = 0;
        scene_report();
        scene_begin(interval, swap_end);
        return;
    }

    if (interval > GAP_US) {
        vita_log_printf("[PERF] %.1f s frame in %s (work %.1f ms, swap %.1f ms): the Vita was suspended or the game "
            "froze; left out of the numbers\n", interval / 1000000.0f, scene, work / 1000.0f, swap / 1000.0f);
        window = (span){0};
        window_begin = swap_end;
        return;
    }
    span_add(&scene_span, interval, work, swap);

    if (interval > SLOWFRAME_US && ++scene_slowframes <= SLOWFRAME_MAX)
        vita_log_printf("[SLOWFRAME] %.1f ms in %s: work %.1f ms, swap %.1f ms\n", interval / 1000.0f, scene,
            work / 1000.0f, swap / 1000.0f);

    span_add(&window, interval, work, swap);
    if (swap_end - window_begin >= SLOW_WINDOW_US) {
        float fps = span_fps(&window);
        if (fps < SLOW_FPS)
            vita_log_printf("[SLOW] %s: %.1f fps over %.1f s | work %.2f ms, swap %.2f ms | worst %.1f ms, over 20/40 "
                "ms: %u/%u\n", scene, fps, window.shown_us / 1000000.0f, per_frame_ms(window.work_us, window.frames),
                per_frame_ms(window.swap_us, window.frames), window.worst_us / 1000.0f, window.over20, window.over40);
        window = (span){0};
        window_begin = swap_end;
    }
}

void vita_perf_term(void) {
    if (started) scene_report();
}
