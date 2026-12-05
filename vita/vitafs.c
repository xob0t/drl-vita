// File system / time glue for the FPC Vita runtime shim (vitart.pas).
// Thin wrappers over VitaSDK newlib so the Pascal side never mirrors C struct
// layouts (struct stat, dirent, tm). All paths are passed through unchanged;
// newlib handles "ux0:..." absolute paths and its own cwd for relative ones.
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/threadmgr.h>
#include <psp2/io/devctl.h>
#include <psp2/rtc.h>
#include "vitalog.h"
#ifdef VITA_PROFILE
#include "vitaprof.h"
#endif

// FPC attribute bits (sysutils fa*)
#define FA_READONLY  0x01
#define FA_DIRECTORY 0x10
#define FA_ARCHIVE   0x20

int vfs_errno(void) { return errno; }
const char *vfs_strerror(int e) { return strerror(e); }

// FPC InOutRes code for the current errno (same mapping as rtl/unix Errno2InOutRes).
int vfs_inoutres(void) {
    switch (errno) {
    case ENFILE: case EMFILE: return 4;
    case ENOENT: return 2;
    case EBADF: return 6;
    case ENOMEM: case EFAULT: return 217;
    case EINVAL: return 218;
    case EPIPE: case EINTR: case EIO: case EAGAIN: case ENOSPC: return 101;
    case ENAMETOOLONG: return 3;
    case EROFS: case EEXIST: case ENOTEMPTY: case EACCES: return 5;
    case EISDIR: return 5;
    case ENOTDIR: return 3;
    default: return 5;
    }
}

// DRL's error.log (vdebug.pas: crash reports, Lua errors) is copied into jhc.log as it is written.
static int g_error_log_fd = -1;

static int is_error_log(const char *path) {
    size_t n = strlen(path);
    return n >= 9 && strcmp(path + n - 9, "error.log") == 0;
}

static int vfs_open_impl(const char *path, int access, int create, int trunc, int append);

// access: 0 read, 1 write, 2 read/write
int vfs_open(const char *path, int access, int create, int trunc, int append) {
    int fd = vfs_open_impl(path, access, create, trunc, append);
    if (fd >= 0 && access != 0 && is_error_log(path)) {
        g_error_log_fd = fd;
        vita_log_printf("[vitafs] %s opened for writing; its lines follow\n", path);
    }
    return fd;
}

static int vfs_open_impl(const char *path, int access, int create, int trunc, int append) {
    int fl = access == 0 ? O_RDONLY : access == 1 ? O_WRONLY : O_RDWR;
    if (create) fl |= O_CREAT;
    if (append) fl |= O_APPEND;
    if (trunc) {
        // Vita3K ignores SCE_O_TRUNC (an existing file keeps its old tail), so
        // remove the file first; O_TRUNC stays for real hardware.
        struct stat st;
        if (stat(path, &st) == 0 && !S_ISDIR(st.st_mode) && st.st_size > 0) unlink(path);
        fl |= O_TRUNC | O_CREAT;
    }
    return open(path, fl, 0666);
}
int vfs_close(int fd) {
    if (fd == g_error_log_fd) g_error_log_fd = -1;
    return close(fd);
}
int vfs_read(int fd, void *buf, int len) {
#ifdef VITA_PROFILE
    uint64_t t0 = vita_prof_now_us();
    int r = read(fd, buf, len);
    uint64_t t1 = vita_prof_now_us();
    vita_prof_add_read(r > 0 ? (uint32_t)r : 0u, (t1 >= t0) ? (t1 - t0) : 0u);
    return r;
#else
    return read(fd, buf, len);
#endif
}
int vfs_write(int fd, const void *buf, int len) {
    if (fd >= 0 && (fd == g_error_log_fd || fd == 1 || fd == 2)) vita_log_write((const char *)buf, len);
    return write(fd, buf, len);
}
long long vfs_seek(int fd, long long off, int whence) { return lseek(fd, (off_t)off, whence); }
int vfs_truncate(int fd, long long size) { return ftruncate(fd, (off_t)size); }

// Times go through sceRtc: newlib's localtime_r returned year 1970 for current
// timestamps under Vita3K.
static long long dos_from_datetime(const SceDateTime *t) {
    if (t->year < 1980 || t->year > 2107) return 0x00210000; // 1980-01-01, keeps FileDateToDateTime valid
    return ((long long)(t->year - 1980) << 25) | ((long long)t->month << 21) | ((long long)t->day << 16) |
           (t->hour << 11) | (t->minute << 5) | (t->second / 2);
}

