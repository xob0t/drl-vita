// Microsecond CPU/GPU/IO profiler for jhc-vita (compiled only when PROFILE=1).
// Uses sceKernelGetProcessTimeWide() (1 us monotonic clock) and
// sceKernelGetThreadInfo() runClocks (active CPU execution us of main thread).
#include "vitaprof.h"

#include <psp2/io/fcntl.h>
#include <psp2/io/stat.h>
#include <psp2/kernel/clib.h>
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/threadmgr.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#define VPROF_WINDOW_FRAMES 60u
#define VPROF_LOG_DIR       "ux0:data/jhc"
#define VPROF_LOG_PATH      "ux0:data/jhc/perf.log"

static const char *const kSlotNames[VPROF_SLOT_COUNT] = {
    "frame_work",
    "inter_frame",
    "vtig_hud",
    "gl_clear",
    "smap_upd",
    "smap_light",
    "smap_terr",
    "smap_dec_obj",
    "particles",
    "smap_draw",
    "int2flt",
    "buf_data",
    "quad_ren",
    "audio_lay",
    "console",
    "blit_fb",
    "vgl_swap",
    "cap_stat",
    "bloom_emit",
    "bloom_blur",
    "bloom_comp",
    "spr_draw",
    "terr_wall",
    "terr_fluid",
    "terr_plain",
    "terr_rb",
    "rb_view",
    "rb_light",
    "rb_map",
    "rb_flow",
    "rb_anim",
};

typedef struct {
    uint64_t draw_calls, draw_verts, draw_us;
    uint64_t buf_calls, buf_bytes, buf_us;
    uint64_t tex_calls, tex_bytes, tex_us;
    uint64_t fbo_binds, prog_switches, attrib_calls;
    uint64_t clear_us, blit_us;
    uint64_t sleep_calls, sleep_us;
    uint64_t read_calls, read_bytes, read_us;
} prof_counters_t;

static int      g_inited = 0;
static int      g_first_frame_started = 0;
static int      g_has_prev_frame_end = 0;
static SceUID   g_main_tid = 0;

static uint64_t g_boot_wall_us = 0;
static uint64_t g_boot_cpu_us = 0;
static uint64_t g_last_mark_wall_us = 0;
static uint64_t g_last_mark_cpu_us = 0;

static uint64_t g_frame_begin_wall_us = 0;
static uint64_t g_frame_begin_cpu_us = 0;
static uint64_t g_prev_frame_end_wall_us = 0;
static uint64_t g_prev_frame_end_cpu_us = 0;

// Per-slot active timers and current-frame accumulators
static uint64_t g_slot_start_us[VPROF_SLOT_COUNT];
static uint32_t g_slot_depth[VPROF_SLOT_COUNT];
static uint64_t g_frame_us[VPROF_SLOT_COUNT];
static uint32_t g_frame_calls[VPROF_SLOT_COUNT];

// Per-window (60-frame) accumulators
static uint32_t g_win_index = 0;
static uint32_t g_win_frames = 0;
static uint64_t g_total_frames = 0;
static uint64_t g_win_wall_us = 0;
static uint64_t g_win_wall_max_us = 0;
static uint64_t g_win_cpu_us = 0;
static uint64_t g_win_slot_sum_us[VPROF_SLOT_COUNT];
static uint64_t g_win_slot_max_us[VPROF_SLOT_COUNT];
static uint64_t g_win_slot_calls[VPROF_SLOT_COUNT];

static prof_counters_t g_win_cnt;
static prof_counters_t g_mark_cnt;

// Static formatting buffer (zero heap allocation)
static char g_log_buf[4096];

static uint64_t prof_thread_cpu_us(void) {
    SceKernelThreadInfo ti;
    memset(&ti, 0, sizeof(ti));
    ti.size = sizeof(ti);
    if (sceKernelGetThreadInfo(g_main_tid, &ti) == 0) {
        return (uint64_t)ti.runClocks;
    }
    return 0;
}

