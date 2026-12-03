/* mod_golden.ld - Goldene/Blaue Stunde (mod_golden.c + golden_core.c) @0x02B5A000, Slot 0x3000 (Stufe 2.89). */
ENTRY(gold_entry)
fw_c5bits    = 0x02AF1800;   /* C5G 'bits': r0 = Byte Setting 0x151 Bank 0, nur r0/Flags */
fw_cam       = 0x026F1708;   /* FUN_026f1708 Kamera-Singleton */
fw_gps_on    = 0x026F2248;   /* FUN_026f2248(cam): Setting 0x2A3 (movw r1,#0x2a3; b FUN_026f1a50) */
fw_gps_ctor  = 0x026E9AD8;   /* FUN_026e9ad8(buf): Modell-Ctor, 0xA4 B */
fw_gps_copy  = 0x026EA244;   /* FUN_026ea244(svc, buf): Kopie des aktuellen Modells (0xA0 B) */
fw_gps_item  = 0x026EA43C;   /* FUN_026ea43c(buf, item): Feld nach Tabelle 0x029DF2A8 */
fw_gps_dtor  = 0x026EA428;   /* FUN_026ea428(buf): Dtor (wie FUN_026fc5cc) */
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B5A000, LENGTH = 0x3000
}
SECTIONS {
  .text : { KEEP(*(.text.gold_entry)) *(.text*) __gold_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "gold: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "gold: .bss nicht leer")
ASSERT(gold_entry == 0x02B5A000, "gold: Sprungtabelle nicht am Blob-Anfang")
