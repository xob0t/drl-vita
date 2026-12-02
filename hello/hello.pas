program hello;

{$mode objfpc}{$H+}

uses
  vitart, vitaos, sysutils, classes, math, fgl;

{ ---- vita2d / SceCtrl imports (hard-float: float args go in VFP regs) ---- }
procedure vita2d_init; cdecl; external name 'vita2d_init';
procedure vita2d_set_clear_color(color: LongWord); cdecl; external name 'vita2d_set_clear_color';
procedure vita2d_start_drawing; cdecl; external name 'vita2d_start_drawing';
procedure vita2d_clear_screen; cdecl; external name 'vita2d_clear_screen';
procedure vita2d_end_drawing; cdecl; external name 'vita2d_end_drawing';
procedure vita2d_swap_buffers; cdecl; external name 'vita2d_swap_buffers';
procedure vita2d_draw_rectangle(x, y, w, h: Single; color: LongWord); cdecl; external name 'vita2d_draw_rectangle';
function vita2d_load_default_pgf: Pointer; cdecl; external name 'vita2d_load_default_pgf';
function vita2d_pgf_draw_text(font: Pointer; x, y: LongInt; color: LongWord; scale: Single; text: PChar): LongInt; cdecl; external name 'vita2d_pgf_draw_text';

{ helpers in main.c }
type
  TIntFn = function(v: LongInt): LongInt; cdecl;
function c_apply(fn: TIntFn; v: LongInt): LongInt; cdecl; external name 'c_apply';
function c_scale(x: Double; y: Single): Double; cdecl; external name 'c_scale';

function RGBA(r, g, b, a: Byte): LongWord;
begin
  Result := (LongWord(a) shl 24) or (LongWord(b) shl 16) or (LongWord(g) shl 8) or r;
end;

{ ---- test machinery ---- }
type
  TResult = record
    Name: string;
    Ok: Boolean;
    Detail: string;
  end;

var
  Results: array of TResult;

procedure Check(const AName: string; AOk: Boolean; const ADetail: string = '');
var
  n: Integer;
begin
  n := Length(Results);
  SetLength(Results, n + 1);
  Results[n].Name := AName;
  Results[n].Ok := AOk;
  Results[n].Detail := ADetail;
  if AOk then
    WriteLn('[PASS] ', AName, ' ', ADetail)
  else
    WriteLn('[FAIL] ', AName, ' ', ADetail);
end;

{ ---- things under test ---- }
type
  IGreeter = interface
    ['{6F1D2C3B-1111-4A2B-9C3D-123456789ABC}']
    function Greet: string;
  end;

  TBase = class
    function Kind: string; virtual;
  end;

  TDerived = class(TBase)
    function Kind: string; override;
  end;

  TGreeter = class(TInterfacedObject, IGreeter)
    function Greet: string;
    destructor Destroy; override;
  end;

  TIntList = specialize TFPGList<Integer>;

var
  GreeterFreed: Boolean = False;

function TBase.Kind: string; begin Result := 'base'; end;
function TDerived.Kind: string; begin Result := 'derived:' + inherited Kind; end;
function TGreeter.Greet: string; begin Result := 'hi from interface'; end;
destructor TGreeter.Destroy; begin GreeterFreed := True; inherited; end;

function PasTriple(v: LongInt): LongInt; cdecl;
begin
  Result := v * 3;
end;

function IntCmp(const a, b: Integer): Integer;
begin
  Result := a - b;
end;

procedure RunTests;
var
  s: string;
  d: Double;
  i64: Int64;
  b: TBase;
  g: IGreeter;
  sl: TStringList;
  il: TIntList;
  arr: array of LongInt;
  i, zero: Integer;
  sum: Int64;
  ok: Boolean;
  ms: TMemoryStream;