static void prof_write_file(const char *data, int len) {
    if (!data || len <= 0) return;
    SceUID fd = sceIoOpen(VPROF_LOG_PATH, SCE_O_WRONLY | SCE_O_CREAT | SCE_O_APPEND, 0777);
    if (fd >= 0) {
        sceIoWrite(fd, data, len);
        sceIoClose(fd);
    }
}

static void prof_ensure_init(void) {
    if (g_inited) return;
    g_inited = 1;
    g_main_tid = sceKernelGetThreadId();
    g_boot_wall_us = (uint64_t)sceKernelGetProcessTimeWide();
    g_boot_cpu_us = prof_thread_cpu_us();
    g_last_mark_wall_us = g_boot_wall_us;
    g_last_mark_cpu_us = g_boot_cpu_us;

    sceIoMkdir("ux0:data", 0777);
    sceIoMkdir(VPROF_LOG_DIR, 0777);
    // Vita3K ignores SCE_O_TRUNC, so unlink any previous perf.log explicitly.
    sceIoRemove(VPROF_LOG_PATH);

    static const char hdr[] =
        "# jhc-vita profiler log (window=60 frames, wall=ProcessTimeWide, cpu=ThreadInfo.runClocks)\n";
    prof_write_file(hdr, (int)(sizeof(hdr) - 1));
}

static void prof_reset_window(void) {
    g_win_frames = 0;
    g_win_wall_us = 0;
    g_win_wall_max_us = 0;
    g_win_cpu_us = 0;
    memset(g_win_slot_sum_us, 0, sizeof(g_win_slot_sum_us));
    memset(g_win_slot_max_us, 0, sizeof(g_win_slot_max_us));
    memset(g_win_slot_calls, 0, sizeof(g_win_slot_calls));
    memset(&g_win_cnt, 0, sizeof(g_win_cnt));
}

// Append formatted text to static g_log_buf with overflow guard.
static int buf_append(int pos, const char *fmt, ...) __attribute__((format(printf, 2, 3)));
static int buf_append(int pos, const char *fmt, ...) {
    if (pos < 0 || pos >= (int)sizeof(g_log_buf) - 1) return pos;
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(g_log_buf + pos, sizeof(g_log_buf) - (size_t)pos, fmt, ap);
    va_end(ap);
    if (n <= 0) return pos;
    pos += n;
    if (pos >= (int)sizeof(g_log_buf)) pos = (int)sizeof(g_log_buf) - 1;
    return pos;
}

