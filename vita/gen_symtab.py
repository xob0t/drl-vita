#!/usr/bin/env python3
"""Generate vita/vitalibs.c static symbol tables for PS Vita (jhc-vita).

Parses fpcvalkyrie's dynamic-loading library units:
  - vsdl3library.pas
  - vsdl3imagelibrary.pas
  - vgl3library.pas + vgl15calls.inc + vgl21calls.inc + vgl33calls.inc
  - vsdl3mixerlibrary.pas (Phase 3 audio)

Cross-checks every requested symbol against VitaSDK's static archives
(libSDL3.a, libSDL3_image.a, libvitaGL.a, and libSDL3_mixer.a)
using arm-vita-eabi-nm, and emits vita/vitalibs.c with:
  - #ifdef VITA_HEADLESS support (Phase 1 headless builds link with no SDL3/vitaGL)
  - Full sorted static symbol tables + binary search for SDL3, SDL3_image, vitaGL
  - Targeted shims/stubs for GL3 functions absent from libvitaGL.a so LoadGL3 succeeds
  - Real-hardware IME / CommonDialog initialization and swap integration
  - #ifdef VITA_USE_SDL3_MIXER static symbol table (Handle 4) for SDL3_mixer

Example usage inside the fpc-vita Docker container:
  python3 /w/vita/gen_symtab.py \
      --valkyrie-libs /w/fpcvalkyrie-jhc/libs \
      --vitasdk-lib "$VITASDK/arm-vita-eabi/lib" \
      --mixer-lib /w/sdl3mixer-vita/libSDL3_mixer.a \
      --output /w/vita/vitalibs.c
"""

from __future__ import annotations

import argparse
import os
import pathlib
import re
import subprocess
import sys
from typing import Dict, List, Optional, Sequence, Set, Tuple

# Non-Vita GL proc address loaders referenced in {$IFDEF UNIX}/{$ELSE} branches of vgl3library.pas.
NON_VITA_GL_SYMS = {"glXGetProcAddress", "wglGetProcAddress"}

# GL functions that we declare with full C prototypes because vitalibs.c calls them directly.
FULL_PROTO_GL_SYMS = {
    "vglGetProcAddress",
    "glEnable",
    "glDisable",
    "glIsEnabled",
    # FBO-0 logical->physical wrappers below call these directly
    "glBindFramebuffer",
    "glViewport",
    "glScissor",
}

# The game renders in a 1280x720 logical space straight into the 960x544 default
# framebuffer. These wrappers track the bound draw FBO and rescale viewport/scissor
# rectangles while FBO 0 is bound. glBindFramebuffer also counts FBO binds when
# built with -DVITA_PROFILE.
FBO0_GL_WRAPPERS: Dict[str, Tuple[str, str]] = {
    "glBindFramebuffer": ("vita_gl_wrap_glBindFramebuffer", "FBO tracker + prof wrapper"),
    "glScissor": ("vita_gl_wrap_glScissor", "FBO 0 logical->phys wrapper"),
    "glViewport": ("vita_gl_wrap_glViewport", "FBO 0 logical->phys wrapper"),
}

# Custom shims / one-time-warning stubs for GL3 symbols missing from libvitaGL.a
# that are referenced in fpcvalkyrie-jhc/drl-jhc or have specific sentinel return values.
CUSTOM_GL_SHIMS: Dict[str, Tuple[str, str]] = {
    # Indexed blend state -> forward index 0 to vitaGL's single-target state
    "glEnablei": ("vita_gl_shim_glEnablei", "shim -> glEnable when index == 0"),
    "glDisablei": ("vita_gl_shim_glDisablei", "shim -> glDisable when index == 0"),
    "glIsEnabledi": ("vita_gl_shim_glIsEnabledi", "shim -> glIsEnabled when index == 0"),
    # Referenced in fpcvalkyrie-jhc (vglframebuffer.pas, vtextures.pas, vglconsole.pas)
    "glDrawBuffers": ("vita_gl_stub_glDrawBuffers", "logged stub (no MRT in vitaGL)"),
    "glTexImage3D": ("vita_gl_stub_glTexImage3D", "logged stub (no 3D textures in vitaGL)"),
    "glTexBuffer": ("vita_gl_stub_glTexBuffer", "logged stub (no texture buffers in vitaGL)"),
    # OpenGL spec returns -1 when fragment data location/index is not found
    "glGetFragDataLocation": ("vita_gl_ret_neg1_stub", "stub returning -1"),
    "glGetFragDataIndex": ("vita_gl_ret_neg1_stub", "stub returning -1"),
}

# Opt-in profiler wrappers (enabled only under -DVITA_PROFILE).
PROF_SDL3_WRAPPERS: Dict[str, str] = {
    "SDL_Delay": "vita_prof_SDL_Delay",
}

PROF_GL_WRAPPERS: Dict[str, str] = {
    "glDrawArrays": "vita_prof_glDrawArrays",
    "glBufferData": "vita_prof_glBufferData",
    "glBufferSubData": "vita_prof_glBufferSubData",
    "glTexSubImage2D": "vita_prof_glTexSubImage2D",
    "glBlitFramebuffer": "vita_prof_glBlitFramebuffer",
    "glClear": "vita_prof_glClear",
    "glUseProgram": "vita_prof_glUseProgram",
    "glVertexAttribPointer": "vita_prof_glVertexAttribPointer",
}

GET_SYM_RE = re.compile(r"GetSymbol(?:Ext)?\s*\(\s*'([^']+)'\s*\)")


def parse_pas_symbols(libs_dir: pathlib.Path, filenames: Sequence[str], exclude: Set[str] = frozenset()) -> List[str]:
    """Extract unique symbol names loaded via GetSymbol / GetSymbolExt in order."""
    syms: List[str] = []
    seen: Set[str] = set()
    for fn in filenames:
        path = libs_dir / fn
        if not path.is_file():
            raise FileNotFoundError(f"Missing Pascal library file: {path}")
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in GET_SYM_RE.finditer(text):
            name = m.group(1)
            if name in exclude or name in seen:
                continue
            seen.add(name)
            syms.append(name)
    return syms


