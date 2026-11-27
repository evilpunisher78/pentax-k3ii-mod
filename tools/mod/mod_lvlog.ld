/* mod_lvlog.ld — Blob MLVJ (Stufe 2.22 lvlog, notes/stage_lvlog.md) @0x02B22000, Hooks HLVF4/HPER2/HETA2/HETB2. */
ENTRY(lvd_entry)
mod_log      = 0x02AF2404;   /* MODC2-Sprungtabelle +4 */
mod_cfg_int  = 0x02AF2408;   /* MODC2-Sprungtabelle +8 */
fw_malloc    = 0x0270C56C;
fw_find      = 0x026D60E8;
fw_set_text  = 0x0270B4BC;
fw_set_get   = 0x02701EF4;
fw_lens_type = 0x026F5038;
fw_lv_low    = 0x026F7214;
fw_get_otm   = 0x024C4768;
fw_dc_inval  = 0x0272C734;
fw_aeb_ctor  = 0x026EAD78;
fw_aeb_copy  = 0x026EAEBC;
fw_aeb_get   = 0x026EB180;
fw_aeb_dtor  = 0x026EB16C;
fw_cam_mgr   = 0x024FBFE0;   /* Ausloesezaehler **(m+0x40) (FUN_026fd234-Muster, 1.86) */
fw_dly       = 0x0270BF34;   /* tk_dly_tsk */
fw_cre_tsk   = 0x0270C034;   /* Task-Objekt anlegen (wie MBOOT2) */
fw_sta_tsk   = 0x0270C044;
fw_ref_tsk   = 0x024ACF90;
fw_drv_idx   = 0x026EFF28;
fw_fs_ready  = 0x026F0CEC;
fw_fs_wrok   = 0x026F0D10;
fw_fs_open   = 0x026EFF48;
fw_fs_seek   = 0x026F01C0;
fw_fs_write  = 0x026F012C;
fw_fs_close  = 0x026F000C;
fw_ison      = 0x026FF660;   /* isOn(0 = S1, 1 = S2) */
fw_stw       = 0x026EF63C;   /* Zustandswort-Store */
fw_stw_get   = 0x026EF9D8;
fw_lvf_stub  = 0x02AF0EEC;
fw_lv_ret    = 0x0230CEE4;
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B22000, LENGTH = 0x4000
}
SECTIONS {
  .text : { KEEP(*(.text.lvd_entry)) *(.text*) __lvd_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "lvlog: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "lvlog: .bss nicht leer")
ASSERT(lvd_entry == 0x02B22000, "lvlog: Sprungtabelle nicht am Blob-Anfang")
