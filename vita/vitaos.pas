{ OS services for FPC's arm-embedded RTL on PS Vita: files, directories,
  FindFirst, file dates, local time, tick count, Sleep, environment.

  Fills system's rtl_do_* hooks (Assign/Reset/Rewrite/BlockRead/Seek/Erase/
  MkDir/ChDir/GetDir...) and sysutils' SysUtilsHooks (FileOpen/FileRead/
  FileSeek/FileAge/FindFirst/DirectoryExists/Now/GetTickCount64...), both added
  by fpc-vita.patch. The C side is vitafs.c (newlib).

  List it right after vitart in the program's uses clause: it uses sysutils,
  whose initialization needs vitart's heap and thread manager first. }
unit vitaos;

{$mode objfpc}{$H+}

interface

{ Directory DiskFree/DiskSize(0) report on; default 'ux0:'. }
var
  VitaDiskDevice: AnsiString = 'ux0:';

implementation

uses sysutils;

function vfs_errno: LongInt; cdecl; external name 'vfs_errno';
function vfs_strerror(e: LongInt): PChar; cdecl; external name 'vfs_strerror';
function vfs_inoutres: LongInt; cdecl; external name 'vfs_inoutres';
function vfs_open(path: PChar; access, create, trunc, append: LongInt): LongInt; cdecl; external name 'vfs_open';
function vfs_close(fd: LongInt): LongInt; cdecl; external name 'vfs_close';
function vfs_read(fd: LongInt; buf: Pointer; len: LongInt): LongInt; cdecl; external name 'vfs_read';
function vfs_write(fd: LongInt; buf: Pointer; len: LongInt): LongInt; cdecl; external name 'vfs_write';
function vfs_seek(fd: LongInt; off: Int64; whence: LongInt): Int64; cdecl; external name 'vfs_seek';
function vfs_truncate(fd: LongInt; size: Int64): LongInt; cdecl; external name 'vfs_truncate';
function vfs_stat(path: PChar; attr: PLongInt; size, dostime: PInt64): LongInt; cdecl; external name 'vfs_stat';
function vfs_fstat(fd: LongInt; size, dostime: PInt64): LongInt; cdecl; external name 'vfs_fstat';
function vfs_unlink(path: PChar): LongInt; cdecl; external name 'vfs_unlink';
function vfs_rename(a, b: PChar): LongInt; cdecl; external name 'vfs_rename';
function vfs_mkdir(path: PChar): LongInt; cdecl; external name 'vfs_mkdir';
function vfs_rmdir(path: PChar): LongInt; cdecl; external name 'vfs_rmdir';
function vfs_chdir(path: PChar): LongInt; cdecl; external name 'vfs_chdir';
function vfs_getcwd(buf: PChar; size: LongInt): LongInt; cdecl; external name 'vfs_getcwd';
function vfs_opendir(path: PChar): Pointer; cdecl; external name 'vfs_opendir';
function vfs_closedir(d: Pointer): LongInt; cdecl; external name 'vfs_closedir';
function vfs_readdir(d: Pointer; name: PChar; namesize: LongInt; attr: PLongInt; size, dostime: PInt64): LongInt; cdecl; external name 'vfs_readdir';
function vfs_diskfree(dev: PChar; total: PInt64): Int64; cdecl; external name 'vfs_diskfree';
procedure vfs_localtime(out_: PLongInt); cdecl; external name 'vfs_localtime';
function vfs_ticks_ms: QWord; cdecl; external name 'vfs_ticks_ms';
procedure vfs_sleep_ms(ms: LongWord); cdecl; external name 'vfs_sleep_ms';
function vfs_getenv(name: PChar): PChar; cdecl; external name 'vfs_getenv';

const
  SEEK_SET = 0;
  SEEK_CUR = 1;
  SEEK_END = 2;

{ ===================== system unit hooks (rtl_do_*) ===================== }

procedure SetIORes;
begin
  InOutRes := vfs_inoutres;
end;

procedure R_Close(handle: LongInt);
begin
  { 0..2 are the std handles; consoleio owns Output/ErrOutput }
  if handle > 2 then
    if vfs_close(handle) <> 0 then SetIORes;
end;

procedure R_Erase(p: PChar);
begin
  if vfs_unlink(p) <> 0 then SetIORes;
end;

procedure R_Rename(p1, p2: PChar);
begin
  if vfs_rename(p1, p2) <> 0 then SetIORes;
end;

