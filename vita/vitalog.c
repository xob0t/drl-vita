// Rotating background log for jhc-vita.
//
// Log lines are copied into a 64 KiB RAM buffer and written to the memory card by a low-priority thread on a core the
// game thread isn't on, every 500 ms, so logging never blocks a frame on a card write.
//
// A launch's log is ux0:data/jhc/jhc.log, plus jhc.1.log once it passed LOG_FILE_CAP: then jhc.log moves to jhc.1.log
// (replacing it) and the run goes on in a new jhc.log, so a long run keeps its last 1-2 caps of lines. The next launch
// moves both to jhc.old.log and jhc.old.1.log, where the previous run's lines (a crash's) stay untouched however long
// this run gets. The four files stay under 4 * LOG_FILE_CAP.
//
// The log gets the C shims' lines (vita_log_printf), Pascal Output/ErrOutput (vitart.pas: DRL's Log() console sink,
// Lua errors, error.log mirror) and the vitaperf.c lines. An empty file ux0:data/jhc/no_log turns the file log off
// (sceClibPrintf output stays).
#include <malloc.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <psp2/io/fcntl.h>
#include <psp2/io/stat.h>
#include <psp2/kernel/clib.h>
#include <psp2/kernel/cpu.h>
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/sysmem.h>
#include <psp2/kernel/threadmgr.h>
#include <psp2/power.h>
#include <psp2/rtc.h>
#include "vitalog.h"

#ifndef VITA_APP_VER
#define VITA_APP_VER "unknown"
#endif
#ifndef VITA_GIT_HASH
#define VITA_GIT_HASH "unknown"
#endif

#define LOG_DIR "ux0:data/jhc"
#define LOG_PATH LOG_DIR "/jhc.log"
#define LOG_PART_PATH LOG_DIR "/jhc.1.log"
#define LOG_OLD_PATH LOG_DIR "/jhc.old.log"
#define LOG_OLD_PART_PATH LOG_DIR "/jhc.old.1.log"
#define LOG_OPT_OUT_PATH LOG_DIR "/no_log"
#define LOG_BUF_SIZE (64 * 1024)
#define LOG_FILE_CAP (1024 * 1024)
#define LOG_FLUSH_US (500 * 1000)
// Below SCE_KERNEL_DEFAULT_PRIORITY_USER (0x10000100): the writer yields to the game and audio threads.
#define LOG_THREAD_PRIORITY (0x10000100 + 16) // 176 of 64 (highest) .. 191
// User cores 0 and 2: off core 1, where the game thread mostly runs.
#define LOG_THREAD_AFFINITY (SCE_KERNEL_CPU_MASK_USER_0 | SCE_KERNEL_CPU_MASK_USER_2)

static char log_buf[LOG_BUF_SIZE];
static char log_flush_buf[LOG_BUF_SIZE];
static int log_len;
static unsigned log_dropped_lines; // lines not logged because the buffer was full (under log_mutex)
static int log_file_bytes;         // written to the current jhc.log (writer side, under log_flush_mutex)
static int log_truncate;           // the next flush starts jhc.log over: it couldn't be moved away
static SceKernelLwMutexWork log_mutex;       // log_buf / log_len
static SceKernelLwMutexWork log_flush_mutex; // one flush at a time: they share log_flush_buf and keep lines in order
static volatile int log_ready;               // buffer and writer thread set up, file logging on
static volatile int log_writer_stop;

static int log_write_all(SceUID fd, const char *data, int len) {
    int written = 0;
    while (written < len) {
        int n = sceIoWrite(fd, data + written, len - written);
        if (n <= 0) break;
        written += n;
    }
    return written;
}

// from becomes to, replacing it (a missing from leaves no to). Returns sceIoRename's result.
static int log_move(const char *from, const char *to) {
    sceIoRemove(to);
    return sceIoRename(from, to);
}

void vita_log_flush(void) {
    if (!log_ready) return;
    sceKernelLockLwMutex(&log_flush_mutex, 1, NULL);
    sceKernelLockLwMutex(&log_mutex, 1, NULL);
    int len = log_len;
    sceClibMemcpy(log_flush_buf, log_buf, len);
    log_len = 0;
    unsigned dropped = log_dropped_lines;
    log_dropped_lines = 0;
    sceKernelUnlockLwMutex(&log_mutex, 1);

    if (len || dropped) {
        char note[192];
        int note_len = 0;
        if (log_file_bytes && log_file_bytes + len > LOG_FILE_CAP) {
            int r = log_move(LOG_PATH, LOG_PART_PATH);
            if (r < 0) log_truncate = 1; // jhc.log stays: start it over rather than let it grow past the cap
            note_len = snprintf(note, sizeof(note), r < 0 ?
                "[LOG] log size limit reached; jhc.log could not be moved to jhc.1.log (0x%08X): this run's earlier lines are gone\n" :
                "[LOG] log size limit reached: the earlier lines of this run are in jhc.1.log\n", r);
            log_file_bytes = 0;
        }
        if (dropped && note_len < (int)sizeof(note) - 1)
            note_len += snprintf(note + note_len, sizeof(note) - note_len,
                "[LOG] %u lines not logged: the log buffer was full\n", dropped);
        if (note_len > (int)sizeof(note) - 1) note_len = sizeof(note) - 1;

        if (log_truncate) sceIoRemove(LOG_PATH); // Vita3K ignores SCE_O_TRUNC
        log_truncate = 0;
        SceUID fd = sceIoOpen(LOG_PATH, SCE_O_WRONLY | SCE_O_CREAT | SCE_O_APPEND, 0777);
        if (fd >= 0) {
            if (note_len > 0) log_file_bytes += log_write_all(fd, note, note_len);
            int written = log_write_all(fd, log_flush_buf, len);
            log_file_bytes += written;
            if (sceIoClose(fd) < 0 || written != len)
                sceClibPrintf("[vitalog] short write or close failure for " LOG_PATH "\n");
        }
    }
    sceKernelUnlockLwMutex(&log_flush_mutex, 1);
}

