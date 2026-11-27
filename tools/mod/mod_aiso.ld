/* mod_aiso.ld — Blob MAISO (Entwurf Auto-ISO, notes/stage_aiso.md), Hook HAISO 0x0250494C. Nur Emulator bis zur Freigabe. */
ENTRY(ma_entry)
fw_aiso_orig = 0x025047F0;   /* Original-Schwelle (Ziel des Tail-Calls) */
fw_cam       = 0x026F1708;   /* Kamera-Singleton */
fw_set_get   = 0x026F1A50;   /* Setting(cam, id), aktuelle Bank (wie 0x025048B4 fuer 0x74) */
fw_flcode    = 0x026C6C38;   /* FLcode ~ 8*log2(f) + 1 */
fw_focal_mm  = 0x02A56196;   /* u16[38] SR-Brennweiten in mm */
mod_cfg_str  = 0x02AF240C;   /* MODC-Sprungtabelle +0xC (Stufe 1.96 / A) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02AF5000, LENGTH = 0x800
}
SECTIONS {
  .text : { KEEP(*(.text.ma_entry)) *(.text*) __ma_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "ma: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "ma: .bss nicht leer")
ASSERT(ma_entry == 0x02AF5000, "ma: Einsprung nicht am Blob-Anfang")
