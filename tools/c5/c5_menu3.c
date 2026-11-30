/*
 * c5_menu3.c — Stufe 1.92 (notes/stage_focal.md): c5_menu2.c (1.90) plus
 *   - Zeile 8 "SR BRENNW: nnMM": Wippe links/rechts waehlt die Brennweite fuer manuelle Objektive (Setting 0x94 = Index
 *     in die Firmware-Tabelle 0x02A56196, dazu die Verlaufsliste des Original-Dialogs). Acht Zeilen im 43er-Raster
 *     statt sieben im 48er (Platz zwischen y = 80 und der Fusslinie bei 428).
 *   - lvf_text / lvf_stub: Anzeige "nnmm" im Live View bei Objektiv ohne eigene Brennweitenmeldung (Typ 0..2), im sonst nur im Debug-Modus
 *     benutzten Textfeld 0x011020cb (Hook HLVF @0x0230CDDC, nur der Nicht-Debug-Zweig).
 * Der Rest ist unveraendert aus 1.90:
 *
 * Menueseite "C5" hinter C4 mit Schaltern (notes/stage_c5menu.md Abschnitt 8).
 *
 * Aufbau wie c5_menu.c (1.88): eigener Screen C5_SCREEN als Objekt der TEST-MODE-Seitenklasse mit vtable-Kopie
 * (c5_build statt FUN_024ac3bc, c5_focus statt 0x024acc20, c5_event statt FUN_024acc9c), eigene GUI-Gruppe 0x1410.
 * Neu: sieben Zeilen, die Zeile "DEBUG SEITE" entfaellt. Alle Schalter liegen als Bitmaske in EINEM Byte:
 * Setting C5_ID (Bank 0, unabhaengig vom USER-Modus). Zeile i gehoert Bit i. ROM-Default 0 = Verhalten von 1.86.
 * Die Bits lesen CAVEBWA4 (Bit 0) und die Schalter-Stubs C5G (tools/cave/c5_gates.py).
 * Bit gesetzt = Funktion AUS; Ausnahme C5_INV (Hersteller-Augensuche): Bit gesetzt = AN.
 *
 * Kein .data/.bss; die Zeilentexte liegen in .rodata dieses Blobs.
 */
typedef unsigned int u32;
typedef unsigned char u8;

/* Firmware (Adressen in c5_menu.ld) */
extern void  fw_page_begin(void *page, int z);                 /* FUN_026d5fe4: page+0xd0 = 1 */
extern void *fw_builder(void);                                 /* FUN_02709124: Ressourcen-Builder (Singleton) */
extern void  fw_builder_group(void *b, const void *group);     /* FUN_0270916c */
extern void *fw_widget(void *b, u32 res, int x, int y);        /* FUN_0270a1b8 */
extern void  fw_add_child(void *parent, void *child);          /* FUN_027085e4 */
extern void  fw_add_focus(void *row, void *w);                 /* FUN_02707b48: nur bei Fokus sichtbar */
extern void  fw_link(void *from, void *to, int dir);           /* FUN_02707b80: 0x1e = auf, 0x1f = ab */
extern void  fw_set_root(void *tree, void *root);              /* FUN_026fef1c */
extern void *fw_find(void *page, u32 res);                     /* FUN_026d60e8 */
extern void  fw_set_text(void *w, const char *s);              /* FUN_0270b4bc */
extern void *fw_cam(void);                                     /* FUN_026f1708: Kamera-Singleton */
extern u32   fw_set_get(void *store, int id, int slot);        /* FUN_02701ef4 */
extern void  fw_set_put(void *store, int id, int val, int slot); /* FUN_02700e84 */
extern void  fw_event_orig(void *page, u32 ev, u32 p3, u32 p4);  /* FUN_024acc9c */
extern u32   fw_debug(void *cam);                              /* FUN_026fceec: DEBUG-Flag (Argument unbenutzt) */
extern u32   fw_dial_group(int a, int b);                      /* FUN_026ff660(8, 0): Kategoriesprung? */
extern u32   fw_tab_next(void *tabctx, u32 screen, u32 dir, u32 step, u32 z, u32 dbg, u32 group);  /* FUN_024aec54 */
extern void  fw_goto(void *page, u32 screen, u32 ev, u32 a, u32 b, u32 c);                      /* FUN_026d5ff0 */
extern u32   fw_mru_get(void *store, int i);                   /* FUN_02700e7c: Verlauf Brennweitendialog, i = 0..8 */
extern void  fw_mru_put(void *store, int val, int i);          /* FUN_02700e50 */
extern u32   fw_lens_type(void *cam);                          /* FUN_026f5038: Objektivtyp (Item 1 der Objektivdaten) */
extern u32   fw_lv_low(void *cam);                             /* FUN_026f7214: Setting 0x8d == 1 */
extern const unsigned short fw_focal_mm[];                     /* 0x02A56196: u16[38], Index -> mm (FUN_026eec70) */
extern const u8   c5_group[];                                  /* eigene GUI-Gruppe 0x1410 (C5DAT) */

