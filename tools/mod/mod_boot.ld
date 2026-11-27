/* mod_boot.ld — Blob MODB (Stufe 1.98, notes/stage_boot.md) @0x02AF4000, Hook HBOOT 0x0230A480. */
ENTRY(mb_entry)
fw_get_otm   = 0x024C4768;   /* tk_get_otm-Stub: 0 = ok, ms in t[1] */
fw_dly       = 0x0270BF34;   /* tk_dly_tsk(ms) */
fw_cre_tsk   = 0x0270C034;   /* Task-Objekt anlegen (tk_cre_tsk, Vorlage 0x02a546bc) -> tid > 0 */
fw_sta_tsk   = 0x0270C044;   /* tk_sta_tsk(obj->tid, obj) -> 1 = ok */
fw_ref_tsk   = 0x024ACF90;   /* tk_ref_tsk(tid, pk) (svc #9), 0xFFD60000 = E_NOEXS (frei) */
fw_set_flg   = 0x0270C3CC;   /* Original-Ziel des Hooks (set_flg(obj, ptn)) */
fw_drv_idx   = 0x026EFF28;   /* Laufwerksindex(fs, pfad) ueber fs+8, < 0 = unbekannt */
fw_fs_ready  = 0x026F0CEC;   /* Karte steckt */
fw_fs_wrok   = 0x026F0D10;   /* schreibbar */
fw_fs_mkdir  = 0x026F0444;   /* mkdir(fs, pfad) -> != 0 ok; Treiberfehler in fs+0x20 */
fw_fs_open   = 0x026EFF48;   /* open(fs, pfad, modus, &h); 0 = O_CREAT|O_RDWR, 1 = nur lesen */
fw_fs_write  = 0x026F012C;
fw_fs_close  = 0x026F000C;
MEMORY {
  CODE  (rx) : ORIGIN = 0x02AF4000, LENGTH = 0x1000
}
SECTIONS {
  .text : { KEEP(*(.text.mb_entry)) *(.text*) __mb_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "mb: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "mb: .bss nicht leer")
ASSERT(mb_entry == 0x02AF4000, "mb: Huelle nicht am Blob-Anfang")
