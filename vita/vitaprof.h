// Microsecond CPU/GPU/IO profiler for jhc-vita (opt-in via -DVITA_PROFILE).
// Zero per-frame heap allocations; flushes structured summaries every 60 frames
// to ux0:data/jhc/perf.log.
#ifndef VITA_PROF_H
#define VITA_PROF_H

#include <stdint.h>

enum {
    VPROF_FRAME_WORK  = 0,  // TIO.FullUpdate entry -> exit
    VPROF_INTER_FRAME = 1,  // FullUpdate exit -> next FullUpdate entry
    VPROF_VTIG_HUD    = 2,  // drlio.pas VTIG_Clear + DrawHud
    VPROF_GL_CLEAR    = 3,  // vsdlio.pas PreUpdate FVirtualFB bind + glClear
    VPROF_SMAP_UPD    = 4,  // drlgfxio.pas FSpriteMap.Update
    VPROF_SMAP_LIGHT  = 5,  // drlspritemap.pas UpdateLightMap
    VPROF_SMAP_TERR   = 6,  // drlspritemap.pas PushTerrain
    VPROF_SMAP_DECOBJ = 7,  // drlspritemap.pas PushDecals + PushObjects
    VPROF_PARTICLES   = 8,  // drlgfxio.pas FAnimations + Particles
    VPROF_SMAP_DRAW   = 9,  // drlgfxio.pas FSpriteMap.Draw
    VPROF_INT2FLT     = 10, // vgldrawarrays.pas GL_INT -> GL_FLOAT loop
    VPROF_BUF_DATA    = 11, // vgldrawarrays.pas glBufferData calls
    VPROF_QUAD_REN    = 12, // drlgfxio.pas FQuadRenderer.Render calls
    VPROF_AUDIO_LAY   = 13, // drlio.pas/vio.pas FAudio.Update + FLayers.Update
    VPROF_CONSOLE     = 14, // vglconsole.pas TGLConsoleRenderer.Update
    VPROF_BLIT_FB     = 15, // vsdlio.pas glBlitFramebuffer 1280x720 -> 960x544
    VPROF_VGL_SWAP    = 16, // vitalibs.c sceImeDialogGetStatus + vglSwapBuffers
    VPROF_CAP_STAT    = 17, // vitalibs.c vita_maybe_capture_shot
    VPROF_BLOOM_EMIT  = 18, // drlspritemapbase.pas RenderBloom emissive pre-pass
    VPROF_BLOOM_BLUR  = 19, // drlspritemapbase.pas RenderBloom H+V blur
    VPROF_BLOOM_COMP  = 20, // drlspritemapbase.pas CompositeBloom
    VPROF_SPR_DRAW    = 21, // drlspritemapbase.pas FSpriteEngine.Draw (main scene)
    VPROF_TERR_WALL   = 22, // drlspritemap.pas PushTerrain: PushWallDebrisTerrain
    VPROF_TERR_FLUID  = 23, // drlspritemap.pas PushTerrain: PushFluidTerrain
    VPROF_TERR_PLAIN  = 24, // drlspritemap.pas PushTerrain: base sprite push (plain/flow/multi)
    VPROF_TERR_RB     = 25, // drlspritemap.pas terrain cache rebuild (count; reasons below)
    VPROF_RB_VIEW     = 26, //   visible rect or grid changed
    VPROF_RB_LIGHT    = 27, //   light map changed
    VPROF_RB_MAP      = 28, //   per-tile map/explored state changed
    VPROF_RB_FLOW     = 29, //   fluid flow shift changed
    VPROF_RB_ANIM     = 30, //   animated deco frame changed
    VPROF_SLOT_COUNT  = 31
};

// Exported C API (also called from Pascal via vita/vitaprof.pas)
void vita_prof_begin(int id);
void vita_prof_end(int id);
void vita_prof_frame_begin(void);
void vita_prof_frame_end(void);
void vita_prof_mark(const char *tag);
void vita_prof_flush(void);

// Internal C counter hooks for wrapped GL / SDL / FS calls
uint64_t vita_prof_now_us(void);
void vita_prof_add_draw(uint32_t verts, uint64_t us);
void vita_prof_add_buf(uint32_t bytes, uint64_t us);
void vita_prof_add_tex(uint32_t bytes, uint64_t us);
void vita_prof_inc_fbo(void);
void vita_prof_inc_prog(void);
void vita_prof_inc_attrib(void);
void vita_prof_add_clear(uint64_t us);
void vita_prof_add_blit(uint64_t us);
void vita_prof_add_sleep(uint64_t us);
void vita_prof_add_read(uint32_t bytes, uint64_t us);

#endif // VITA_PROF_H
