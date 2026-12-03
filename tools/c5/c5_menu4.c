/*
 * c5_menu4.c — Stufe 2.92 "c5ui" (notes/stage_c5ui.md): Neubau der eigenen Menueseiten C5/C6 nach dem UI-Review
 * notes/ui_review_c5.md. Nachfolger von c5_menu3.c (2.91, bleibt fuer die Vorgaenger bytegleich nachbaubar).
 *
 * Gegenueber 2.91:
 *   - Eine Zeilentabelle {Setting, Bit, Flags, Text} fuer beide Seiten (Review C1), ein Handler. Belegung Review 6b mit
 *     der Objektivzeile oben: C5 = Objektiv, M-Blende, Auto-ISO-Zeit, Mittenbetont, Augenerkennung, Halbdruck-Lupe,
 *     Zoom auf AF-Punkt; C6 = LV Zeitwarnung, LV Schaerfewert, LV Objektivname, LV Goldene Stunde, Mono-Hebel,
 *     Fx Looks, (leer). Bits behalten ihre Bedeutung (C5G-Stubs, LYESG, GOLD, MLAP, MLV, MAISO lesen sie).
 *   - Texte als Firmware-Ressourcentext (GUI-Typ 3, Menueschrift mit Klein-/Grossbuchstaben und Umlauten wie C1..C4)
 *     statt ASCII-Typ 7; Name links mit fortlaufender Nummer (27. ... 39.), Wert in eigener Spalte (Review C2/B1/B7).
 *     Deutsch, wenn die Kamera auf Deutsch steht (Sprachobjekt FUN_02874138 +8 == 2), sonst Englisch (Review C5).
 *     Die Texte liegen im Abschnitt .c5txt und werden NACH dem Linken vom Builder in die Firmware-Kodierung
 *     (Latein: ASCII - 0x1e, Umlaute 0x6d..0x73) umgesetzt; der C-Code liest sie nie als ASCII.
 *   - Schalter: rechts = AN, links = AUS (idempotent), OK = umschalten (Review B2). Werte "Ein/Aus", "Ein, ohne INI",
 *     wenn die Funktion den MODC2-Block braucht und er fehlt (B5); Mittenbetont: "Lichter"/"Normal", Hinweis bei
 *     Spot bzw. Mehrfeld mit Objektiv mit Blendenuebertragung (B5).
 *   - Objektivzeile: OK oder rechts oeffnet den Bearbeitungsmodus (Pfeile links/rechts sichtbar), dort aendern links/
 *     rechts/hinteres Rad, OK oder MENU beendet ihn (Review C6). Zustand in der Seitenerweiterung (C5F2 alloziert
 *     0xE8 + EXT_SIZE), nie global.
 *   - Seite beim Eintritt nach Richtung (B3): vom Vorgaenger C4 (0x44) -> C5, vom Nachfolger Aufnahme 1 (0x37) -> C6,
 *     sonst (MENU, Seitenwechsel innerhalb) die gemerkte Seite (0x2AD Bit 7). Vorgaenger-Screen = page+0xe6 (setzt das
 *     TEST-MODE-Init FUN_024ac32c = vt+0x98 aus dem Eintrittsparameter +8; c5_init liest param+8 selbst, waehlt und
 *     beschriftet VOR FUN_024ac32c, weil das am Ende zeichnet - sonst eine Bildfolge die alte Seite, 2.92 Abschnitt 9).
 *   - Startfokus wie C1..C4 beim Reiterwechsel (B4): die Reiterzeile (Firmware ebenso, Zwilling 2026-12-02); der
 *     Seitenwechsel C5 <-> C6 betritt den Screen neu (wie ein Reiterwechsel), Fokus ebenfalls Reiterzeile.
 *   - Vorderes Rad wechselt die Kategorie wie C4 (N6), hinteres Rad/Wippe auf der Reiterzeile blaettert C5 <-> C6.
 *   - Reiterleiste: "5" und "6" immer sichtbar, aktive Seite mit orangem Unterstrich wie die Firmware-Reiter,
 *     Reiterfokus als gruener Rahmen (Review C3); Panel und Balken 720 breit (C4), 48er-Raster (A1).
 * lvf_text / lvf_stub (Brennweite im LV, Hook HLVF7 ueber MLVW) unveraendert aus c5_menu3.c.
 *
 * Kein .data/.bss; Zustand nur in den Settings 0x151/0x2AD/0x94/0x2AC und der Seitenerweiterung (0xde wird nicht geschrieben).
 */
typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

/* Firmware (Adressen in c5_menu4.ld) */
extern void  fw_page_begin(void *page, int z);                 /* FUN_026d5fe4: page+0xd0 = 1 */
extern void *fw_builder(void);                                 /* FUN_02709124 */
extern void  fw_builder_group(void *b, const void *group);     /* FUN_0270916c */
extern void *fw_widget(void *b, u32 res, int x, int y);        /* FUN_0270a1b8 */
extern void  fw_add_child(void *parent, void *child);          /* FUN_027085e4 */
extern void  fw_add_focus(void *row, void *w);                 /* FUN_02707b48: nur bei Fokus sichtbar */
extern void  fw_link(void *from, void *to, int dir);           /* FUN_02707b80: 0x1e = auf, 0x1f = ab */
extern void  fw_set_root(void *tree, void *root);              /* FUN_026fef1c */
extern void *fw_find(void *page, u32 res);                     /* FUN_026d60e8 */
extern void  fw_set_text(void *w, const char *s);              /* FUN_0270b4bc (ASCII-Typ 7/8, nur lvf_text) */
extern void *fw_cam(void);                                     /* FUN_026f1708: Kamera-Singleton */
extern u32   fw_set_get(void *store, int id, int slot);        /* FUN_02701ef4 */
extern void  fw_set_put(void *store, int id, int val, int slot); /* FUN_02700e84 */
extern u32   fw_cur_get(void *cam, int id);                    /* FUN_026f1a50: Setting im aktuellen Slot */
extern void  fw_event_orig(void *page, u32 ev, u32 p3, u32 p4);  /* FUN_024acc9c */
extern void  fw_init_orig(void *page, void *param);            /* FUN_024ac32c (vt+0x98): page+0xe6 = param+8 */
extern void  fw_focus_in_orig(void *page, u32 res);            /* FUN_024b15bc (vt+0xc0): page+0xd4 = res */
extern u32   fw_debug(void *cam);                              /* FUN_026fceec */
extern u32   fw_tab_next(void *tabctx, u32 screen, u32 dir, u32 step, u32 z, u32 dbg, u32 group);  /* FUN_024aec54 */
extern void  fw_goto(void *page, u32 screen, u32 ev, u32 a, u32 b, u32 c);                      /* FUN_026d5ff0 */
extern u32   fw_mru_get(void *store, int i);                   /* FUN_02700e7c */
extern void  fw_mru_put(void *store, int val, int i);          /* FUN_02700e50 */
extern u32   fw_lens_type(void *cam);                          /* FUN_026f5038 */
extern u32   fw_lv_low(void *cam);                             /* FUN_026f7214 */
extern u8   *fw_lang_obj(void);                                /* FUN_02874138: Sprachobjekt, +8 = Sprache (2 = deutsch) */
extern void  fw_txt_row(void *t, const void *row, u32 style);  /* FUN_02873b08: t+0x90 = Zeile, t+0x84 = Stil */
extern void  fw_txt_mode(void *w, int a, int b);               /* FUN_02708224: Textobjekt +0xac (1 = Spalte 0) */
extern void  fw_row0(void *w, const void *row);                /* FUN_0270822c: w+0x20 (ohne Fokus) */
extern void  fw_row1(void *w, const void *row);                /* FUN_02708238: w+0x24 (mit Fokus) */
extern void  fw_dirty(void *w, int v);                         /* FUN_0270aa64: w+0x1c = neu zeichnen */
extern void  fw_txt_color(void *w, u32 col);                   /* FUN_0270813c: Typ 3, Palettenfarbe (4 = weiss) */
extern void  fw_txt_grey(void *w, int g);
#ifdef C5UI_V2
extern void  fw_cur_put(void *cam, int id, int val);           /* FUN_026f1a38 */
extern void *fw_scr_mgr(void);                                 /* FUN_026d6364: Screen-Verwaltung (Singleton) */
extern u8   *fw_scr_rec(void *mgr, int id);                    /* FUN_026da26c: Satz des Screens (0x30 B, +1 = Art) */
extern void *fw_tree(void *page);                              /* FUN_026da5d4: page+0xc */
extern void  fw_tree_mode(void *tree, int a, int b);           /* FUN_026ff2c4 */
extern void  fw_tree_bg(void *tree, int on);                   /* FUN_026ff300: Flag 0x4000 (Menuehintergrund, C4 = 1) */
extern void  fw_tree_f8(void *tree, int a, int b);             /* FUN_026ff324: Flag 0x8000 */
#endif                      /* FUN_0270aae0: vt+0x24, 1 = grau (Farbe 0x2b)  */
extern const unsigned short fw_focal_mm[];                     /* 0x02A56196 */
extern u32 mlens_next(u32 k, u32 idx, u32 right);              /* MLENS +0 */
extern u32 mlens_label(u32 k, u32 idx, char *out);             /* MLENS +4: "LENS <NAME>" */

