/* hp_file.ld — Blob FD3SN (Stufe 1.76, notes/stage_hpdiag.md): nummerierte Diagnose-Dateien + Menuezeile, Slot von
 * FD3S/FD3SC (0x02AE0000, Hook HMENS unveraendert). tools/fd3/fd3_sdlog.c wird unveraendert eingebunden; behalten
 * wird nur, was von hpf_entry erreichbar ist. */
ENTRY(hpf_entry)
fw_get_otm  = 0x024C4768;   /* tk_get_otm-Stub (svc #6) */
fw_set_text = 0x0270B4BC;   /* Widget-Text setzen */
fw_cam_mgr  = 0x024FBFE0;   /* Kamera-Manager-Singleton FUN_024fbfe0 (nur -DHP_SHOTCNT, Stufe 1.86) */
fw_sd_dly   = 0x0270BF34;   /* tk_dly_tsk(ms) -> 1 = ok */
fw_fs_ready = 0x026F0CEC;
fw_fs_wrok  = 0x026F0D10;
fw_fs_open  = 0x026EFF48;   /* fs vt+0x14 open(fs, pfad, modus, &h); Modus 0 = O_CREAT|O_RDWR, 1 = nur lesen */
fw_fs_write = 0x026F012C;
fw_fs_close = 0x026F000C;
MEMORY {
  CODE  (rx) : ORIGIN = 0x02AE0000, LENGTH = 0x4000
}
SECTIONS {
  .text : { KEEP(*(.text.hpf_entry)) *(.text*) __hpf_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.text.fd3_entry) *(.text.fd3s_entry) *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "hpf: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "hpf: .bss nicht leer")
ASSERT(hpf_entry == 0x02AE0000, "hpf: Sprungtabelle nicht am Blob-Anfang")
