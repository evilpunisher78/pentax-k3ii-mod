/* c5_menu3.ld — Blob C5C3 (Stufe 1.92, notes/stage_focal.md) @0x02AF0800; Daten C5DAT3 @0x02AF0000, Gruppe C5GRP3 @0x02AF1C00. */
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
fw_mru_get       = 0x02700E7C;
fw_mru_put       = 0x02700E50;
fw_lens_type     = 0x026F5038;
fw_lv_low        = 0x026F7214;
fw_focal_mm      = 0x02A56196;
fw_lv_dbg_tail   = 0x0230CEF4;
c5_group         = 0x02AF1C00;
mlens_next       = 0x02AF5800;   /* nur mit -DC5_LENS: Blob MLENS (tools/mod/mod_lens.c) +0 */
mlens_label      = 0x02AF5804;   /* +4 */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02AF0800, LENGTH = 0x1000
}
SECTIONS {
  .text : { KEEP(*(.text.c5_build)) KEEP(*(.text.c5_event)) KEEP(*(.text.c5_focus)) KEEP(*(.text.c5_tab5)) KEEP(*(.text.lvf_stub)) *(.text*) *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "c5: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "c5: .bss nicht leer")
ASSERT(c5_build == 0x02AF0800, "c5: c5_build nicht am Blob-Anfang")