#define RES(n)      (0x01410000u + (n))
#define C5_SCREEN   0x68
#define SCR_C4      0x44                                       /* Vorgaenger in der Reiterliste */
#define SCR_REC1    0x37                                       /* Nachfolger (Aufnahme 1) */
#define C5_ROWS     7
#define ROW_Y(i)    (64 + 48 * (i))                            /* 48er-Raster wie C4 (Tabelle 0x029B6790: 64, 112, ..);
                                                                  Zeile 7 endet bei 400 < 428 (Fusslinie) */
#define NAME_X      32
#define VAL_X       486                                        /* Wertspalte (Namen enden bei x ~ 445, linker Pfeil 466; Review N3) */
#define LENS_X      280                                        /* Wert der Objektivzeile (Profilnamen bis 17 Zeichen) */
#define LARR_DX     20                                         /* linker Pfeil vor dem Wert */
#define RARR_X      688                                        /* wie der Pfeil in C4 */
#define TXT_DY      4                                          /* Typ-3-Text: Oberkante im 48er-Balken */
#define EV_MENU     0x0f
#define EV_OK       0x1d
#define EV_UP       0x1e
#define EV_DOWN     0x1f
#define EV_LEFT     0x20
#define EV_RIGHT    0x21
#define EV_FDIAL_P  0x2a
#define EV_FDIAL_M  0x2b
#define EV_RDIAL_P  0x2c
#define EV_RDIAL_M  0x2d
#define PAGE_FOCUS  0xd4
#define PAGE_CAM    0xb4
#define PAGE_TABCTX 0xc8
#define PAGE_PREV   0xe6                                       /* Vorgaenger-Screen (TEST-MODE-Init) */
#define EXT_OFF     0xe8                                       /* Seitenerweiterung (C5F2: Objekt 0xE8 + EXT_SIZE) */
#define EXT_MAGIC   0x31553543u                                /* "C5U1" */
#define FOC_ID      0x94
#define FOC_N       38
#define FOC_MRU     9
#define BANK_CUR    0xff
#define ML_ID       0x2AC
#define SW1_ID      0x151                                      /* Bank 0: C5G-Stubs, LYESG, GOLD */
#define SW2_ID      0x2AD                                      /* global: MLV, MAISO, MLAP, RVZ; Bit 7 = Seite */
#define P2_PAGE     0x80
#define METER_ID    0x55                                       /* Messart: 0 Mehrfeld, 1 mittenbetont, 2 Spot */
#define LANG_DE     2

/* MODC2-Block (mod_cfg2.h): nur vorhanden, wenn MODCFG.INI geladen wurde */
#define MOD2_ANCHOR   0x40409518u
#define MOD2_MAGIC    0x32444F4Du
#define MOD2_BLKPTR   0x18u
#define MOD_BLK_MAGIC 0x4746434Du
#define MOD_LAYOUT    2u

/* ---------------------------------------------------------------------------------------------------------------------
 * Ressourcen der Gruppe 0x1410 (c5_group, unten)
 */
#define R_ROOT      RES(0x000)
#define R_HEAD      RES(0x001)
#define R_TAB       RES(0x002)
#define R_ROWC(i)   RES(0x003 + (i))                           /* Zeilen-Container 0x003..0x009 */
#define R_FOOT      RES(0x00a)
#define R_PANEL     RES(0x00b)
#define R_FLINE     RES(0x00c)
#define R_LINE_L    RES(0x00d)
#define R_LINE_R    RES(0x00e)
#define R_ICON(i)   RES(0x010 + (i))                           /* 10 Reiter-Icons wie C1..C4 */
#define R_TAB5      RES(0x01a)                                 /* Text "5" */
#define R_TAB6      RES(0x01b)                                 /* Text "6" */
#define R_ULINE     RES(0x01c)                                 /* oranger Unterstrich der aktiven Seite */
#define R_FRAME(i)  RES(0x01d + (i))                           /* gruener Reiterfokus-Rahmen: oben, unten, links, rechts */
#define R_MENU_IC   RES(0x021)
#define R_MENU_TX   RES(0x022)
#define R_NAME(i)   RES(0x030 + 8 * (i))
#define R_VAL(i)    RES(0x031 + 8 * (i))
#define R_BAR(i)    RES(0x032 + 8 * (i))
#define R_RARR(i)   RES(0x033 + 8 * (i))
#define R_LARR(i)   RES(0x034 + 8 * (i))
#define TAB_ICONS   10
#define TAB5_X      464                                        /* Reiterplatz 48 breit hinter "4" (416) */
#define TAB6_X      512
#define TABTXT_DX   14
#define TABTXT_Y    4

/* ---------------------------------------------------------------------------------------------------------------------
 * Texte. TX(name, "...") legt einen Text in .c5txt ab (Latin-1 im Quelltext, der Builder kodiert um); eine Textzeile
 * fuer die Firmware ist {EN, EN, DE}: Modus 1 (Spalte 0, Latein-Schrift) liest EN, Modus 0 bei Sprache 2 liest DE.
 */
#define TX(n, s)    static const char n[] __attribute__((section(".c5txt"), aligned(1))) = s
#define ROW3(n, en, de) static const char *const n[3] = { en, en, de }
typedef const char *const txtrow[3];