#define RES(n)      (0x01410000u + (n))
#define C5_SCREEN   0x68
#define COL(n)      ((int)(((n) & 0xfff) << 4))                /* = FUN_0270b29c / FUN_0270b2a8 */
#define C5_ROWS     8                                          /* Zeilen 0..6 Schalter, Zeile 7 Brennweite */
#define C5_SW       7
#define ROW_FOC     7
#define ROW_Y(i)    (80 + 43 * (i))                            /* Markierungsbalken; Text und Pfeil 2 hoeher (48er-Box) */
#define FOC_ID      0x94                                       /* Setting "Input Focal Length": Index 0..37 */
#define FOC_N       38
#define FOC_MRU     9
#define BANK_CUR    0xff
#define C5_ID       0x151
#define C5_INV      0x40                                       /* Bits mit umgekehrtem Sinn (gesetzt = an) */
/* Ressourcen je Zeile: 0..5 wie die TEST-MODE-Seite, Zeilen 6/7 eigene Nummern (0x009/0x021/0x022 sind Fuss) */
#define ROWC(i)     RES((i) < 6 ? 0x003 + (i) : 0x030 + 4 * ((i) - 6))        /* Container */
#define ROWT(i)     RES((i) < 6 ? 0x00f + 3 * (i) : 0x031 + 4 * ((i) - 6))    /* Text */
#define ROWB(i)     RES((i) < 6 ? 0x010 + 3 * (i) : 0x032 + 4 * ((i) - 6))    /* Markierungsbalken */
#define ROWI(i)     RES((i) < 6 ? 0x011 + 3 * (i) : 0x033 + 4 * ((i) - 6))    /* Pfeil rechts */
#define EV_RIGHT    0x21
#define EV_LEFT     0x20
#define EV_DIAL_FWD 0x2c
#define EV_DIAL_REV 0x2d
#define PAGE_FOCUS  0xd4                                       /* FUN_026cbcbc */
#define PAGE_CAM    0xb4                                       /* FUN_026da5e4 */
#define PAGE_TABCTX 0xc8                                       /* FUN_024b17d8 */

static void *c5_store(void)
{
    void *cam = fw_cam();
    return cam ? *(void **)((u8 *)cam + 0xc) : (void *)0;
}