function R_Write(h: LongInt; addr: Pointer; len: LongInt): LongInt;
begin
  Result := vfs_write(h, addr, len);
  if Result < 0 then begin SetIORes; Result := 0; end;
end;

function R_Read(h: LongInt; addr: Pointer; len: LongInt): LongInt;
begin
  Result := vfs_read(h, addr, len);
  if Result < 0 then begin SetIORes; Result := 0; end;
end;

function R_FilePos(handle: LongInt): LongInt;
begin
  Result := LongInt(vfs_seek(handle, 0, SEEK_CUR));
  if Result < 0 then begin SetIORes; Result := 0; end;
end;

procedure R_Seek(handle, pos: LongInt);
begin
  if vfs_seek(handle, pos, SEEK_SET) < 0 then SetIORes;
end;

function R_SeekEnd(handle: LongInt): LongInt;
begin
  Result := LongInt(vfs_seek(handle, 0, SEEK_END));
  if Result < 0 then begin SetIORes; Result := 0; end;
end;

function R_FileSize(handle: LongInt): LongInt;
var
  sz: Int64;
begin
  if vfs_fstat(handle, @sz, nil) <> 0 then begin SetIORes; Exit(0); end;
  Result := LongInt(sz);
end;

procedure R_Truncate(handle, pos: LongInt);
begin
  if vfs_truncate(handle, pos) <> 0 then SetIORes;
end;

