#pragma once
#include <stdint.h>

// The EDITH demo identity card, 240x240 RGB565. Portable C, host tested.
#define CARD_W 240
#define CARD_H 240

// Renders rows y0 .. y0 + rows - 1 into buf (CARD_W * rows pixels, native-endian RGB565).
void card_render(uint16_t *buf, int y0, int rows);
