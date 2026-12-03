/* mod_rvz.ld — Blob RVZ (Stufe 2.80 "rvz", notes/stage_rvz1.md) @0x02B58000, Patches HSNAP 0x026396A4, HRVZ 0x023338A0. */
ENTRY(rvz_entry)
fw_cam       = 0x026F1708;   /* Kamera-Singleton */
fw_set_cur   = 0x026F1A50;   /* Setting(cam, id); 0x2AD global */
fw_setjob    = 0x02630E24;   /* Original-Ziel von HSNAP: str r1,[r0,#0x220]; bx lr */
fw_ztab      = 0x029B690C;   /* u32[13] Massstab je Rueckschau-Zoomstufe (4096 = 1.0) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B58000, LENGTH = 0x1000
}
SECTIONS {
  .text : { KEEP(*(.text.rvz_entry)) *(.text*) __rvz_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "rvz: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "rvz: .bss nicht leer")
ASSERT(rvz_entry == 0x02B58000, "rvz: Einsprung nicht am Blob-Anfang")