/* Texte: nur Grossbuchstaben, Ziffern, Leerzeichen, ':' (Glyphen am Body in der Firmware-Info-Zeile bestaetigt) */
#ifdef C5_EN
#define T(de, en)   en                                         /* Stufe 2.46: englische Menuetexte */
#else
#define T(de, en)   de
#endif
static const char *const c5_txt[C5_SW][2] = {               /* [Zeile][0 = an, 1 = aus] */
    { T("BW HEBEL: AN", "BW LEVER: ON"), T("BW HEBEL: AUS", "BW LEVER: OFF") },
    { T("FX LOOKS: AN", "FX LOOKS: ON"), T("FX LOOKS: AUS", "FX LOOKS: OFF") },
    { T("HALBDRUCK LUPE: AN", "HALF PRESS ZOOM: ON"), T("HALBDRUCK LUPE: AUS", "HALF PRESS ZOOM: OFF") },
    { T("LUPE AUF AUGE: AN", "ZOOM TO EYE: ON"), T("LUPE AUF AUGE: AUS", "ZOOM TO EYE: OFF") },
    { T("CAF AUF AUGE: AN", "CAF TO EYE: ON"), T("CAF AUF AUGE: AUS", "CAF TO EYE: OFF") },
    { T("AUGENRAHMEN: AN", "EYE FRAME: ON"), T("AUGENRAHMEN: AUS", "EYE FRAME: OFF") },
    { T("PENTAX AUGENSUCHE: AN", "PENTAX EYE DETECT: ON"), T("PENTAX AUGENSUCHE: AUS", "PENTAX EYE DETECT: OFF") },
};

static u32 c5_bits(void *st)
{
    return st ? fw_set_get(st, C5_ID, 0) & 0xff : 0;
}

#ifdef C5_PAGE2
/* Seite 2 ("6", Stufe 2.30, notes/stage_c5p2.md): fuenf Schalter der eigenen Stufen in Setting 0x2AD (global, Slot 0),
 * Bit gesetzt = AN, ausser P2_INV (Auto-ISO-Zeit: gesetzt = AUS; ROM-Default 0 = Auto-ISO an wie 2.28, Rest aus).
 * Bit 7 = C5 zeigt Seite 2 (bleibt beim Verlassen stehen: vorwaerts
 * verlaesst man C5 nur von Seite 2, rueckwaerts nur von Seite 1 -> Wiedereintritt landet auf der passenden Seite). */
#define P2_ID       0x2AD
#if defined(C5_PEAK) || defined(C5_BLINK)
#define P2_SW       6                                          /* Bit 5: 2.34 PEAKING DUNKEL (verworfen) bzw. 2.36 PEAKING BLINKT */
#elif defined(C5_MLENS)
#define P2_SW       7                                          /* 2.56: Zeile 6 leer (Bit 5 = PEAKING BLINKT der 2.36-Linie,
                                                                  hier ohne Funktion), Zeile 7 = Bit 6 M LENS APERTURE */
#define P2_SKIP     0x20                                       /* Bits ohne Zeile: kein Text, rechts ohne Wirkung */
#else
#define P2_SW       5
#endif
#define P2_PAGE     0x80
#define P2_INV      0x04                                       /* Bits mit umgekehrtem Sinn (mod_sw.h MSW_INV) */
static const char *const p2_txt[P2_SW][2] = {               /* [Zeile][0 = an, 1 = aus] */
    { T("LICHTERMESSUNG: AN", "HIGHLIGHT METER: ON"), T("LICHTERMESSUNG: AUS", "HIGHLIGHT METER: OFF") },
    { T("ZEITWARNUNG LV: AN", "SHUTTER WARN LV: ON"), T("ZEITWARNUNG LV: AUS", "SHUTTER WARN LV: OFF") },
    { T("AUTO ISO ZEIT: AN", "AUTO ISO SHUTTER: ON"), T("AUTO ISO ZEIT: AUS", "AUTO ISO SHUTTER: OFF") },
    { T("PROFILNAME LV: AN", "PROFILE NAME LV: ON"), T("PROFILNAME LV: AUS", "PROFILE NAME LV: OFF") },
    { T("FOKUSWERT LV: AN", "FOCUS VALUE LV: ON"), T("FOKUSWERT LV: AUS", "FOCUS VALUE LV: OFF") },
#ifdef C5_PEAK
    { T("PEAKING DUNKEL: AN", "PEAKING DARK: ON"), T("PEAKING DUNKEL: AUS", "PEAKING DARK: OFF") },
#endif
#ifdef C5_BLINK
    { T("PEAKING BLINKT: AN", "PEAKING BLINK: ON"), T("PEAKING BLINKT: AUS", "PEAKING BLINK: OFF") },
#endif
#ifdef C5_MLENS
    { " ", " " },                                              /* Bit 5: nicht belegt (P2_SKIP) */
    { T("M OBJ BLENDE: AN", "M LENS APERTURE: ON"), T("M OBJ BLENDE: AUS", "M LENS APERTURE: OFF") },
#endif
};

