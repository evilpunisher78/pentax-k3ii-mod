/* mod_pkdim.ld — Blob PKDIM (Stufe 2.34, notes/stage_pkdim.md) @0x02B3C000, Hook HPKD 0x024BAECC. */
ENTRY(pkd_entry)
fw_color     = 0x024C2774;   /* Farbe/YC berechnen (Original an der Hook-Stelle) */
fw_cam       = 0x026F1708;   /* Kamera-Singleton */
fw_set_get   = 0x026F1A50;   /* Setting(cam, id); 0x2AD global */
mod_cfg_int  = 0x02AF2408;   /* MODC2-Sprungtabelle +8 (Stufe 2.00) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B3C000, LENGTH = 0x1000
}
SECTIONS {
  .text : { KEEP(*(.text.pkd_entry)) *(.text*) __pkd_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "pkd: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "pkd: .bss nicht leer")
ASSERT(pkd_entry == 0x02B3C000, "pkd: Einsprung nicht am Blob-Anfang")
