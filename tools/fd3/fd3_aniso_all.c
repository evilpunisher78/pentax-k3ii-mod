/* fd3_aniso_all.c — Host-Build (Bench/Referenz) fuer eye_aniso.c (1.66). */
#include "eye_aniso.c"

/* Referenz der Selbsttests (build_stage_aniso.py) und read_crop.py: nur die Suche auf einer fertigen Kopie
 * (Geometrie x0, y0, sx, sy) */
int eye_aniso_search(const uint8_t *m, const int32_t *geo, const fd3_box *face, fd3_eye *out, const ez_params *p,
                     int32_t *ce)
{
    ea_geo g;
    g.x0 = geo[0]; g.y0 = geo[1]; g.sx = geo[2]; g.sy = geo[3];
    return ea_search(m, &g, face, out, p, ce);
}

/* Nur die Kopie (Referenz/Bench): geo[4] = x0, y0, sx, sy */
void eye_aniso_copy(const uint8_t *img, int stride, int W, int H, const int32_t *geo, uint8_t *dst)
{
    ea_geo g;
    g.x0 = geo[0]; g.y0 = geo[1]; g.sx = geo[2]; g.sy = geo[3];
    ea_copy(img, stride, W, H, &g, dst);
}

void eye_aniso_geom(const fd3_box *face, const ez_params *p, int32_t rq10, int32_t *geo)
{
    ea_geo g;
    ea_geom(face, p, rq10, &g);
    geo[0] = g.x0; geo[1] = g.y0; geo[2] = g.sx; geo[3] = g.sy;
}
