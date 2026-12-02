// C entry point for a Free Pascal (arm-embedded) program on PS Vita.
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/clib.h>

// FPC's embedded system unit reads _stack_top for StackTop/stack checks.
// The Vita gives the main thread its own stack; this symbol only has to exist.
char _stack_top[4];

// Called by Halt / end of program (System_exit).
void _haltproc(void) {
    sceClibPrintf("[fpcvita] _haltproc: exitcode reached, exiting\n");
    sceKernelExitProcess(0);
    for (;;) {}
}

// No C main(): FPC's arm-embedded program object exports PASCALMAIN as `main`,
// so the VitaSDK CRT calls straight into the Pascal program.

// C helper used by the test: call back into Pascal through a function pointer.
int c_apply(int (*fn)(int), int v) { return fn(v) + 1; }
double c_scale(double x, float y) { return x * (double)y; }
