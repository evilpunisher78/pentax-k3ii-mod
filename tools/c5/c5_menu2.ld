/* c5_menu2.ld — Blob C5C2 (Stufe 1.90, notes/stage_c5menu.md) @0x02AF0800; Daten C5DAT2 @0x02AF0000, Gruppe C5GRP @0x02AF0400. */
fw_page_begin    = 0x026D5FE4;
fw_builder       = 0x02709124;
fw_builder_group = 0x0270916C;
fw_widget        = 0x0270A1B8;
fw_add_child     = 0x027085E4;
fw_add_focus     = 0x02707B48;
fw_link          = 0x02707B80;
fw_set_root      = 0x026FEF1C;
fw_find          = 0x026D60E8;
fw_set_text      = 0x0270B4BC;
fw_cam           = 0x026F1708;
fw_set_get       = 0x02701EF4;
fw_set_put       = 0x02700E84;
fw_event_orig    = 0x024ACC9C;
fw_debug         = 0x026FCEEC;
fw_dial_group    = 0x026FF660;
fw_tab_next      = 0x024AEC54;
fw_goto          = 0x026D5FF0;
c5_group         = 0x02AF0400;
MEMORY {
  CODE  (rx) : ORIGIN = 0x02AF0800, LENGTH = 0x1000
}
SECTIONS {
  .text : { KEEP(*(.text.c5_build)) KEEP(*(.text.c5_event)) KEEP(*(.text.c5_focus)) KEEP(*(.text.c5_tab5)) *(.text*) *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "c5: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "c5: .bss nicht leer")
ASSERT(c5_build == 0x02AF0800, "c5: c5_build nicht am Blob-Anfang")
