#pragma once
#include <stdint.h>

// Clockwise turns of the content relative to the panel's native pixels.
typedef enum { TURN_0 = 0, TURN_90 = 90, TURN_180 = 180, TURN_270 = 270 } turn_t;

typedef struct {
    turn_t angle, pending;
    uint32_t since, last;
    int x, y, z;
} rotation_t; // Zero-initialize for native orientation.

// One QMI8658 sample in mg. A failed read cancels the pending turn only.
void rotation_sample(rotation_t *r, uint32_t now, int x, int y, int z);
void rotation_interrupted(rotation_t *r);

// Split the existing 24-row DMA allocation into two equal strips. Render
// in native coordinates, then pack the panel rectangle in wire byte order.
#define STRIP_H 12
typedef struct { int x, y, width, height; } panel_rect_t;
panel_rect_t rotation_pack(turn_t angle, int top, const uint16_t *src, uint16_t *dst);
