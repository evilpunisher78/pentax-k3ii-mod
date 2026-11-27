/* mod_lens.ld — Blob MLENS (Entwurf Objektivprofile, notes/stage_lens.md) @0x02AF5800. Nur Emulator bis zur Freigabe. */
ENTRY(mlens_entry)
fw_focal_mm  = 0x02A56196;   /* u16[38] SR-Brennweiten in mm */
mod_cfg_str  = 0x02AF240C;   /* MODC-Sprungtabelle +0xC (Stufe 1.96 / A) */
fw_exif_cont = 0x027E945C;   /* Exif-Verteiler FUN_027e9458 nach dem ersten Befehl */
fw_mn_focal  = 0x025C6464;   /* MakerNote 0x1d */
fw_push_back = 0x026AD7B0;
fw_tag_alloc = 0x026C657C;
fw_tag_ascii = 0x027626D4;
fw_tag_delete = 0x027626F4;
fw_tag_word  = 0x026C612C;
fw_tag_half  = 0x026C6114;
fw_tag_copy  = 0x026C6140;
fw_ctr_info  = 0x0281D26C;
fw_info_src  = 0x0281D84C;
fw_ctr_shot  = 0x0282D8A8;
fw_snap_get  = 0x026EF450;
MEMORY {
  CODE  (rx) : ORIGIN = 0x02AF5800, LENGTH = 0x1000
}
SECTIONS {
  .text : { KEEP(*(.text.mlens_entry)) *(.text*) __mlens_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "mlens: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "mlens: .bss nicht leer")
ASSERT(mlens_entry == 0x02AF5800, "mlens: Sprungtabelle nicht am Blob-Anfang")
