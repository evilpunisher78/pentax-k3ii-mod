/* c5_menu4.ld — Blob C5UI (Stufe 2.92 "c5ui", notes/stage_c5ui.md) @0x02B5D000, Slot 0x3000. Daten C5DATC @0x02AF0000
   (vtable-Kopie), Factory C5F2 @0x02AF0380; die GUI-Gruppe 0x1410 (c5_group) liegt im Blob. Texte in .c5txt
   (__c5txt_start..__c5txt_end) kodiert der Builder nach dem Linken in die Firmware-Kodierung um. */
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
fw_cur_get       = 0x026F1A50;
fw_event_orig    = 0x024ACC9C;
fw_init_orig     = 0x024AC32C;
fw_focus_in_orig = 0x024B15BC;
fw_debug         = 0x026FCEEC;
fw_tab_next      = 0x024AEC54;
fw_goto          = 0x026D5FF0;
fw_mru_get       = 0x02700E7C;
fw_mru_put       = 0x02700E50;
fw_lens_type     = 0x026F5038;
fw_lv_low        = 0x026F7214;
fw_lang_obj      = 0x02874138;
fw_txt_row       = 0x02873B08;
fw_txt_mode      = 0x02708224;
fw_row0          = 0x0270822C;
fw_row1          = 0x02708238;
fw_dirty         = 0x0270AA64;
fw_txt_color     = 0x0270813C;
fw_txt_grey      = 0x0270AAE0;
fw_cur_put       = 0x026F1A38;   /* ab hier nur -DC5UI_V2 (2.92.2) */
fw_scr_mgr       = 0x026D6364;
fw_scr_rec       = 0x026DA26C;
fw_tree          = 0x026DA5D4;
fw_tree_mode     = 0x026FF2C4;
fw_tree_bg       = 0x026FF300;
fw_tree_f8       = 0x026FF324;
fw_focal_mm      = 0x02A56196;
fw_lv_dbg_tail   = 0x0230CEF4;
mlens_next       = 0x02AF5800;   /* Blob MLENS3 (tools/mod/mod_lens.c) +0 */
mlens_label      = 0x02AF5804;   /* +4 */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B5D000, LENGTH = 0x3000
}
SECTIONS {
  .text : {
    KEEP(*(.text.c5_build)) KEEP(*(.text.c5_event)) KEEP(*(.text.c5_focus)) KEEP(*(.text.c5_init))
    KEEP(*(.text.c5_focus_in)) KEEP(*(.text.c5_tab5)) KEEP(*(.text.lvf_stub))
    *(.text*)
    __c5_code_end = .;
    *(.rodata*)
    __c5txt_start = .;
    KEEP(*(.c5txt))
    __c5txt_end = .;
    . = ALIGN(4);
  } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "c5: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "c5: .bss nicht leer")
ASSERT(c5_build == 0x02B5D000, "c5: c5_build nicht am Blob-Anfang")