static u32 p2_bits(void *st)
{
    return st ? fw_set_get(st, P2_ID, 0) & 0xff : 0;
}
#endif

/* Dezimalzahl ohne Division (kein __aeabi_uidiv im Blob); v < 10000 (Tabelle: 8 .. 2000) */
static char *c5_dec(char *o, u32 v)
{
    static const unsigned short p10[3] = { 1000, 100, 10 };
    int k, lead = 0;
    for (k = 0; k < 3; k++) {
        u32 d = 0;
        while (v >= p10[k]) { v -= p10[k]; d++; }
        if (d || lead) {
            *o++ = (char)('0' + d);
            lead = 1;
        }
    }
    *o++ = (char)('0' + v);
    return o;
}

static u32 c5_foc_idx(void *st)
{
    return st ? fw_set_get(st, FOC_ID, BANK_CUR) & 0xff : 0xff;
}

/* Brennweite setzen wie der Original-Dialog (FUN_02700f08: Setting 0x94 + Verlauf), aber ohne den Verlauf mit jedem
 * Zwischenschritt zu fuellen: der neue Wert ersetzt Platz 0; steht er schon weiter hinten, tauscht er mit Platz 0.
 * Der Original-Dialog nimmt Platz 0 als aktuellen Wert (0x023caee4), darum muss Platz 0 == Setting 0x94 bleiben. */
static void c5_foc_set(void *st, u32 idx)
{
    u32 old = fw_mru_get(st, 0) & 0xff;
    int j;

    fw_set_put(st, FOC_ID, (int)idx, BANK_CUR);
    if (old == idx)
        return;
    for (j = 1; j < FOC_MRU; j++) {
        if ((fw_mru_get(st, j) & 0xff) == idx) {
            fw_mru_put(st, (int)old, j);
            break;
        }
    }
    fw_mru_put(st, (int)idx, 0);
}

#ifdef C5_LENS
/* Objektivprofile (notes/stage_lens.md): Logik im Blob MLENS (tools/mod/mod_lens.c), hier nur Setting-Zugriffe.
 * Zeile ROW_FOC blaettert durch [Profil 1..9 aus MODCFG.INI, Brennweite 0..37]; Profil = Setting 0x2AC (global). */
#define ML_ID       0x2AC
extern u32 mlens_next(u32 k, u32 idx, u32 right);              /* MLENS +0: (neues k << 8) | neuer Index */
extern u32 mlens_label(u32 k, u32 idx, char *out);             /* MLENS +4: 1 = Profiltext (<= 23 Zeichen) in out */

static void c5_lens_move(void *st, int right)
{
    u32 k = fw_set_get(st, ML_ID, 0) & 0xff, r = mlens_next(k, c5_foc_idx(st), (u32)right), nk = r >> 8;
    if (nk != k)
        fw_set_put(st, ML_ID, (int)nk, 0);
    c5_foc_set(st, r & 0xff);
}
#endif