TX(s_blank, " ");
TX(s_5, "5");
TX(s_6, "6");
TX(s_lens_en, "27.Lens");                  TX(s_lens_de, "27.Objektiv");
TX(s_mapv_en, "28.M Lens Aperture");       TX(s_mapv_de, "28.M-Objektiv Blende");
TX(s_aiso_en, "29.Auto ISO Shutter");      TX(s_aiso_de, "29.Auto-ISO Zeit");
TX(s_cw_en,   "30.CW Meter");              TX(s_cw_de,   "30.Mittenbetont");
TX(s_eye_en,  "31.Eye Detection");         TX(s_eye_de,  "31.Augenerkennung");
TX(s_hp_en,   "32.Half Press Zoom");       TX(s_hp_de,   "32.Halbdruck-Lupe");
TX(s_rvz_en,  "33.Zoom to AF Point");      TX(s_rvz_de,  "33.Zoom auf AF-Punkt");
TX(s_warn_en, "34.LV Shutter Warn");       TX(s_warn_de, "34.LV Zeitwarnung");
TX(s_foc_en,  "35.LV Focus Meter");        TX(s_foc_de,  "35.LV Sch\xe4rfewert");
TX(s_prof_en, "36.LV Lens Name");          TX(s_prof_de, "36.LV Objektivname");
TX(s_gold_en, "37.LV Golden Hour");        TX(s_gold_de, "37.LV Goldene Stunde");
TX(s_mono_en, "38.Mono Lever");            TX(s_mono_de, "38.Mono-Hebel");
TX(s_fx_en,   "39.Fx Looks");              TX(s_fx_de,   "39.Fx Looks");
TX(s_on_en,   "On");                       TX(s_on_de,   "Ein");
TX(s_off_en,  "Off");                      TX(s_off_de,  "Aus");
TX(s_noini_en, "On, no INI");              TX(s_noini_de, "Ein o. INI");
TX(s_hl_en,   "Highlight");                TX(s_hl_de,   "Lichter");
TX(s_hlni_en, "No INI");                   TX(s_hlni_de, "INI fehlt");     /* Lichter an, ohne MODC2-Block */
TX(s_norm_en, "Normal");                   TX(s_norm_de, "Normal");

ROW3(r_blank, s_blank, s_blank);
ROW3(r_5, s_5, s_5);
ROW3(r_6, s_6, s_6);
ROW3(r_lens, s_lens_en, s_lens_de);
ROW3(r_mapv, s_mapv_en, s_mapv_de);
ROW3(r_aiso, s_aiso_en, s_aiso_de);
ROW3(r_cw, s_cw_en, s_cw_de);
ROW3(r_eye, s_eye_en, s_eye_de);
ROW3(r_hp, s_hp_en, s_hp_de);
ROW3(r_rvz, s_rvz_en, s_rvz_de);
ROW3(r_warn, s_warn_en, s_warn_de);
ROW3(r_foc, s_foc_en, s_foc_de);
ROW3(r_prof, s_prof_en, s_prof_de);
ROW3(r_gold, s_gold_en, s_gold_de);
ROW3(r_mono, s_mono_en, s_mono_de);
ROW3(r_fx, s_fx_en, s_fx_de);
ROW3(r_on, s_on_en, s_on_de);
ROW3(r_off, s_off_en, s_off_de);
ROW3(r_noini, s_noini_en, s_noini_de);
ROW3(r_hl, s_hl_en, s_hl_de);
ROW3(r_hlni, s_hlni_en, s_hlni_de);
ROW3(r_norm, s_norm_en, s_norm_de);

/* ---------------------------------------------------------------------------------------------------------------------
 * Zeilentabelle (Review C1). Bitbedeutungen (gelesen von anderen Blobs, NICHT aendern):
 *   0x151 Bank 0: Bit 0 BW-Hebel (gesetzt = aus, CAVEBWA4), Bit 1 Fx Looks (aus, C5G), Bit 2 Halbdruck-Lupe (aus, C5G),
 *                 Bit 5 Augenerkennung (aus, C5G/LYESG), Bit 7 Goldene Stunde (gesetzt = AN, GOLD); 3/4/6 Altlasten
 *   0x2AD global: Bit 0 Lichtermessung, 1 LV-Zeitwarnung, 2 Auto-ISO-Zeit (gesetzt = AUS), 3 LV-Profilname,
 *                 4 LV-Fokuswert, 5 Rueckschau-Zoom auf AF, 6 M-Objektiv-Blende (gesetzt = an), Bit 7 = Seite
 */
#define F_SETOFF    0x01                                       /* Bit gesetzt = Funktion AUS */
#define F_INI       0x02                                       /* wirkt nur mit MODC2-Block (MODCFG.INI auf SD2) */
#define F_CW        0x04                                       /* Werte Lichter/Normal, Hinweis ausserhalb mittenbetont */
#define F_LENS      0x08                                       /* Objektivzeile (Setting 0x94/0x2AC) */
#define F_NONE      0x10                                       /* leere Zeile */
typedef struct {
    u16 id;
    u8 bit;
    u8 fl;
    const char *const *name;
} c5_row;

static const c5_row c5_rows[2][C5_ROWS] = {
    {   /* C5 "Objektiv, Belichtung, Fokus" */
        { 0, 0, F_LENS, r_lens },
        { SW2_ID, 6, 0, r_mapv },
        { SW2_ID, 2, F_SETOFF | F_INI, r_aiso },
        { SW2_ID, 0, F_INI | F_CW, r_cw },
        { SW1_ID, 5, F_SETOFF, r_eye },
        { SW1_ID, 2, F_SETOFF, r_hp },
        { SW2_ID, 5, 0, r_rvz },
    },
    {   /* C6 "Anzeigen, Looks" */
        { SW2_ID, 1, F_INI, r_warn },
        { SW2_ID, 4, F_INI, r_foc },
        { SW2_ID, 3, F_INI, r_prof },
        { SW1_ID, 7, 0, r_gold },
        { SW1_ID, 0, F_SETOFF, r_mono },
        { SW1_ID, 1, F_SETOFF, r_fx },
        { 0, 0, F_NONE, r_blank },
    },
};
#define LAST_ROW(pg) ((pg) ? C5_ROWS - 2 : C5_ROWS - 1)        /* letzte ansteuerbare Zeile */

/* ---------------------------------------------------------------------------------------------------------------------
 * GUI-Gruppe 0x1410: {ResID, Typ, Daten, Eigenschaft (vt+0x90), Breite | Hoehe << 16}
 * Typ 0x16 Container, 0xA/0xB Rechteck (Daten = Palettenfarbe), 1 Icon, 3 Ressourcentext (Daten = Textzeile).
 * Farben (Palette der Icons): 0x1d Markierungsbalken, 0x2a Linie, 0x2e Panelgrau, 0x3d orange (aktiver Reiter),
 * 0x21 gruen (Reiterfokus, Pfeile).
 */
#define WH(w, h)    ((u32)(w) | (u32)(h) << 16)
#define G_CONT(n)   { RES(n), 0x16, 0, 0, 0 }
#define G_RECT(n, t, col, w, h) { RES(n), (t), (col), 3 | (u32)(w) << 16, (h) }
#define G_ICON(n, id) { RES(n), 1, (id), 3, 0 }
#define G_TEXT(n, row) { RES(n), 3, (u32)(row), 3, 0 }
#define G_ROW(i)    G_TEXT(0x30 + 8 * (i), r_blank), G_TEXT(0x31 + 8 * (i), r_blank), \
                    G_RECT(0x32 + 8 * (i), 0xb, 0x1d, 720, 48), G_ICON(0x33 + 8 * (i), 0x19d), G_ICON(0x34 + 8 * (i), 0x199)
