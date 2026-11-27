/* mod_lvdiag3.ld — Blob MLVO (Stufe 2.32 lvdiag3, notes/stage_lvdiag3.md; mod_lvdiag3.c -DMOD_SW) @0x02B36000, Hooks HLVF8/HPER7/HETA7/HETB7/HFWI5/HSTI. */
ENTRY(lvd_entry)
mod_cfg_int  = 0x02AF2408;   /* MODC2-Sprungtabelle +8 */
mod_cfg_str  = 0x02AF240C;   /* MODC2-Sprungtabelle +0xC */
mlens_label  = 0x02AF5804;   /* MLENS +4 (2.04): "OBJ: <NAME>" */
fw_malloc    = 0x0270C56C;
fw_find      = 0x026D60E8;   /* Kind-Widget per Ressourcen-ID (wie FUN_0230cd88) */
fw_set_text  = 0x0270B4BC;   /* Textfeld setzen (+ Dirty-Byte) */
fw_lv_low    = 0x026F7214;   /* Setting 0x8d == 1 (Firmware-Regel "tief") */
fw_set_get   = 0x02701EF4;
fw_lens_type = 0x026F5038;
fw_cam       = 0x026F1708;   /* Kamera-Singleton (wie MALBL) */
fw_set_cur   = 0x026F1A50;   /* Setting(cam, id), aktuelle Bank (wie MALBL/MAISO fuer 0x74/0x94) */
fw_focal100  = 0x026FC290;   /* Brennweite mm*100 (wie MALBL) */
fw_focal_mm  = 0x02A56196;   /* u16[38] SR-Brennweiten */
fw_get_otm   = 0x024C4768;
fw_dc_inval  = 0x0272C734;
fw_aeb_ctor  = 0x026EAD78;
fw_aeb_copy  = 0x026EAEBC;
fw_aeb_get   = 0x026EB180;
fw_aeb_dtor  = 0x026EB16C;
fw_cam_mgr   = 0x024FBFE0;
fw_drv_idx   = 0x026EFF28;
fw_fs_ready  = 0x026F0CEC;
fw_fs_wrok   = 0x026F0D10;
fw_fs_mkdir  = 0x026F0444;
fw_fs_open   = 0x026EFF48;
fw_fs_write  = 0x026F012C;
fw_fs_close  = 0x026F000C;
fw_fs_seek   = 0x026F01C0;   /* wie MLVJ 2.22: seek(fs, h, off, whence 0 = absolut, auf Dateigroesse geklemmt) */
fw_dly       = 0x0270BF34;   /* tk_dly_tsk */
fw_cre_tsk   = 0x0270C034;   /* Task-Objekt anlegen (wie MBOOT2/MLVJ) */
fw_sta_tsk   = 0x0270C044;
fw_ref_tsk   = 0x024ACF90;
fw_ison      = 0x026FF660;   /* isOn(0 = S1, 1 = S2) */
fw_stw       = 0x026EF63C;   /* Zustandswort-Store */
fw_stw_get   = 0x026EF9D8;
fw_iq_get    = 0x02784E38;   /* Original-Ziel von HSTI: movw r1,#0x1520; ldr r0,[r0,r1]; bx lr */
fw_fwls      = 0x025D671C;   /* Original-Ziel von HFWI (FWLS???.BIN-Suche der Firmware) */
fw_lvf_stub  = 0x02AF10AC;   /* lvf_stub in C5C5 (2.30) */
fw_lv_ret    = 0x0230CEE4;   /* FUN_0230cd88: cmp r5,#0 (48-px-Regel) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B36000, LENGTH = 0xA000
}
SECTIONS {
  .text : { KEEP(*(.text.lvd_entry)) *(.text*) __lvd_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "lvdiag3: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "lvdiag3: .bss nicht leer")
ASSERT(lvd_entry == 0x02B36000, "lvdiag3: Sprungtabelle nicht am Blob-Anfang")
