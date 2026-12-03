/* mod_eyesw.ld — Augenerkennung + Ebene-1-Rahmen (mod_eyesw.c) @0x02B56000, Slot 0x2000. */
ENTRY(lyf_entry)
fw_c5bits    = 0x02AF1800;   /* C5G 'bits': r0 = Byte Setting 0x151 Bank 0 (0 ohne Kamera-Singleton/Store), nur r0/Flags */
fw_lv_per    = 0x0231857C;   /* LV-Screen vt+0xB8 Periodik (Original) */
fw_lv_deact  = 0x0231834C;   /* LV-Screen vt+0xB0 Verlassen (Original) */
fw_fd3_pre   = 0x02AAEFA4;   /* FD3CL fd3_pre (Ziel der FD3CL-Tabelle +0, mit -DEYS_FD_DIRECT) */
fw_gheos     = 0x02AF19C4;   /* C5G-Schalter-Stub GHEOS (bisheriges Ziel von 0x02311154) */
fw_heos_ret  = 0x02311158;   /* FUN_02310648 hinter dem verdraengten 'ldr r0,[sp,#0xc30]' */
fw_cave4e    = 0x02AAC000;   /* CAVE4E Augen-Producer (bisheriges Ziel von HEYED 0x02663DF0) */
fw_eye_ret   = 0x02664088;   /* Original-Ziel des 'b' bei 0x02663DF0 (1.12) */
fw_mtx_lock  = 0x0230823C;   /* tk_loc_mtx(id, tmo) */
fw_mtx_unlock = 0x02308264;  /* tk_unl_mtx(id) */
fw_l1_onoff  = 0x0254ADF0;   /* FUN_0254adf0(lcd, on, addr, w, h, stride) */
fw_l_cfg     = 0x025497B8;   /* FUN_025497b8(lcd, mode, layer, desc) */
fw_l_en      = 0x02549330;   /* FUN_02549330(lcd, on, mask) */
fw_lcd_run   = 0x0254931C;   /* FUN_0254931c(lcd) */
fw_ch_run    = 0x02545A38;   /* FUN_02545a38(dev) */
fw_ch_sync   = 0x02548E7C;   /* FUN_02548e7c(lcd, 0) */
fw_l_addr    = 0x02549734;   /* FUN_02549734(lcd, layer, addr, 0, 0) */
fw_lcd_ok    = 0x02548DDC;   /* FUN_02548ddc(lcd) */
fw_dc_clean  = 0x0272C734;   /* L1-D clean+inv [addr, addr+len) */
fw_stat2f    = 0x026F7DE8;   /* FUN_026f7de8(ctx): Statusfeld 0x2F */
fw_m_c68     = 0x02661C68;
fw_m_adc     = 0x02661ADC;
fw_m_b00     = 0x02661B00;
fw_m_b24     = 0x02661B24;
fw_m_b64     = 0x02661B64;
fw_m_c8c     = 0x02661C8C;
fw_m_cdc     = 0x02661CDC;
MEMORY {
  CODE  (rx) : ORIGIN = 0x02B56000, LENGTH = 0x2000
}
SECTIONS {
  .text : { KEEP(*(.text.lyf_entry)) *(.text*) __lyf_code_end = .; *(.rodata*) } > CODE
  .data : { *(.data*) } > CODE
  .bss  : { *(.bss*) *(COMMON) } > CODE
  /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.ARM.attributes) *(.comment) }
}
ASSERT(SIZEOF(.data) == 0, "lyf: .data nicht leer")
ASSERT(SIZEOF(.bss) == 0, "lyf: .bss nicht leer")
ASSERT(lyf_entry == 0x02B56000, "lyf: Sprungtabelle nicht am Blob-Anfang")
/* Stufe 2.89 (-DEYS_GOLDEN, LYESG): Blob GOLD (mod_golden.c); ohne -DEYS_GOLDEN unbenutzt */
fw_gold_key    = 0x02B5A000;
fw_gold_render = 0x02B5A004;
/* Stufe 3.00.1 (-DEYS_AFMODE, LYESH): LV-AF-Feldmodus wie die GUI; ohne -DEYS_AFMODE unbenutzt */
fw_afmode      = 0x026F6DA4;
