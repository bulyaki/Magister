#ifndef MAGISTER_SDK_H
#define MAGISTER_SDK_H

#include <stdint.h>

#ifdef _WIN32
#  ifdef MAGISTER_SDK_BUILD
#    define MAGISTER_API __declspec(dllexport)
#  else
#    define MAGISTER_API __declspec(dllimport)
#  endif
#  define MAGISTER_CALL __cdecl
#else
#  define MAGISTER_API __attribute__((visibility("default")))
#  define MAGISTER_CALL
#endif

#ifdef __cplusplus
extern "C" {
#endif

typedef struct magister_publisher magister_publisher;

/* All strings are NUL-terminated UTF-8, borrowed for the duration of the call.
 * Open one publisher per visible surface, on a private absolute directory.
 * Returns NULL on failure. Call these synchronous functions off real-time threads. */
MAGISTER_API magister_publisher *MAGISTER_CALL magister_open(const char *directory_utf8);

/* Seed takes {"size":[width,height],"children":[...]}. Patch takes an array
 * of keyed edits. Both return the committed sequence or zero on failure. */
MAGISTER_API int64_t MAGISTER_CALL magister_seed(magister_publisher *, const char *utf8_json);
MAGISTER_API int64_t MAGISTER_CALL magister_patch(magister_publisher *, int64_t base, const char *utf8_json);

/* Returns one on success, zero if a new seed is required or an error occurred. */
MAGISTER_API int MAGISTER_CALL magister_heartbeat(magister_publisher *);

/* Stop and dispose after all calls on this handle finish. NULL is accepted. */
MAGISTER_API void MAGISTER_CALL magister_close(magister_publisher *);

#ifdef __cplusplus
}
#endif
#endif
