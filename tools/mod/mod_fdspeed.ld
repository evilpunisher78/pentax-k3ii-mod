/* mod_fdspeed.ld — Present-Blob @0x02B4A000 (mod_fdspeed.c, private Stufe 2.52 bzw. -DFDS_SOLO 2.76), Hooks HCLUT/HPGATE. */
ENTRY(fds_entry)
fw_malloc    = 0x0270C56C;   /* Firmware-Malloc (Pool 4, TMO_POL), 0 = Fehler */
fw_dm        = 0x0270DE4C;   /* dm-Singleton (Grafik-Verwaltung), wie das Original FUN_02594F3C */
fw_present   = 0x0270F2D0;   /* Original-Ziel HPGATE: GUI-Present */
fw_clut      = 0x02594F3C;   /* Original-Ziel HCLUT: CLUT-Wandlung (Originalweg) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B4A000, LENGTH = 0x2000
}
SECTIONS {
  .text : { KEEP(*(.text.fds_entry)) *(.text*) __fds_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "fdspeed: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "fdspeed: .bss nicht leer")
ASSERT(fds_entry == 0x02B4A000, "fdspeed: Sprungtabelle nicht am Blob-Anfang")
