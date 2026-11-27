/*
 * c5_menu.c — Stufe 1.88 (notes/stage_c5menu.md): eigene Menueseite "C5" hinter C4.
 *
 * Eigener Screen (ID C5_SCREEN, in der Firmware unbenutzt): Die Screen-Factory (Hook HC5F -> Stub C5F) legt ein Objekt
 * der TEST-MODE-Seitenklasse an (Konstruktor FUN_024ac2fc) und setzt dessen vtable auf eine Kopie im Cave (C5DAT), in
 * der zwei Eintraege auf diesen Blob zeigen. Die TEST-MODE-Seite selbst (Screen 0x46, Gruppe 0x140f) bleibt unberuehrt.
 *   c5_build  (statt FUN_024ac3bc): baut Kopf, Tab-Zeile, C5_ROWS Zeilen, Fusszeile mit denselben Firmware-Aufrufen wie
 *             das Original, aber aus der eigenen GUI-Gruppe 0x1410 (C5DAT).
 *   c5_focus  (statt 0x024acc20, vt+0xbc): Startfokus = Tab-Zeile der eigenen Gruppe.
 *   c5_event  (statt FUN_024acc9c): Tab-Wechsel wie das Original, aber mit der eigenen Screen-ID; Ereignis 0x21
 *             (rechts) auf einer Zeile schaltet die Einstellung um; alle uebrigen Ereignisse gehen ans Original
 *             (die oeffnen dort keinen Test-Unterscreen: das kann nur 0x21).
 *
 * Zeile 1 = B&W-Hebel: Setting C5_ID_BW (Bank 0, unabhaengig vom USER-Modus). Wert 1 = Hebel aus (Movie-Stellung =
 * normales Video), jeder andere Wert = Hebel an (Deep Tone). Denselben Wert liest CAVEBWA3.
 * Zeile 2 = Debug-Seite: RAM-Byte C5_DBG_FLAG, 1 = TEST-MODE-Seite in der Tab-Liste (Stub C5T in FUN_024aec54 liest es),
 * jeder andere Wert = aus. Nicht gespeichert: die Zelle ist das erste Byte der alten RAM-Tab-Liste (durch TABP/TABPD
 * unbenutzt) und wird bei jedem Start aus dem ROM mit 0x37 geladen. Das echte DEBUG-Flag der Kamera bleibt unberuehrt.
 *
 * Kein .data/.bss.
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
extern const char c5_txt_bw_on[], c5_txt_bw_off[], c5_txt_dbg_on[], c5_txt_dbg_off[];   /* Patch C5DAT */

#define RES(n)      (0x01410000u + (n))
#define C5_SCREEN   0x68
#define COL(n)      ((int)(((n) & 0xfff) << 4))                /* = FUN_0270b29c / FUN_0270b2a8 */
#define C5_ROWS     2
#define C5_ID_BW    0x151
#define C5_DBG_FLAG (*(volatile u8 *)0x40409518u)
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

static int c5_bw_off(void)
{
    void *st = c5_store();
    return st && (fw_set_get(st, C5_ID_BW, 0) & 0xff) == 1;
}

static int c5_dbg_on(void)
{
    return C5_DBG_FLAG == 1;
}

static void c5_label(void *page, int row)
{
    void *w = fw_find(page, RES(0x00f + 3 * row));
    if (!w)
        return;
    if (row == 0)
        fw_set_text(w, c5_bw_off() ? c5_txt_bw_off : c5_txt_bw_on);
    else
        fw_set_text(w, c5_dbg_on() ? c5_txt_dbg_on : c5_txt_dbg_off);
}

void c5_build(void *page)
{
    void *b, *root, *head, *tab, *foot, *row[C5_ROWS], *htxt, *w;
    int i;

    fw_page_begin(page, 0);
    b = fw_builder();
    fw_builder_group(b, c5_group);
    root = fw_widget(b, RES(0x000), 0, 0);
    head = fw_widget(b, RES(0x001), 0, 0);
    tab  = fw_widget(b, RES(0x002), 0, 0);
    for (i = 0; i < C5_ROWS; i++)
        row[i] = fw_widget(b, RES(0x003 + i), 0, 0);
    foot = fw_widget(b, RES(0x009), 0, 0);

    fw_add_child(head, fw_widget(b, RES(0x00a), COL(0), COL(4)));
    fw_add_child(head, fw_widget(b, RES(0x00b), COL(0), COL(0x1b) - 4));
    fw_add_child(head, fw_widget(b, RES(0x00c), COL(0), COL(0)));
    htxt = fw_widget(b, RES(0x00d), COL(2), COL(1));
    fw_add_child(head, htxt);
    for (i = 0; i < C5_ROWS; i++)
        fw_add_child(row[i], fw_widget(b, RES(0x00f + 3 * i), COL(1), COL(5 + 3 * i)));
    fw_add_child(foot, fw_widget(b, RES(0x021), COL(1), COL(0x1b)));
    fw_add_child(foot, fw_widget(b, RES(0x022), COL(7), COL(0x1b)));

    fw_add_child(root, head);
    fw_add_child(root, tab);
    for (i = 0; i < C5_ROWS; i++)
        fw_add_child(root, row[i]);
    fw_add_child(root, foot);

    (*(void (**)(void *))(*(u8 **)htxt + 0xb8))(htxt);          /* wie das Original (Kopftext) */

    fw_add_focus(tab, fw_widget(b, RES(0x00e), COL(2), COL(1)));
    for (i = 0; i < C5_ROWS; i++) {
        w = fw_widget(b, RES(0x010 + 3 * i), COL(0), COL(5 + 3 * i));
        fw_add_focus(row[i], w);
        w = fw_widget(b, RES(0x011 + 3 * i), COL(0x26), COL(5 + 3 * i));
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

    if (ev == EV_RIGHT && focus != RES(0x002)) {               /* rechts auf einer Zeile: umschalten */
        if (focus == RES(0x003)) {
            void *st = c5_store();
            if (st) {
                fw_set_put(st, C5_ID_BW, c5_bw_off() ? 0 : 1, 0);
                c5_label(page, 0);
            }
        } else if (focus == RES(0x004)) {
            C5_DBG_FLAG = c5_dbg_on() ? 0 : 1;
            c5_label(page, 1);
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