static void utc_to_local(SceDateTime *dt) {
    SceRtcTick utc, local;
    if (sceRtcGetTick(dt, &utc) == 0 && sceRtcConvertUtcToLocalTime(&utc, &local) == 0)
        sceRtcSetTick(dt, &local);
}

// DOS-packed local date/time (what FPC's non-unix FileDateToDateTime expects).
static long long dos_datetime(time_t t) {
    SceDateTime dt;
    memset(&dt, 0, sizeof(dt));
    sceRtcSetTime64_t(&dt, (SceUInt64)t);
    utc_to_local(&dt);
    return dos_from_datetime(&dt);
}

static int attr_of(const struct stat *st) {
    int a = S_ISDIR(st->st_mode) ? FA_DIRECTORY : FA_ARCHIVE;
    if (!(st->st_mode & S_IWUSR)) a |= FA_READONLY;
    return a;
}

// Returns 0 and fills attr/size/time, or -1.
int vfs_stat(const char *path, int *attr, long long *size, long long *dostime) {
    struct stat st;
    if (stat(path, &st) != 0) return -1;
    if (attr) *attr = attr_of(&st);
    if (size) *size = st.st_size;
    if (dostime) *dostime = dos_datetime(st.st_mtime);
    return 0;
}

int vfs_fstat(int fd, long long *size, long long *dostime) {
    struct stat st;
    if (fstat(fd, &st) != 0) return -1;
    if (size) *size = st.st_size;
    if (dostime) *dostime = dos_datetime(st.st_mtime);
    return 0;
}

int vfs_unlink(const char *path) { return unlink(path); }
int vfs_rename(const char *a, const char *b) { return rename(a, b); }
int vfs_mkdir(const char *path) { return mkdir(path, 0777); }
int vfs_rmdir(const char *path) { return rmdir(path); }
int vfs_chdir(const char *path) { return chdir(path); }
int vfs_getcwd(char *buf, int size) { return getcwd(buf, size) ? 0 : -1; }

// Directory listing. Vita's struct dirent carries the SceIoStat, so no extra
// stat() per entry is needed.
void *vfs_opendir(const char *path) { return opendir(path); }
int vfs_closedir(void *d) { return closedir((DIR *)d); }
// Returns 1 and fills name (NUL-terminated, truncated to namesize), attr, size, time; 0 at end.
int vfs_readdir(void *d, char *name, int namesize, int *attr, long long *size, long long *dostime) {
    struct dirent *e = readdir((DIR *)d);
    if (!e) return 0;
    strncpy(name, e->d_name, namesize - 1);
    name[namesize - 1] = 0;
    SceMode m = e->d_stat.st_mode;
    *attr = SCE_S_ISDIR(m) ? FA_DIRECTORY : FA_ARCHIVE;
    if (!(m & SCE_S_IWUSR)) *attr |= FA_READONLY;
    *size = e->d_stat.st_size;
    // same convention as stat(): SceIoStat time taken as UTC, reported local
    SceDateTime t = e->d_stat.st_mtime;
    utc_to_local(&t);
    *dostime = dos_from_datetime(&t);
    return 1;
}

// Free space on the device holding path ("ux0:" etc.), -1 if unknown.
long long vfs_diskfree(const char *dev, long long *total) {
    SceIoDevInfo info;
    memset(&info, 0, sizeof(info));
    if (sceIoDevctl(dev, 0x3001, NULL, 0, &info, sizeof(info)) < 0) return -1;
    if (total) *total = info.max_size;
    return info.free_size;
}

// Local time: out[0..7] = year, month, day, hour, minute, second, millisecond, day of week
void vfs_localtime(int *out) {
    SceDateTime t;
    memset(&t, 0, sizeof(t));
    sceRtcGetCurrentClockLocalTime(&t);
    out[0] = t.year; out[1] = t.month; out[2] = t.day;
    out[3] = t.hour; out[4] = t.minute; out[5] = t.second;
    out[6] = t.microsecond / 1000;
    out[7] = sceRtcGetDayOfWeek(t.year, t.month, t.day);
}

unsigned long long vfs_ticks_ms(void) { return sceKernelGetProcessTimeWide() / 1000; }
void vfs_sleep_ms(unsigned int ms) {
#ifdef VITA_PROFILE
    uint64_t t0 = vita_prof_now_us();
    sceKernelDelayThread(ms * 1000);
    uint64_t t1 = vita_prof_now_us();
    vita_prof_add_sleep((t1 >= t0) ? (t1 - t0) : 0u);
#else
    sceKernelDelayThread(ms * 1000);
#endif
}
const char *vfs_getenv(const char *name) { return getenv(name); }

