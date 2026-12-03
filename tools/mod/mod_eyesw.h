/*
 * mod_eyesw.h — Stufen 2.85..2.87 (mod_eyesw.c): Augenerkennung +
 * Gesichts-/Augenrahmen auf OSD-Ebene 1 (aus 2.84 Modus 2) hinter dem C5-Schalter Seite 1 Zeile 6 (Setting 0x151 Bit 5,
 * gesetzt = AUS = Original-Gesichtserkennung ohne Augen). Die Stufen-Builder lesen die
 * #defines dieser Datei; Layout nur gemeinsam aendern.
 */
#ifndef MOD_EYESW_H
#define MOD_EYESW_H

#define SW_OFF       0x20u        /* Setting 0x151 Bank 0 (C5G 'bits', 0x02AF1800): Bit 5 gesetzt = Augenerkennung AUS */
#define LF_GAP       500u         /* ms: groessere Abstaende zaehlen nicht (Ebenen-Zeit, FD-Abstand) */
#define LF_FDTMO     300u         /* ms ohne FD-Ergebnis -> Tick loescht den Rahmen; GUI-Rahmen nur so lange aus */
#define LF_FD_TMO    1            /* tk_loc_mtx-Timeout im FDS (ms; Kernel-Tick -> real bis ~2 ms), sonst BUSY */
#define LF_TICK_TMO  100          /* tk_loc_mtx-Timeout im Tick (ms, wie 2.78/2.84) */

/* Zustand in der NOINIT-Luecke 0x403094B0..0x404094AF (nicht genullt, kein Firmware-Nutzer, statisch geprueft):
 * 0x40408100..0x4040821F, zwischen RVZP (0x40408000..0x4040804F) und RVZ (0x40409400..).
 * Gueltig nur mit Magic + Boot-Fingerabdruck; vom ersten LV-Tick angelegt (genullt). */
#define LF_BASE      0x40408100u
#define LF_SIZE      0x120u
#define LF_MAGIC     0x31535945u  /* "EYS1" */
#define F_MAGIC      0x00u
#define F_FP         0x04u        /* Boot-Fingerabdruck MOD2-Anker +0x14 */
#define F_LAST       0x08u        /* otm des letzten Tick-/Verlassen-Laufs (Neustarterkennung) */
#define F_FLAGS      0x0Cu        /* FF_* (nur Steuer-Task schreibt) */
#define F_SW         0x10u        /* Schalter beim letzten Tick: 0 AN, 1 AUS */
#define F_TICKS      0x14u
#define F_TICKT      0x18u        /* otm des letzten Ticks (FF_TICKT) */
#define F_OFFT       0x1Cu        /* Ticks mit Schalter AUS */
#define F_ENA        0x20u        /* Einschaltungen der Ebene */
#define F_DIS        0x24u        /* Abschaltungen durch den Tick */
#define F_DEACT      0x28u        /* Abschaltungen beim Verlassen des LV-Screens */
#define F_LOST       0x2Cu        /* Ebene fremd uebernommen / Zustand passte nicht mehr */
#define F_ERR        0x30u        /* letzter Grund, warum nicht eingeschaltet wurde (FE_*) */
#define F_NERR       0x34u
#define F_FDT        0x38u        /* otm des letzten FD-Ergebnisses (FDS) */
#define F_FRONT      0x3Cu        /* 0/1 = angezeigter Puffer */
#define F_BUF        0x40u        /* Pufferadressen A, B bei der Einschaltung (2 Worte) */
#define F_FDERR      0x48u        /* letzter Grund, warum das FDS nicht zeichnete (FD_*) */
#define F_NFDERR     0x4Cu
#define F_RECT       0x50u        /* je Puffer 2 Rechtecke (Gesicht, Auge) je x|y<<16, w|h<<16: 2 x 2 x 8 B */
#define F_FACE       0x70u        /* letzte Anzeige-Gesichtsbox x|y<<16, w|h<<16 (0 = keine) */
#define F_EYE        0x78u        /* letzte Anzeige-Augenbox x|y<<16, w|h<<16 (0 = keine) */
#define F_DRAWT      0x80u        /* otm des letzten Tauschs */
#define F_STAT       0x90u        /* Statistik (S_*) */
#define F_VREC       0xE8u        /* Einschaltungen mit Registerbild, otm erste, 10 Register (0x30 B) */
#define F_END        0x118u

