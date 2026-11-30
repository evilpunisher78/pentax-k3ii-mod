/* mod_mlav.ld — Blob MLAV (Stufe 2.58 "mlens_av", notes/stage_mlens_av.md) @0x02B4D000 (im MLAP-Slot, hinter MLAP). */
ENTRY(mlav_entry)
fw_cam        = 0x026F1708;   /* Kamera-Singleton */
fw_set_cur    = 0x026F1A50;   /* Setting(cam, id), aktuelle Bank; IDs >= 0x180 global */
fw_app        = 0x024F1748;   /* App-Singleton (Guard-Init, vom AE-Code selbst benutzt) */
fw_cap        = 0x0272D844;   /* [app+0x18] = Capture-Objekt (+0x340 LV-Sitzung) */
fw_ftab       = 0x02A54DB8;   /* u16 F*10-Tabellen (FUN_026eca38) */
fw_focal_mm   = 0x02A56196;   /* u16[38] SR-Brennweiten */
mod_cfg_str   = 0x02AF240C;   /* MODC2-Sprungtabelle +0xC */
fw_avl_free   = 0x024E92E8;   /* FUN_024e9214: mov r0,r4; bl FUN_024e9200 (Hebel ganz frei) */
fw_avl_zero   = 0x024E92F4;   /* FUN_024e9214: mov r0,#0 (Hebel 0 = offen) */
fw_lever_get  = 0x024EB934;   /* ctx+0x3e & 0xFF (0xFF -> 0), Hebelwert fuer Kmd 8 */
fw_item       = 0x026EC280;   /* nur MLAV_CAMITEM (2.61): Item-Getter FUN_026ec280(blk, item) */
fw_cfgobj     = 0x02704458;   /* nur MLAV_SHOT (2.63): Konfig-Singleton */
fw_lv_on      = 0x02754BA4;   /* nur MLAV_SHOT: ldrb [cfg+0x20] (LV, wie 0x02638510) */
fw_capab      = 0x02706B30;   /* nur MLAV_SHOT: Faehigkeit(cfg, id) (0x79 wie 0x026383F8) */
fw_lvfree     = 0x024E9200;   /* nur MLAV_SHOT: Hebel ganz frei (b6 ? 0x48 : 0x54) */
fw_shot_kmd   = 0x0258FEE8;   /* nur MLAV_SHOT: Original-Ziel von 0x02638594 (Kmd 1) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B4D000, LENGTH = 0x2000
}
SECTIONS {
  .text : { KEEP(*(.text.mlav_entry)) *(.text*) __mlav_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "mlav: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "mlav: .bss nicht leer")
ASSERT(mlav_entry == 0x02B4D000, "mlav: Sprungtabelle nicht am Blob-Anfang")
