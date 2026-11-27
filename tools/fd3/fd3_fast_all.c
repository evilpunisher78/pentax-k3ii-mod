/* fd3_fast_all.c — Host-Build (Bench) fuer eye_fast.c (1.60). */
#include "eye_fast.c"

/* Referenz der Selbsttests (build_stage_fd3.py): nur die Suche auf einer fertigen Kopie (Geometrie x0, y0, step) */
int eye_fast_search(const uint8_t *m, const int32_t *geo, const fd3_box *face, fd3_eye *out, const ez_params *p,
                    int32_t *ce)
{
    ez_geo g;
    g.x0 = geo[0]; g.y0 = geo[1]; g.step = geo[2];
    return ez_search(m, &g, face, out, p, ce);
}