static void prof_emit_window(uint64_t now_wall) {
    if (g_win_frames == 0) return;

    uint32_t nf = g_win_frames;
    g_win_index++;

    uint64_t elapsed_ms = (now_wall >= g_boot_wall_us) ? ((now_wall - g_boot_wall_us) / 1000u) : 0u;
    uint64_t wall_avg_us = g_win_wall_us / nf;
    uint64_t cpu_avg_us  = g_win_cpu_us / nf;
    uint64_t wait_avg_us = (wall_avg_us > cpu_avg_us) ? (wall_avg_us - cpu_avg_us) : 0u;
    // fps * 10 = nf * 10_000_000 / g_win_wall_us
    uint64_t fps_x10 = (g_win_wall_us > 0) ? (((uint64_t)nf * 10000000ULL) / g_win_wall_us) : 0u;

    int pos = 0;
    pos = buf_append(
        pos,
        "[WIN #%u frames=%u t=%u.%02us] fps=%u.%u wall=%u.%02ums(max=%u.%02ums) cpu=%u.%02ums wait=%u.%02ums\n",
        (unsigned)g_win_index,
        (unsigned)nf,
        (unsigned)(elapsed_ms / 1000u), (unsigned)((elapsed_ms % 1000u) / 10u),
        (unsigned)(fps_x10 / 10u), (unsigned)(fps_x10 % 10u),
        (unsigned)(wall_avg_us / 1000u), (unsigned)((wall_avg_us % 1000u) / 10u),
        (unsigned)(g_win_wall_max_us / 1000u), (unsigned)((g_win_wall_max_us % 1000u) / 10u),
        (unsigned)(cpu_avg_us / 1000u), (unsigned)((cpu_avg_us % 1000u) / 10u),
        (unsigned)(wait_avg_us / 1000u), (unsigned)((wait_avg_us % 1000u) / 10u)
    );

    pos = buf_append(pos, "  stages(avg/max ms):");
    for (int i = 0; i < VPROF_SLOT_COUNT; ++i) {
        if (g_win_slot_sum_us[i] == 0 && g_win_slot_max_us[i] == 0 && g_win_slot_calls[i] == 0)
            continue;
        uint64_t avg_us = g_win_slot_sum_us[i] / nf;
        uint64_t max_us = g_win_slot_max_us[i];
        pos = buf_append(
            pos,
            " %s=%u.%02u/%u.%02u",
            kSlotNames[i],
            (unsigned)(avg_us / 1000u), (unsigned)((avg_us % 1000u) / 10u),
            (unsigned)(max_us / 1000u), (unsigned)((max_us % 1000u) / 10u)
        );
        // Slots entered more than once per frame report their calls per frame,
        // the others how many times they ran in the window.
        if (g_win_slot_calls[i] > nf)
            pos = buf_append(pos, "(x%u)", (unsigned)(g_win_slot_calls[i] / nf));
        else if (g_win_slot_calls[i] < nf)
            pos = buf_append(pos, "(n=%u)", (unsigned)g_win_slot_calls[i]);
    }
    pos = buf_append(pos, "\n");
    uint64_t draw_c_x10 = (g_win_cnt.draw_calls * 10u) / nf;
    uint64_t draw_v_avg = g_win_cnt.draw_verts / nf;
    uint64_t draw_u_avg = g_win_cnt.draw_us / nf;
    uint64_t buf_c_x10  = (g_win_cnt.buf_calls * 10u) / nf;
    uint64_t buf_b_avg  = g_win_cnt.buf_bytes / nf;
    uint64_t buf_u_avg  = g_win_cnt.buf_us / nf;
    uint64_t tex_c_x10  = (g_win_cnt.tex_calls * 10u) / nf;
    uint64_t tex_b_avg  = g_win_cnt.tex_bytes / nf;
    uint64_t tex_u_avg  = g_win_cnt.tex_us / nf;
    uint64_t fbo_x10    = (g_win_cnt.fbo_binds * 10u) / nf;
    uint64_t prog_x10   = (g_win_cnt.prog_switches * 10u) / nf;
    uint64_t attr_x10   = (g_win_cnt.attrib_calls * 10u) / nf;
    uint64_t clr_u_avg  = g_win_cnt.clear_us / nf;
    uint64_t blit_u_avg = g_win_cnt.blit_us / nf;

    pos = buf_append(
        pos,
        "  gl/frame: draw=%u.%u(verts=%u,%u.%02ums) buf=%u.%u(bytes=%u,%u.%02ums) "
        "tex=%u.%u(bytes=%u,%u.%02ums) fbo=%u.%u prog=%u.%u attrib=%u.%u "
        "clear=%u.%02ums blit=%u.%02ums\n",
        (unsigned)(draw_c_x10 / 10u), (unsigned)(draw_c_x10 % 10u),
        (unsigned)draw_v_avg,
        (unsigned)(draw_u_avg / 1000u), (unsigned)((draw_u_avg % 1000u) / 10u),
        (unsigned)(buf_c_x10 / 10u), (unsigned)(buf_c_x10 % 10u),
        (unsigned)buf_b_avg,
        (unsigned)(buf_u_avg / 1000u), (unsigned)((buf_u_avg % 1000u) / 10u),
        (unsigned)(tex_c_x10 / 10u), (unsigned)(tex_c_x10 % 10u),
        (unsigned)tex_b_avg,
        (unsigned)(tex_u_avg / 1000u), (unsigned)((tex_u_avg % 1000u) / 10u),
        (unsigned)(fbo_x10 / 10u), (unsigned)(fbo_x10 % 10u),
        (unsigned)(prog_x10 / 10u), (unsigned)(prog_x10 % 10u),
        (unsigned)(attr_x10 / 10u), (unsigned)(attr_x10 % 10u),
        (unsigned)(clr_u_avg / 1000u), (unsigned)((clr_u_avg % 1000u) / 10u),
        (unsigned)(blit_u_avg / 1000u), (unsigned)((blit_u_avg % 1000u) / 10u)
    );

    uint64_t slp_c_x10 = (g_win_cnt.sleep_calls * 10u) / nf;
    uint64_t slp_u_avg = g_win_cnt.sleep_us / nf;
    uint64_t rd_c_x10  = (g_win_cnt.read_calls * 10u) / nf;
    uint64_t rd_b_avg  = g_win_cnt.read_bytes / nf;
    uint64_t rd_u_avg  = g_win_cnt.read_us / nf;

    pos = buf_append(
        pos,
        "  io/frame: sleep=%u.%u(%u.%02ums) read=%u.%u(bytes=%u,%u.%02ums)\n",
        (unsigned)(slp_c_x10 / 10u), (unsigned)(slp_c_x10 % 10u),
        (unsigned)(slp_u_avg / 1000u), (unsigned)((slp_u_avg % 1000u) / 10u),
        (unsigned)(rd_c_x10 / 10u), (unsigned)(rd_c_x10 % 10u),
        (unsigned)rd_b_avg,
        (unsigned)(rd_u_avg / 1000u), (unsigned)((rd_u_avg % 1000u) / 10u)
    );

    prof_write_file(g_log_buf, pos);
    sceClibPrintf(
        "[vitaprof] WIN #%u (%uf): fps=%u.%u wall=%u.%02ums cpu=%u.%02ums wait=%u.%02ums\n",
        (unsigned)g_win_index, (unsigned)nf,
        (unsigned)(fps_x10 / 10u), (unsigned)(fps_x10 % 10u),
        (unsigned)(wall_avg_us / 1000u), (unsigned)((wall_avg_us % 1000u) / 10u),
        (unsigned)(cpu_avg_us / 1000u), (unsigned)((cpu_avg_us % 1000u) / 10u),
        (unsigned)(wait_avg_us / 1000u), (unsigned)((wait_avg_us % 1000u) / 10u)
    );

    prof_reset_window();
}