{ Same semantics as rtl/unix Do_Open: flags and 3 = access, $1000 = create/
  truncate (Rewrite), $100 = append, $10000 = don't auto-close (text files). }
procedure R_Open(var f; p: PChar; flags: LongInt);
var
  access, create, trunc, append: LongInt;
begin
  if (flags and $10000) = 0 then
    case FileRec(f).Mode of
      fmInput, fmOutput, fmInOut: R_Close(FileRec(f).Handle);
      fmClosed: ;
    else
      begin
        InOutRes := 102; { not assigned }
        Exit;
      end;
    end;
  FileRec(f).Handle := UnusedHandle;
  access := flags and 3;
  case access of
    0: FileRec(f).Mode := fmInput;
    1: FileRec(f).Mode := fmOutput;
    2: FileRec(f).Mode := fmInOut;
  end;
  create := 0; trunc := 0; append := 0;
  if (flags and $1000) <> 0 then begin create := 1; trunc := 1; end
  else if (flags and $100) <> 0 then append := 1;
  { empty name = standard handles }
  if p^ = #0 then
  begin
    case FileRec(f).Mode of
      fmInput: FileRec(f).Handle := StdInputHandle;
      fmInOut, fmOutput: FileRec(f).Handle := StdOutputHandle;
      fmAppend:
        begin
          FileRec(f).Handle := StdOutputHandle;
          FileRec(f).Mode := fmOutput;
        end;
    end;
    Exit;
  end;
  FileRec(f).Handle := vfs_open(p, access, create, trunc, append);
  if FileRec(f).Handle < 0 then
  begin
    SetIORes;
    FileRec(f).Handle := UnusedHandle;
    FileRec(f).Mode := fmClosed;
  end;
end;

function R_IsDevice(handle: LongInt): Boolean;
begin
  Result := (handle >= 0) and (handle <= 2);
end;

procedure R_MkDir(p: PChar);
begin
  if vfs_mkdir(p) <> 0 then SetIORes;
end;

procedure R_RmDir(p: PChar);
begin
  if vfs_rmdir(p) <> 0 then SetIORes;
end;

procedure R_ChDir(p: PChar);
begin
  if vfs_chdir(p) <> 0 then SetIORes;
end;

procedure R_GetDir(var dir: RawByteString);
var
  buf: array[0..1023] of Char;
begin
  if vfs_getcwd(@buf[0], SizeOf(buf)) <> 0 then
  begin
    SetIORes;
    dir := '';
  end
  else
    dir := StrPas(@buf[0]);
end;

{ ===================== sysutils hooks ===================== }

function S_FileOpen(const FileName: RawByteString; Mode: Integer): THandle;
begin
  Result := vfs_open(PChar(FileName), Mode and 3, 0, 0, 0);
  if Result < 0 then Result := THandle(-1);
end;

function S_FileCreate(const FileName: RawByteString; ShareMode, Rights: Integer): THandle;
begin
  Result := vfs_open(PChar(FileName), 2, 1, 1, 0);
  if Result < 0 then Result := THandle(-1);
end;

function S_FileRead(Handle: THandle; out Buffer; Count: LongInt): LongInt;
begin
  Result := vfs_read(Handle, @Buffer, Count);
end;

function S_FileWrite(Handle: THandle; const Buffer; Count: LongInt): LongInt;
begin
  Result := vfs_write(Handle, @Buffer, Count);
end;

function S_FileSeek(Handle: THandle; FOffset: Int64; Origin: LongInt): Int64;
begin
  { fsFromBeginning/Current/End = 0/1/2 = SEEK_SET/CUR/END }
  Result := vfs_seek(Handle, FOffset, Origin);
end;

procedure S_FileClose(Handle: THandle);
begin
  if Handle > 2 then vfs_close(Handle);
end;

function S_FileTruncate(Handle: THandle; Size: Int64): Boolean;
begin
  Result := vfs_truncate(Handle, Size) = 0;
end;

function S_FileGetDate(Handle: THandle): TOSTimestamp;
var
  t: Int64;
begin
  if vfs_fstat(Handle, nil, @t) <> 0 then Exit(-1);
  Result := t;
end;

function S_DeleteFile(const FileName: RawByteString): Boolean;
begin
  Result := vfs_unlink(PChar(FileName)) = 0;
end;

function S_RenameFile(const OldName, NewName: RawByteString): Boolean;
begin
  Result := vfs_rename(PChar(OldName), PChar(NewName)) = 0;
end;

function S_FileAge(const FileName: RawByteString): TOSTimestamp;
var
  a: LongInt;
  t: Int64;
begin
  if (vfs_stat(PChar(FileName), @a, nil, @t) <> 0) or ((a and faDirectory) <> 0) then
    Exit(-1);
  Result := t;
end;

function S_FileGetAttr(const FileName: RawByteString): LongInt;
var
  a: LongInt;
  n: RawByteString;
  d: Pointer;
begin
  n := FileName;
  { stat() rejects a trailing separator ("ux0:data/"), DRL passes those }
  while (Length(n) > 1) and (n[Length(n)] in ['/', '\']) and (n[Length(n) - 1] <> ':') do
    SetLength(n, Length(n) - 1);
  if vfs_stat(PChar(n), @a, nil, nil) = 0 then Exit(a);
  { device roots ("ux0:", "app0:/") may not stat; they exist if they list }
  if (n <> '') and ((n[Length(n)] = ':') or ((Length(n) > 1) and (n[Length(n) - 1] = ':'))) then
  begin
    d := vfs_opendir(PChar(n));
    if d <> nil then
    begin
      vfs_closedir(d);
      Exit(faDirectory);
    end;
  end;
  Result := -1;
end;

{ ---- FindFirst: opendir + wildcard match on the last path component ---- }
type
  PFindState = ^TFindState;
  TFindState = record
    Dir: Pointer;
    Mask: RawByteString;
  end;

{ * and ? wildcards, ASCII case-insensitive (Vita file systems are) }
function MatchMask(const Name, Mask: RawByteString): Boolean;
var
  n, m, starN, starM: SizeInt;
begin
  n := 1; m := 1; starN := 0; starM := 0;
  while n <= Length(Name) do
  begin
    if (m <= Length(Mask)) and ((Mask[m] = '?') or (UpCase(Mask[m]) = UpCase(Name[n]))) then
    begin
      Inc(n); Inc(m);
    end
    else if (m <= Length(Mask)) and (Mask[m] = '*') then
    begin
      starM := m; starN := n; Inc(m);
    end
    else if starM > 0 then
    begin
      m := starM + 1; Inc(starN); n := starN;
    end
    else
      Exit(False);
  end;
  while (m <= Length(Mask)) and (Mask[m] = '*') do Inc(m);
  Result := m > Length(Mask);
end;

function S_FindNext(Handle: THandle; out Data: TEmbeddedFindData): LongInt;
var
  st: PFindState;
  buf: array[0..259] of Char;
  a: LongInt;
  sz, t: Int64;
begin
  st := PFindState(Handle);
  Data.Name := '';
  while vfs_readdir(st^.Dir, @buf[0], SizeOf(buf), @a, @sz, @t) = 1 do
  begin
    Data.Name := StrPas(@buf[0]);
    if MatchMask(Data.Name, st^.Mask) then
    begin
      Data.Attr := a;
      Data.Size := sz;
      Data.Time := t;
      Exit(0);
    end;
  end;
  Result := -1;
end;

procedure S_FindClose(Handle: THandle);
var
  st: PFindState;
begin
  st := PFindState(Handle);
  if st = nil then Exit;
  vfs_closedir(st^.Dir);
  Dispose(st);
end;

function S_FindFirst(const Path: RawByteString; out Handle: THandle; out Data: TEmbeddedFindData): LongInt;
var
  dir: RawByteString;
  d: Pointer;
  st: PFindState;
begin
  Handle := THandle(-1);
  Data.Name := '';
  dir := ExtractFilePath(Path);
  if dir = '' then dir := GetCurrentDir;
  d := vfs_opendir(PChar(dir));
  if d = nil then Exit(-1);
  New(st);
  st^.Dir := d;
  st^.Mask := ExtractFileName(Path);
  { DOS/Windows semantics: '*.*' matches names without a dot too }
  if (st^.Mask = '') or (st^.Mask = '*.*') then st^.Mask := '*';
  Handle := THandle(st);
  Result := S_FindNext(Handle, Data);
  if Result <> 0 then
  begin
    S_FindClose(Handle);
    Handle := THandle(-1);
  end;
end;

function S_DiskFree(Drive: Byte): Int64;
begin
  Result := vfs_diskfree(PChar(VitaDiskDevice), nil);
end;

function S_DiskSize(Drive: Byte): Int64;
var
  total: Int64;
begin
  total := -1;
  if vfs_diskfree(PChar(VitaDiskDevice), @total) < 0 then Exit(-1);
  Result := total;
end;

procedure S_GetLocalTime(var SystemTime: TSystemTime);
var
  t: array[0..7] of LongInt;
begin
  vfs_localtime(@t[0]);
  SystemTime.Year := t[0];
  SystemTime.Month := t[1];
  SystemTime.Day := t[2];
  SystemTime.Hour := t[3];
  SystemTime.Minute := t[4];
  SystemTime.Second := t[5];
  SystemTime.MilliSecond := t[6];
  SystemTime.DayOfWeek := t[7];
end;

function S_GetTickCount64: QWord;
begin
  Result := vfs_ticks_ms;
end;

function S_GetLastOSError: Integer;
begin
  Result := vfs_errno;
end;

function S_SysErrorMessage(ErrorCode: Integer): String;
begin
  Result := StrPas(vfs_strerror(ErrorCode));
end;

function S_GetEnv(const EnvVar: String): String;
var
  p: PChar;
begin
  p := vfs_getenv(PChar(EnvVar));
  if p = nil then Result := '' else Result := StrPas(p);
end;

procedure S_Sleep(ms: Cardinal);
begin
  vfs_sleep_ms(ms);
end;

initialization
  rtl_do_close := @R_Close;
  rtl_do_erase := @R_Erase;
  rtl_do_rename := @R_Rename;
  rtl_do_write := @R_Write;
  rtl_do_read := @R_Read;
  rtl_do_filepos := @R_FilePos;
  rtl_do_seek := @R_Seek;
  rtl_do_seekend := @R_SeekEnd;
  rtl_do_filesize := @R_FileSize;
  rtl_do_truncate := @R_Truncate;
  rtl_do_open := @R_Open;
  rtl_do_isdevice := @R_IsDevice;
  rtl_do_mkdir := @R_MkDir;
  rtl_do_rmdir := @R_RmDir;
  rtl_do_chdir := @R_ChDir;
  rtl_do_getdir := @R_GetDir;

  with SysUtilsHooks do
  begin
    FileOpen := @S_FileOpen;
    FileCreate := @S_FileCreate;
    FileRead := @S_FileRead;
    FileWrite := @S_FileWrite;
    FileSeek := @S_FileSeek;
    FileClose := @S_FileClose;
    FileTruncate := @S_FileTruncate;
    FileGetDate := @S_FileGetDate;
    DeleteFile := @S_DeleteFile;
    RenameFile := @S_RenameFile;
    FileAge := @S_FileAge;
    FileGetAttr := @S_FileGetAttr;
    FindFirst := @S_FindFirst;
    FindNext := @S_FindNext;
    FindClose := @S_FindClose;
    DiskFree := @S_DiskFree;
    DiskSize := @S_DiskSize;
    GetLocalTime := @S_GetLocalTime;
    GetTickCount64 := @S_GetTickCount64;
    GetLastOSError := @S_GetLastOSError;
    SysErrorMessage := @S_SysErrorMessage;
    GetEnvironmentVariable := @S_GetEnv;
  end;
  SleepHandler := @S_Sleep;
end.
