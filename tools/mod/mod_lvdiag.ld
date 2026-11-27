/* mod_lvdiag.ld — Blob MLVI (Stufe 2.20 lvdiag, notes/stage_lvdiag.md) @0x02B20000, Hooks HLVF3/HPER/HETA/HETB. */
ENTRY(lvd_entry)
mod_cfg_int  = 0x02AF2408;   /* MODC2-Sprungtabelle +8 */
fw_malloc    = 0x0270C56C;   /* Firmware-Malloc (Pool), 0 = Fehler */
fw_find      = 0x026D60E8;   /* Kind-Widget per Ressourcen-ID (wie FUN_0230cd88) */
fw_set_text  = 0x0270B4BC;   /* Textfeld setzen (+ Dirty-Byte) */
fw_set_get   = 0x02701EF4;   /* Setting(store, id, slot) */
fw_lens_type = 0x026F5038;   /* Objektivtyp */
fw_lv_low    = 0x026F7214;   /* Setting 0x8d == 1 (Firmware-Regel "tief") */
fw_get_otm   = 0x024C4768;   /* tk_get_otm */
fw_dc_inval  = 0x0272C734;   /* L1 clean+invalidate (wie eye2/fd3) */
fw_aeb_ctor  = 0x026EAD78;   /* AE-Block-Kopie (FUN_026f968c-Muster) */
fw_aeb_copy  = 0x026EAEBC;
fw_aeb_get   = 0x026EB180;
fw_aeb_dtor  = 0x026EB16C;
fw_lvf_stub  = 0x02AF0EEC;   /* lvf_stub in C5C4 = bisheriges Ziel von HLVF2 */
fw_lv_ret    = 0x0230CEE4;   /* FUN_0230cd88: cmp r5,#0 (48-px-Regel) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B20000, LENGTH = 0x2000
}
SECTIONS {
  .text : { KEEP(*(.text.lvd_entry)) *(.text*) __lvd_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "lvdiag: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "lvdiag: .bss nicht leer")
ASSERT(lvd_entry == 0x02B20000, "lvdiag: Sprungtabelle nicht am Blob-Anfang")
