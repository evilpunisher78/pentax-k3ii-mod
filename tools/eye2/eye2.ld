/* eye2.ld — C-Blob EYE2C an fester Adresse (Builder tools/cave/build_stage_eye2.py). Einsprung = Blob-Anfang. */
ENTRY(eye2_step)
/* Firmware-Routinen (ARM, Allowlist im Builder) */
fw_get_otm  = 0x024C4768;   /* tk_get_otm-Stub (svc #6) */
fw_dc_inval = 0x0272C734;   /* L1 DCCIMVAC (clean+invalidate)-Schleife, erhaelt alle Register */
MEMORY { CAVE (rx) : ORIGIN = 0x02AA9000, LENGTH = 0x3000 }
SECTIONS {
  .text : { KEEP(*(.text.eye2_step)) *(.text*) __eye2_code_end = .; *(.rodata*) } > CAVE
  .data : { *(.data*) } > CAVE
  .bss  : { *(.bss*) *(COMMON) } > CAVE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "eye2: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "eye2: .bss nicht leer")
ASSERT(eye2_step == 0x02AA9000, "eye2: Einsprung nicht am Blob-Anfang")