const u32 c5_group[][5] __attribute__((aligned(4))) = {
    G_CONT(0x000), G_CONT(0x001), G_CONT(0x002), G_CONT(0x003), G_CONT(0x004), G_CONT(0x005), G_CONT(0x006),
    G_CONT(0x007), G_CONT(0x008), G_CONT(0x009), G_CONT(0x00a),
#ifndef C5UI_V2
    G_RECT(0x00b, 0xa, 0x2e, 720, 364),                         /* Panel (TEST MODE: 640 x 364); V2: Menuehintergrund */
#endif
    G_RECT(0x00c, 0xa, 0x2a, 720, 4),                           /* Fusslinie bei y = 428 */
    G_RECT(0x00d, 0xa, 0x2a, 16, 2),                            /* Kopflinien wie C4 (0x140d00f/010) */
    G_RECT(0x00e, 0xa, 0x2a, 16, 2),
    G_ICON(0x010, 0xb0), G_ICON(0x011, 0xb2), G_ICON(0x012, 0xb4), G_ICON(0x013, 0xb7), G_ICON(0x014, 0xb6),
    G_ICON(0x015, 0x2dd), G_ICON(0x016, 0x2e7), G_ICON(0x017, 0x2e8), G_ICON(0x018, 0x2e9), G_ICON(0x019, 0x2ea),
    G_TEXT(0x01a, r_5), G_TEXT(0x01b, r_6),
    G_RECT(0x01c, 0xa, 0x3d, 48, 4),                            /* Unterstrich wie Icon 0x2e5 (Zeilen 44..47) */
    G_RECT(0x01d, 0xa, 0x21, 48, 4), G_RECT(0x01e, 0xa, 0x21, 48, 4),
    G_RECT(0x01f, 0xa, 0x21, 4, 40), G_RECT(0x020, 0xa, 0x21, 4, 40),
    G_ICON(0x021, 0x280),
    { RES(0x022), 3, 0x02e39630, 3, 0 },                         /* "Ende" (Firmware-Zeile, wie TEST MODE 0x140f022) */
    G_ROW(0), G_ROW(1), G_ROW(2), G_ROW(3), G_ROW(4), G_ROW(5), G_ROW(6),
    { 0, 0, 0, 0, 0 },
};
static const unsigned short c5_tab_x[TAB_ICONS] = { 16, 64, 112, 160, 208, 224, 272, 320, 368, 416 };

/* ---------------------------------------------------------------------------------------------------------------------
 * Seitenerweiterung (hinter dem 0xE8-Objekt der TEST-MODE-Klasse; C5F2 alloziert 0xE8 + EXT_SIZE)
 */
typedef struct {
    u32 magic;
    u8 edit;                                                   /* 1 = Objektivzeile im Bearbeitungsmodus */
    u8 de;                                                     /* 1 = Texte deutsch (Modus 0, Spalte 2) */
    u8 res[2];
    const char *lrow[3];                                       /* Textzeile des Objektivwerts -> ltxt */
    char ltxt[28];                                             /* Objektivwert, Firmware-Kodierung */
} c5_ext;
#define EXT_SIZE    0x40
_Static_assert(sizeof(c5_ext) <= EXT_SIZE, "c5_ext");

static c5_ext *c5_x(void *page)
{
    c5_ext *x = (c5_ext *)((u8 *)page + EXT_OFF);
    return x->magic == EXT_MAGIC ? x : (c5_ext *)0;
}

static void *c5_store(void)
{
    void *cam = fw_cam();
    return cam ? *(void **)((u8 *)cam + 0xc) : (void *)0;
}

static u32 sw_get(void *st, u32 id)
{
    return st ? fw_set_get(st, (int)id, 0) & 0xff : 0;
}

static u32 c5_page(void *st)
{
    return (sw_get(st, SW2_ID) & P2_PAGE) ? 1 : 0;
}

/* MODC2-Block vorhanden (wie blk_get in mod_lvmeter.c, ohne Groessenpruefung des Layouts) */
static int c5_ini(void)
{
    const volatile u32 *a = (const volatile u32 *)MOD2_ANCHOR;
    u32 p;
    if (a[0] != MOD2_MAGIC)
        return 0;
    p = a[MOD2_BLKPTR / 4];
    if ((p & 3u) || p < 0x40000000u || p >= 0xC0000000u - 16)
        return 0;
    return ((const volatile u32 *)p)[0] == MOD_BLK_MAGIC && ((const volatile u32 *)p)[1] == p &&
           ((const volatile u32 *)p)[3] == MOD_LAYOUT;
}

/* Typ-3-Text setzen: Zeile fuer beide Fokuszustaende, Modus nach Sprache, neu zeichnen */
static void c5_txt(void *w, const void *row, int de)
{
    void *t;
    if (!w)
        return;
    t = *(void **)((u8 *)w + 4);
    fw_row0(w, row);
    fw_row1(w, row);
    if (t) {
        fw_txt_row(t, row, *(u16 *)((u8 *)w + 0x28));
        fw_txt_mode(w, !de, 0);
    }
    fw_dirty(w, 1);
}

static void c5_vis(void *w, int on)
{
    if (w)
        ((void (*)(void *, int))(*(u32 **)w)[0x1c / 4])(w, on);
}

/* Dezimalzahl ohne Division; v < 10000 */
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

/* Brennweite setzen wie der Original-Dialog (Setting 0x94 + Verlauf, Platz 0 == 0x94), unveraendert aus c5_menu3.c */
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

static void c5_lens_move(void *st, int right)
{
    u32 k = fw_set_get(st, ML_ID, 0) & 0xff, r = mlens_next(k, c5_foc_idx(st), (u32)right), nk = r >> 8;
    if (nk != k)
        fw_set_put(st, ML_ID, (int)nk, 0);
    c5_foc_set(st, r & 0xff);
}

/* Objektivwert (Profilname ohne "LENS " bzw. "28mm") in Firmware-Kodierung nach x->ltxt */
static void c5_lens_text(c5_ext *x, void *st)
{
    char lb[24], *o = x->ltxt, *e = x->ltxt + sizeof(x->ltxt) - 1;
    const char *s = lb;
    u32 idx = c5_foc_idx(st);

    if (st && mlens_label(fw_set_get(st, ML_ID, 0) & 0xff, idx, lb)) {
        lb[sizeof(lb) - 1] = 0;
        s = lb + 5;                                            /* "LENS " */
    } else {
        char *p = lb;
        if (idx < FOC_N) {
            p = c5_dec(p, fw_focal_mm[idx]);
            *p++ = 'm';
            *p++ = 'm';
        } else {
            *p++ = '-';
        }
        *p = 0;
    }
    for (; *s && o < e; s++) {
        u8 c = (u8)*s;
        *o++ = (char)((c >= 0x20 && c < 0x7f ? c : '?') - 0x1e);
    }
    *o = 0;
    x->lrow[0] = x->lrow[1] = x->lrow[2] = x->ltxt;
}

/* Lage eines Widgets setzen: vt+0x2c(w, {x, y}) (FUN_0270ab28, zeichnet nur bei Aenderung neu) */
static void c5_pos(void *w, int x, int y)
{
    int pt[2];
    if (!w)
        return;
    pt[0] = x;
    pt[1] = y;
    ((void (*)(void *, int *))(*(u32 **)w)[0x2c / 4])(w, pt);
}

