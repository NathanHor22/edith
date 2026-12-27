ENTRY(b01)
SECTIONS {
 .text 0x40380000 : ALIGN(4) { *(.literal*) *(.text*) . = ALIGN(4); }
 .data 0x3fc98000 : ALIGN(4) { *(.srodata*) *(.rodata*) *(.data*) *(.bss*) *(.sbss*) *(COMMON) . = ALIGN(4); }
 /DISCARD/ : { *(.xt*) *(.comment*) *(.note*) *(.eh_frame*) }
}
