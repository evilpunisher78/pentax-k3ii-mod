/* mod_mlens.ld — Blob MLAP (Stufe 2.56 "mlens", notes/stage_mlens.md) @0x02B4C000 (Slot 0x4000). */
ENTRY(mlap_entry)
fw_cam        = 0x026F1708;   /* Kamera-Singleton */
fw_set_cur    = 0x026F1A50;   /* Setting(cam, id), aktuelle Bank; IDs >= 0x180 global */
fw_set_put    = 0x02700E84;   /* Setting schreiben (store, id, v, slot) wie C5 */
fw_lens_type  = 0x026F5038;   /* Objektiv-Item 1 (RomType) */
fw_mode       = 0x026F24C4;   /* Item 0 (Belichtungsmodus) */
fw_scr_cam    = 0x026DA5E4;   /* screen+0xb4 */
fw_step2      = 0x02530330;   /* Av-Raster 1/2 EV (aus FUN_02530458) */
fw_step3      = 0x0253024C;   /* Av-Raster 1/3 EV */
fw_ftab       = 0x02A54DB8;   /* u16 F*10-Tabellen (FUN_026eca38) */
fw_focal_mm   = 0x02A56196;   /* u16[38] SR-Brennweiten */
mod_cfg_str   = 0x02AF240C;   /* MODC2-Sprungtabelle +0xC */
mlens_exif    = 0x02AF5808;   /* MLENS2 +8 (bisheriges Ziel von HLXV) */
fw_mn_fnum    = 0x025C6E74;   /* MakerNote 0x13 FNumber */
fw_exif_mode  = 0x027E87F0;   /* Item 0 aus [prov+0x14] */
fw_tag_word   = 0x026C612C;
fw_tag_half   = 0x026C6114;
fw_ctr_info   = 0x0281D26C;
fw_info_src   = 0x0281D84C;
fw_ctr_shot   = 0x0282D8A8;
fw_snap_get   = 0x026EF450;
fw_mlr_cont   = 0x025131F0;   /* FUN_02510744 nach 'mov fp,#1' */
fw_mlg1_cont  = 0x026F89F4;   /* FUN_026f89f0 nach dem push */
fw_mlg2_cont  = 0x026F88A8;   /* FUN_026f88a4 nach dem push */
fw_mlg3_free  = 0x026F8B0C;   /* FUN_026f8a84: normaler Weg ueber FUN_026f89f0 */
fw_mlg3_cont  = 0x026F8B00;   /* FUN_026f8a84 nach 'mov r0,#1' */
fw_dial_done  = 0x02532330;   /* FUN_02531af4: gemeinsames Ende des hinteren Rads */
fw_dial_tv    = 0x02532390;   /* FUN_02531af4: hinteres Rad = Tv */
fw_val_cont   = 0x026F97F0;   /* FUN_026f97ec nach dem push */
fw_st_cont    = 0x02369BC0;   /* FUN_02369b48: Zeichnen (r1 = F*10) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B4C000, LENGTH = 0x4000
}
SECTIONS {
  .text : { KEEP(*(.text.mlap_entry)) *(.text*) __mlap_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "mlap: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "mlap: .bss nicht leer")
ASSERT(mlap_entry == 0x02B4C000, "mlap: Sprungtabelle nicht am Blob-Anfang")
