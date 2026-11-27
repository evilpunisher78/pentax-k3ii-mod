/* fd3s.ld — Blob FD3S (Stufe 1.62, notes/stage_fd3.md 18): Datei-Diagnose + Menuezeile, eigene Cave 0x02AE0000.
 * fd3_glue.c wird mit den FD3CF-Schaltern eingebunden; behalten wird nur, was von fd3s_entry erreichbar ist. */
ENTRY(fd3s_entry)
fw_get_otm  = 0x024C4768;   /* tk_get_otm-Stub (svc #6) */
fw_set_text = 0x0270B4BC;   /* Widget-Text setzen (liest den Text nur waehrend des Aufrufs) */
fw_sd_dly   = 0x0270BF34;   /* tk_dly_tsk(ms) -> 1 = ok */
fw_fs_ready = 0x026F0CEC;   /* Dateisystem: Laufwerk bereit (Treiber vt+0x24) */
fw_fs_wrok  = 0x026F0D10;   /* Dateisystem: nicht schreibgeschuetzt (Treiber vt+0x28 == 0) */
fw_fs_open  = 0x026EFF48;   /* fs vt+0x14 open(fs, pfad, modus, &h) */
fw_fs_write = 0x026F012C;   /* fs vt+0x20 write(fs, h, buf, n) */
fw_fs_close = 0x026F000C;   /* fs vt+0x18 close(fs, h) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02AE0000, LENGTH = 0x4000
}
SECTIONS {
  .text : { KEEP(*(.text.fd3s_entry)) *(.text*) __fd3s_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.text.fd3_entry) *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "fd3s: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "fd3s: .bss nicht leer")
ASSERT(fd3s_entry == 0x02AE0000, "fd3s: Sprungtabelle nicht am Blob-Anfang")