static void c5_label(void *page, int row)
{
    void *w = fw_find(page, ROWT(row));
    u32 off;
    if (!w)
        return;
#ifdef C5_PAGE2
    {
        u32 b = p2_bits(c5_store());
        if (b & P2_PAGE) {
            fw_set_text(w, row < P2_SW ? p2_txt[row][(((b ^ P2_INV) >> row) & 1) ^ 1] : " ");
            return;
        }
    }
#endif
    if (row == ROW_FOC) {
#ifdef C5_LENS
        {
            void *st = c5_store();
            char lb[24];
            if (st && mlens_label(fw_set_get(st, ML_ID, 0) & 0xff, c5_foc_idx(st), lb)) {
                fw_set_text(w, lb);
                return;
            }
        }
#endif
        static const char pre[] = T("SR BRENNW: ", "SR FOCAL: ");
        char buf[20], *o = buf;
        const char *s;
        u32 idx = c5_foc_idx(c5_store());
        for (s = pre; *s; s++)
            *o++ = *s;
        if (idx < FOC_N) {
            o = c5_dec(o, fw_focal_mm[idx]);
            *o++ = 'M';
            *o++ = 'M';
        } else {
            *o++ = '-';
        }
        *o = 0;
        fw_set_text(w, buf);
        return;
    }
    off = ((c5_bits(c5_store()) ^ C5_INV) >> row) & 1;
    fw_set_text(w, c5_txt[row][off]);
}

/* Gruppe 0x1410 beim Builder anmelden, aber nur einmal (Review M1): der Builder leert seine Gruppenliste nie
 * (Vektor begin +4 / end +8, wie FUN_0285a2d8 / FUN_0285a2b8), und FUN_0270916c gibt fuer jedes Duplikat eine
 * Debug-Meldung auf den UART aus. Die Factory findet die Gruppe ueber die ID, die Position in der Liste ist egal. */
static void c5_reg(void *b)
{
    void **p = *(void ***)((u8 *)b + 4), **e = *(void ***)((u8 *)b + 8);
    for (; p != e; p++)
        if (*p == (void *)c5_group)
            return;
    fw_builder_group(b, c5_group);
}

/* Reiterleiste wie auf C1..C4 (dort Kinder des Tab-Containers, Icons 48x48 bei y = 0): vier Kategorien, aktiver
 * Reiter, "C", Ziffern 1..4 inaktiv; die "5" gibt es nicht als Icon -> ASCII-Text. Koordinaten in Pixeln. */
#define TAB_ICONS   10
#define R_ICON(i)   RES(0x040 + (i))
#define R_FIVE      RES(0x04a)                                 /* Text "5" */
#define R_TABFOCUS  RES(0x04b)                                 /* Markierung 48x48 hinter der "5" (nur mit Fokus) */
#define R_LINE_L    RES(0x04c)                                 /* Kopflinien links/rechts wie C1..C4 */
#define R_LINE_R    RES(0x04d)
#define FIVE_X      480
#define FIVE_Y      8
#define FIVE_SLOT_X 464
static const unsigned short c5_tab_x[TAB_ICONS] = { 16, 64, 112, 160, 208, 224, 272, 320, 368, 416 };