// ---------------------------------------------------------------------------
// Exported C API
// ---------------------------------------------------------------------------

uint64_t vita_prof_now_us(void) {
    return (uint64_t)sceKernelGetProcessTimeWide();
}

void vita_prof_begin(int id) {
    if ((unsigned)id >= VPROF_SLOT_COUNT) return;
    if (g_slot_depth[id]++ == 0) {
        g_slot_start_us[id] = (uint64_t)sceKernelGetProcessTimeWide();
    }
}

void vita_prof_end(int id) {
    if ((unsigned)id >= VPROF_SLOT_COUNT) return;
    if (g_slot_depth[id] == 0) return;
    if (--g_slot_depth[id] == 0) {
        uint64_t now = (uint64_t)sceKernelGetProcessTimeWide();
        uint64_t dt = (now >= g_slot_start_us[id]) ? (now - g_slot_start_us[id]) : 0u;
        g_frame_us[id] += dt;
        g_frame_calls[id] += 1;
    }
}

void vita_prof_frame_begin(void) {
    prof_ensure_init();
    if (!g_first_frame_started) {
        g_first_frame_started = 1;
        // Clear pre-frame-0 boot GL/IO counters so Window #1 reflects real frames.
        prof_reset_window();
        memset(g_frame_us, 0, sizeof(g_frame_us));
        memset(g_frame_calls, 0, sizeof(g_frame_calls));
    }

    uint64_t now = (uint64_t)sceKernelGetProcessTimeWide();
    g_frame_begin_wall_us = now;
    if (g_has_prev_frame_end) {
        uint64_t inter = (now >= g_prev_frame_end_wall_us) ? (now - g_prev_frame_end_wall_us) : 0u;
        g_frame_us[VPROF_INTER_FRAME] += inter;
        g_frame_calls[VPROF_INTER_FRAME] += 1;
    } else {
        g_frame_begin_cpu_us = prof_thread_cpu_us();
    }
    g_slot_depth[VPROF_FRAME_WORK] = 1;
    g_slot_start_us[VPROF_FRAME_WORK] = now;
}

