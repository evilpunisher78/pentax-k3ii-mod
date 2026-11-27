/* mod_lvdiag2.ld — Blob MLVK (Stufe 2.24 lvdiag2, notes/stage_lvdiag2.md) @0x02B26000, Hooks HPER3/HETA3/HETB3/HFWI. */
ENTRY(lvd_entry)
mod_cfg_int  = 0x02AF2408;   /* MODC2-Sprungtabelle +8 */
fw_malloc    = 0x0270C56C;
fw_set_get   = 0x02701EF4;
fw_lens_type = 0x026F5038;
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
fw_fwls      = 0x025D671C;   /* Original-Ziel von HFWI (FWLS???.BIN-Suche der Firmware) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B26000, LENGTH = 0x4000
}
SECTIONS {
  .text : { KEEP(*(.text.lvd_entry)) *(.text*) __lvd_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "lvdiag2: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "lvdiag2: .bss nicht leer")
ASSERT(lvd_entry == 0x02B26000, "lvdiag2: Sprungtabelle nicht am Blob-Anfang")