/* Zeile i der aktuellen Seite beschriften: Name, Wert, Pfeile (nur mit Fokus sichtbar) */
static void c5_label(void *page, int i)
{
    c5_ext *x = c5_x(page);
    void *st = c5_store();
    u32 pg = c5_page(st);
    const c5_row *r = &c5_rows[pg][i];
    const void *val = r_blank;
    int de = x ? x->de : 0, larr = 1, rarr = 1, grey = 0, vx;
    void *vw, *w;

    c5_txt(fw_find(page, R_NAME(i)), r->name, de);
    if (r->fl & F_NONE) {
        larr = rarr = 0;
    } else if (r->fl & F_LENS) {
        if (x) {
            c5_lens_text(x, st);
            val = x->lrow;
            larr = x->edit;
        }
    } else {
        u32 on = ((sw_get(st, r->id) >> r->bit) & 1) ^ ((r->fl & F_SETOFF) ? 1 : 0);
        if (!on) {
            val = (r->fl & F_CW) ? r_norm : r_off;
        } else if ((r->fl & F_INI) && !c5_ini()) {
            val = (r->fl & F_CW) ? r_hlni : r_noini;           /* Review B5: an, wirkt aber nicht (kein MODC2-Block) */
            grey = 1;
        } else if (r->fl & F_CW) {
            void *cam = fw_cam();
            u32 m = cam ? fw_cur_get(cam, METER_ID) & 0xff : 1;
            val = r_hl;
            /* sicher nicht mittenbetont -> grau wie ein nicht verfuegbarer Firmware-Wert: Spot, oder Mehrfeld mit einem
             * Objektiv mit Blendenuebertragung (Typ > 2). Bei Typ 0..2 erzwingt die Firmware ohne M-Objektiv-Blende
             * mittenbetont; das wird nicht nachgebildet (kein Hinweis). */
            grey = m == 2 || (m == 0 && cam && fw_lens_type(cam) > 2);
        } else {
            val = r_on;
        }
    }
    vw = fw_find(page, R_VAL(i));
    vx = (r->fl & F_LENS) ? LENS_X : VAL_X;                    /* lange Profilnamen: Wert weiter links */
    c5_pos(vw, vx, ROW_Y(i) + TXT_DY);
    c5_txt(vw, val, de);
    if (vw)
        fw_txt_grey(vw, grey);
    w = fw_find(page, R_LARR(i));
    c5_pos(w, vx - LARR_DX, ROW_Y(i));
    c5_vis(w, larr);
    c5_vis(fw_find(page, R_RARR(i)), rarr);
}

/* Reiterleiste: aktive Ziffer orange mit Unterstrich (wie die Firmware-Reiter), die andere grau; gruener Fokusrahmen
 * an die aktive Ziffer */
#ifdef C5UI_V2
/* 2.92.2 (Reiterziffern wie 1..4): Textmodus 2 (FUN_02708224(w, x, 1): Text aus Spalte 0, Schrift der Kamerasprache
 * mit Kennung 2 an FUN_028c41bc) liefert die fette Ziffernschrift, so hoch wie die Reiter-Icons 1..4 (Zwilling: Glyphe
 * 26..29 px, Icons 26 px); Modus 0/1 ist die schmale Menueschrift (2.92/2.92.1). Nur bei Latein-Sprachen (Spalten 0..7,
 * 14..19), sonst Modus 1 (sicher Latein-Kodierung). Farben aus der Palette der Reiter-Icons: inaktiv 0x27 (Fuellung von
 * 0x2e7..0x2ea), aktiv 0x3d (0x2e2..0x2e5); kein Grau-Flag (0x2b ist dunkler als die echten Reiter). Ein Icon "5"/"6" im
 * Reiterstil gibt es nicht (Ziffern 1..4 je Kategorie, Icon-Tabelle voll); die Wertspalten-Ziffern 0x352/0x353 sind
 * 38 px hoch und weiss - geprueft, verworfen (notes/stage_c5ui.md 11). */
#define TABTXT_V2_DX 12
#define TABTXT_V2_Y  1
#define TABCOL_ON    0x3d
#define TABCOL_OFF   0x27
static void c5_digit(void *w, int active)
{
    u8 *lang = fw_lang_obj();
    u32 l = lang ? lang[8] : 0;
    if (!w)
        return;
    fw_txt_mode(w, 1, l <= 7 || (l >= 14 && l <= 19));
    fw_txt_grey(w, 0);
    fw_txt_color(w, active ? TABCOL_ON : TABCOL_OFF);
}
#else
static void c5_digit(void *w, int active)
{
    if (!w)
        return;
    fw_txt_grey(w, !active);
    fw_txt_color(w, active ? 0x3d : 4);
}
#endif

static void c5_tabs(void *page, u32 pg)
{
    static const unsigned char fx[4] = { 0, 0, 0, 44 }, fy[4] = { 0, 44, 4, 4 };
    int i, x0 = pg ? TAB6_X : TAB5_X;
    c5_digit(fw_find(page, R_TAB5), !pg);
    c5_digit(fw_find(page, R_TAB6), (int)pg);
    c5_pos(fw_find(page, R_ULINE), x0, 44);
    for (i = 0; i < 4; i++)
        c5_pos(fw_find(page, R_FRAME(i)), x0 + fx[i], fy[i]);
}

/* gruener Rahmen = Fokus auf der Reiterzeile (wie Icon 0x2e1 der Firmware: Rahmen statt Unterstrich) */
static void c5_frame(void *page, int on)
{
    int i;
    for (i = 0; i < 4; i++)
        c5_vis(fw_find(page, R_FRAME(i)), on);
}

static void c5_relabel(void *page)
{
    int i;
    for (i = 0; i < C5_ROWS; i++)
        c5_label(page, i);
    c5_tabs(page, c5_page(c5_store()));
}

/* Gruppe 0x1410 beim Builder anmelden, aber nur einmal (Review 1.90 M1) */
static void c5_reg(void *b)
{
    void **p = *(void ***)((u8 *)b + 4), **e = *(void ***)((u8 *)b + 8);
    for (; p != e; p++)
        if (*p == (void *)c5_group)
            return;
    fw_builder_group(b, c5_group);
}

/* Fokuskette: Seite C6 hat eine leere letzte Zeile -> letzte belegte Zeile RUNTER -> Reiterzeile, Reiterzeile HOCH ->
 * letzte belegte Zeile (Verweisliste der Firmware: Vektor +0x28, begin [+0x2C], end [+0x30], Eintrag {Ziel, Richtung};
 * nur vorhandene Eintraege werden umgehaengt, wie c5_menu3.c) */
#define DIR_UP      0x1e
#define DIR_DOWN    0x1f
__attribute__((noinline))
static void c5_relink(void *from, void *to, u32 dir)
{
    u32 **p, **e;
    if (!from || !to)
        return;
    p = *(u32 ***)((u8 *)from + 0x2c);
    e = *(u32 ***)((u8 *)from + 0x30);
    for (; p != e; p++) {
        if ((*p)[1] == dir) {
            (*p)[0] = (u32)to;
            return;
        }
    }
}

static void c5_chain(void *page, u32 pg)
{
    /* C5: Zeile 6 RUNTER -> Zeile 7, Reiterzeile HOCH -> Zeile 7 (wie gebaut); C6: Zeile 6 RUNTER -> Reiterzeile,
     * Reiterzeile HOCH -> Zeile 6. Beide Richtungen jedes Mal setzen (Seitenwechsel in beide Richtungen). */
    void *tab = fw_find(page, R_TAB), *r6 = fw_find(page, R_ROWC(C5_ROWS - 2)), *r7 = fw_find(page, R_ROWC(C5_ROWS - 1));
    c5_relink(r6, pg ? tab : r7, DIR_DOWN);
    c5_relink(tab, pg ? r6 : r7, DIR_UP);
}