void vita_prof_frame_end(void) {
    if (!g_inited) return;

    uint64_t now_wall = (uint64_t)sceKernelGetProcessTimeWide();
    uint64_t now_cpu = prof_thread_cpu_us();

    uint64_t work_us = (now_wall >= g_frame_begin_wall_us) ? (now_wall - g_frame_begin_wall_us) : 0u;
    g_frame_us[VPROF_FRAME_WORK] = work_us;
    g_frame_calls[VPROF_FRAME_WORK] = 1;
    g_slot_depth[VPROF_FRAME_WORK] = 0;

    uint64_t base_wall = g_has_prev_frame_end ? g_prev_frame_end_wall_us : g_frame_begin_wall_us;
    uint64_t base_cpu  = g_has_prev_frame_end ? g_prev_frame_end_cpu_us  : g_frame_begin_cpu_us;
    uint64_t frame_wall = (now_wall >= base_wall) ? (now_wall - base_wall) : 0u;
    uint64_t frame_cpu  = (now_cpu  >= base_cpu)  ? (now_cpu  - base_cpu)  : 0u;

    g_win_wall_us += frame_wall;
    if (frame_wall > g_win_wall_max_us) g_win_wall_max_us = frame_wall;
    g_win_cpu_us += frame_cpu;

    for (int i = 0; i < VPROF_SLOT_COUNT; ++i) {
        uint64_t u = g_frame_us[i];
        g_win_slot_sum_us[i] += u;
        if (u > g_win_slot_max_us[i]) g_win_slot_max_us[i] = u;
        g_win_slot_calls[i] += g_frame_calls[i];
        g_frame_us[i] = 0;
        g_frame_calls[i] = 0;
    }

    g_win_frames++;
    g_total_frames++;

    if (g_win_frames >= VPROF_WINDOW_FRAMES) {
        prof_emit_window(now_wall);
        // Re-sample baseline after flush so perf.log I/O is excluded from inter_frame.
        g_prev_frame_end_wall_us = (uint64_t)sceKernelGetProcessTimeWide();
        g_prev_frame_end_cpu_us  = prof_thread_cpu_us();
    } else {
        g_prev_frame_end_wall_us = now_wall;
        g_prev_frame_end_cpu_us  = now_cpu;
    }
    g_has_prev_frame_end = 1;
}

void vita_prof_mark(const char *tag) {
    prof_ensure_init();
    if (!tag) tag = "MARK";

    uint64_t now_wall = (uint64_t)sceKernelGetProcessTimeWide();
    uint64_t now_cpu = prof_thread_cpu_us();

    uint64_t tot_us = (now_wall >= g_boot_wall_us) ? (now_wall - g_boot_wall_us) : 0u;
    uint64_t dt_us  = (now_wall >= g_last_mark_wall_us) ? (now_wall - g_last_mark_wall_us) : 0u;
    uint64_t dcpu_us = (now_cpu >= g_last_mark_cpu_us) ? (now_cpu - g_last_mark_cpu_us) : 0u;

    int pos = buf_append(
        0,
        "[MARK] t=%u.%02ums dt=%u.%02ums cpu=%u.%02ums tag=%s | "
        "read: calls=%llu bytes=%llu time=%u.%02ums | "
        "sleep: calls=%llu time=%u.%02ums | "
        "gl: draw=%llu buf=%llu(%llub) tex=%llu(%llub)\n",
        (unsigned)(tot_us / 1000u), (unsigned)((tot_us % 1000u) / 10u),
        (unsigned)(dt_us / 1000u), (unsigned)((dt_us % 1000u) / 10u),
        (unsigned)(dcpu_us / 1000u), (unsigned)((dcpu_us % 1000u) / 10u),
        tag,
        (unsigned long long)g_mark_cnt.read_calls,
        (unsigned long long)g_mark_cnt.read_bytes,
        (unsigned)(g_mark_cnt.read_us / 1000u), (unsigned)((g_mark_cnt.read_us % 1000u) / 10u),
        (unsigned long long)g_mark_cnt.sleep_calls,
        (unsigned)(g_mark_cnt.sleep_us / 1000u), (unsigned)((g_mark_cnt.sleep_us % 1000u) / 10u),
        (unsigned long long)g_mark_cnt.draw_calls,
        (unsigned long long)g_mark_cnt.buf_calls,
        (unsigned long long)g_mark_cnt.buf_bytes,
        (unsigned long long)g_mark_cnt.tex_calls,
        (unsigned long long)g_mark_cnt.tex_bytes
    );

    prof_write_file(g_log_buf, pos);
    sceClibPrintf("[vitaprof] %s", g_log_buf);

    memset(&g_mark_cnt, 0, sizeof(g_mark_cnt));
    g_last_mark_wall_us = (uint64_t)sceKernelGetProcessTimeWide();
    g_last_mark_cpu_us = prof_thread_cpu_us();
}

