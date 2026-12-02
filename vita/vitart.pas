{ Minimal runtime glue so FPC's arm-embedded RTL runs as a Vita app:
  - heap via newlib malloc (embedded RTL has no default heap)
  - Output/StdOut/ErrOutput -> sceClibPrintf + ux0:data/jhc/stdout.log
  Must be the first unit in the program's uses clause. }
unit vitart;

{$mode objfpc}

interface

procedure LogLine(const s: AnsiString);

implementation

{ heapmgr is listed so its initialization (which installs FPC's fixed-size
  embedded heap, 0 bytes by default; sysutils depends on it) runs BEFORE ours
  and we get the last word with the malloc-backed manager. }
uses heapmgr, consoleio;

function c_malloc(size: PtrUInt): Pointer; cdecl; external name 'malloc';
procedure c_free(p: Pointer); cdecl; external name 'free';
function c_realloc(p: Pointer; size: PtrUInt): Pointer; cdecl; external name 'realloc';
function c_calloc(n, size: PtrUInt): Pointer; cdecl; external name 'calloc';
function sceClibPrintf(fmt: PChar): LongInt; cdecl; varargs; external name 'sceClibPrintf';
function c_fopen(path, mode: PChar): Pointer; cdecl; external name 'fopen';
function c_fputs(s: PChar; f: Pointer): LongInt; cdecl; external name 'fputs';
function c_fflush(f: Pointer): LongInt; cdecl; external name 'fflush';
function c_mkdir(path: PChar; mode: LongWord): LongInt; cdecl; external name 'mkdir';

{ The embedded system unit never installs a thread manager, leaving the table
  nil; sysutils (TEncoding) calls InitCriticalSection through it during init.
  Single-threaded no-op manager for now. A real port needs one backed by
  SceKernel threads/mutexes (sceKernelCreateThread, SceKernelLwMutex). }
procedure TM_CSNop(var cs); begin end;
function TM_CSTry(var cs): LongInt; begin Result := 1; end;
function TM_ThreadId: TThreadID; begin Result := TThreadID(1); end;
procedure TM_Switch; begin end;
function TM_Begin(sa: Pointer; stacksize: PtrUInt; ThreadFunction: TThreadFunc;
  p: Pointer; creationFlags: DWord; var ThreadId: TThreadID): TThreadID;
begin
  ThreadId := TThreadID(0);
  Result := TThreadID(0);
end;
function TM_RTLEventCreate: PRTLEvent; begin Result := PRTLEvent(-1); end;
procedure TM_RTLEventNop(AEvent: PRTLEvent); begin end;
procedure TM_RTLEventTimeout(AEvent: PRTLEvent; timeout: LongInt); begin end;
function TM_True: Boolean; begin Result := True; end;
function TM_BasicEventCreate(EventAttributes: Pointer; AManualReset, InitialState: Boolean;
  const Name: AnsiString): PEventState;
begin
  Result := PEventState(-1);
end;
procedure TM_BasicEventNop(state: PEventState); begin end;
function TM_BasicEventWaitFor(timeout: Cardinal; state: PEventState; FUseComWait: Boolean = False): LongInt;
begin
  Result := 0; { wrSignaled }
end;

{ ---- Ansi* string routines: the embedded RTL leaves these nil in the
  unicode string manager (AnsiCompareText, TStringList.Sort, AnsiUpperCase...).
  ASCII-only implementations; fine for DRL's English text. ---- }
function UpC(c: Char): Char; inline;
begin
  if (c >= 'a') and (c <= 'z') then Result := Chr(Ord(c) - 32) else Result := c;
end;

function LoC(c: Char): Char; inline;
begin
  if (c >= 'A') and (c <= 'Z') then Result := Chr(Ord(c) + 32) else Result := c;
end;

function CmpBuf(p1, p2: PChar; l1, l2: SizeInt; ci: Boolean): PtrInt;
var
  i, n: SizeInt;
  c1, c2: Char;
begin
  if l1 < l2 then n := l1 else n := l2;
  for i := 0 to n - 1 do
  begin
    c1 := p1[i]; c2 := p2[i];
    if ci then begin c1 := UpC(c1); c2 := UpC(c2); end;
    if c1 <> c2 then
      Exit(PtrInt(Ord(c1)) - PtrInt(Ord(c2)));
  end;
  Result := l1 - l2;
end;

function PLen(p: PChar; MaxLen: PtrUInt): SizeInt;
begin
  Result := 0;
  if p <> nil then
    while (PtrUInt(Result) < MaxLen) and (p[Result] <> #0) do Inc(Result);
end;

function SM_Upper(const s: AnsiString): AnsiString;
var i: SizeInt;
begin
  Result := s; UniqueString(Result);
  for i := 1 to Length(Result) do Result[i] := UpC(Result[i]);
end;

function SM_Lower(const s: AnsiString): AnsiString;
var i: SizeInt;
begin
  Result := s; UniqueString(Result);
  for i := 1 to Length(Result) do Result[i] := LoC(Result[i]);
end;

function SM_CompareStr(const S1, S2: AnsiString): PtrInt;
begin
  Result := CmpBuf(PChar(S1), PChar(S2), Length(S1), Length(S2), False);
end;

function SM_CompareText(const S1, S2: AnsiString): PtrInt;
begin
  Result := CmpBuf(PChar(S1), PChar(S2), Length(S1), Length(S2), True);
end;

function SM_StrComp(S1, S2: PChar): PtrInt;
begin
  Result := CmpBuf(S1, S2, PLen(S1, High(PtrUInt)), PLen(S2, High(PtrUInt)), False);
end;

function SM_StrIComp(S1, S2: PChar): PtrInt;
begin
  Result := CmpBuf(S1, S2, PLen(S1, High(PtrUInt)), PLen(S2, High(PtrUInt)), True);
end;

function SM_StrLComp(S1, S2: PChar; MaxLen: PtrUInt): PtrInt;
begin
  Result := CmpBuf(S1, S2, PLen(S1, MaxLen), PLen(S2, MaxLen), False);
end;

function SM_StrLIComp(S1, S2: PChar; MaxLen: PtrUInt): PtrInt;
begin
  Result := CmpBuf(S1, S2, PLen(S1, MaxLen), PLen(S2, MaxLen), True);
end;

function SM_StrLower(Str: PChar): PChar;
var p: PChar;
begin
  Result := Str; p := Str;
  if p <> nil then
    while p^ <> #0 do begin p^ := LoC(p^); Inc(p); end;
end;

function SM_StrUpper(Str: PChar): PChar;
var p: PChar;
begin
  Result := Str; p := Str;
  if p <> nil then
    while p^ <> #0 do begin p^ := UpC(p^); Inc(p); end;
end;

procedure SM_Unicode2AnsiMove(source: PUnicodeChar; var dest: RawByteString; cp: TSystemCodePage; len: SizeInt);
var
  i: SizeInt;
  u: UnicodeString;
begin
  if len <= 0 then begin dest := ''; Exit; end;
  if cp = CP_UTF8 then
  begin
    SetLength(u, len);
    Move(source^, u[1], len * SizeOf(UnicodeChar));
    dest := UTF8Encode(u);
    SetCodePage(dest, CP_UTF8, False);
    Exit;
  end;
  SetLength(dest, len);
  for i := 1 to len do
    if Ord(source[i - 1]) < 256 then
      dest[i] := Char(Ord(source[i - 1]))
    else
      dest[i] := '?';
  SetCodePage(dest, cp, False);
end;

procedure SM_Ansi2UnicodeMove(source: PChar; cp: TSystemCodePage; var dest: UnicodeString; len: SizeInt);
var
  i: SizeInt;
  s: RawByteString;
begin
  if len <= 0 then begin dest := ''; Exit; end;
  if cp = CP_UTF8 then
  begin
    SetLength(s, len);
    Move(source^, s[1], len);
    dest := UTF8Decode(s);
    Exit;
  end;
  SetLength(dest, len);
  for i := 1 to len do
    dest[i] := UnicodeChar(Ord(source[i - 1]));
end;

procedure SM_Ansi2WideMove(source: PChar; cp: TSystemCodePage; var dest: WideString; len: SizeInt);
var
  u: UnicodeString;
begin
  SM_Ansi2UnicodeMove(source, cp, u, len);
  dest := u;
end;

function SM_UpperUnicode(const S: UnicodeString): UnicodeString;
var i: SizeInt;
begin
  Result := S; UniqueString(Result);
  for i := 1 to Length(Result) do
    if (Result[i] >= 'a') and (Result[i] <= 'z') then
      Result[i] := UnicodeChar(Ord(Result[i]) - 32);
end;

function SM_LowerUnicode(const S: UnicodeString): UnicodeString;
var i: SizeInt;
begin
  Result := S; UniqueString(Result);
  for i := 1 to Length(Result) do
    if (Result[i] >= 'A') and (Result[i] <= 'Z') then
      Result[i] := UnicodeChar(Ord(Result[i]) + 32);
end;

function SM_UpperWide(const S: WideString): WideString;
begin
  Result := SM_UpperUnicode(S);
end;

function SM_LowerWide(const S: WideString): WideString;
begin
  Result := SM_LowerUnicode(S);
end;

function SM_CompareUnicode(const s1, s2: UnicodeString; Options: TCompareOptions): PtrInt;
var
  i, n: SizeInt;
  c1, c2: Word;
  ci: Boolean;
begin
  ci := coIgnoreCase in Options;
  if Length(s1) < Length(s2) then n := Length(s1) else n := Length(s2);
  for i := 1 to n do
  begin
    c1 := Ord(s1[i]); c2 := Ord(s2[i]);
    if ci then
    begin
      if (c1 >= Ord('a')) and (c1 <= Ord('z')) then Dec(c1, 32);
      if (c2 >= Ord('a')) and (c2 <= Ord('z')) then Dec(c2, 32);
    end;
    if c1 <> c2 then Exit(PtrInt(c1) - PtrInt(c2));
  end;
  Result := Length(s1) - Length(s2);
end;

function SM_CompareWide(const s1, s2: WideString; Options: TCompareOptions): PtrInt;
begin
  Result := SM_CompareUnicode(s1, s2, Options);
end;

function SM_CharLengthPChar(const Str: PChar): PtrInt;
begin
  Result := PLen(Str, High(PtrUInt));
end;

function SM_CodePointLength(const Str: PChar; MaxLookAhead: PtrInt): PtrInt;
begin
  if (Str = nil) or (MaxLookAhead <= 0) or (Str^ = #0) then Result := 0
  else Result := 1;
end;

procedure SM_ThreadNop;
begin
end;

function SM_GetStdCP(const stdcp: TStandardCodePageEnum): TSystemCodePage;
begin
  Result := DefaultSystemCodePage;
end;

procedure InstallStringManager;
var
  m: TUnicodeStringManager;
begin
  GetUnicodeStringManager(m);
  if m.Wide2AnsiMoveProc = nil then m.Wide2AnsiMoveProc := @SM_Unicode2AnsiMove;
  if m.Ansi2WideMoveProc = nil then m.Ansi2WideMoveProc := @SM_Ansi2WideMove;
  if m.UpperWideStringProc = nil then m.UpperWideStringProc := @SM_UpperWide;
  if m.LowerWideStringProc = nil then m.LowerWideStringProc := @SM_LowerWide;
  if m.CompareWideStringProc = nil then m.CompareWideStringProc := @SM_CompareWide;
  if m.CharLengthPCharProc = nil then m.CharLengthPCharProc := @SM_CharLengthPChar;
  if m.CodePointLengthProc = nil then m.CodePointLengthProc := @SM_CodePointLength;
  if m.UpperAnsiStringProc = nil then m.UpperAnsiStringProc := @SM_Upper;
  if m.LowerAnsiStringProc = nil then m.LowerAnsiStringProc := @SM_Lower;
  if m.CompareStrAnsiStringProc = nil then m.CompareStrAnsiStringProc := @SM_CompareStr;
  if m.CompareTextAnsiStringProc = nil then m.CompareTextAnsiStringProc := @SM_CompareText;
  if m.StrCompAnsiStringProc = nil then m.StrCompAnsiStringProc := @SM_StrComp;
  if m.StrICompAnsiStringProc = nil then m.StrICompAnsiStringProc := @SM_StrIComp;
  if m.StrLCompAnsiStringProc = nil then m.StrLCompAnsiStringProc := @SM_StrLComp;
  if m.StrLICompAnsiStringProc = nil then m.StrLICompAnsiStringProc := @SM_StrLIComp;
  if m.StrLowerAnsiStringProc = nil then m.StrLowerAnsiStringProc := @SM_StrLower;
  if m.StrUpperAnsiStringProc = nil then m.StrUpperAnsiStringProc := @SM_StrUpper;
  if m.ThreadInitProc = nil then m.ThreadInitProc := @SM_ThreadNop;
  if m.ThreadFiniProc = nil then m.ThreadFiniProc := @SM_ThreadNop;
  if m.Unicode2AnsiMoveProc = nil then m.Unicode2AnsiMoveProc := @SM_Unicode2AnsiMove;
  if m.Ansi2UnicodeMoveProc = nil then m.Ansi2UnicodeMoveProc := @SM_Ansi2UnicodeMove;
  if m.UpperUnicodeStringProc = nil then m.UpperUnicodeStringProc := @SM_UpperUnicode;
  if m.LowerUnicodeStringProc = nil then m.LowerUnicodeStringProc := @SM_LowerUnicode;
  if m.CompareUnicodeStringProc = nil then m.CompareUnicodeStringProc := @SM_CompareUnicode;
  if m.GetStandardCodePageProc = nil then m.GetStandardCodePageProc := @SM_GetStdCP;
  SetUnicodeStringManager(m);
end;

procedure InstallThreadManager;
var
  tm: TThreadManager;
begin
  FillChar(tm, SizeOf(tm), 0);
  tm.InitManager := @TM_True;
  tm.DoneManager := @TM_True;
  tm.BeginThread := @TM_Begin;
  tm.ThreadSwitch := @TM_Switch;
  tm.GetCurrentThreadId := @TM_ThreadId;
  tm.InitCriticalSection := @TM_CSNop;
  tm.DoneCriticalSection := @TM_CSNop;
  tm.EnterCriticalSection := @TM_CSNop;
  tm.TryEnterCriticalSection := @TM_CSTry;
  tm.LeaveCriticalSection := @TM_CSNop;
  tm.BasicEventCreate := @TM_BasicEventCreate;
  tm.BasicEventDestroy := @TM_BasicEventNop;
  tm.BasicEventResetEvent := @TM_BasicEventNop;
  tm.BasicEventSetEvent := @TM_BasicEventNop;
  tm.BasicEventWaitFor := @TM_BasicEventWaitFor;
  tm.RTLEventCreate := @TM_RTLEventCreate;
  tm.RTLEventDestroy := @TM_RTLEventNop;
  tm.RTLEventSetEvent := @TM_RTLEventNop;
  tm.RTLEventResetEvent := @TM_RTLEventNop;
  tm.RTLEventWaitFor := @TM_RTLEventNop;
  tm.RTLEventWaitForTimeout := @TM_RTLEventTimeout;
  SetThreadManager(tm);
end;

{ 8-byte header keeps returned blocks 8-aligned (doubles, LDRD). }
const
  HDR = 8;

function VGetMem(Size: PtrUInt): Pointer;
begin
  Result := c_malloc(Size + HDR);
  if Result <> nil then
  begin
    PPtrUInt(Result)^ := Size;
    Inc(Result, HDR);
  end;
end;

function VFreeMem(p: Pointer): PtrUInt;
begin
  if p <> nil then
    c_free(p - HDR);
  Result := 0;
end;

function VFreeMemSize(p: Pointer; Size: PtrUInt): PtrUInt;
begin
  Result := VFreeMem(p);
end;

function VAllocMem(Size: PtrUInt): Pointer;
begin
  Result := c_calloc(Size + HDR, 1);
  if Result <> nil then
  begin
    PPtrUInt(Result)^ := Size;
    Inc(Result, HDR);
  end;
end;

function VReAllocMem(var p: Pointer; Size: PtrUInt): Pointer;
begin
  if Size = 0 then
  begin
    if p <> nil then
      c_free(p - HDR);
    p := nil;
  end
  else
  begin
    if p = nil then
      p := c_malloc(Size + HDR)
    else
      p := c_realloc(p - HDR, Size + HDR);
    if p <> nil then
    begin
      PPtrUInt(p)^ := Size;
      Inc(p, HDR);
    end;
  end;
  Result := p;
end;

function VMemSize(p: Pointer): PtrUInt;
begin
  Result := PPtrUInt(p - HDR)^;
end;

function VGetHeapStatus: THeapStatus;
begin
  FillChar(Result, SizeOf(Result), 0);
end;

function VGetFPCHeapStatus: TFPCHeapStatus;
begin
  FillChar(Result, SizeOf(Result), 0);
end;

const
  VitaMM: TMemoryManager = (
    NeedLock: False;
    GetMem: @VGetMem;
    FreeMem: @VFreeMem;
    FreeMemSize: @VFreeMemSize;
    AllocMem: @VAllocMem;
    ReAllocMem: @VReAllocMem;
    MemSize: @VMemSize;
    InitThread: nil;
    DoneThread: nil;
    RelocateHeap: nil;
    GetHeapStatus: @VGetHeapStatus;
    GetFPCHeapStatus: @VGetFPCHeapStatus;
  );

var
  LogFile: Pointer = nil;
  LineBuf: array[0..1023] of Char;
  LinePos: Integer = 0;

procedure FlushLine;
begin
  LineBuf[LinePos] := #0;
  sceClibPrintf('%s'#10, PChar(@LineBuf[0]));
  if LogFile <> nil then
  begin
    c_fputs(@LineBuf[0], LogFile);
    c_fputs(#10, LogFile);
    c_fflush(LogFile);
  end;
  LinePos := 0;
end;

function VitaWriteChar(ACh: Char; AUserData: Pointer): Boolean;
begin
  if ACh = #10 then
    FlushLine
  else if ACh <> #13 then
  begin
    LineBuf[LinePos] := ACh;
    Inc(LinePos);
    if LinePos >= High(LineBuf) then
      FlushLine;
  end;
  Result := True;
end;

function VitaReadChar(var ACh: Char; AUserData: Pointer): Boolean;
begin
  ACh := #0;
  Result := True;
end;

procedure LogLine(const s: AnsiString);
begin
  WriteLn(s);
end;

initialization
  SetMemoryManager(VitaMM);
  InstallThreadManager;
  InstallStringManager;
  c_mkdir('ux0:data/jhc', &777);
  LogFile := c_fopen('ux0:data/jhc/stdout.log', 'w');
  OpenIO(Output, @VitaWriteChar, @VitaReadChar, fmOutput, nil);
  OpenIO(StdOut, @VitaWriteChar, @VitaReadChar, fmOutput, nil);
  OpenIO(ErrOutput, @VitaWriteChar, @VitaReadChar, fmOutput, nil);
end.