/* Statistik (Schreiber in Klammern) */
#define S_FD         0x00u        /* FD-Ergebnisse mit Hauptgesicht bei aktiver Ebene (FDS) */
#define S_DRAW       0x04u        /* gezeichnet + getauscht (FDS) */
#define S_SAME       0x08u        /* Rahmen unveraendert, nichts gezeichnet (FDS) */
#define S_BUSY       0x0Cu        /* Mutex dm+0x34 nicht in LF_FD_TMO bekommen (FDS) */
#define S_LATS       0x10u        /* Summe ms FD-Eintritt -> Tausch (FDS) */
#define S_LATM       0x14u        /* max ms FD-Eintritt -> Tausch (FDS) */
#define S_LAT2       0x18u        /* Tausche mit Latenz >= 2 ms (FDS) */
#define S_CLR        0x1Cu        /* Rahmen geloescht durch den Tick (Timeout) (Tick) */
#define S_CLRT       0x20u        /* ms-Summe der Tick-Loeschungen unter dem Mutex (Tick) */
#define S_GUI        0x24u        /* GUI-Rahmenaufbau FUN_02310648 mit Hauptgesicht bei aktiver Ebene (Steuer-Task) */
#define S_HIDE       0x28u        /* davon GUI-Rahmen ausgeblendet (Steuer-Task) */
#define S_SHOW       0x2Cu        /* davon GUI-Rahmen gezeigt, weil Ebene 1 keinen aktuellen Rahmen traegt (N44) */
#define S_EYE        0x30u        /* Zeichnungen mit Augenrahmen (FDS) */
#define S_NOFACE     0x34u        /* FD-Ergebnis ohne verwendbare Gesichtsbox (FDS) */
#define S_SKIP       0x38u        /* sonst nicht gezeichnet (USR, Zustand unter dem Mutex anders) (FDS) */
#define S_GAPM       0x3Cu        /* max. Abstand zweier FD-Ergebnisse < LF_GAP (FDS) */
#define S_HOLDS      0x40u        /* Summe ms Mutex-Haltezeit im FDS (lock -> unlock) (FDS) */
#define S_HOLDM      0x44u        /* max ms Mutex-Haltezeit im FDS (FDS) */
#define S_HOLD2      0x48u        /* FDS-Haltezeiten >= 2 ms (Verdraengung unter dem Mutex, Review M15) (FDS) */
#define S_ENTM       0x4Cu        /* max ms Mutex-Haltezeit beim Einschalten (2 Puffer leeren) (Tick) */
#define S_EYEOFF     0x50u        /* FD-Ergebnisse mit Schalter AUS (eigene Augensuche uebersprungen) (FDS) */
#define S_MS         0x54u        /* ms Ebene an (Tick) */
#define LF_STATSZ    0x58u

#define FF_ACTIVE    0x01u        /* Ebene 1 von uns eingeschaltet (lcd+0xCD = 1 gehoert uns) */
#define FF_TICKT     0x04u        /* F_TICKT gueltig */

#define FE_DM        1u           /* dm/lcd/Geraet 0x108/Deskriptor ungueltig */
#define FE_MODE      2u           /* Anzeigemodus != LCD (HDMI/aus) */
#define FE_FWOVL     3u           /* Firmware-Overlay dm+0x55 != 0 */
#define FE_FOREIGN   4u           /* lcd+0xCD = 1, aber nicht von uns */
#define FE_SCREEN    5u           /* LV-Screen nicht im Normalzustand (f0 != 1: Lupe, INFO, Uebergang) */
#define FE_MEXP      6u           /* Statusfeld 0x2F (Mehrfachbelichtung) aktiv */
#define FE_BUF       7u           /* Ebene-1-Puffer dm+0x318 nicht wie erwartet */
#define FE_USR       8u           /* Task im USR-Modus: keine Cache-Pflege moeglich */
#define FE_LOCK      9u           /* Mutex dm+0x34 nicht bekommen (Tick, 100 ms) */

#define FD_USR       1u
#define FD_DM        2u
#define FD_STATE     3u           /* unter dem Mutex: nicht mehr aktiv / Ebene nicht mehr unsere / Puffer anders */

/* Ebene-1-Puffer (Firmware-Layout LCD-Modus 2, Tabelle 0x02A51B4C: Stride 720 px, 720 x 480, 32 bit) */
#define LF_W         720u
#define LF_H         480u
#define LF_STRIDE    2880u
#define LF_BYTES     1382400u

/* Rahmen */
#define LW_FACE      3u
#define LW_EYE       2u
#define C_FACE       0xFE00FF00u  /* Bytes R,G,B,A: Gruen, Alpha 0xFE */
#define C_EYE        0xFE00FF00u
#define EYE_K16      24576u       /* Augenfenster-Kante = max(48, W*3/8) wie CAVE9B (mul16(3/8)) */
#define EYE_KMIN     48u
#define MIN_PX       8u           /* kleinere Rechtecke (nach Klemmung) werden nicht gezeichnet */

#endif