static int log_writer_thread(SceSize args, void *argp) {
    (void)args; (void)argp;
    while (!log_writer_stop) {
        sceKernelDelayThread(LOG_FLUSH_US);
        vita_log_flush();
    }
    return 0;
}

void vita_log_write(const char *buf, int len) {
    if (!log_ready || !buf || len <= 0) return;
    sceKernelLockLwMutex(&log_mutex, 1, NULL);
    if (log_len + len <= LOG_BUF_SIZE) {
        sceClibMemcpy(&log_buf[log_len], buf, len);
        log_len += len;
    } else {
        log_dropped_lines++;
    }
    sceKernelUnlockLwMutex(&log_mutex, 1);
}

// "[   12.345] " (seconds since launch)
static int log_prefix(char *out, int cap) {
    uint64_t ms = sceKernelGetProcessTimeWide() / 1000;
    return snprintf(out, cap, "[%5u.%03u] ", (unsigned)(ms / 1000), (unsigned)(ms % 1000));
}

void vita_log_line(const char *line, int len) {
    if (!log_ready || !line || len < 0) return;
    char local[1024];
    int n = log_prefix(local, sizeof(local));
    if (len > (int)sizeof(local) - n - 1) len = sizeof(local) - n - 1;
    sceClibMemcpy(local + n, line, len);
    n += len;
    local[n++] = '\n';
    vita_log_write(local, n);
}

void vita_log_printf(const char *fmt, ...) {
    char local[1024];
    int prefix = log_prefix(local, sizeof(local));
    char *body = local + prefix;
    int cap = (int)sizeof(local) - prefix - 1; // room for a newline we may add
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(body, cap, fmt, ap);
    va_end(ap);
    if (n < 0) return;
    if (n >= cap) n = cap - 1;
    sceClibPrintf("%s", body);
    if (!log_ready) return;
    if (n == 0 || body[n - 1] != '\n') body[n++] = '\n';
    vita_log_write(local, prefix + n);
}

static void log_header(void) {
    SceDateTime t;
    sceClibMemset(&t, 0, sizeof(t));
    sceRtcGetCurrentClockLocalTime(&t);
    vita_log_printf("jhc-vita %s (%s), log started %04d-%02d-%02d %02d:%02d:%02d\n", VITA_APP_VER, VITA_GIT_HASH,
        t.year, t.month, t.day, t.hour, t.minute, t.second);
    vita_log_printf("[vitalog] clocks: cpu %d, bus %d, gpu %d, xbar %d MHz\n", scePowerGetArmClockFrequency(),
        scePowerGetBusClockFrequency(), scePowerGetGpuClockFrequency(), scePowerGetGpuXbarClockFrequency());
    SceKernelFreeMemorySizeInfo mem;
    sceClibMemset(&mem, 0, sizeof(mem));
    mem.size = sizeof(mem);
    sceKernelGetFreeMemorySize(&mem);
    struct mallinfo mi = mallinfo();
    vita_log_printf("[vitalog] free memory: user %d KB, cdram %d KB, phycont %d KB | newlib heap %d KB used, %d KB free\n",
        mem.size_user / 1024, mem.size_cdram / 1024, mem.size_phycont / 1024, mi.uordblks / 1024, mi.fordblks / 1024);
}

void vita_log_init(void) {
    static int initialized;
    if (initialized) return;
    initialized = 1;

    sceIoMkdir(LOG_DIR, 0777);
    SceIoStat st;
    if (sceIoGetstat(LOG_OPT_OUT_PATH, &st) >= 0) {
        sceClibPrintf("[vitalog] " LOG_OPT_OUT_PATH " exists: file logging off\n");
        return;
    }
    if (sceKernelCreateLwMutex(&log_mutex, "jhc log", 0, 0, NULL) < 0) return;
    if (sceKernelCreateLwMutex(&log_flush_mutex, "jhc log flush", 0, 0, NULL) < 0) {
        sceKernelDeleteLwMutex(&log_mutex);
        return;
    }

    // This launch starts a new jhc.log; the previous launch's files become jhc.old*.log.
    if (log_move(LOG_PATH, LOG_OLD_PATH) < 0 && sceIoGetstat(LOG_PATH, &st) >= 0)
        log_truncate = 1; // couldn't move it: start it over rather than append to the old run
    log_move(LOG_PART_PATH, LOG_OLD_PART_PATH);

    SceUID thid = sceKernelCreateThread("jhc log writer", log_writer_thread, LOG_THREAD_PRIORITY, 0x4000, 0,
        LOG_THREAD_AFFINITY, NULL);
    if (thid < 0) {
        // No writer thread: no file log rather than card writes on the game thread
        sceClibPrintf("[vitalog] writer thread failed (0x%08X): file logging off\n", thid);
        return;
    }
    log_ready = 1;
    if (sceKernelStartThread(thid, 0, NULL) < 0) {
        log_ready = 0;
        sceKernelDeleteThread(thid);
        sceClibPrintf("[vitalog] writer thread failed to start: file logging off\n");
        return;
    }
    log_header();
}

void vita_log_term(void) {
    if (!log_ready) return;
    vita_log_printf("[vitalog] log closed\n");
    log_writer_stop = 1;
    vita_log_flush();
}