void vita_prof_flush(void) {
    if (!g_inited) return;
    if (g_win_frames > 0) {
        prof_emit_window((uint64_t)sceKernelGetProcessTimeWide());
    }
}

// ---------------------------------------------------------------------------
// Counter hooks (called by GL / SDL / VFS wrappers)
// ---------------------------------------------------------------------------

void vita_prof_add_draw(uint32_t verts, uint64_t us) {
    g_win_cnt.draw_calls += 1;
    g_win_cnt.draw_verts += verts;
    g_win_cnt.draw_us += us;
    g_mark_cnt.draw_calls += 1;
    g_mark_cnt.draw_verts += verts;
    g_mark_cnt.draw_us += us;
}

void vita_prof_add_buf(uint32_t bytes, uint64_t us) {
    g_win_cnt.buf_calls += 1;
    g_win_cnt.buf_bytes += bytes;
    g_win_cnt.buf_us += us;
    g_mark_cnt.buf_calls += 1;
    g_mark_cnt.buf_bytes += bytes;
    g_mark_cnt.buf_us += us;
}

void vita_prof_add_tex(uint32_t bytes, uint64_t us) {
    g_win_cnt.tex_calls += 1;
    g_win_cnt.tex_bytes += bytes;
    g_win_cnt.tex_us += us;
    g_mark_cnt.tex_calls += 1;
    g_mark_cnt.tex_bytes += bytes;
    g_mark_cnt.tex_us += us;
}

void vita_prof_inc_fbo(void) {
    g_win_cnt.fbo_binds += 1;
    g_mark_cnt.fbo_binds += 1;
}

void vita_prof_inc_prog(void) {
    g_win_cnt.prog_switches += 1;
    g_mark_cnt.prog_switches += 1;
}

void vita_prof_inc_attrib(void) {
    g_win_cnt.attrib_calls += 1;
    g_mark_cnt.attrib_calls += 1;
}

void vita_prof_add_clear(uint64_t us) {
    g_win_cnt.clear_us += us;
    g_mark_cnt.clear_us += us;
}

void vita_prof_add_blit(uint64_t us) {
    g_win_cnt.blit_us += us;
    g_mark_cnt.blit_us += us;
}

void vita_prof_add_sleep(uint64_t us) {
    g_win_cnt.sleep_calls += 1;
    g_win_cnt.sleep_us += us;
    g_mark_cnt.sleep_calls += 1;
    g_mark_cnt.sleep_us += us;
}

void vita_prof_add_read(uint32_t bytes, uint64_t us) {
    g_win_cnt.read_calls += 1;
    g_win_cnt.read_bytes += bytes;
    g_win_cnt.read_us += us;
    g_mark_cnt.read_calls += 1;
    g_mark_cnt.read_bytes += bytes;
    g_mark_cnt.read_us += us;
}