/* vt+0x8c: Aufbau (einmal je Seitenobjekt, solange page+0xd0 gesetzt bleibt) */
void c5_build(void *page)
{
    void *b, *root, *head, *tab, *foot, *row[C5_ROWS], *w;
    c5_ext *x = (c5_ext *)((u8 *)page + EXT_OFF);
    u8 *lang;
    int i;

    fw_page_begin(page, 0);
    x->magic = EXT_MAGIC;
    x->edit = 0;
    lang = fw_lang_obj();
    x->de = lang && lang[8] == LANG_DE;
    b = fw_builder();
    c5_reg(b);
    root = fw_widget(b, R_ROOT, 0, 0);
    head = fw_widget(b, R_HEAD, 0, 0);
    tab  = fw_widget(b, R_TAB, 0, 0);
    for (i = 0; i < C5_ROWS; i++)
        row[i] = fw_widget(b, R_ROWC(i), 0, 0);
    foot = fw_widget(b, R_FOOT, 0, 0);

#ifndef C5UI_V2
    fw_add_child(head, fw_widget(b, R_PANEL, 0, 64));          /* V2: Menuehintergrund der Firmware (fw_tree_bg) */
#endif
    fw_add_child(head, fw_widget(b, R_FLINE, 0, 428));
    fw_add_child(head, fw_widget(b, R_LINE_L, 0, 46));
    fw_add_child(head, fw_widget(b, R_LINE_R, 704, 46));
    for (i = 0; i < TAB_ICONS; i++)
        fw_add_child(tab, fw_widget(b, R_ICON(i), c5_tab_x[i], 0));
#ifdef C5UI_V2
    fw_add_child(tab, fw_widget(b, R_TAB5, TAB5_X + TABTXT_V2_DX, TABTXT_V2_Y));
    fw_add_child(tab, fw_widget(b, R_TAB6, TAB6_X + TABTXT_V2_DX, TABTXT_V2_Y));
#else
    fw_add_child(tab, fw_widget(b, R_TAB5, TAB5_X + TABTXT_DX, TABTXT_Y));
    fw_add_child(tab, fw_widget(b, R_TAB6, TAB6_X + TABTXT_DX, TABTXT_Y));
#endif
    fw_add_child(tab, fw_widget(b, R_ULINE, TAB5_X, 44));
    for (i = 0; i < 4; i++) {                                 /* Fokusrahmen ueber Icons und Unterstrich (als Fokus-
                                                                 begleiter laege er darunter), Sichtbarkeit c5_frame */
        w = fw_widget(b, R_FRAME(i), TAB5_X, 0);
        fw_add_child(tab, w);
        c5_vis(w, 0);
    }
    for (i = 0; i < C5_ROWS; i++) {
        fw_add_child(row[i], fw_widget(b, R_NAME(i), NAME_X, ROW_Y(i) + TXT_DY));
        fw_add_child(row[i], fw_widget(b, R_VAL(i), VAL_X, ROW_Y(i) + TXT_DY));
    }
    fw_add_child(foot, fw_widget(b, R_MENU_IC, 16, 432));
    fw_add_child(foot, fw_widget(b, R_MENU_TX, 112, 432));

    fw_add_child(root, head);
    fw_add_child(root, tab);
    for (i = 0; i < C5_ROWS; i++)
        fw_add_child(root, row[i]);
    fw_add_child(root, foot);

    for (i = 0; i < C5_ROWS; i++) {
        w = fw_widget(b, R_BAR(i), 0, ROW_Y(i));
        fw_add_focus(row[i], w);
        fw_add_focus(row[i], fw_widget(b, R_LARR(i), VAL_X - LARR_DX, ROW_Y(i)));
        fw_add_focus(row[i], fw_widget(b, R_RARR(i), RARR_X, ROW_Y(i)));
    }
    /* Fokuskette: Reiterzeile <-> Zeilen, ringfoermig wie im Original; C6-Ende per c5_chain */
    fw_link(tab, row[C5_ROWS - 1], DIR_UP);
    fw_link(tab, row[0], DIR_DOWN);
    for (i = 0; i < C5_ROWS; i++) {
        fw_link(row[i], i ? row[i - 1] : tab, DIR_UP);
        fw_link(row[i], i + 1 < C5_ROWS ? row[i + 1] : tab, DIR_DOWN);
    }
    fw_set_root((u8 *)page + 0xc, root);
    c5_chain(page, c5_page(c5_store()));
    c5_relabel(page);
}

#ifdef C5UI_V2
/* 2.92.2 Menueposition (MENU fuehrt wie bei den Firmware-Reitern zur letzten Stelle zurueck, notes/stage_c5ui.md 11).
 * Die Firmware merkt sich den letzten Menuereiter in Setting 0xdd (FUN_022f9828 bei jedem Screenwechsel, aber nur fuer
 * Screens mit Satzart 0 = Menuereiter) und die Zeile in 0xde (C1..C4 je Fokuswechsel, 0xff vor einem Reiterwechsel).
 * MENU vom Statusbild: FUN_0230c948 -> bei 0x158 != 0 ("Menueposition speichern" = 2) Screen 0xdd, falls dessen Satzart 0
 * ist, sonst Aufnahme 1 (0x37). Der Satz von 0x68 hat die Vorbelegung Art 1 (wie TEST MODE 0x46) -> 0xdd blieb C4.
 * Art 0 und 1 behandelt die Firmware sonst gleich (alle Leser von Satz+1 vergleichen auf < 2, < 5, == 5, == 6, 0/1, 3/4;
 * Inline-Leser nach FUN_026da26c/290 gibt es nicht) -> Satz 0x68 auf Art 0, 0xdd/0xde wie ein Firmware-Reiter. */
#define SET_MENU_SAVE 0x158
#define SET_MENU_SCR  0xdd
#define SET_MENU_ROW  0xde
#define REC_KIND      1                                        /* Satz+1: 0 Menuereiter, 1 Sonderseite (Vorbelegung) */
#ifdef C5UI_V3
/* 2.92.3 (nach Aus/Ein beginnt MENU wie im Original mit Aufnahme 1, die C5/C6-Position gilt nur, solange die Kamera
 * an ist). Nach dem Einschalten ist Satz 0x68 wieder Art 1 -> das erste MENU oeffnet Aufnahme 1 (0x37), dessen
 * Startfokus FUN_02483c48 die Zeile 0xde liest. Bisher stand dort die C5/C6-Zeilennummer (Aufnahme 1 auf "Zeile 31").
 * Jetzt schreibt C5/C6 die Zeile mit Kennbit 0x80: alle 14 Startfokus-Leser der Firmware (FUN_02483c48, 02487acc,
 * 0248b914, 0248dca8, 02491c94, 02495080, 02497ad4, 0249ad3c, 0249e120, 024a0624, 024a2ac4, 024a4f48, 024a73cc,
 * 024a9418) pruefen `cmp #0xff; beq X` und `cmp #7..9; bcs X` mit demselben Ziel X -> Wert >= 0x80 wirkt exakt wie 0xff
 * (Reiterzeile). C5/C6 selbst nimmt die Zeile ohne Kennbit. Auch die Original-1.12 liest 0x8n so. */
#define ROW_C5        0x80u
#endif

