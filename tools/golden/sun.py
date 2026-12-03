#!/usr/bin/env python3
"""sun.py - Sonnenstand und Goldene/Blaue Stunde (NOAA-Naeherung, ~0.01 Grad; Referenz fuer eine spaetere C-Fassung).

Definition (Fotografen-ueblich, in der Literatur nicht einheitlich):
  Goldene Stunde: Sonnenhoehe -4 .. +6 Grad, Blaue Stunde: -6 .. -4 Grad (Hoehe ohne Refraktion, Sonnenmitte).
  python3 tools/golden/sun.py 51.0 10.0 2026-12-02 1     (Breite, Laenge Ost+, Datum, UTC-Versatz in h)
"""
import math, sys
from datetime import datetime, timedelta, timezone

GOLD_HI, GOLD_LO, BLUE_LO = 6.0, -4.0, -6.0


def sun_pos(t_utc, lat, lon):
    """-> (Hoehe Grad, Azimut Grad ab Nord im Uhrzeigersinn)"""
    jd = t_utc.timestamp() / 86400.0 + 2440587.5
    T = (jd - 2451545.0) / 36525.0
    L0 = (280.46646 + T * (36000.76983 + 0.0003032 * T)) % 360
    M = 357.52911 + T * (35999.05029 - 0.0001537 * T)
    e = 0.016708634 - T * (0.000042037 + 0.0000001267 * T)
    Mr = math.radians(M)
    C = (math.sin(Mr) * (1.914602 - T * (0.004817 + 0.000014 * T)) + math.sin(2 * Mr) * (0.019993 - 0.000101 * T)
         + math.sin(3 * Mr) * 0.000289)
    om = 125.04 - 1934.136 * T
    lam = L0 + C - 0.00569 - 0.00478 * math.sin(math.radians(om))
    eps0 = 23 + (26 + (21.448 - T * (46.815 + T * (0.00059 - T * 0.001813))) / 60) / 60
    eps = math.radians(eps0 + 0.00256 * math.cos(math.radians(om)))
    dec = math.asin(math.sin(eps) * math.sin(math.radians(lam)))
    y = math.tan(eps / 2) ** 2
    L0r = math.radians(L0)
    eqt = 4 * math.degrees(y * math.sin(2 * L0r) - 2 * e * math.sin(Mr) + 4 * e * y * math.sin(Mr) * math.cos(2 * L0r)
                           - 0.5 * y * y * math.sin(4 * L0r) - 1.25 * e * e * math.sin(2 * Mr))
    mins = t_utc.hour * 60 + t_utc.minute + t_utc.second / 60
    ha = math.radians(((mins + eqt + 4 * lon) / 4) - 180)
    la = math.radians(lat)
    cz = math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(ha)
    zen = math.acos(max(-1, min(1, cz)))
    az = math.degrees(math.atan2(math.sin(ha), math.cos(ha) * math.sin(la) - math.tan(dec) * math.cos(la))) + 180
    return 90 - math.degrees(zen), az % 360


def crossings(day_local, tz_h, lat, lon, step_s=60):
    """Uebergaenge der Hoehe ueber 6/-0.833/-4/-6 Grad am lokalen Tag -> [(lokale Zeit, Schwelle, steigend)]"""
    tz = timezone(timedelta(hours=tz_h))
    t0 = datetime(day_local.year, day_local.month, day_local.day, tzinfo=tz)
    out, prev = [], None
    for s in range(0, 86400 + step_s, step_s):
        t = t0 + timedelta(seconds=s)
        h = sun_pos(t.astimezone(timezone.utc), lat, lon)[0]
        if prev is not None:
            for thr in (GOLD_HI, -0.833, GOLD_LO, BLUE_LO):
                if (prev[1] - thr) * (h - thr) < 0:
                    f = (thr - prev[1]) / (h - prev[1])
                    out.append((prev[0] + (t - prev[0]) * f, thr, h > prev[1]))
        prev = (t, h)
    return out


def phase(h):
    return "gold" if GOLD_LO <= h <= GOLD_HI else "blue" if BLUE_LO <= h < GOLD_LO else "day" if h > GOLD_HI else "night"


if __name__ == "__main__":
    lat, lon, d, tz = float(sys.argv[1]), float(sys.argv[2]), datetime.fromisoformat(sys.argv[3]), float(sys.argv[4])
    for t, thr, up in crossings(d, tz, lat, lon):
        print(t.strftime("%H:%M"), f"{thr:+.1f}", "steigend" if up else "fallend")