def dump_archive_symbols(nm_bin: str, archive_path: pathlib.Path) -> Set[str]:
    """Return set of globally defined symbols in a static archive (.a)."""
    if not archive_path.is_file():
        raise FileNotFoundError(f"Missing static library archive: {archive_path}")
    proc = subprocess.run(
        [nm_bin, "-g", "--defined-only", str(archive_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=True,
    )
    defined: Set[str] = set()
    for line in proc.stdout.splitlines():
        parts = line.split()
        if len(parts) == 3 and parts[1] in ("T", "W", "D", "B", "R"):
            defined.add(parts[2])
    return defined


def emit_extern_decls(
    names: Sequence[str],
    skip: Set[str] = frozenset(),
    prof_syms: Set[str] = frozenset(),
) -> List[str]:
    lines: List[str] = []
    for name in sorted(names):
        if name in skip:
            continue
        if name in prof_syms:
            lines.append("#ifndef VITA_PROFILE")
            lines.append(f"extern void {name}(void);")
            lines.append("#endif")
        else:
            lines.append(f"extern void {name}(void);")
    return lines


def generate_vitalibs_c(
    sdl3_req: Sequence[str],
    sdl3_avail: Set[str],
    img_req: Sequence[str],
    img_avail: Set[str],
    gl_req: Sequence[str],
    gl_avail: Set[str],
    mixer_req: Optional[Sequence[str]] = None,
    mixer_avail: Optional[Set[str]] = None,
) -> Tuple[str, Dict[str, Dict[str, int]]]:
    """Generate the full C source for vitalibs.c plus coverage statistics."""
    stats: Dict[str, Dict[str, int]] = {}

    def classify(
        req: Sequence[str],
        avail: Set[str],
        custom_map: Optional[Dict[str, Tuple[str, str]]] = None,
        override_direct: Optional[Dict[str, Tuple[str, str]]] = None,
    ) -> Tuple[List[str], List[Tuple[str, str, str]], Dict[str, int]]:
        direct_syms: List[str] = []
        entries: List[Tuple[str, str, str]] = []  # (sym_name, c_expr, comment)
        n_direct = 0
        n_custom = 0
        n_stub = 0
        for sym in sorted(req):
            if override_direct and sym in override_direct:
                # Still link the real symbol if present, but dispatch to wrapper
                if sym in avail:
                    direct_syms.append(sym)
                expr, note = override_direct[sym]
                entries.append((sym, expr, note))
                n_direct += 1
            elif sym in avail:
                direct_syms.append(sym)
                entries.append((sym, f"(void *)(uintptr_t)&{sym}", ""))
                n_direct += 1
            elif custom_map and sym in custom_map:
                fn, note = custom_map[sym]
                entries.append((sym, f"(void *)(uintptr_t)&{fn}", note))
                n_custom += 1
            else:
                entries.append((sym, "(void *)(uintptr_t)&vita_noop_stub", "missing stub"))
                n_stub += 1
        return direct_syms, entries, {
            "total": len(req),
            "direct": n_direct,
            "custom": n_custom,
            "stub": n_stub,
        }

    sdl3_direct, sdl3_entries, stats["SDL3"] = classify(sdl3_req, sdl3_avail)
    img_direct, img_entries, stats["SDL3_image"] = classify(img_req, img_avail)
    gl_direct, gl_entries, stats["GL3"] = classify(
        gl_req,
        gl_avail,
        custom_map=CUSTOM_GL_SHIMS,
        override_direct={
            "vglGetProcAddress": ("(void *)(uintptr_t)&vita_gl_get_proc_address", "wrapper"),
            **{sym: (f"(void *)(uintptr_t)&{fn}", note) for sym, (fn, note) in FBO0_GL_WRAPPERS.items()},
        },
    )

    mixer_direct: List[str] = []
    mixer_entries: List[Tuple[str, str, str]] = []
    if mixer_req is not None and mixer_avail is not None:
        mixer_direct, mixer_entries, stats["SDL3_mixer"] = classify(mixer_req, mixer_avail)

    out: List[str] = []
    w = out.append

    w("// AUTO-GENERATED by vita/gen_symtab.py — do not hand-edit symbol tables.")
    w("// Static library/symbol lookup for fpcvalkyrie's vlibrary.TLibrary on PS Vita.")
    w("// Vita has no dlopen(); TLibrary.Load/Get delegate here instead.")
    w("//")
    w("// Build modes:")
    w("//   -DVITA_HEADLESS       : Phase 1 headless build (no SDL3 / SDL3_image / vitaGL)")
    w("//   (default)             : Phase 2 graphics build (SDL3 + SDL3_image + vitaGL)")
    w("//   -DVITA_USE_SDL3_MIXER : Phase 3 audio hook (enables Handle 4 for SDL3_mixer)")
    w("//")
    mixer_cov = ""
    if "SDL3_mixer" in stats:
        mixer_cov = f", SDL3_mixer={stats['SDL3_mixer']['direct']}/{stats['SDL3_mixer']['total']}"
    w(
        f"// Symbol coverage: SDL3={stats['SDL3']['direct']}/{stats['SDL3']['total']}, "
        f"SDL3_image={stats['SDL3_image']['direct']}/{stats['SDL3_image']['total']}, "
        f"GL3={stats['GL3']['direct']}/{stats['GL3']['total']} direct "
        f"(+{stats['GL3']['custom']} shimmed/logged, +{stats['GL3']['stub']} no-op stubs)"
        f"{mixer_cov}"
    )
    w("#include <stddef.h>")
    w("#include <stdint.h>")
    w("#include <string.h>")
    w("#include <psp2/kernel/clib.h>")
    w("#include \"vitalog.h\"")
    w("")
    w("enum {")
    w("    VITA_LIB_NONE       = 0,")
    w("    VITA_LIB_SDL3       = 1,")
    w("    VITA_LIB_SDL3_IMAGE = 2,")
    w("    VITA_LIB_GL         = 3,")
    w("    VITA_LIB_SDL3_MIXER = 4")
    w("};")
    w("")
    w("typedef struct {")
    w("    const char *name;")
    w("    void *addr;")
    w("} vita_sym_t;")
    w("")
    w("static int has_substr_ci(const char *hay, const char *needle) {")
    w("    if (!hay || !needle) return 0;")
    w("    size_t nlen = strlen(needle);")
    w("    for (; *hay; ++hay) {")
    w("        size_t i = 0;")
    w("        while (i < nlen && hay[i]) {")
    w("            char a = hay[i];")
    w("            char b = needle[i];")
    w("            if (a >= 'A' && a <= 'Z') a = (char)(a + 32);")
    w("            if (b >= 'A' && b <= 'Z') b = (char)(b + 32);")
    w("            if (a != b) break;")
    w("            ++i;")
    w("        }")
    w("        if (i == nlen) return 1;")
    w("    }")
    w("    return 0;")
    w("}")
    w("")
    w("#ifndef VITA_HEADLESS")
    w("#include <psp2/apputil.h>")
    w("#include <psp2/common_dialog.h>")
    w("#include <psp2/display.h>")
    w("#include <psp2/ime_dialog.h>")
    w("#include <psp2/io/fcntl.h>")
    w("#include <psp2/io/stat.h>")
    w("#include <psp2/kernel/processmgr.h>")
    w("#include <psp2/kernel/sysmem.h>")
    w("#include <psp2/power.h>")
    w("#include <malloc.h>")
    w("#include <stdio.h>")
    w("#include \"vitaperf.h\"")
    w("#ifdef VITA_PROFILE")
    w("#include \"vitaprof.h\"")
    w("#endif")
    w("")
    w("static void *sym_lookup(const vita_sym_t *table, size_t count, const char *sym) {")
    w("    size_t lo = 0, hi = count;")
    w("    while (lo < hi) {")
    w("        size_t mid = lo + ((hi - lo) >> 1);")
    w("        int cmp = strcmp(table[mid].name, sym);")
    w("        if (cmp == 0) return table[mid].addr;")
    w("        if (cmp < 0) lo = mid + 1;")
    w("        else hi = mid;")
    w("    }")
    w("    return NULL;")
    w("}")
    w("")
    w("// Safe generic no-op stub for unused symbols required to be non-NULL by loaders.")
    w("// Returning uint64_t 0 clears both r0 and r1 on ARM EABIHF, safely covering")
    w("// void, GLboolean, GLenum, GLint, GLuint, pointers, and 64-bit integer returns.")
    w("static uint64_t vita_noop_stub(void) {")
    w("    return 0;")
    w("}")
    w("")
    w("static int32_t vita_gl_ret_neg1_stub(void) {")
    w("    return -1;")
    w("}")
    w("")
    w("// ---------------------------------------------------------------------------")
    w("// Direct vitaGL prototypes called by shims and VitaGL lifecycle helpers")
    w("// ---------------------------------------------------------------------------")
    w("#include <vitashark.h>")
    w("#ifndef GL_TRUE")
    w("#define GL_TRUE 1")
    w("#endif")
    w("")
    w("extern void *vglGetProcAddress(const char *name);")
    w("extern void vglSetupRuntimeShaderCompiler(shark_opt opt_level, int32_t use_fastmath,")
    w("                                          int32_t use_fastprecision, int32_t use_fastint);")
    w("extern void vglUseVramForUSSE(unsigned char usage);")
    w("extern unsigned char vglInitWithCustomThreshold(int pool_size, int width, int height,")
    w("                                                int ram_threshold, int cdram_threshold,")
    w("                                                int phycont_threshold, int cdlg_threshold,")
    w("                                                SceGxmMultisampleMode msaa);")
    w("extern void vglSwapBuffers(unsigned char has_commondialog);")
    w("extern void vglWaitVblankStart(unsigned char enable);")
    w("extern void glEnable(unsigned int cap);")
    w("extern void glDisable(unsigned int cap);")
    w("extern unsigned char glIsEnabled(unsigned int cap);")
    w("")
    w("// Boot loading screen (vitaboot.c); replaces vitaGL's built-in splashscreen.")
    w("extern void vita_boot_screen_show(void);")
    w("")
    w("// Local PS Vita trophies (vitatrophy.c): SceNpTrophySetupDialog runs before the boot screen.")
    w("extern void vita_trophies_init(void);")
    w("")
    w("// VitaGL lifecycle helpers for vsdlio.pas (VitaSDK's libSDL3.a has no GL backend).")
    w("static int g_vita_gl_inited = 0;")
    w("")
    w("int vita_gl_init(int width, int height) {")
    w("    if (g_vita_gl_inited) return 1;")
    w("    if (width <= 0) width = 960;")
    w("    if (height <= 0) height = 544;")
    w("")
    w("    SceAppUtilInitParam app_init;")
    w("    SceAppUtilBootParam app_boot;")
    w("    sceClibMemset(&app_init, 0, sizeof(app_init));")
    w("    sceClibMemset(&app_boot, 0, sizeof(app_boot));")
    w("    sceAppUtilInit(&app_init, &app_boot);")
    w("")
    w("    SceCommonDialogConfigParam cdlg_param;")
    w("    sceCommonDialogConfigParamInit(&cdlg_param);")
    w("    sceCommonDialogSetConfigParam(&cdlg_param);")
    w("")
    w("    // Boost PS Vita clocks to max safe handheld frequencies for faster Lua/WAD boot & 60 FPS.")
    w("    scePowerSetArmClockFrequency(444);")
    w("    scePowerSetBusClockFrequency(222);")
    w("    scePowerSetGpuClockFrequency(222);")
    w("    scePowerSetGpuXbarClockFrequency(166);")
    w("")
    w("    vglSetupRuntimeShaderCompiler(SHARK_OPT_FAST, SHARK_ENABLE, SHARK_ENABLE, SHARK_ENABLE);")
    w("    vglUseVramForUSSE(GL_TRUE);")
    w("    vglWaitVblankStart(GL_TRUE);")
    w("    // NOTE: vglInitWithCustomThreshold returns GL_TRUE ONLY if width/height exceeded display max")
    w("    // and got clamped, and GL_FALSE (0) on normal native-resolution success.")
    w("    // Leave 32 MB LPDDR, 8 MB CDRAM, 8 MB PHYCONT, 10 MB CDLG free for system/plugins")
    w("    // (e.g. vitacompanion screenshots, shell overlays, dialogs, audio).")
    w("    unsigned char clamped = vglInitWithCustomThreshold(")
    w("        0x100000, width, height,")
    w("        32 * 1024 * 1024, 8 * 1024 * 1024, 8 * 1024 * 1024, 10 * 1024 * 1024,")
    w("        SCE_GXM_MULTISAMPLE_NONE);")
    w("    g_vita_gl_inited = 1;")
    w("    vita_log_printf(\"[vitalibs] vitaGL initialized (%dx%d, clamped=%u)\\n\", width, height, (unsigned)clamped);")
    w("    // Trophy setup dialog first, so the boot screen painted next stays up for the whole WAD load.")
    w("    vita_trophies_init();")
    w("    vita_boot_screen_show();")
    w("    return 1;")
    w("}")
    w("")
    w("static unsigned int g_vita_swap_count = 0;")
    w("")
    w("static void vita_maybe_capture_shot(void) {")
    w("    static const char *req_path = \"ux0:data/jhc/capture_shot.req\";")
    w("    SceIoStat st;")
    w("    if (sceIoGetstat(req_path, &st) < 0) return;")
    w("    sceIoRemove(req_path);")
    w("")
    w("    SceDisplayFrameBuf fb;")
    w("    sceClibMemset(&fb, 0, sizeof(fb));")
    w("    fb.size = sizeof(fb);")
    w("    if (sceDisplayGetFrameBuf(&fb, SCE_DISPLAY_SETBUF_NEXTFRAME) >= 0 && fb.base && fb.width > 0 && fb.height > 0) {")
    w("        SceUID fd = sceIoOpen(\"ux0:data/jhc/real_shot.ppm\", SCE_O_WRONLY | SCE_O_CREAT | SCE_O_TRUNC, 0777);")
    w("        if (fd >= 0) {")
    w("            char hdr[64];")
    w("            int hlen = snprintf(hdr, sizeof(hdr), \"P6\\n%u %u\\n255\\n\", fb.width, fb.height);")
    w("            if (hlen > 0) sceIoWrite(fd, hdr, hlen);")
    w("            unsigned char row[960 * 3];")
    w("            unsigned int w = fb.width <= 960 ? fb.width : 960;")
    w("            const uint32_t *base = (const uint32_t *)fb.base;")
    w("            for (unsigned int y = 0; y < fb.height; ++y) {")
    w("                const uint32_t *src = base + (size_t)y * fb.pitch;")
    w("                unsigned char *dst = row;")
    w("                for (unsigned int x = 0; x < w; ++x) {")
    w("                    uint32_t px = src[x];")
    w("                    *dst++ = (unsigned char)(px & 0xFFu);")
    w("                    *dst++ = (unsigned char)((px >> 8) & 0xFFu);")
    w("                    *dst++ = (unsigned char)((px >> 16) & 0xFFu);")
    w("                }")
    w("                sceIoWrite(fd, row, (int)(w * 3));")
    w("            }")
    w("            sceIoClose(fd);")
    w("        }")
    w("    }")
    w("")
    w("    SceKernelFreeMemorySizeInfo mem;")
    w("    sceClibMemset(&mem, 0, sizeof(mem));")
    w("    mem.size = sizeof(mem);")
    w("    sceKernelGetFreeMemorySize(&mem);")
    w("    struct mallinfo mi = mallinfo();")
    w("    SceUID mfd = sceIoOpen(\"ux0:data/jhc/memstats.txt\", SCE_O_WRONLY | SCE_O_CREAT | SCE_O_TRUNC, 0777);")
    w("    if (mfd >= 0) {")
    w("        char buf[512];")
    w("        int n = snprintf(buf, sizeof(buf),")
    w("            \"swap_count=%u\\nfb=%ux%u pitch=%u fmt=0x%x\\n\"")
    w("            \"free_user=%d\\nfree_cdram=%d\\nfree_phycont=%d\\n\"")
    w("            \"heap_arena=%d\\nheap_used=%d\\nheap_free=%d\\n\",")
    w("            g_vita_swap_count, fb.width, fb.height, fb.pitch, fb.pixelformat,")
    w("            mem.size_user, mem.size_cdram, mem.size_phycont,")
    w("            mi.arena, mi.uordblks, mi.fordblks);")
    w("        if (n > 0) sceIoWrite(mfd, buf, n);")
    w("        sceIoClose(mfd);")
    w("    }")
    w("}")
    w("")
    w("void vita_gl_swap(void) {")
    w("    if (g_vita_gl_inited) {")
    w("        uint64_t swap_start = sceKernelGetProcessTimeWide();")
    w("#ifdef VITA_PROFILE")
    w("        vita_prof_begin(VPROF_VGL_SWAP);")
    w("#endif")
    w("        unsigned char has_dialog =")
    w("            (sceImeDialogGetStatus() == SCE_COMMON_DIALOG_STATUS_RUNNING) ? 1 : 0;")
    w("        vglSwapBuffers(has_dialog);")
    w("#ifdef VITA_PROFILE")
    w("        vita_prof_end(VPROF_VGL_SWAP);")
    w("#endif")
    w("        vita_perf_frame(swap_start, sceKernelGetProcessTimeWide());")
    w("        if ((++g_vita_swap_count & 31u) == 0u) {")
    w("#ifdef VITA_PROFILE")
    w("            vita_prof_begin(VPROF_CAP_STAT);")
    w("#endif")
    w("            vita_maybe_capture_shot();")
    w("#ifdef VITA_PROFILE")
    w("            vita_prof_end(VPROF_CAP_STAT);")
    w("#endif")
    w("        }")
    w("    }")
    w("}")
    w("")
    w("void vita_gl_set_vsync(int enable) {")
    w("    if (g_vita_gl_inited) {")
    w("        vglWaitVblankStart(enable ? 1 : 0);")
    w("    }")
    w("}")
    w("")
    w("// ---------------------------------------------------------------------------")
    w("// Targeted GL3 shims & logged stubs for functions absent from libvitaGL.a")
    w("// ---------------------------------------------------------------------------")
    w("static void vita_gl_shim_glEnablei(unsigned int target, unsigned int index) {")
    w("    if (index == 0) glEnable(target);")
    w("}")
    w("")
    w("static void vita_gl_shim_glDisablei(unsigned int target, unsigned int index) {")
    w("    if (index == 0) glDisable(target);")
    w("}")
    w("")
    w("static unsigned char vita_gl_shim_glIsEnabledi(unsigned int target, unsigned int index) {")
    w("    return (index == 0) ? glIsEnabled(target) : 0;")
    w("}")
    w("")
    w("static void vita_gl_stub_glDrawBuffers(int n, const unsigned int *bufs) {")
    w("    static int warned = 0;")
    w("    (void)bufs;")
    w("    if (!warned && n > 1) {")
    w("        warned = 1;")
    w("        vita_log_printf(\"[vitalibs] WARN: glDrawBuffers(n=%d) called; vitaGL has no MRT\\n\", n);")
    w("    }")
    w("}")
    w("")
    w("static void vita_gl_stub_glTexImage3D(unsigned int target, int level, int internalformat,")
    w("                                      int width, int height, int depth, int border,")
    w("                                      unsigned int format, unsigned int type, const void *data) {")
    w("    static int warned = 0;")
    w("    (void)target; (void)level; (void)internalformat; (void)border;")
    w("    (void)format; (void)type; (void)data;")
    w("    if (!warned) {")
    w("        warned = 1;")
    w("        vita_log_printf(\"[vitalibs] WARN: glTexImage3D(%dx%dx%d) unsupported in vitaGL\\n\",")
    w("                      width, height, depth);")
    w("    }")
    w("}")
    w("")
    w("static void vita_gl_stub_glTexBuffer(unsigned int target, unsigned int internalformat,")
    w("                                     unsigned int buffer) {")
    w("    static int warned = 0;")
    w("    (void)target; (void)internalformat; (void)buffer;")
    w("    if (!warned) {")
    w("        warned = 1;")
    w("        vita_log_printf(\"[vitalibs] WARN: glTexBuffer() unsupported in vitaGL\\n\");")
    w("    }")
    w("}")
    w("")
    w("static void *vita_gl_get_proc_address(const char *name);")
    w("")
    w("// ---------------------------------------------------------------------------")
    w("// Direct 960x544 FBO 0 viewport/scissor scaling (from 1280x720 logical coords)")
    w("// ---------------------------------------------------------------------------")
    w("#define VITA_LOGICAL_W 1280")
    w("#define VITA_LOGICAL_H 720")
    w("#define VITA_PHYS_W    960")
    w("#define VITA_PHYS_H    544")
    w("#ifndef GL_FRAMEBUFFER")
    w("#define GL_FRAMEBUFFER      0x8D40u")
    w("#endif")
    w("#ifndef GL_DRAW_FRAMEBUFFER")
    w("#define GL_DRAW_FRAMEBUFFER 0x8CA9u")
    w("#endif")
    w("")
    w("extern void glBindFramebuffer(unsigned int target, unsigned int framebuffer);")
    w("extern void glViewport(int x, int y, int width, int height);")
    w("extern void glScissor(int x, int y, int width, int height);")
    w("")
    w("static unsigned int s_bound_draw_fbo = 0;")
    w("")
    w("static void vita_gl_wrap_glBindFramebuffer(unsigned int target, unsigned int framebuffer) {")
    w("    if (target == GL_FRAMEBUFFER || target == GL_DRAW_FRAMEBUFFER) {")
    w("        s_bound_draw_fbo = framebuffer;")
    w("    }")
    w("#ifdef VITA_PROFILE")
    w("    vita_prof_inc_fbo();")
    w("#endif")
    w("    glBindFramebuffer(target, framebuffer);")
    w("}")
    for fn in ("glViewport", "glScissor"):
        w("")
        w(f"static void vita_gl_wrap_{fn}(int x, int y, int width, int height) {{")
        w("    if (s_bound_draw_fbo == 0) {")
        w("        x = (x * VITA_PHYS_W) / VITA_LOGICAL_W;")
        w("        y = (y * VITA_PHYS_H) / VITA_LOGICAL_H;")
        w("        if (width > 0) {")
        w("            width = (width * VITA_PHYS_W) / VITA_LOGICAL_W;")
        w("            if (width < 1) width = 1;")
        w("        }")
        w("        if (height > 0) {")
        w("            height = (height * VITA_PHYS_H) / VITA_LOGICAL_H;")
        w("            if (height < 1) height = 1;")
        w("        }")
        w("    }")
        w(f"    {fn}(x, y, width, height);")
        w("}")
    w("")
    w("#ifdef VITA_PROFILE")
    w("// ---------------------------------------------------------------------------")
    w("// Opt-in GL / SDL3 profiler wrappers (-DVITA_PROFILE)")
    w("// ---------------------------------------------------------------------------")
    w("extern void SDL_Delay(uint32_t ms);")
    w("extern void glDrawArrays(unsigned int mode, int first, int count);")
    w("extern void glBufferData(unsigned int target, int size, const void *data, unsigned int usage);")
    w("extern void glBufferSubData(unsigned int target, ptrdiff_t offset, ptrdiff_t size, const void *data);")
    w("extern void glTexSubImage2D(unsigned int target, int level, int xoffset, int yoffset,")
    w("                            int width, int height, unsigned int format, unsigned int type,")
    w("                            const void *pixels);")
    w("extern void glBlitFramebuffer(int srcX0, int srcY0, int srcX1, int srcY1,")
    w("                              int dstX0, int dstY0, int dstX1, int dstY1,")
    w("                              unsigned int mask, unsigned int filter);")
    w("extern void glClear(unsigned int mask);")
    w("extern void glUseProgram(unsigned int program);")
    w("extern void glVertexAttribPointer(unsigned int index, int size, unsigned int type,")
    w("                                  unsigned char normalized, int stride, const void *pointer);")
    w("")
    w("static void vita_prof_SDL_Delay(uint32_t ms) {")
    w("    uint64_t t0 = vita_prof_now_us();")
    w("    SDL_Delay(ms);")
    w("    uint64_t t1 = vita_prof_now_us();")
    w("    vita_prof_add_sleep((t1 >= t0) ? (t1 - t0) : 0u);")
    w("}")
    w("")
    w("static void vita_prof_glDrawArrays(unsigned int mode, int first, int count) {")
    w("    uint64_t t0 = vita_prof_now_us();")
    w("    glDrawArrays(mode, first, count);")
    w("    uint64_t t1 = vita_prof_now_us();")
    w("    vita_prof_add_draw(count > 0 ? (uint32_t)count : 0u, (t1 >= t0) ? (t1 - t0) : 0u);")
    w("}")
    w("")
    w("static void vita_prof_glBufferData(unsigned int target, int size, const void *data, unsigned int usage) {")
    w("    uint64_t t0 = vita_prof_now_us();")
    w("    glBufferData(target, size, data, usage);")
    w("    uint64_t t1 = vita_prof_now_us();")
    w("    vita_prof_add_buf(size > 0 ? (uint32_t)size : 0u, (t1 >= t0) ? (t1 - t0) : 0u);")
    w("}")
    w("")
    w("static void vita_prof_glBufferSubData(unsigned int target, ptrdiff_t offset, ptrdiff_t size, const void *data) {")
    w("    uint64_t t0 = vita_prof_now_us();")
    w("    glBufferSubData(target, offset, size, data);")
    w("    uint64_t t1 = vita_prof_now_us();")
    w("    vita_prof_add_buf(size > 0 ? (uint32_t)size : 0u, (t1 >= t0) ? (t1 - t0) : 0u);")
    w("}")
    w("")
    w("static uint32_t vita_prof_bpp(unsigned int format, unsigned int type) {")
    w("    if (type == 0x8363u || type == 0x8033u || type == 0x8034u) return 2u;")
    w("    switch (format) {")
    w("        case 0x1908u: return 4u; // GL_RGBA")
    w("        case 0x1907u: return 3u; // GL_RGB")
    w("        case 0x190Au: return 2u; // GL_LUMINANCE_ALPHA")
    w("        case 0x1906u:            // GL_ALPHA")
    w("        case 0x1909u:            // GL_LUMINANCE")
    w("        case 0x1903u: return 1u; // GL_RED")
    w("        default:      return 4u;")
    w("    }")
    w("}")
    w("")
    w("static void vita_prof_glTexSubImage2D(unsigned int target, int level, int xoffset, int yoffset,")
    w("                                      int width, int height, unsigned int format, unsigned int type,")
    w("                                      const void *pixels) {")
    w("    uint64_t t0 = vita_prof_now_us();")
    w("    glTexSubImage2D(target, level, xoffset, yoffset, width, height, format, type, pixels);")
    w("    uint64_t t1 = vita_prof_now_us();")
    w("    uint32_t bytes = (width > 0 && height > 0)")
    w("        ? (uint32_t)width * (uint32_t)height * vita_prof_bpp(format, type) : 0u;")
    w("    vita_prof_add_tex(bytes, (t1 >= t0) ? (t1 - t0) : 0u);")
    w("}")
    w("")
    w("static void vita_prof_glBlitFramebuffer(int srcX0, int srcY0, int srcX1, int srcY1,")
    w("                                        int dstX0, int dstY0, int dstX1, int dstY1,")
    w("                                        unsigned int mask, unsigned int filter) {")
    w("    uint64_t t0 = vita_prof_now_us();")
    w("    glBlitFramebuffer(srcX0, srcY0, srcX1, srcY1, dstX0, dstY0, dstX1, dstY1, mask, filter);")
    w("    uint64_t t1 = vita_prof_now_us();")
    w("    vita_prof_add_blit((t1 >= t0) ? (t1 - t0) : 0u);")
    w("}")
    w("")
    w("static void vita_prof_glClear(unsigned int mask) {")
    w("    uint64_t t0 = vita_prof_now_us();")
    w("    glClear(mask);")
    w("    uint64_t t1 = vita_prof_now_us();")
    w("    vita_prof_add_clear((t1 >= t0) ? (t1 - t0) : 0u);")
    w("}")
    w("")
    w("static void vita_prof_glUseProgram(unsigned int program) {")
    w("    vita_prof_inc_prog();")
    w("    glUseProgram(program);")
    w("}")
    w("")
    w("static void vita_prof_glVertexAttribPointer(unsigned int index, int size, unsigned int type,")
    w("                                            unsigned char normalized, int stride, const void *pointer) {")
    w("    vita_prof_inc_attrib();")
    w("    glVertexAttribPointer(index, size, type, normalized, stride, pointer);")
    w("}")
    w("#endif // VITA_PROFILE")
    w("")

    # SDL3 externs & table
    w("// ---------------------------------------------------------------------------")
    w(f"// Handle 1: SDL3 ({stats['SDL3']['direct']}/{stats['SDL3']['total']} symbols in libSDL3.a)")
    w("// ---------------------------------------------------------------------------")
    out.extend(emit_extern_decls(sdl3_direct, prof_syms=set(PROF_SDL3_WRAPPERS.keys())))
    w("")
    w("static const vita_sym_t kSDL3Table[] = {")
    for sym, expr, note in sdl3_entries:
        comment = f" // {note}" if note else ""
        if sym in PROF_SDL3_WRAPPERS and sym in sdl3_avail:
            w("#ifdef VITA_PROFILE")
            w(f'    {{ "{sym}", (void *)(uintptr_t)&{PROF_SDL3_WRAPPERS[sym]} }}, // prof wrapper')
            w("#else")
            w(f'    {{ "{sym}", {expr} }},{comment}')
            w("#endif")
        else:
            w(f'    {{ "{sym}", {expr} }},{comment}')
    w("};")
    w("")

    # SDL3_image externs & table (optional: removed in fpcvalkyrie 0_10_13)
    if img_entries:
        w("// ---------------------------------------------------------------------------")
        w(f"// Handle 2: SDL3_image ({stats['SDL3_image']['direct']}/{stats['SDL3_image']['total']} symbols in libSDL3_image.a)")
        w("// ---------------------------------------------------------------------------")
        out.extend(emit_extern_decls(img_direct))
        w("")
        w("static const vita_sym_t kSDL3ImageTable[] = {")
        for sym, expr, note in img_entries:
            comment = f" // {note}" if note else ""
            w(f'    {{ "{sym}", {expr} }},{comment}')
        w("};")
        w("")

    # GL3 / vitaGL externs & table
    w("// ---------------------------------------------------------------------------")
    w(
        f"// Handle 3: OpenGL / vitaGL ({stats['GL3']['direct']} direct in libvitaGL.a, "
        f"{stats['GL3']['custom']} shimmed/logged, {stats['GL3']['stub']} no-op stubs)"
    )
    w("// ---------------------------------------------------------------------------")
    out.extend(emit_extern_decls(gl_direct, skip=FULL_PROTO_GL_SYMS, prof_syms=set(PROF_GL_WRAPPERS.keys())))
    w("")
    w("static const vita_sym_t kGLTable[] = {")
    for sym, expr, note in gl_entries:
        comment = f" // {note}" if note else ""
        if sym in PROF_GL_WRAPPERS and sym in gl_avail:
            w("#ifdef VITA_PROFILE")
            w(f'    {{ "{sym}", (void *)(uintptr_t)&{PROF_GL_WRAPPERS[sym]} }}, // prof wrapper')
            w("#else")
            w(f'    {{ "{sym}", {expr} }},{comment}')
            w("#endif")
        else:
            w(f'    {{ "{sym}", {expr} }},{comment}')
    w("};")
    w("")
    w("static void *vita_gl_get_proc_address(const char *name) {")
    w("    if (!name) return NULL;")
    w("    void *p = sym_lookup(kGLTable, sizeof(kGLTable) / sizeof(kGLTable[0]), name);")
    w("    if (p) return p;")
    w("    p = vglGetProcAddress(name);")
    w("    if (p) return p;")
    w("    vita_log_printf(\"[vitalibs] missing GL ext symbol '%s'\\n\", name);")
    w("    return NULL;")
    w("}")
    w("")

    # Handle 4: SDL3_mixer
    w("// ---------------------------------------------------------------------------")
    if "SDL3_mixer" in stats:
        w(
            f"// Handle 4: SDL3_mixer ({stats['SDL3_mixer']['direct']}/{stats['SDL3_mixer']['total']} "
            f"symbols in libSDL3_mixer.a — guard with -DVITA_USE_SDL3_MIXER)"
        )
    else:
        w("// Handle 4: SDL3_mixer (Phase 3 audio hook — guard with -DVITA_USE_SDL3_MIXER)")
    w("// ---------------------------------------------------------------------------")
    w("#ifdef VITA_USE_SDL3_MIXER")
    if mixer_entries:
        out.extend(emit_extern_decls(mixer_direct))
        w("")
        w("static const vita_sym_t kSDL3MixerTable[] = {")
        for sym, expr, note in mixer_entries:
            comment = f" // {note}" if note else ""
            w(f'    {{ "{sym}", {expr} }},{comment}')
        w("};")
    else:
        w("// Regenerate with gen_symtab.py once libSDL3_mixer.a is built for VitaSDK.")
        w("static const vita_sym_t kSDL3MixerTable[] = {")
        w("    { \"\", NULL }")
        w("};")
    w("#endif // VITA_USE_SDL3_MIXER")
    w("#else // VITA_HEADLESS")
    w("int vita_gl_init(int width, int height) { (void)width; (void)height; return 0; }")
    w("void vita_gl_swap(void) {}")
    w("void vita_gl_set_vsync(int enable) { (void)enable; }")
    w("#endif // !VITA_HEADLESS")
    w("")

    # vita_lib_load / vita_lib_sym
    w("unsigned int vita_lib_load(const char *name) {")
    w("    if (!name) return VITA_LIB_NONE;")
    w("")
    w("    // Steam, StormLib, and FMOD are unavailable on Vita -> valkyrie uses built-in stubs.")
    w("    if (has_substr_ci(name, \"steam\") ||")
    w("        has_substr_ci(name, \"storm\") ||")
    w("        has_substr_ci(name, \"fmod\")) {")
    w("        vita_log_printf(\"[vitalibs] load '%s' -> unavailable (stub fallback)\\n\", name);")
    w("        return VITA_LIB_NONE;")
    w("    }")
    w("")
    w("#ifdef VITA_HEADLESS")
    w("    vita_log_printf(\"[vitalibs] load '%s' -> disabled in VITA_HEADLESS build\\n\", name);")
    w("    return VITA_LIB_NONE;")
    w("#else")
    w("    // Match SDL3_image and SDL3_mixer BEFORE SDL3 because their names contain \"sdl3\".")
    w("    if (has_substr_ci(name, \"sdl3_image\") || has_substr_ci(name, \"sdl_image\")) {")
    w("        vita_log_printf(\"[vitalibs] load '%s' -> handle %d (SDL3_image)\\n\", name, VITA_LIB_SDL3_IMAGE);")
    w("        return VITA_LIB_SDL3_IMAGE;")
    w("    }")
    w("    if (has_substr_ci(name, \"sdl3_mixer\") || has_substr_ci(name, \"sdl_mixer\")) {")
    w("#ifdef VITA_USE_SDL3_MIXER")
    w("        vita_log_printf(\"[vitalibs] load '%s' -> handle %d (SDL3_mixer)\\n\", name, VITA_LIB_SDL3_MIXER);")
    w("        return VITA_LIB_SDL3_MIXER;")
    w("#else")
    w("        vita_log_printf(\"[vitalibs] load '%s' -> SDL3_mixer not enabled in this build\\n\", name);")
    w("        return VITA_LIB_NONE;")
    w("#endif")
    w("    }")
    w("    if (has_substr_ci(name, \"sdl3\")) {")
    w("        vita_log_printf(\"[vitalibs] load '%s' -> handle %d (SDL3)\\n\", name, VITA_LIB_SDL3);")
    w("        return VITA_LIB_SDL3;")
    w("    }")
    w("    if (has_substr_ci(name, \"libgl\") ||")
    w("        has_substr_ci(name, \"opengl\") ||")
    w("        has_substr_ci(name, \"vitagl\")) {")
    w("        vita_log_printf(\"[vitalibs] load '%s' -> handle %d (vitaGL)\\n\", name, VITA_LIB_GL);")
    w("        return VITA_LIB_GL;")
    w("    }")
    w("")
    w("    vita_log_printf(\"[vitalibs] load '%s' -> unknown library\\n\", name);")
    w("    return VITA_LIB_NONE;")
    w("#endif")
    w("}")
    w("")
    w("void *vita_lib_sym(unsigned int handle, const char *sym) {")
    w("    if (!sym || handle == VITA_LIB_NONE) return NULL;")
    w("#ifdef VITA_HEADLESS")
    w("    vita_log_printf(\"[vitalibs] headless missing symbol '%s' (handle=%u)\\n\", sym, handle);")
    w("    return NULL;")
    w("#else")
    w("    void *addr = NULL;")
    w("    switch (handle) {")
    w("        case VITA_LIB_SDL3:")
    w("            addr = sym_lookup(kSDL3Table, sizeof(kSDL3Table) / sizeof(kSDL3Table[0]), sym);")
    w("            break;")
    if img_entries:
        w("        case VITA_LIB_SDL3_IMAGE:")
        w("            addr = sym_lookup(kSDL3ImageTable, sizeof(kSDL3ImageTable) / sizeof(kSDL3ImageTable[0]), sym);")
        w("            break;")
    w("        case VITA_LIB_GL:")
    w("            addr = vita_gl_get_proc_address(sym);")
    w("            break;")
    w("#ifdef VITA_USE_SDL3_MIXER")
    w("        case VITA_LIB_SDL3_MIXER:")
    w("            addr = sym_lookup(kSDL3MixerTable, sizeof(kSDL3MixerTable) / sizeof(kSDL3MixerTable[0]), sym);")
    w("            break;")
    w("#endif")
    w("        default:")
    w("            break;")
    w("    }")
    w("    if (!addr) {")
    w("        vita_log_printf(\"[vitalibs] missing symbol '%s' (handle=%u)\\n\", sym, handle);")
    w("    }")
    w("    return addr;")
    w("#endif")
    w("}")
    w("")

    return "\n".join(out), stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate vita/vitalibs.c from fpcvalkyrie libs and VitaSDK .a archives.")
    parser.add_argument(
        "--valkyrie-libs",
        type=pathlib.Path,
        default=pathlib.Path("/w/fpcvalkyrie-jhc/libs"),
        help="Path to fpcvalkyrie-jhc/libs directory",
    )
    parser.add_argument(
        "--vitasdk-lib",
        type=pathlib.Path,
        default=pathlib.Path(os.environ.get("VITASDK", "/usr/local/vitasdk")) / "arm-vita-eabi" / "lib",
        help="Path to $VITASDK/arm-vita-eabi/lib directory",
    )
    parser.add_argument(
        "--mixer-lib",
        type=pathlib.Path,
        default=pathlib.Path("/w/sdl3mixer-vita/libSDL3_mixer.a"),
        help="Path to static libSDL3_mixer.a archive (falls back to --vitasdk-lib/libSDL3_mixer.a)",
    )
    parser.add_argument(
        "--nm",
        default="arm-vita-eabi-nm",
        help="Path to arm-vita-eabi-nm binary",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=pathlib.Path,
        default=pathlib.Path("vitalibs.c"),
        help="Output C file path (default: vitalibs.c)",
    )
    args = parser.parse_args()

    sdl3_req = parse_pas_symbols(args.valkyrie_libs, ["vsdl3library.pas"])
    img_pas = args.valkyrie_libs / "vsdl3imagelibrary.pas"
    img_req = parse_pas_symbols(args.valkyrie_libs, ["vsdl3imagelibrary.pas"]) if img_pas.is_file() else []
    gl_req = parse_pas_symbols(
        args.valkyrie_libs,
        ["vgl3library.pas", "vgl15calls.inc", "vgl21calls.inc", "vgl33calls.inc"],
        exclude=NON_VITA_GL_SYMS,
    )

    sdl3_avail = dump_archive_symbols(args.nm, args.vitasdk_lib / "libSDL3.a")
    img_avail = dump_archive_symbols(args.nm, args.vitasdk_lib / "libSDL3_image.a") if img_req else set()
    gl_avail = dump_archive_symbols(args.nm, args.vitasdk_lib / "libvitaGL.a")

    mixer_req: Optional[List[str]] = None
    mixer_avail: Optional[Set[str]] = None
    mixer_archive = args.mixer_lib
    if not mixer_archive.is_file():
        fallback_mixer = args.vitasdk_lib / "libSDL3_mixer.a"
        if fallback_mixer.is_file():
            mixer_archive = fallback_mixer
    if mixer_archive.is_file() and (args.valkyrie_libs / "vsdl3mixerlibrary.pas").is_file():
        mixer_req = parse_pas_symbols(args.valkyrie_libs, ["vsdl3mixerlibrary.pas"])
        mixer_avail = dump_archive_symbols(args.nm, mixer_archive)

    source, stats = generate_vitalibs_c(
        sdl3_req=sdl3_req,
        sdl3_avail=sdl3_avail,
        img_req=img_req,
        img_avail=img_avail,
        gl_req=gl_req,
        gl_avail=gl_avail,
        mixer_req=mixer_req,
        mixer_avail=mixer_avail,
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(source, encoding="utf-8", newline="\n")

    for lib, s in stats.items():
        print(
            f"[gen_symtab] {lib}: {s['direct']}/{s['total']} direct, "
            f"{s['custom']} custom/logged, {s['stub']} no-op stubs"
        )
    print(f"[gen_symtab] Wrote {args.output} ({len(source.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
