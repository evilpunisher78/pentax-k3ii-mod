/* mod_rvzc.ld — Blob RVZP4 (Stufe 2.86, mod_rvzc.c, notes/stage_rvz2.md "2.86 Cache"; Einspruenge wie RVZP 2.81) @0x02B59000: HPZE 0x0288EDEC, HPZN 0x0288BEE4,
   HMNB 0x02A76F18 / HMNT 0x02A76F1C (vtable-Datenworte des MakerNote-Visitors). */
ENTRY(rvzp_entry)
fw_cam       = 0x026F1708;   /* Kamera-Singleton */
fw_set_cur   = 0x026F1A50;   /* Setting(cam, id); 0x2AD global */
fw_zinit     = 0x0288C784;   /* Original-Ziel HPZE: Startstufe/Init Zoomobjekt */
fw_zsetc     = 0x026CD484;   /* Original-Ziel HPZN: Mitte gedreht zurueckschreiben */
fw_vbegin    = 0x027BE8CC;   /* Original HMNB: Visitor-Beginn */
fw_vtag      = 0x027C15BC;   /* Original HMNT: Visitor je Tag */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B59000, LENGTH = 0x1000
}
SECTIONS {
  .text : { KEEP(*(.text.rvzp_entry)) *(.text*) __rvzp_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "rvzp: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "rvzp: .bss nicht leer")
ASSERT(rvzp_entry == 0x02B59000, "rvzp: Einsprung nicht am Blob-Anfang")
