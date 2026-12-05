/*
 * vitatrophy.c - local PS Vita trophies for Jupiter Hell Classic
 * (JHCV00001_00, 41 trophies: 1 Platinum + 40 Steam achievements).
 *
 * 1. Reads app0:trophies.tsv (line 1 "np_comm_id\t<ID>", then "<id>\t<steam key>"), written by trophies.py.
 * 2. Loads SCE_SYSMODULE_NP and SCE_SYSMODULE_NP_TROPHY, initialises NP / NP Trophy, creates the trophy
 *    context with a zeroed 160-byte signature (retail firmware needs NoTrpDrm under *main; Vita3K accepts
 *    unsigned packs directly) and runs SceNpTrophySetupDialog while pumping vglSwapBuffers(GL_TRUE).
 * 3. Any error (0x8055160c / 0x80551617 without NoTrpDrm) logs one "[trophies] disabled: ..." line, tears
 *    everything down and leaves the game unaffected.
 * 4. Seeds a 128-bit unlocked mask from sceNpTrophyGetTrophyUnlockState and starts one worker thread that
 *    drains a non-blocking 128-slot ring buffer through sceNpTrophyUnlockTrophy, so unlock calls from the
 *    game (TVitaStore.DoSetAchievement in fpcvalkyrie) never stall a frame.
 *
 * MODE=headless builds get no-op stubs.
 */

#include "vitalog.h"
#include "vitatrophy.h"

#include <psp2/kernel/clib.h>

#ifdef VITA_HEADLESS

void vita_trophies_init(void) {}
void vita_trophies_term(void) {}
int vita_trophies_is_ready(void) { return 0; }
int vita_trophies_unlock(const char *key) { (void)key; return 0; }

#else

#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <psp2/common_dialog.h>
#include <psp2/ctrl.h>
#include <psp2/io/stat.h>
#include <psp2/np/common.h>
#include <psp2/sysmodule.h>
#include <psp2/touch.h>

#define TROPHY_MAX 128
#define TROPHY_MAP_PATH "app0:trophies.tsv"
#define TROPHY_INVALID (-1)

#define ERR_NP_ALREADY_INITED ((int)0x80550001u)
#define ERR_TROPHY_ALREADY_INITED ((int)0x80551602u)
#define ERR_COMM_SIGN_VERIFY ((int)0x8055160cu)
#define ERR_ALREADY_UNLOCKED ((int)0x8055160fu)
#define ERR_PLATINUM_CANNOT_UNLOCK ((int)0x80551610u)
#define ERR_TRP_VERIFY ((int)0x80551617u)

// VitaSDK has no NP Trophy header; these match the firmware exports (SceNpTrophy / SceNpManager).
typedef struct {
	int sdkVersion;
	SceCommonDialogParam commonParam;
	int context;
	int options;
	uint8_t reserved[128];
} SceNpTrophySetupDialogParam;

typedef struct {
	int result;
	uint8_t reserved[128];
} SceNpTrophySetupDialogResult;

typedef struct {
	uint32_t bits[4];
} SceNpTrophyUnlockState;

extern int sceNpInit(const void *config, void *opt);
extern int sceNpTerm(void);
extern int sceNpTrophyInit(void *unk);
extern int sceNpTrophyTerm(void);
extern int sceNpTrophyCreateContext(int *context, const SceNpCommunicationId *commId, const void *commSign, uint64_t options);
extern int sceNpTrophyDestroyContext(int context);
extern int sceNpTrophySetupDialogInit(SceNpTrophySetupDialogParam *param);
extern SceCommonDialogStatus sceNpTrophySetupDialogGetStatus(void);
extern int sceNpTrophySetupDialogGetResult(SceNpTrophySetupDialogResult *result);
extern int sceNpTrophySetupDialogTerm(void);
extern int sceNpTrophyCreateHandle(int *handle);
extern int sceNpTrophyDestroyHandle(int handle);
extern int sceNpTrophyAbortHandle(int handle);
extern int sceNpTrophyUnlockTrophy(int ctx, int handle, int id, int *plat_id);
extern int sceNpTrophyGetTrophyUnlockState(int ctx, int handle, SceNpTrophyUnlockState *state, uint32_t *count);

