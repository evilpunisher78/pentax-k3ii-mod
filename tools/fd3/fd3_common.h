/* fd3_common.h — gemeinsame Typen/Helfer fuer tools/fd3 (freistehendes C99, keine Globals). */
#ifndef FD3_COMMON_H
#define FD3_COMMON_H
#include <stdint.h>
#include "../eye2/eye_refine.c"      /* udiv32, sdiv32, eye_refine (unveraendert) */

typedef struct { int32_t x, y, w, h; } fd3_box;                 /* Pixel des jeweiligen Bildes */
typedef struct { int32_t x_q4, y_q4, r_q4, conf; } fd3_eye;     /* Q4, Pixelmitte = 16i+8; conf 0..255 */

static uint32_t isqrt32(uint32_t v)
{
    uint32_t r = 0, b = 1u << 30;
    while (b > v) b >>= 2;
    while (b) {
        if (v >= r + b) { v -= r + b; r = (r >> 1) + b; }
        else r >>= 1;
        b >>= 2;
    }
    return r;
}
#endif