begin
  { strings + heap }
  s := 'Hello' + ' from ' + 'Free Pascal';
  s := s + ' ' + IntToStr(Length(s));
  Check('ansistring', s = 'Hello from Free Pascal 22', s);

  { Format with floats }
  s := Format('%d|%s|%.3f|%x', [42, 'abc', Pi, 255]);
  Check('format', s = '42|abc|3.142|FF', s);

  { hard-float math }
  d := Sqrt(2.0) * Sqrt(2.0);
  Check('sqrt', Abs(d - 2.0) < 1e-12, FloatToStr(d));
  Check('sin', Abs(Sin(Pi / 6) - 0.5) < 1e-12, FloatToStr(Sin(Pi / 6)));
  Check('math.power', Power(2, 10) = 1024, FloatToStr(Power(2, 10)));

  { float ABI across Pascal -> C }
  d := c_scale(1.5, 4.0);
  Check('c double/float args', d = 6.0, FloatToStr(d));

  { Int64 div/mod (calls RTL helpers on 32-bit ARM) }
  i64 := 1234567890123;
  Check('int64', (i64 div 1000 = 1234567890) and (i64 mod 1000 = 123), IntToStr(i64 div 7));

  { exceptions }
  ok := False;
  try
    raise Exception.Create('boom');
  except
    on E: Exception do ok := E.Message = 'boom';
  end;
  Check('raise/except', ok);

  ok := False;
  try
    StrToInt('notanumber');
  except
    on E: EConvertError do ok := True;
  end;
  Check('EConvertError', ok);

  ok := False;
  zero := 0;
  try
    i := 10 div zero;
  except
    on E: EDivByZero do ok := True;
  end;
  Check('EDivByZero', ok);

  ok := False;
  try
    try
      raise Exception.Create('inner');
    finally
      ok := True;
    end;
  except
    on E: Exception do ok := ok and (E.Message = 'inner');
  end;
  Check('try/finally', ok);

  { classes / virtual methods / RTTI }
  b := TDerived.Create;
  Check('virtual+is', (b.Kind = 'derived:base') and (b is TDerived) and (b.ClassName = 'TDerived'), b.ClassName);
  b.Free;

  { COM interfaces + refcount }
  g := TGreeter.Create;
  s := g.Greet;
  g := nil;
  Check('interface refcount', (s = 'hi from interface') and GreeterFreed, s);

  { TStringList sort }
  sl := TStringList.Create;
  sl.CommaText := 'cyberdemon,imp,baron,former';
  sl.Sort;
  Check('TStringList.Sort', sl.CommaText = 'baron,cyberdemon,former,imp', sl.CommaText);
  sl.Free;

  { generics }
  il := TIntList.Create;
  for i := 10 downto 1 do il.Add(i * i);
  il.Sort(@IntCmp);
  Check('fgl generics', (il[0] = 1) and (il[9] = 100), IntToStr(il.Count));
  il.Free;

  { big dynamic array (4 MB) }
  SetLength(arr, 1000000);
  for i := 0 to High(arr) do arr[i] := i;
  sum := 0;
  for i := 0 to High(arr) do sum := sum + arr[i];
  Check('dynarray 4MB', sum = Int64(999999) * 1000000 div 2, IntToStr(sum));
  arr := nil;

  { streams }
  ms := TMemoryStream.Create;
  s := 'stream data';
  ms.WriteBuffer(s[1], Length(s));
  Check('TMemoryStream', ms.Size = Length(s));
  ms.Free;

  { C calling back into Pascal }
  Check('C->Pascal callback', c_apply(@PasTriple, 14) = 43, IntToStr(c_apply(@PasTriple, 14)));
end;

{ ---- file system / time (vitaos.pas + fpc-vita.patch RTL hooks) ---- }
const
  TestDir = 'ux0:data/fpcvita/ftest/';

procedure RunFileTests;
var
  fs: TFileStream;
  buf, buf2: array of Byte;
  i, n, h, cnt: Integer;
  ok: Boolean;
  s, cwd: string;
  sr: TSearchRec;
  t: Text;
  bf: file of LongInt;
  v: LongInt;
  age: LongInt;
  dt: TDateTime;
  t0, t1: QWord;
  sl: TStringList;
  free: Int64;
  hdr: array[0..8] of Char;