void c5_build(void *page)
{
    void *b, *root, *head, *tab, *foot, *row[C5_ROWS], *w;
    int i;

    fw_page_begin(page, 0);
    b = fw_builder();
    c5_reg(b);
    root = fw_widget(b, RES(0x000), 0, 0);
    head = fw_widget(b, RES(0x001), 0, 0);
    tab  = fw_widget(b, RES(0x002), 0, 0);
    for (i = 0; i < C5_ROWS; i++)
        row[i] = fw_widget(b, ROWC(i), 0, 0);
    foot = fw_widget(b, RES(0x009), 0, 0);

    fw_add_child(head, fw_widget(b, RES(0x00a), COL(0), COL(4)));
    fw_add_child(head, fw_widget(b, RES(0x00b), COL(0), COL(0x1b) - 4));
    fw_add_child(head, fw_widget(b, R_LINE_L, 0, 46));
    fw_add_child(head, fw_widget(b, R_LINE_R, 704, 46));
    for (i = 0; i < TAB_ICONS; i++)
        fw_add_child(tab, fw_widget(b, R_ICON(i), c5_tab_x[i], 0));
    fw_add_child(tab, fw_widget(b, R_FIVE, FIVE_X, FIVE_Y));
    for (i = 0; i < C5_ROWS; i++)
        fw_add_child(row[i], fw_widget(b, ROWT(i), COL(1), ROW_Y(i) - 2));
    fw_add_child(foot, fw_widget(b, RES(0x021), COL(1), COL(0x1b)));
    fw_add_child(foot, fw_widget(b, RES(0x022), COL(7), COL(0x1b)));

    fw_add_child(root, head);
    fw_add_child(root, tab);
    for (i = 0; i < C5_ROWS; i++)
        fw_add_child(root, row[i]);
    fw_add_child(root, foot);

    fw_add_focus(tab, fw_widget(b, R_TABFOCUS, FIVE_SLOT_X, 0));
    for (i = 0; i < C5_ROWS; i++) {
        w = fw_widget(b, ROWB(i), COL(0), ROW_Y(i));
        fw_add_focus(row[i], w);
        w = fw_widget(b, ROWI(i), COL(0x26), ROW_Y(i) - 2);
        fw_add_focus(row[i], w);
    }
    /* Fokuskette: Tab-Zeile <-> Zeilen, ringfoermig wie im Original */
    fw_link(tab, row[C5_ROWS - 1], 0x1e);
    fw_link(tab, row[0], 0x1f);
    for (i = 0; i < C5_ROWS; i++) {
        fw_link(row[i], i ? row[i - 1] : tab, 0x1e);
        fw_link(row[i], i + 1 < C5_ROWS ? row[i + 1] : tab, 0x1f);
    }
    fw_set_root((u8 *)page + 0xc, root);
    for (i = 0; i < C5_ROWS; i++)
        c5_label(page, i);
#ifdef C5_PAGE2
    if (p2_bits(c5_store()) & P2_PAGE) {
        w = fw_find(page, R_FIVE);
        if (w)
            fw_set_text(w, "6");
    }
#endif
}

#ifdef C5_PAGE2
/* Seite wechseln: Bit 7 umschalten, alle Zeilen und die Reiterziffer neu beschriften (Fokus bleibt auf der Tab-Zeile
 * bzw. der Zeile; leere Zeilen der Seite 2 reagieren nicht) */
static void p2_flip(void *page, void *st)
{
    void *w;
    int i;
    u32 b = p2_bits(st) ^ P2_PAGE;
    fw_set_put(st, P2_ID, (int)b, 0);
    for (i = 0; i < C5_ROWS; i++)
        c5_label(page, i);
    w = fw_find(page, R_FIVE);
    if (w)
        fw_set_text(w, (b & P2_PAGE) ? "6" : "5");
}
#endif

/* 'bl' aus den Aufbaufunktionen von C1..C4 anstelle des letzten fw_add_child(Tab-Container, Fokusanker):
 * haengt danach die "5" in die Reiterleiste. Die Gruppe 0x1410 wird dazu beim Builder angemeldet (wie in c5_build);
 * fw_widget findet die Ressource ueber die Gruppen-ID. */
void c5_tab5(void *tab, void *anchor)
{
    void *b, *w;

    fw_add_child(tab, anchor);
    b = fw_builder();
    c5_reg(b);
    w = fw_widget(b, R_FIVE, FIVE_X, FIVE_Y);
    if (w)
        fw_add_child(tab, w);
}

/* vt+0xbc (statt 0x024acc20): Startfokus. Der Wurzel-Container fragt mit seiner eigenen ResID nach dem Kind, das den
 * Fokus bekommt; das Original antwortet nur fuer 0x0140f000 (Review M1). C5 hat keine Unterscreens -> immer Tab-Zeile. */
