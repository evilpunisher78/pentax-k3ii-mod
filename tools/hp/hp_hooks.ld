/* hp_hooks.ld — Blob HPDC (Stufe 1.76, notes/stage_hpdiag.md): Halbdruck-Diagnose-Hooks im LV-Screen, Cave 0x02AA2000. */
ENTRY(hpd_entry)
fw_get_otm  = 0x024C4768;   /* tk_get_otm-Stub (svc #6) */
fw_malloc   = 0x0270C56C;   /* Firmware-Malloc (tk_get_mpl, TMO_POL), 0 = Fehler */
fw_is_af    = 0x026F6F1C;   /* 0 = MF (Setting-Getter, cam = [this+0xb4]) */
fw_f3ba8    = 0x026F3BA8;   /* Gate G6 (Taste-0x1e-Zustand) */
fw_ison     = 0x026FF660;   /* isOn(logische Taste, 0): 0 = S1, 1 = S2 */
fw_caved    = 0x02AA1840;   /* CAVED (Stufe 14, bleibt bytegleich): fuehrt den Originalbefehl von 0x02323480 aus */
fw_da5e4    = 0x026DA5E4;   /* ldr r0,[r0,#0xb4]; bx lr (Original-Ziel von 0x02318588) */
fw_df03c    = 0x026DF03C;   /* ZOOM senden (Original-Ziel von 0x02316E44) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02AA2000, LENGTH = 0x2000
}
SECTIONS {
  .text : { KEEP(*(.text.hpd_entry)) *(.text*) __hpd_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "hpd: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "hpd: .bss nicht leer")
ASSERT(hpd_entry == 0x02AA2000, "hpd: Sprungtabelle nicht am Blob-Anfang")
