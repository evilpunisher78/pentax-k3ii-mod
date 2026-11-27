/* mod_pkblk.ld — Blob PKBLK (Stufe 2.36, notes/stage_pkblk.md) @0x02B3C000, Patch HPKB 0x024E3184 (Peaking-Getter). */
ENTRY(pkb_get)
fw_get_otm   = 0x024C4768;   /* tk_get_otm-Stub: 0 = ok, ms in t[1] */
fw_cam       = 0x026F1708;   /* Kamera-Singleton */
fw_set_get   = 0x026F1A50;   /* Setting(cam, id); 0x2AD global */
mod_cfg_int  = 0x02AF2408;   /* MODC2-Sprungtabelle +8 (Stufe 2.00) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B3C000, LENGTH = 0x1000
}
SECTIONS {
  .text : { KEEP(*(.text.pkb_get)) *(.text*) __pkb_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "pkb: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "pkb: .bss nicht leer")
ASSERT(pkb_get == 0x02B3C000, "pkb: Einsprung nicht am Blob-Anfang")