// vitaGL (declared here like vitalibs.c does, to avoid pulling vitaGL.h into the shim).
extern void vglSwapBuffers(unsigned char has_commondialog);
extern void glClearColor(float r, float g, float b, float a);
extern void glClear(unsigned int mask);
#define TROPHY_GL_COLOR_BUFFER_BIT 0x00004000

typedef struct {
	char key[64];
	int id;
} trophy_map_entry;

static trophy_map_entry s_map[TROPHY_MAX];
static const char *s_id_to_key[TROPHY_MAX];
static int s_map_count = 0;
static char s_comm_id_str[16];

static pthread_mutex_t s_lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t s_cond = PTHREAD_COND_INITIALIZER;
static pthread_t s_worker;
static int s_worker_started = 0;

static int s_ctx = TROPHY_INVALID;
static int s_inflight_handle = TROPHY_INVALID;
static int s_loaded_np = 0;
static int s_loaded_trophy = 0;
static int s_np_inited = 0;
static int s_trophy_inited = 0;
static volatile int s_ready = 0;
static volatile int s_disabled = 0;
static volatile int s_stopping = 0;

static uint32_t s_unlocked_mask[4];
static uint32_t s_queued_mask[4];
static uint32_t s_ignored_mask[4];
static int s_queue[TROPHY_MAX];
static int s_qhead = 0, s_qtail = 0, s_qcount = 0;

static inline int mask_test(const uint32_t m[4], int id) { return (m[id >> 5] & (1u << (id & 31))) != 0; }
static inline void mask_set(uint32_t m[4], int id) { m[id >> 5] |= 1u << (id & 31); }
static inline void mask_clear(uint32_t m[4], int id) { m[id >> 5] &= ~(1u << (id & 31)); }

static const char *error_hint(int code) {
	if (code == ERR_COMM_SIGN_VERIFY || code == ERR_TRP_VERIFY)
		return " (install NoTrpDrm under *main for retail firmware)";
	return "";
}

