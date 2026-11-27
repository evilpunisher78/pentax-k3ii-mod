/* mod_ini.ld — Blob MODC (Stufe 1.96, notes/stage_ini.md) @0x02AF2400, Hook HMENS2; danach weiter nach FD3SN3. */
ENTRY(mod_entry)
fw_get_otm   = 0x024C4768;   /* tk_get_otm-Stub (svc #6) */
fw_malloc    = 0x0270C56C;   /* Firmware-Malloc (Pool, TMO_POL), 0 = Fehler */
fw_irq_off   = 0x026D592C;   /* mrs r0,cpsr; orr #0x80; msr -> alter Zustand */
fw_irq_on    = 0x026D5940;   /* msr cpsr, r0 */
fw_sd_dly    = 0x0270BF34;   /* tk_dly_tsk(ms) */
fw_fs_ready  = 0x026F0CEC;
fw_fs_wrok   = 0x026F0D10;
fw_fs_open   = 0x026EFF48;   /* open(fs, pfad, modus, &h); 0 = O_CREAT|O_RDWR, 1 = nur lesen */
fw_fs_read   = 0x026F0098;   /* read(fs, h, buf, n) -> 1 wenn Treiberergebnis >= 0 (keine Byteanzahl) */
fw_fs_write  = 0x026F012C;
fw_fs_close  = 0x026F000C;
fw_hpf_entry = 0x02AE0000;   /* FD3SN3 (Stufe 1.86): b hpf_mline */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02AF2400, LENGTH = 0x1C00
}
SECTIONS {
  .text : { KEEP(*(.text.mod_entry)) *(.text*) __mod_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "mod: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "mod: .bss nicht leer")
ASSERT(mod_entry == 0x02AF2400, "mod: Sprungtabelle nicht am Blob-Anfang")
