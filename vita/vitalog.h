// Rotating background log for jhc-vita: ux0:data/jhc/jhc.log (see vitalog.c).
#ifndef VITA_LOG_H
#define VITA_LOG_H

// Rotates the previous launch's logs and starts the writer thread. Called once from vitart.pas's
// initialization, before any other Pascal unit runs.
void vita_log_init(void);
// printf to sceClibPrintf and, with a timestamp, to jhc.log.
void vita_log_printf(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
// One line (no newline needed) to jhc.log only, with a timestamp. vitart.pas mirrors Pascal Output/ErrOutput here.
void vita_log_line(const char *line, int len);
// Raw text to jhc.log only. Copies into the RAM buffer; never touches the memory card.
void vita_log_write(const char *buf, int len);
// Writes the buffer to the card now (on the calling thread).
void vita_log_flush(void);
// Final synchronous flush, from _haltproc.
void vita_log_term(void);

#endif // VITA_LOG_H
