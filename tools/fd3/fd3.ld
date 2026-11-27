/* fd3.ld — C-Blob FD3C (Code + kleine Konstanten) und FD3M (Modell) an festen Adressen
 * (Builder tools/cave/build_stage_fd3.py). Einsprungtabelle = Blob-Anfang. Symbole der Firmware: Allowlist. */
ENTRY(fd3_entry)
fw_get_otm  = 0x024C4768;   /* tk_get_otm-Stub (svc #6) */
fw_dc_inval = 0x0272C734;   /* L1 DCCIMVAC-Schleife, erhaelt alle Register, len >= 1 */
fw_malloc   = 0x0270C56C;   /* Firmware-Malloc (tk_get_mpl, TMO_POL), 0 = Fehler */
eye2_step   = 0x02AA9000;   /* EYE2C2 (Stufe 48, unveraendert) */
fw_cre_tsk  = 0x0270C034;   /* Task-Objekt anlegen (tk_cre_tsk, Vorlage 0x02a546bc) */
fw_sta_tsk  = 0x0270C044;   /* tk_sta_tsk(obj->tid, obj) */
fw_cre_flg  = 0x0270C384;   /* tk_cre_flg (Vorlage 0x02a54624) */
fw_set_flg  = 0x0270C3CC;
fw_clr_flg  = 0x0270C3E8;
fw_wai_flg  = 0x0270C408;   /* TWF_ORW, tmo < 0 -> TMO_FEVR */
fw_dly_tsk  = 0x0270BF34;
fw_ref_tsk  = 0x024ACF90;   /* tk_ref_tsk(tid, pk) (svc #9), 0 = existiert */
fw_chg_pri  = 0x0270C070;   /* tk_chg_pri(obj->tid, pri) */
fw_rst_pri  = 0x0270C098;   /* tk_chg_pri(obj->tid, obj->prio) */
fw_fd_getframe = 0x0279581C; /* AhipService FdGetFrame (1.74: Huelle fd3_gf, Hook HGF) */
fw_set_text = 0x0270B4BC;   /* Widget-Text setzen (liest den Text nur waehrend des Aufrufs) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02AAD000, LENGTH = 0x7000
  MODEL (r)  : ORIGIN = 0x02AB4000, LENGTH = 0x26000
}
SECTIONS {
  .model : { *(.rodata.EM_STAGES) *(.rodata.EM_TESTS) *(.rodata.EM_LEAVES) __fd3_model_end = .; } > MODEL
  .text : { KEEP(*(.text.fd3_entry)) *(.text*) __fd3_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "fd3: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "fd3: .bss nicht leer")
ASSERT(fd3_entry == 0x02AAD000, "fd3: Sprungtabelle nicht am Blob-Anfang")
ASSERT(ADDR(.model) == 0x02AB4000, "fd3: Modell nicht an 0x02AB4000")
