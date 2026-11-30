/* mod_slap.ld — Blob SLAP (Stufe 2.71 "slow_aperture", notes/stage_slow_aperture.md) @0x02B52000, Patch HSLAP 0x02638598. */
ENTRY(slap_entry)
fw_cam       = 0x026F1708;   /* Kamera-Singleton */
fw_set_cur   = 0x026F1A50;   /* Setting(cam, id); 0x2AD global */
mod_cfg_int  = 0x02AF2408;   /* MODC2-Sprungtabelle +8 (Stufe 2.00) */
fw_dly       = 0x0270BF34;   /* FUN_0270bf34(ms): tk_dly_tsk-Huelle */
fw_ret       = 0x0263859C;   /* hinter HSLAP in FUN_02637d80 */
mod_cfg_str  = 0x02AF240C;   /* MODC2-Sprungtabelle +0xC (SLAP_PROF: LENSn) */
fw_ftab      = 0x02A54DB8;   /* u16 F*10-Tabellen (SLAP_PROF, wie MLAV) */
fw_focal_mm  = 0x02A56196;   /* u16[38] SR-Brennweiten (SLAP_PROF) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B52000, LENGTH = 0x1000
}
SECTIONS {
  .text : { KEEP(*(.text.slap_entry)) *(.text*) __slap_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "slap: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "slap: .bss nicht leer")
ASSERT(slap_entry == 0x02B52000, "slap: Einsprung nicht am Blob-Anfang")
