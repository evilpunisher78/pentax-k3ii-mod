/*
 * c5_menu2.c — Stufe 1.90 (notes/stage_c5menu.md Abschnitt 8): Menueseite "C5" hinter C4 mit C5_ROWS Schaltern.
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
extern const u8   c5_group[];                                  /* eigene GUI-Gruppe 0x1410 (C5DAT) */

#define RES(n)      (0x01410000u + (n))
#define C5_SCREEN   0x68
#define COL(n)      ((int)(((n) & 0xfff) << 4))                /* = FUN_0270b29c / FUN_0270b2a8 */
#define C5_ROWS     7
#define C5_ID       0x151
#define C5_INV      0x40                                       /* Bits mit umgekehrtem Sinn (gesetzt = an) */
/* Ressourcen je Zeile: 0..5 wie die TEST-MODE-Seite, Zeile 6 eigene Nummern (0x009/0x021/0x022 sind Fuss) */
#define ROWC(i)     RES((i) < 6 ? 0x003 + (i) : 0x030)        /* Container */
#define ROWT(i)     RES((i) < 6 ? 0x00f + 3 * (i) : 0x031)    /* Text */
#define ROWB(i)     RES((i) < 6 ? 0x010 + 3 * (i) : 0x032)    /* Markierungsbalken */
#define ROWI(i)     RES((i) < 6 ? 0x011 + 3 * (i) : 0x033)    /* Pfeil rechts */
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
static const char *const c5_txt[C5_ROWS][2] = {               /* [Zeile][0 = an, 1 = aus] */
    { "BW HEBEL: AN",         "BW HEBEL: AUS" },
    { "FX LOOKS: AN",         "FX LOOKS: AUS" },
    { "HALBDRUCK LUPE: AN",   "HALBDRUCK LUPE: AUS" },
    { "LUPE AUF AUGE: AN",    "LUPE AUF AUGE: AUS" },
    { "CAF AUF AUGE: AN",     "CAF AUF AUGE: AUS" },
    { "AUGENRAHMEN: AN",      "AUGENRAHMEN: AUS" },
    { "PENTAX AUGENSUCHE: AN", "PENTAX AUGENSUCHE: AUS" },
};

static u32 c5_bits(void *st)
{
    return st ? fw_set_get(st, C5_ID, 0) & 0xff : 0;
}

static void c5_label(void *page, int row)
{
    void *w = fw_find(page, ROWT(row));
    u32 off;
    if (!w)
        return;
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
        fw_add_child(row[i], fw_widget(b, ROWT(i), COL(1), COL(5 + 3 * i)));
    fw_add_child(foot, fw_widget(b, RES(0x021), COL(1), COL(0x1b)));
    fw_add_child(foot, fw_widget(b, RES(0x022), COL(7), COL(0x1b)));

    fw_add_child(root, head);
    fw_add_child(root, tab);
    for (i = 0; i < C5_ROWS; i++)
        fw_add_child(root, row[i]);
    fw_add_child(root, foot);

    fw_add_focus(tab, fw_widget(b, R_TABFOCUS, FIVE_SLOT_X, 0));
    for (i = 0; i < C5_ROWS; i++) {
        w = fw_widget(b, ROWB(i), COL(0), COL(5 + 3 * i));
        fw_add_focus(row[i], w);
        w = fw_widget(b, ROWI(i), COL(0x26), COL(5 + 3 * i));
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
}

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


    if (ev == EV_RIGHT && focus != RES(0x002)) {               /* rechts auf einer Zeile: Bit der Zeile umschalten */
        int i;
        for (i = 0; i < C5_ROWS; i++) {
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
    dbg = fw_debug(*(void **)((u8 *)page + PAGE_CAM));
    next = fw_tab_next(*(void **)((u8 *)page + PAGE_TABCTX), C5_SCREEN, dir, step, 0, dbg, group);
    if (next)
        fw_goto(page, next, ev & 0xffff, 0, 0, 0);
}