static void c5_menu_tab(void)
{
    void *m = fw_scr_mgr();
    u8 *r = m ? fw_scr_rec(m, C5_SCREEN) : (u8 *)0;
    if (r && r[0] == C5_SCREEN && r[REC_KIND] == 1)
        r[REC_KIND] = 0;
}

static void c5_mem(void *page, int id, u32 v)
{
    void *cam = *(void **)((u8 *)page + PAGE_CAM);
    if (cam && (fw_cur_get(cam, id) & 0xff) != v)
        fw_cur_put(cam, id, (int)v);
}

/* TEST-MODE-Init FUN_024ac32c nachgebaut, mit Menuehintergrund wie C4 (FUN_024a83b0: FUN_026ff300(Baum, 1) statt 0):
 * page+0xe6 = param+8, Baum vt+0x10(page), FUN_026ff2c4(3, 0), vt+0x14, Flag 0x4000, FUN_026ff324(1, 2), zeichnen. */
static void c5_init_tm(void *page, void *param)
{
    void *t;
    *((u8 *)page + PAGE_PREV) = *((const u8 *)param + 8);
    t = fw_tree(page);
    ((void (*)(void *, void *))(*(u32 **)t)[0x10 / 4])(t, page);
    fw_tree_mode(t, 3, 0);
    ((void (*)(void *))(*(u32 **)t)[0x14 / 4])(t);
    fw_tree_bg(t, 1);
    fw_tree_f8(t, 1, 2);
    ((void (*)(void *, int))(*(u32 **)page)[0x78 / 4])(page, 1);
}
#endif

/* vt+0x98 (statt FUN_024ac32c): je Eintritt. Seite nach Herkunft waehlen (B3), Texte frisch - und zwar VOR dem
 * TEST-MODE-Init: FUN_024ac32c zeichnet am Ende den Baum (vt+0x78(page, 1)); liefe c5_relabel erst danach, stuende fuer
 * zwei Bildwechsel die beim letzten Besuch gezeigte Seite auf dem Schirm (Body 2.92: "erst 6, dann 5", Zwilling
 * c5ui_check Fall "flackern", notes/stage_c5ui.md 9). Der Vorgaenger-Screen ist der Eintrittsparameter +8 (dasselbe Byte,
 * das FUN_024ac32c nach page+0xe6 kopiert, FUN_024b15a0). */
void c5_init(void *page, void *param)
{
    void *st = c5_store();
    c5_ext *x = c5_x(page);
    u32 prev = param ? *((const u8 *)param + 8) : 0, b, want;

    if (st) {
        b = sw_get(st, SW2_ID);
        want = b & P2_PAGE;
        if (prev == SCR_C4)
            want = 0;
        else if (prev == SCR_REC1)
            want = P2_PAGE;
        if (want != (b & P2_PAGE))
            fw_set_put(st, SW2_ID, (int)((b & ~P2_PAGE) | want), 0);
    }
    if (x) {
        u8 *lang = fw_lang_obj();
        x->edit = 0;
        x->de = lang && lang[8] == LANG_DE;
    }
    c5_chain(page, c5_page(st));
    c5_relabel(page);
#ifdef C5UI_V2
    c5_menu_tab();
    c5_mem(page, SET_MENU_SCR, C5_SCREEN);                     /* wie FUN_022f9828 fuer einen Menuereiter */
    c5_init_tm(page, param);
#else
    fw_init_orig(page, param);                                 /* page+0xe6 = param+8, Fokus, Zeichnen */
#endif
}

static int c5_row_of(u32 res)
{
    int i;
    for (i = 0; i < C5_ROWS; i++)
        if (res == R_ROWC(i))
            return i;
    return -1;
}

/* vt+0xbc: Startfokus. Wurzel fragt mit ihrer ResID. Immer die Reiterzeile: C5/C6 betritt man nur per Reiterwechsel
 * (C4/Aufnahme 1/Seitenwechsel), und dort setzt auch die Firmware den Fokus auf die Reiterzeile (C1..C4 schreiben vor
 * dem Wechsel 0xff in die gemerkte Zeile 0xde, Zwilling build/twin/c5ui/probe/tabfocus.png). MENU nach dem Verlassen
 * oeffnet den zuletzt gezeigten Firmware-Reiter (C4 bzw. Aufnahme 1), nie C5/C6; 0xde wird hier darum nicht benutzt. */
u32 c5_focus(void *page, u32 res)
{
    if (res != R_ROOT)
        return res;
#ifdef C5UI_V2
    {   /* 2.92.2: wie C4 (FUN_024a9418): mit "Menueposition speichern" die gemerkte Zeile 0xde, sonst/0xff Reiterzeile.
         * Beim Reiterwechsel schreibt der verlassene Reiter vorher 0xff (C1..C4, Aufnahme, c5_leave/c5_flip). */
        void *cam = *(void **)((u8 *)page + PAGE_CAM);
        u32 r;
        if (cam && fw_cur_get(cam, SET_MENU_SAVE)) {
            r = fw_cur_get(cam, SET_MENU_ROW) & 0xff;
#ifdef C5UI_V3
            if (r != 0xff)
                r &= ~ROW_C5;                                  /* 2.92.3: C5/C6-Zeile mit Kennbit, siehe ROW_C5 */
#endif
            if (r <= (u32)LAST_ROW(c5_page(c5_store()))) {
                c5_frame(page, 0);
                return R_ROWC(r);
            }
        }
    }
#endif
    c5_frame(page, 1);
    return R_TAB;
}

/* vt+0xc0: Fokus kommt an (Original: page+0xd4 = res). Bearbeitungsmodus endet, sobald der Fokus die Objektivzeile
 * verlaesst. */
void c5_focus_in(void *page, u32 res)
{
    c5_ext *x = c5_x(page);
    int i = c5_row_of(res);
    fw_focus_in_orig(page, res);
    c5_frame(page, res == R_TAB);
#ifdef C5UI_V2
    if (i >= 0 || res == R_TAB)
#ifdef C5UI_V3
        c5_mem(page, SET_MENU_ROW, i >= 0 ? (u32)i | ROW_C5 : 0xff);
#else
        c5_mem(page, SET_MENU_ROW, i >= 0 ? (u32)i : 0xff);    /* wie C4 FUN_024a98e4 -> FUN_024a94b4 */
#endif
#endif
    if (x && x->edit && i != 0) {
        x->edit = 0;
        c5_label(page, 0);
    }
}

/* Reiterwechsel nach aussen (wie C4: FUN_024aec54 / FUN_026d5ff0) */
static void c5_leave(void *page, u32 ev, u32 dir, u32 step, u32 group)
{
    u32 dbg = fw_debug(*(void **)((u8 *)page + PAGE_CAM));
    u32 next = fw_tab_next(*(void **)((u8 *)page + PAGE_TABCTX), C5_SCREEN, dir, step, 0, dbg, group);
#ifdef C5UI_V2
    c5_mem(page, SET_MENU_ROW, 0xff);                          /* wie C4 vor FUN_026d5ff0 */
#endif
    if (next)
        fw_goto(page, next, ev & 0xffff, 0, 0, 0);
}

/* Seite C5 <-> C6: Bit 7 umschalten und den Screen 0x68 neu betreten wie bei einem Reiterwechsel der Firmware
 * (FUN_026d5ff0): c5_init sieht den Vorgaenger 0x68 und behaelt das Bit, der Startfokus ist die Reiterzeile
 * (c5_focus). So kann der Fokus nie auf der leeren C6-Zeile 7 landen. */
