set pagination off
set language c
handle SIGSEGV stop print
handle SIGPIPE nostop noprint
break luaD_throw
commands
  set $s = (char*)lua_tolstring($rdi, -1, 0)
  printf "LUAERR: %s\n", $s
  bt 25
  continue
end
run
bt 3
