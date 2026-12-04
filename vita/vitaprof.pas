{ Thin Pascal bindings for the opt-in jhc-vita microsecond profiler (vitaprof.c).
  Only referenced under $IFDEF VITA_PROFILE; completely excluded from normal builds. }
unit vitaprof;

{$mode objfpc}{$H+}

interface

const
  VPROF_FRAME_WORK  = 0;
  VPROF_INTER_FRAME = 1;
  VPROF_VTIG_HUD    = 2;
  VPROF_GL_CLEAR    = 3;
  VPROF_SMAP_UPD    = 4;
  VPROF_SMAP_LIGHT  = 5;
  VPROF_SMAP_TERR   = 6;
  VPROF_SMAP_DECOBJ = 7;
  VPROF_PARTICLES   = 8;
  VPROF_SMAP_DRAW   = 9;
  VPROF_INT2FLT     = 10;
  VPROF_BUF_DATA    = 11;
  VPROF_QUAD_REN    = 12;
  VPROF_AUDIO_LAY   = 13;
  VPROF_CONSOLE     = 14;
  VPROF_BLIT_FB     = 15;
  VPROF_VGL_SWAP    = 16;
  VPROF_CAP_STAT    = 17;

procedure vita_prof_begin(id: LongInt); cdecl; external name 'vita_prof_begin';
procedure vita_prof_end(id: LongInt); cdecl; external name 'vita_prof_end';
procedure vita_prof_frame_begin; cdecl; external name 'vita_prof_frame_begin';
procedure vita_prof_frame_end; cdecl; external name 'vita_prof_frame_end';
procedure vita_prof_mark(tag: PChar); cdecl; external name 'vita_prof_mark';
procedure vita_prof_flush; cdecl; external name 'vita_prof_flush';

procedure VProfBegin(id: LongInt); inline;
procedure VProfEnd(id: LongInt); inline;
procedure VProfFrameBegin; inline;
procedure VProfFrameEnd; inline;
procedure VProfMark(tag: PChar); inline;

implementation

procedure VProfBegin(id: LongInt); inline;
begin
  vita_prof_begin(id);
end;

procedure VProfEnd(id: LongInt); inline;
begin
  vita_prof_end(id);
end;

procedure VProfFrameBegin; inline;
begin
  vita_prof_frame_begin;
end;

procedure VProfFrameEnd; inline;
begin
  vita_prof_frame_end;
end;

procedure VProfMark(tag: PChar); inline;
begin
  vita_prof_mark(tag);
end;

end.
