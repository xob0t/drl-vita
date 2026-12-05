// Local PS Vita trophies for Jupiter Hell Classic (JHCV00001_00). See vitatrophy.c and docs/TROPHIES.md.
#ifndef VITATROPHY_H
#define VITATROPHY_H

// Reads app0:trophies.tsv, runs SceNpTrophySetupDialog and starts the unlock worker.
// Call once after vitaGL is initialised (it pumps vglSwapBuffers while the dialog runs).
// Any failure disables trophies for the session; the game carries on unaffected.
void vita_trophies_init(void);

// Aborts any in-flight unlock, joins the worker and releases NP Trophy resources.
void vita_trophies_term(void);

// 1 once setup succeeded and unlocks are accepted, else 0.
int vita_trophies_is_ready(void);

// Queues the trophy mapped to a Steam achievement key (e.g. "jhc_career_1") without blocking.
// Returns 1 if newly queued, 0 if already unlocked/queued, unknown, or trophies are disabled.
int vita_trophies_unlock(const char *key);

#endif
