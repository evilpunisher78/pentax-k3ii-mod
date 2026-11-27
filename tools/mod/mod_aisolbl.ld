/* mod_aisolbl.ld — Blob MALBL (Stufe 2.06, notes/stage_aisolbl.md) @0x02AF6800, Hook HALBL 0x023C2F50. */
ENTRY(malbl_entry)
fw_lbl_orig  = 0x024ED518;   /* Optionsliste: Label zum Wert (Original-Ziel des Hooks) */
fw_cam       = 0x026F1708;   /* Kamera-Singleton */
fw_set_get   = 0x026F1A50;   /* Setting(cam, id), aktuelle Bank */
fw_lens_type = 0x026F5038;   /* Objektivtyp */
fw_focal100  = 0x026FC290;   /* Brennweite mm*100 (FUN_026ec798) */
fw_txt_set   = 0x02873B08;   /* Textobjekt: Stil + Stringtabellen-Zeile */
fw_redraw    = 0x0270AA64;   /* Widget: Neuzeichnen anfordern */
fw_focal_mm  = 0x02A56196;   /* u16[38] SR-Brennweiten in mm */
mod_cfg_str  = 0x02AF240C;   /* MODC2-Sprungtabelle +0xC */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02AF6800, LENGTH = 0x800
}
SECTIONS {
  .text : { KEEP(*(.text.malbl_entry)) *(.text*) __malbl_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "malbl: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "malbl: .bss nicht leer")
ASSERT(malbl_entry == 0x02AF6800, "malbl: Einsprung nicht am Blob-Anfang")