#ifdef VITA_HEADLESS
void *vita_sdl_io_from_file_slice(const char *path, unsigned int offset, unsigned int size) {
    (void)path; (void)offset; (void)size;
    return NULL;
}
#else
#include <SDL3/SDL_iostream.h>

typedef struct {
    FILE  *fp;
    Sint64 base;
    Sint64 size;
    Sint64 pos;
} vita_file_slice_t;

static Sint64 SDLCALL vita_slice_size(void *userdata) {
    vita_file_slice_t *s = (vita_file_slice_t *)userdata;
    return s ? s->size : -1;
}

static Sint64 SDLCALL vita_slice_seek(void *userdata, Sint64 offset, SDL_IOWhence whence) {
    vita_file_slice_t *s = (vita_file_slice_t *)userdata;
    if (!s || !s->fp) return -1;
    Sint64 target;
    switch (whence) {
        case SDL_IO_SEEK_SET: target = offset; break;
        case SDL_IO_SEEK_CUR: target = s->pos + offset; break;
        case SDL_IO_SEEK_END: target = s->size + offset; break;
        default: return -1;
    }
    if (target < 0) target = 0;
    if (target > s->size) target = s->size;
    if (target != s->pos) {
        if (fseek(s->fp, (long)(s->base + target), SEEK_SET) != 0) return -1;
        s->pos = target;
    }
    return s->pos;
}

static size_t SDLCALL vita_slice_read(void *userdata, void *ptr, size_t size, SDL_IOStatus *status) {
    vita_file_slice_t *s = (vita_file_slice_t *)userdata;
    if (!s || !s->fp) {
        if (status) *status = SDL_IO_STATUS_ERROR;
        return 0;
    }
    Sint64 rem = s->size - s->pos;
    if (rem <= 0) {
        if (status) *status = SDL_IO_STATUS_EOF;
        return 0;
    }
    size_t to_read = (size > (size_t)rem) ? (size_t)rem : size;
    size_t got = fread(ptr, 1, to_read, s->fp);
    s->pos += (Sint64)got;
    if (got < to_read) {
        if (status) *status = (s->pos >= s->size || feof(s->fp)) ? SDL_IO_STATUS_EOF : SDL_IO_STATUS_ERROR;
    }
    return got;
}

static size_t SDLCALL vita_slice_write(void *userdata, const void *ptr, size_t size, SDL_IOStatus *status) {
    (void)userdata; (void)ptr; (void)size;
    if (status) *status = SDL_IO_STATUS_READONLY;
    return 0;
}

static bool SDLCALL vita_slice_flush(void *userdata, SDL_IOStatus *status) {
    (void)userdata; (void)status;
    return true;
}

static bool SDLCALL vita_slice_close(void *userdata) {
    vita_file_slice_t *s = (vita_file_slice_t *)userdata;
    if (s) {
        if (s->fp) fclose(s->fp);
        free(s);
    }
    return true;
}

// Pure-C SDL_IOStream slice over an uncompressed WAD entry. Safe to invoke from
// SDL3's C audio thread without touching Free Pascal's single-threaded runtime/TLS.
SDL_IOStream *vita_sdl_io_from_file_slice(const char *path, unsigned int offset, unsigned int size) {
    if (!path || !*path || size == 0) return NULL;
    FILE *fp = fopen(path, "rb");
    if (!fp) return NULL;
    setvbuf(fp, NULL, _IOFBF, 16384);
    if (fseek(fp, (long)offset, SEEK_SET) != 0) {
        fclose(fp);
        return NULL;
    }
    vita_file_slice_t *s = (vita_file_slice_t *)malloc(sizeof(*s));
    if (!s) {
        fclose(fp);
        return NULL;
    }
    s->fp   = fp;
    s->base = (Sint64)offset;
    s->size = (Sint64)size;
    s->pos  = 0;

    SDL_IOStreamInterface iface;
    SDL_INIT_INTERFACE(&iface);
    iface.size  = vita_slice_size;
    iface.seek  = vita_slice_seek;
    iface.read  = vita_slice_read;
    iface.write = vita_slice_write;
    iface.flush = vita_slice_flush;
    iface.close = vita_slice_close;

    SDL_IOStream *io = SDL_OpenIO(&iface, s);
    if (!io) {
        fclose(fp);
        free(s);
    }
    return io;
}
#endif