begin
  { leftovers from an earlier run would skew the FindFirst counts }
  DeleteFile(TestDir + 'list.txt');

  { directories: ForceDirectories (sysutils CreateDir -> system MkDir hook) }
  ok := ForceDirectories(TestDir + 'sub');
  Check('ForceDirectories', ok and DirectoryExists(TestDir + 'sub') and DirectoryExists(TestDir),
    BoolToStr(DirectoryExists(TestDir + 'sub'), True));

  { TFileStream write 1 MB, read back, seek }
  SetLength(buf, 1024 * 1024);
  for i := 0 to High(buf) do buf[i] := Byte(i * 7 + i shr 9);
  fs := TFileStream.Create(TestDir + 'blob.bin', fmCreate);
  try
    fs.WriteBuffer(buf[0], Length(buf));
  finally
    fs.Free;
  end;
  SetLength(buf2, Length(buf));
  fs := TFileStream.Create(TestDir + 'blob.bin', fmOpenRead);
  try
    n := fs.Size;
    fs.ReadBuffer(buf2[0], n);
    ok := (n = Length(buf)) and CompareMem(@buf[0], @buf2[0], n);
    fs.Seek(-1000, soEnd);
    fs.ReadBuffer(v, 4);
    ok := ok and (fs.Position = n - 996) and (v = PLongInt(@buf[n - 1000])^);
  finally
    fs.Free;
  end;
  Check('TFileStream 1MB', ok, IntToStr(n));

  { raw sysutils FileOpen/FileRead/FileSeek }
  h := FileOpen(TestDir + 'blob.bin', fmOpenRead);
  ok := h >= 0;
  if ok then
  begin
    ok := (FileSeek(h, 0, fsFromEnd) = Length(buf)) and (FileSeek(h, 4096, fsFromBeginning) = 4096);
    ok := ok and (FileRead(h, v, 4) = 4) and (v = PLongInt(@buf[4096])^);
    FileClose(h);
  end;
  Check('FileOpen/Read/Seek', ok, 'h=' + IntToStr(h));
  Check('FileOpen missing', FileOpen(TestDir + 'nope.bin', fmOpenRead) = THandle(-1));
  buf := nil; buf2 := nil;

  { system text files: Rewrite/WriteLn/Append/Reset/ReadLn }
  Assign(t, TestDir + 'text.txt');
  Rewrite(t);
  WriteLn(t, 'line one');
  WriteLn(t, 42, ' ', 3.5:0:1);
  Close(t);
  Append(t);
  WriteLn(t, 'appended');
  Close(t);
  Reset(t);
  cnt := 0; s := '';
  while not Eof(t) do
  begin
    ReadLn(t, cwd);
    s := s + cwd + '|';
    Inc(cnt);
  end;
  Close(t);
  Check('text file I/O', s = 'line one|42 3.5|appended|', s);

  { typed file: Seek/FileSize/FilePos }
  Assign(bf, TestDir + 'ints.dat');
  Rewrite(bf);
  for v := 1 to 100 do Write(bf, v);
  Close(bf);
  Reset(bf);
  ok := FileSize(bf) = 100;
  Seek(bf, 49);
  Read(bf, v);
  ok := ok and (v = 50) and (FilePos(bf) = 50);
  Close(bf);
  Check('typed file Seek', ok, 'v=' + IntToStr(v));

  { IOResult on a missing file }
  Assign(t, TestDir + 'missing.txt');
  {$I-} Reset(t); {$I+}
  i := IOResult;
  Check('IOResult missing', i = 2, IntToStr(i));

  { FileExists / FileAge / FileDateToDateTime }
  Check('FileExists', FileExists(TestDir + 'text.txt') and not FileExists(TestDir + 'nope')
    and not FileExists(TestDir + 'sub'));
  age := FileAge(TestDir + 'text.txt');
  dt := 0;
  if age <> -1 then dt := FileDateToDateTime(age);
  Check('FileAge', (age <> -1) and (dt > EncodeDate(2020, 1, 1)), FormatDateTime('yyyy-mm-dd hh:nn', dt));

  { FindFirst with mask and attributes }
  sl := TStringList.Create;
  try
    if FindFirst(TestDir + '*.*', faAnyFile, sr) = 0 then
    repeat
      if (sr.Attr and faDirectory) <> 0 then
        sl.Add('[' + sr.Name + ']')
      else
        sl.Add(sr.Name + '=' + IntToStr(sr.Size));
    until FindNext(sr) <> 0;
    FindClose(sr);
    sl.Sort;
    s := sl.CommaText;
    cnt := 0;
    if FindFirst(TestDir + '*.TXT', faAnyFile and not faDirectory, sr) = 0 then
    repeat Inc(cnt) until FindNext(sr) <> 0;
    FindClose(sr);
  finally
    sl.Free;
  end;
  Check('FindFirst', (Pos('blob.bin=1048576', s) > 0) and (Pos('ints.dat=400', s) > 0)
    and (Pos('[sub]', s) > 0) and (cnt = 1), s);
  { no-match FindFirst returns non-zero and FindClose is still safe }
  i := FindFirst(TestDir + '*.wad', faAnyFile, sr);
  FindClose(sr);
  Check('FindFirst no match', i <> 0);

  { RenameFile / DeleteFile }
  ok := RenameFile(TestDir + 'ints.dat', TestDir + 'ints2.dat');
  ok := ok and FileExists(TestDir + 'ints2.dat') and not FileExists(TestDir + 'ints.dat');
  ok := ok and DeleteFile(TestDir + 'ints2.dat') and not FileExists(TestDir + 'ints2.dat');
  Check('Rename/DeleteFile', ok);

  { TStringList Save/Load }
  sl := TStringList.Create;
  try
    sl.Add('alpha'); sl.Add('beta');
    sl.SaveToFile(TestDir + 'list.txt');
    sl.Clear;
    sl.LoadFromFile(TestDir + 'list.txt');
    Check('TStringList Save/Load', sl.CommaText = 'alpha,beta', sl.CommaText);
  finally
    sl.Free;
  end;

  { current directory + relative paths }
  cwd := GetCurrentDir;
  ok := SetCurrentDir(TestDir);
  s := GetCurrentDir;
  ok := ok and FileExists('text.txt');
  SetCurrentDir(cwd);
  Check('Set/GetCurrentDir', ok, cwd + ' -> ' + s);

  { app0: is readable }
  Check('app0: read', FileExists('app0:sce_sys/param.sfo') and FileExists('app0:eboot.bin'));

  { RemoveDir }
  Check('RemoveDir', RemoveDir(TestDir + 'sub') and not DirectoryExists(TestDir + 'sub'));

  { time }
  dt := Now;
  Check('Now', dt > EncodeDate(2020, 1, 1), FormatDateTime('yyyy-mm-dd hh:nn:ss.zzz', dt));
  t0 := GetTickCount64;
  Sleep(50);
  t1 := GetTickCount64;
  Check('Sleep/GetTickCount64', (t1 - t0 >= 45) and (t1 - t0 < 500), IntToStr(t1 - t0) + ' ms');

  free := DiskFree(0);
  Check('DiskFree', free > 0, IntToStr(free div (1024 * 1024)) + ' MB');

  { optional: user's game data, if copied to ux0:data/jhc/ }
  if FileExists('ux0:data/jhc/core.wad') then
  begin
    fs := TFileStream.Create('ux0:data/jhc/core.wad', fmOpenRead);
    try
      fs.ReadBuffer(hdr, 9);
      SetString(s, PChar(@hdr[1]), 8);
      Check('core.wad magic', s = 'VDFILE02', IntToStr(fs.Size) + ' bytes');
    finally
      fs.Free;
    end;
  end
  else
    WriteLn('[SKIP] core.wad magic (no ux0:data/jhc/core.wad)');
end;

var
  font: Pointer;
  i, passed, x, y: Integer;
  frame: LongWord;
  line: string;
begin
  WriteLn('[fpcvita] PASCALMAIN running, FPC ', {$I %FPCVERSION%}, ' target ', {$I %FPCTARGETOS%}, '-', {$I %FPCTARGETCPU%});
  RunTests;
  RunFileTests;

  passed := 0;
  for i := 0 to High(Results) do
    if Results[i].Ok then Inc(passed);
  line := Format('%d/%d tests passed', [passed, Length(Results)]);
  WriteLn('[fpcvita] ', line);

  vita2d_init;
  vita2d_set_clear_color(RGBA(16, 16, 24, 255));
  font := vita2d_load_default_pgf;
  WriteLn('[fpcvita] vita2d up, pgf font = ', PtrUInt(font) <> 0);

  frame := 0;
  while True do
  begin
    vita2d_start_drawing;
    vita2d_clear_screen;
    { header bar that animates, proving the loop runs }
    vita2d_draw_rectangle(0, 0, 960, 36, RGBA(40, 40, 70, 255));
    vita2d_draw_rectangle((frame * 4) mod 960, 30, 60, 6, RGBA(255, 200, 0, 255));
    if font <> nil then
      vita2d_pgf_draw_text(font, 12, 26, RGBA(255, 255, 255, 255), 1.0,
        PChar('Free Pascal ' + {$I %FPCVERSION%} + ' on PS Vita - ' + line));
    { two columns of 20 rows }
    for i := 0 to High(Results) do
    begin
      x := 12 + (i div 20) * 480;
      y := 44 + (i mod 20) * 25;
      if Results[i].Ok then
        vita2d_draw_rectangle(x, y, 18, 18, RGBA(40, 200, 60, 255))
      else
        vita2d_draw_rectangle(x, y, 18, 18, RGBA(220, 40, 40, 255));
      if font <> nil then
        vita2d_pgf_draw_text(font, x + 26, y + 15, RGBA(230, 230, 230, 255), 0.8,
          PChar(Results[i].Name + '  ' + Results[i].Detail));
    end;
    vita2d_end_drawing;
    vita2d_swap_buffers;
    Inc(frame);
  end;
end.