static int parse_comm_id(const char *str, SceNpCommunicationId *out) {
	for (int i = 0; i < 9; i++) {
		char c = str[i];
		if (!((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9')))
			return 0;
	}
	if (str[9] != '_' || str[10] < '0' || str[10] > '9' || str[11] < '0' || str[11] > '9' || str[12] != '\0')
		return 0;
	memset(out, 0, sizeof(*out));
	memcpy(out->data, str, 9);
	out->num = (SceUChar8)((str[10] - '0') * 10 + (str[11] - '0'));
	return 1;
}

static int load_trophy_map(const char *path) {
	FILE *f = fopen(path, "r");
	if (!f)
		return 0;
	s_map_count = 0;
	s_comm_id_str[0] = '\0';
	memset(s_id_to_key, 0, sizeof(s_id_to_key));

	char line[256];
	while (fgets(line, sizeof(line), f)) {
		size_t n = strlen(line);
		while (n > 0 && (line[n - 1] == '\n' || line[n - 1] == '\r'))
			line[--n] = '\0';
		if (n == 0 || line[0] == '#')
			continue;
		char *tab = strchr(line, '\t');
		if (!tab || tab == line)
			continue;
		*tab = '\0';
		const char *right = tab + 1;
		if (!strcmp(line, "np_comm_id")) {
			snprintf(s_comm_id_str, sizeof(s_comm_id_str), "%s", right);
			continue;
		}
		if (!right[0] || s_map_count >= TROPHY_MAX)
			continue;
		char *end = NULL;
		long id = strtol(line, &end, 10);
		if (!end || *end != '\0' || id <= 0 || id >= TROPHY_MAX)
			continue;
		snprintf(s_map[s_map_count].key, sizeof(s_map[s_map_count].key), "%s", right);
		s_map[s_map_count].id = (int)id;
		s_id_to_key[id] = s_map[s_map_count].key;
		s_map_count++;
	}
	fclose(f);
	return s_comm_id_str[0] != '\0' && s_map_count > 0;
}

static void teardown_np_resources(void) {
	if (s_ctx != TROPHY_INVALID) {
		sceNpTrophyDestroyContext(s_ctx);
		s_ctx = TROPHY_INVALID;
	}
	if (s_trophy_inited) {
		sceNpTrophyTerm();
		s_trophy_inited = 0;
	}
	if (s_np_inited) {
		sceNpTerm();
		s_np_inited = 0;
	}
	if (s_loaded_trophy) {
		sceSysmoduleUnloadModule(SCE_SYSMODULE_NP_TROPHY);
		s_loaded_trophy = 0;
	}
	if (s_loaded_np) {
		sceSysmoduleUnloadModule(SCE_SYSMODULE_NP);
		s_loaded_np = 0;
	}
}

static void disable_trophies(const char *reason) {
	int first = 0;
	pthread_mutex_lock(&s_lock);
	if (!s_disabled) {
		first = 1;
		s_disabled = 1;
		s_ready = 0;
		s_qhead = s_qtail = s_qcount = 0;
		memset(s_queued_mask, 0, sizeof(s_queued_mask));
		pthread_cond_broadcast(&s_cond);
	}
	pthread_mutex_unlock(&s_lock);
	if (first)
		vita_log_printf("[trophies] disabled: %s\n", reason);
}

// Tear down NP resources, then log one "disabled" line with the error code and NoTrpDrm hint.
static void fail(const char *what, int code) {
	teardown_np_resources();
	char msg[160];
	snprintf(msg, sizeof(msg), "%s failed: 0x%08X%s", what, (unsigned)code, error_hint(code));
	disable_trophies(msg);
}

static void *trophy_worker_main(void *arg) {
	(void)arg;
	for (;;) {
		pthread_mutex_lock(&s_lock);
		while (!s_stopping && !s_disabled && s_qcount == 0)
			pthread_cond_wait(&s_cond, &s_lock);
		if (s_stopping || s_disabled) {
			pthread_mutex_unlock(&s_lock);
			break;
		}
		int id = s_queue[s_qhead];
		s_qhead = (s_qhead + 1) % TROPHY_MAX;
		s_qcount--;
		if (mask_test(s_unlocked_mask, id) || mask_test(s_ignored_mask, id)) {
			mask_clear(s_queued_mask, id);
			pthread_mutex_unlock(&s_lock);
			continue;
		}
		int ctx = s_ctx;
		pthread_mutex_unlock(&s_lock);

		int handle = TROPHY_INVALID;
		int ret = sceNpTrophyCreateHandle(&handle);
		if (ret >= 0) {
			pthread_mutex_lock(&s_lock);
			int abort_now = s_stopping || s_disabled;
			if (!abort_now)
				s_inflight_handle = handle;
			pthread_mutex_unlock(&s_lock);
			if (!abort_now) {
				int plat_id = -1;
				ret = sceNpTrophyUnlockTrophy(ctx, handle, id, &plat_id);
				pthread_mutex_lock(&s_lock);
				s_inflight_handle = TROPHY_INVALID;
				pthread_mutex_unlock(&s_lock);
				if (ret == 0 && plat_id >= 0)
					vita_log_printf("[trophies] platinum #%03d unlocked\n", plat_id);
			} else {
				ret = 0;
			}
			sceNpTrophyDestroyHandle(handle);
		}
		if (s_stopping || s_disabled)
			break;

		if (ret == 0 || ret == ERR_ALREADY_UNLOCKED) {
			pthread_mutex_lock(&s_lock);
			mask_set(s_unlocked_mask, id);
			mask_clear(s_queued_mask, id);
			pthread_mutex_unlock(&s_lock);
			vita_log_printf("[trophies] unlocked #%03d (%s)\n", id, s_id_to_key[id] ? s_id_to_key[id] : "?");
		} else if (ret == ERR_PLATINUM_CANNOT_UNLOCK) {
			pthread_mutex_lock(&s_lock);
			mask_set(s_ignored_mask, id);
			mask_clear(s_queued_mask, id);
			pthread_mutex_unlock(&s_lock);
		} else {
			char msg[160];
			snprintf(msg, sizeof(msg), "unlock #%d failed: 0x%08X%s", id, (unsigned)ret, error_hint(ret));
			disable_trophies(msg);
			break;
		}
	}
	return NULL;
}

static int unlock_id(int id) {
	int queued = 0;
	pthread_mutex_lock(&s_lock);
	if (s_ready && !s_disabled && !s_stopping && !mask_test(s_unlocked_mask, id) &&
	    !mask_test(s_queued_mask, id) && !mask_test(s_ignored_mask, id) && s_qcount < TROPHY_MAX) {
		mask_set(s_queued_mask, id);
		s_queue[s_qtail] = id;
		s_qtail = (s_qtail + 1) % TROPHY_MAX;
		s_qcount++;
		pthread_cond_signal(&s_cond);
		queued = 1;
	}
	pthread_mutex_unlock(&s_lock);
	return queued;
}

int vita_trophies_unlock(const char *key) {
	if (!s_ready || s_disabled || !key || !key[0])
		return 0;
	for (int i = 0; i < s_map_count; i++)
		if (!strcmp(s_map[i].key, key))
			return unlock_id(s_map[i].id);
	vita_log_printf("[trophies] unknown achievement key: %s\n", key);
	return 0;
}

int vita_trophies_is_ready(void) {
	return s_ready && !s_disabled;
}

void vita_trophies_init(void) {
	SceIoStat st;
	if (sceIoGetstat(TROPHY_MAP_PATH, &st) < 0) {
		// VPK built with SKIP_TROPHIES=1: stay quiet and disabled.
		s_disabled = 1;
		return;
	}
	if (!load_trophy_map(TROPHY_MAP_PATH)) {
		disable_trophies("invalid " TROPHY_MAP_PATH);
		return;
	}
	SceNpCommunicationId comm_id;
	if (!parse_comm_id(s_comm_id_str, &comm_id)) {
		disable_trophies("invalid np_comm_id");
		return;
	}

	int ret;
	if (sceSysmoduleIsLoaded(SCE_SYSMODULE_NP) != SCE_SYSMODULE_LOADED) {
		if ((ret = sceSysmoduleLoadModule(SCE_SYSMODULE_NP)) < 0) {
			fail("load SCE_SYSMODULE_NP", ret);
			return;
		}
		s_loaded_np = 1;
	}
	if (sceSysmoduleIsLoaded(SCE_SYSMODULE_NP_TROPHY) != SCE_SYSMODULE_LOADED) {
		if ((ret = sceSysmoduleLoadModule(SCE_SYSMODULE_NP_TROPHY)) < 0) {
			fail("load SCE_SYSMODULE_NP_TROPHY", ret);
			return;
		}
		s_loaded_trophy = 1;
	}

	ret = sceNpInit(NULL, NULL);
	if (ret == 0)
		s_np_inited = 1;
	else if (ret != ERR_NP_ALREADY_INITED) {
		fail("sceNpInit", ret);
		return;
	}
	ret = sceNpTrophyInit(NULL);
	if (ret == 0)
		s_trophy_inited = 1;
	else if (ret != ERR_TROPHY_ALREADY_INITED) {
		fail("sceNpTrophyInit", ret);
		return;
	}

	uint8_t zero_sig[160];
	memset(zero_sig, 0, sizeof(zero_sig));
	ret = sceNpTrophyCreateContext(&s_ctx, &comm_id, zero_sig, 0);
	if (ret < 0) {
		s_ctx = TROPHY_INVALID;
		fail("create context", ret);
		return;
	}

	SceNpTrophySetupDialogParam setup_param;
	memset(&setup_param, 0, sizeof(setup_param));
	_sceCommonDialogSetMagicNumber(&setup_param.commonParam);
	setup_param.sdkVersion = PSP2_SDK_VERSION;
	setup_param.context = s_ctx;
	if ((ret = sceNpTrophySetupDialogInit(&setup_param)) < 0) {
		fail("setup dialog init", ret);
		return;
	}

	vita_log_printf("[trophies] setup started (%s, %d mapped)\n", s_comm_id_str, s_map_count);
	while (sceNpTrophySetupDialogGetStatus() == SCE_COMMON_DIALOG_STATUS_RUNNING) {
		glClearColor(0.0f, 0.0f, 0.0f, 1.0f);
		glClear(TROPHY_GL_COLOR_BUFFER_BIT);
		vglSwapBuffers(1);
	}

	SceNpTrophySetupDialogResult result;
	memset(&result, 0, sizeof(result));
	int res_ret = sceNpTrophySetupDialogGetResult(&result);
	int term_ret = sceNpTrophySetupDialogTerm();
	// SceCommonDialog resets controller sampling to digital and stops touch sampling on close.
	sceCtrlSetSamplingModeExt(SCE_CTRL_MODE_ANALOG_WIDE);
	sceTouchSetSamplingState(SCE_TOUCH_PORT_FRONT, SCE_TOUCH_SAMPLING_STATE_START);
	if (res_ret < 0 || term_ret < 0 || result.result != SCE_COMMON_DIALOG_RESULT_OK) {
		fail("setup", res_ret < 0 ? res_ret : (result.result < 0 ? result.result : term_ret));
		return;
	}

	// Seed already-unlocked trophies so repeat unlocks (rank reconciliation) are O(1) no-ops.
	memset(s_unlocked_mask, 0, sizeof(s_unlocked_mask));
	memset(s_queued_mask, 0, sizeof(s_queued_mask));
	memset(s_ignored_mask, 0, sizeof(s_ignored_mask));
	int handle = TROPHY_INVALID;
	ret = sceNpTrophyCreateHandle(&handle);
	if (ret >= 0) {
		SceNpTrophyUnlockState state;
		memset(&state, 0, sizeof(state));
		uint32_t count = 0;
		ret = sceNpTrophyGetTrophyUnlockState(s_ctx, handle, &state, &count);
		sceNpTrophyDestroyHandle(handle);
		if (ret >= 0)
			memcpy(s_unlocked_mask, state.bits, sizeof(s_unlocked_mask));
	}
	if (ret < 0) {
		fail("unlock state read", ret);
		return;
	}
	mask_set(s_ignored_mask, 0); // Platinum is unlocked by the firmware, never by us.

	int seeded = 0;
	for (int id = 1; id < TROPHY_MAX; id++)
		seeded += mask_test(s_unlocked_mask, id);

	s_ready = 1;
	if (pthread_create(&s_worker, NULL, trophy_worker_main, NULL) != 0) {
		s_ready = 0;
		teardown_np_resources();
		disable_trophies("worker thread creation failed");
		return;
	}
	s_worker_started = 1;
	vita_log_printf("[trophies] ready (%s, %d/%d already unlocked)\n", s_comm_id_str, seeded, s_map_count);
}

void vita_trophies_term(void) {
	pthread_mutex_lock(&s_lock);
	s_stopping = 1;
	s_ready = 0;
	if (s_inflight_handle != TROPHY_INVALID)
		sceNpTrophyAbortHandle(s_inflight_handle);
	pthread_cond_broadcast(&s_cond);
	pthread_mutex_unlock(&s_lock);

	if (s_worker_started) {
		pthread_join(s_worker, NULL);
		s_worker_started = 0;
	}
	teardown_np_resources();
}

#endif // VITA_HEADLESS
