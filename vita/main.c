// C entry point and Vita runtime config for DRL (Free Pascal arm-embedded).
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/clib.h>
#include "vitalog.h"
#include "vitaperf.h"
#include "vitatrophy.h"
#ifdef VITA_PROFILE
#include "vitaprof.h"
#endif

// Give main thread a generous 4 MB stack for Pascal + Lua recursion.
unsigned int sceUserMainThreadStackSize = 4 * 1024 * 1024;

// Cap newlib heap at 128 MB so Vita user RAM remains available for vitaGL's GXM memblock pool.
unsigned int _newlib_heap_size_user = 128 * 1024 * 1024;

// FPC's embedded system unit references _stack_top.
char _stack_top[4];

// Called by Halt / end of program (System_exit), also after a Pascal runtime error.
void _haltproc(void) {
#ifdef VITA_PROFILE
    vita_prof_flush();
#endif
    vita_trophies_term();
    vita_perf_term();
    vita_log_printf("[jhcvita] _haltproc: exiting cleanly\n");
    vita_log_term(); // the last lines before exit or a fatal error reach jhc.log
    sceKernelExitProcess(0);
    for (;;) {}
}