static void c5_flip(void *page, void *st, u32 ev)
{
    u32 b = sw_get(st, SW2_ID) ^ P2_PAGE;
    c5_ext *x = c5_x(page);
    fw_set_put(st, SW2_ID, (int)b, 0);
    if (x)
        x->edit = 0;
    c5_chain(page, c5_page(st));                              /* Review M1: falls der Neueintritt ausfaellt, passen */
    c5_relabel(page);                                         /* Anzeige und Fokuskette schon zur neuen Seite */
#ifdef C5UI_V2
    c5_mem(page, SET_MENU_ROW, 0xff);                          /* Seitenwechsel = Reiterwechsel: Fokus Reiterzeile */
#endif
    fw_goto(page, C5_SCREEN, ev & 0xffff, 0, 0, 0);
}

/* Schalterzeile: want 0 = aus, 1 = an, 2 = umschalten */
static void c5_switch(void *page, void *st, int i, int want)
{
    const c5_row *r = &c5_rows[c5_page(st)][i];
    u32 v = sw_get(st, r->id), m = 1u << r->bit, inv = (r->fl & F_SETOFF) ? m : 0, nv;
    if (want == 2)
        nv = v ^ m;
    else
        nv = (v & ~m) | ((want ? m : 0) ^ inv);
    if (nv != v)
        fw_set_put(st, (int)r->id, (int)nv, 0);
    c5_label(page, i);
}

/* vt+0xd4: Tasten */
void c5_event(void *page, u32 ev, u32 p3, u32 p4)
{
    u32 focus = *(u32 *)((u8 *)page + PAGE_FOCUS);
    void *st = c5_store();
    c5_ext *x = c5_x(page);
    int i = c5_row_of(focus);
    u32 pg = c5_page(st);
    const c5_row *r = i >= 0 ? &c5_rows[pg][i] : (const c5_row *)0;

    /* Bearbeitungsmodus der Objektivzeile */
    if (x && x->edit) {
        if (r && (r->fl & F_LENS) && st) {
            if (ev == EV_LEFT || ev == EV_RIGHT) {
                c5_lens_move(st, ev == EV_RIGHT);
                c5_label(page, i);
                return;
            }
            if (ev == EV_RDIAL_P || ev == EV_RDIAL_M) {
                u32 n = p3 > 6 ? 6 : p3;
                while (n--)
                    c5_lens_move(st, ev == EV_RDIAL_P);
                c5_label(page, i);
                return;
            }
        }
        x->edit = 0;
        if (i >= 0)
            c5_label(page, i);
        if (ev == EV_OK || ev == EV_MENU)                     /* beenden, Menue bleibt offen */
            return;
    }

    if (r && st && (ev == EV_LEFT || ev == EV_RIGHT || ev == EV_OK)) {
        if (r->fl & F_NONE)
            return;                                            /* leere Zeile (nicht ansteuerbar) */
        if (r->fl & F_LENS) {
            if (ev != EV_LEFT && x) {                          /* OK oder rechts: Bearbeitungsmodus */
                x->edit = 1;
                c5_label(page, i);
            }
        } else {
            c5_switch(page, st, i, ev == EV_OK ? 2 : ev == EV_RIGHT);
        }
        return;
    }
    if (ev == EV_LEFT || ev == EV_RIGHT) {                     /* Reiterzeile: Seite bzw. Reiter */
        if (focus != R_TAB)
            return;
        if (st && (ev == EV_RIGHT ? !pg : pg)) {
            c5_flip(page, st, ev);
            return;
        }
        c5_leave(page, ev, ev == EV_RIGHT, 1, 0);
        return;
    }
    if (ev == EV_RDIAL_P || ev == EV_RDIAL_M) {                /* hinteres Rad: Seite bzw. Reiter (wie C4, Gruppe 0) */
        if (st && (ev == EV_RDIAL_P ? !pg : pg)) {
            c5_flip(page, st, ev);
            return;
        }
        c5_leave(page, ev, ev == EV_RDIAL_P, p3, 0);
        return;
    }
    if (ev == EV_FDIAL_P || ev == EV_FDIAL_M) {                /* vorderes Rad: Kategorie (wie C4, Gruppe 1) */
        c5_leave(page, ev, ev == EV_FDIAL_P, p3, 1);
        return;
    }
#ifdef C5UI_V2
    {   /* 2.92.2: Tasten, die C4 (FUN_024a9c0c) direkt aus dem Menue fuehrt, das TEST-MODE-Original aber ignoriert: seit
         * MENU wieder in C5/C6 landet, sonst spuerbar (LV-Taste ohne Wirkung). 3/0x10/0x34 -> 0xc1, LV 6 -> 0xc2,
         * 0x0b/0x2e -> 0xc3, wie C4. */
        u32 to = (ev == 3 || ev == 0x10 || ev == 0x34) ? 0xc1 : ev == 6 ? 0xc2 : (ev == 0x0b || ev == 0x2e) ? 0xc3 : 0;
        if (to) {
            fw_goto(page, to, ev & 0xffff, 0, 0, 0);
            return;
        }
    }
#endif
    fw_event_orig(page, ev, p3, p4);                           /* MENU, Ausloeser usw. */
}

/* 'bl' aus den Aufbaufunktionen von C1..C4 anstelle des letzten fw_add_child(Tab-Container, Fokusanker):
 * haengt danach "5" und "6" in die Reiterleiste. */
void c5_tab5(void *tab, void *anchor)
{
    void *b, *w;
    u8 *lang;
    int de, k;

    fw_add_child(tab, anchor);
    b = fw_builder();
    c5_reg(b);
    lang = fw_lang_obj();
    de = lang && lang[8] == LANG_DE;
#ifdef C5UI_V2
    (void)de;
    c5_menu_tab();                                             /* Satz 0x68 schon vor dem ersten Eintritt als Reiter */
#endif
    for (k = 0; k < 2; k++) {
#ifdef C5UI_V2
        w = fw_widget(b, k ? R_TAB6 : R_TAB5, (k ? TAB6_X : TAB5_X) + TABTXT_V2_DX, TABTXT_V2_Y);
        if (w) {
            fw_add_child(tab, w);
            c5_digit(w, 0);                                    /* inaktiv wie die Ziffern 1..4 */
        }
#else
        w = fw_widget(b, k ? R_TAB6 : R_TAB5, (k ? TAB6_X : TAB5_X) + TABTXT_DX, TABTXT_Y);
        if (w) {
            fw_add_child(tab, w);
            fw_txt_mode(w, !de, 0);
            fw_txt_grey(w, 1);                                 /* inaktiv: grau wie die Ziffern 1..4 */
        }
#endif
    }
}

/* ---------------------------------------------------------------------------------------------------------------------
 * Live View: Brennweite im Textfeld 0x011020cb (unveraendert aus c5_menu3.c, Hook HLVF7 -> MLVW -> lvf_stub)
 */
#define LV_F0       0xf0
#define LV_F1       0xf1
#define LV_LOW      0x137
#define LENS_NOFOCAL 2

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
    "    mov   r0, r6\n"
    "    mov   r1, r8\n"
    "    bl    lvf_text\n"
    "    cmp   r0, #0\n"
    "    movne r1, #1\n"
    "    strne r1, [sp, #0x28]\n"
    "    cmp   r0, #2\n"
    "    moveq r7, #1\n"
    "    mvneq r4, #95\n"
    "    b     fw_lv_dbg_tail\n"
);