u32 c5_focus(void *page, u32 res)
{
    (void)page;
    return res == RES(0x000) ? RES(0x002) : res;
}

void c5_event(void *page, u32 ev, u32 p3, u32 p4)
{
    u32 focus = *(u32 *)((u8 *)page + PAGE_FOCUS);
    u32 dir, step, group, dbg, next;
#ifdef C5_PAGE2
    void *st2 = c5_store();
    u32 p2 = p2_bits(st2) & P2_PAGE;

    if (p2 && (ev == EV_RIGHT || ev == EV_LEFT) && focus != RES(0x002)) {   /* Seite 2: Zeilen 1..5 = Schalter */
        int i;
        if (ev == EV_RIGHT && st2) {
            for (i = 0; i < P2_SW; i++) {
                if (focus == ROWC(i)) {
#ifdef P2_SKIP
                    if (P2_SKIP & (1u << i))
                        break;                                 /* leere Zeile: ohne Wirkung */
#endif
                    fw_set_put(st2, P2_ID, (int)(p2_bits(st2) ^ (1u << i)), 0);
                    c5_label(page, i);
                    break;
                }
            }
        }
        return;
    }
#endif

    if ((ev == EV_RIGHT || ev == EV_LEFT) && focus == ROWC(ROW_FOC)) {   /* Brennweite: links/rechts = Wert -/+ */
        void *st = c5_store();
        if (st) {
#ifdef C5_LENS
            c5_lens_move(st, ev == EV_RIGHT);
#else
            u32 idx = c5_foc_idx(st);
            if (idx >= FOC_N)
                idx = 0;
            else if (ev == EV_RIGHT)
                idx = idx + 1 < FOC_N ? idx + 1 : 0;
            else
                idx = idx ? idx - 1 : FOC_N - 1;
            c5_foc_set(st, idx);
#endif
            c5_label(page, ROW_FOC);
        }
        return;
    }
    if (ev == EV_RIGHT && focus != RES(0x002)) {               /* rechts auf einer Zeile: Bit der Zeile umschalten */
        int i;
        for (i = 0; i < C5_SW; i++) {
            if (focus == ROWC(i)) {
                void *st = c5_store();
                if (st) {
                    fw_set_put(st, C5_ID, (int)(c5_bits(st) ^ (1u << i)), 0);
                    c5_label(page, i);
                }
                break;
            }
        }
        return;
    }
    if (ev == EV_LEFT || ev == EV_RIGHT) {                     /* Tab-Zeile: eine Seite zurueck/vor */
        if (focus != RES(0x002))
            return;
        dir = ev == EV_RIGHT;
        step = 1;
        group = 0;
    } else if (ev == EV_DIAL_FWD || ev == EV_DIAL_REV) {       /* Einstellrad */
        group = fw_dial_group(8, 0);
        dir = ev == EV_DIAL_FWD;
        step = p3;
    } else {
        fw_event_orig(page, ev, p3, p4);                       /* MENU, Ausloeser usw. (keine Screen-ID im Spiel) */
        return;
    }
#ifdef C5_PAGE2
    if (st2 && (dir ? !p2 : p2)) {                              /* vor auf Seite 1 -> "6", zurueck auf Seite 2 -> "5" */
        p2_flip(page, st2);
        return;
    }
#endif
    dbg = fw_debug(*(void **)((u8 *)page + PAGE_CAM));
    next = fw_tab_next(*(void **)((u8 *)page + PAGE_TABCTX), C5_SCREEN, dir, step, 0, dbg, group);
    if (next)
        fw_goto(page, next, ev & 0xffff, 0, 0, 0);
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Live View: Brennweite im Textfeld 0x011020cb (Typ 8, Lage (16, 368) in den LCD-Layouts 0/1). Die Firmware fuellt das
 * Feld nur im Debug-Modus ("Debug Mode", Funktion 0x0230cd88, Tail-Call aus FUN_02314d68) und blendet es sonst aus.
 * HLVF ersetzt dort `beq 0x0230cef4` (Debug-Flag == 0) durch `beq lvf_stub`; der Debug-Zweig bleibt unberuehrt.
 * An der Hook-Stelle gilt: r6 = LV-Screen, r8 = Widget, r4 = r7 = 0, [sp+0x28] = 0 (Anzeige-Flag fuer das Widget).
 * Rueckgabe lvf_text: 0 = nichts (Ablauf wie Original), 1 = anzeigen, 2 = anzeigen und 96 px hoeher (dieselbe Bedingung,
 * mit der die Firmware "Debug Mode" hochschiebt: Setting 0x8d == 1 oder screen+0x137 == 1).
 */
#define LV_F0       0xf0                                       /* 1 = LV normal, 4 = Lupe, 5 = ? (Debug-Text: 1 und 5) */
#define LV_F1       0xf1
#define LV_LOW      0x137
/* Objektivtyp 0..2: FUN_026ec798 liefert Brennweite 0, die Kamera rechnet dann mit der eingegebenen (FUN_02516330).
 * (FUN_026f1ac0 ist NICHT "manuelles Objektiv", sondern die Movie-Stellung des Schalters: notes/movie_switch_bw.md.) */
#define LENS_NOFOCAL 2

/* Steht s schon im Widget? Glyph-Vektor [w+0x24, w+0x28), Element = font_tab[c - 0x20] wie in FUN_0270b4bc
 * (font = vt[0xcc](w), font_tab = *(font + 4)). Spart das Dirty-Flag bei jedem Auffrischen. */
static int lvf_same(void *w, const char *s)
{
    const u32 *b = *(const u32 **)((u8 *)w + 0x24), *e = *(const u32 **)((u8 *)w + 0x28);
    void *font = ((void *(*)(void *))(*(u32 **)w)[0xcc / 4])(w);
    const u32 *tab = *(const u32 **)((u8 *)font + 4);

    for (; *s; s++, b++)
        if (b == e || *b != tab[(u8)*s - 0x20])
            return 0;
    return b == e;
}

u32 lvf_text(void *page, void *w)
{
    u8 *p = (u8 *)page;
    void *cam, *st;
    u32 idx;
    char buf[8], *o;

    if ((p[LV_F0] != 1 && p[LV_F0] != 5) || p[LV_F1] || !w)
        return 0;
    cam = *(void **)(p + PAGE_CAM);
    if (!cam || fw_lens_type(cam) > LENS_NOFOCAL)
        return 0;
    st = *(void **)((u8 *)cam + 0xc);
    idx = c5_foc_idx(st);
    if (idx >= FOC_N)
        return 0;
    o = c5_dec(buf, fw_focal_mm[idx]);
    *o++ = 'm';
    *o++ = 'm';
    *o = 0;
    if (!lvf_same(w, buf))
        fw_set_text(w, buf);
    return (fw_lv_low(cam) || p[LV_LOW] == 1) ? 2 : 1;
}

__asm__(
    ".section .text.lvf_stub,\"ax\",%progbits\n"
    ".arm\n"
    ".global lvf_stub\n"
    "lvf_stub:\n"
    "    mov   r0, r6\n"                 /* LV-Screen */
    "    mov   r1, r8\n"                 /* Textfeld 0x011020cb */
    "    bl    lvf_text\n"
    "    cmp   r0, #0\n"
    "    movne r1, #1\n"
    "    strne r1, [sp, #0x28]\n"        /* Anzeige-Flag, das 0x0230cf10 an show() gibt */
    "    cmp   r0, #2\n"
    "    moveq r7, #1\n"                 /* Versatz an: vt[0x58](w, 1, -96) */
    "    mvneq r4, #95\n"
    "    b     fw_lv_dbg_tail\n"         /* 0x0230cef4 */
);
