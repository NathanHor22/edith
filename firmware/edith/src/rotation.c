#include "rotation.h"
#include "card.h"
#include "wake.h"
#include <stdlib.h>

#if CARD_W != CARD_H || CARD_H % STRIP_H
#error "Rotation expects a square panel and whole strips"
#endif

enum { TURN_HOLD_MS = 200, MAX_GAP_MS = 100, MIN_EDGE_MG = 300 };

static turn_t upper_edge(turn_t current, int x, int y, int z) {
    // The on-badge flip check showed a half-turn between the original
    // fixture and the actual panel. Native top is +Y and right is -X.
    // Z is unchanged so face-up detection and lift-to-wake stay independent.
    int64_t g2 = (int64_t)x * x + (int64_t)y * y + (int64_t)z * z;
    if (g2 < 800 * 800 || g2 > 1200 * 1200 || z * WAKE_UP_Z < -350) return current;
    // Near flat there is no reliable top. Leave a dead band on both sides
    // of the diagonals so rocking around 45 degrees cannot alternate edges.
    int ax = abs(x), ay = abs(y);
    if (ay >= MIN_EDGE_MG && 2 * ay >= 3 * ax) return y > 0 ? TURN_0 : TURN_180;
    if (ax >= MIN_EDGE_MG && 2 * ax >= 3 * ay) return x < 0 ? TURN_90 : TURN_270;
    return current;
}

void rotation_interrupted(rotation_t *r) {
    r->pending = r->angle;
}

void rotation_sample(rotation_t *r, uint32_t now, int x, int y, int z) {
    turn_t next = upper_edge(r->angle, x, y, z);
    // Compare with the start of the hold, not just the previous sample.
    // A slow sweep can move very little between adjacent samples.
    if (next != r->pending || now - r->last > MAX_GAP_MS ||
        abs(x - r->x) > WAKE_STEADY_MG || abs(y - r->y) > WAKE_STEADY_MG ||
        abs(z - r->z) > WAKE_STEADY_MG) {
        r->pending = next;
        r->since = now;
        r->x = x;
        r->y = y;
        r->z = z;
    }
    r->last = now;
    if (now - r->since >= TURN_HOLD_MS) r->angle = r->pending;
}

panel_rect_t rotation_pack(turn_t angle, int top, const uint16_t *src, uint16_t *dst) {
    // Write only the visible 240x240 window. No ST7789 address-mode changes
    // or assumptions about the unused controller rows are needed.
    int end = CARD_H - top - STRIP_H;
    int sideways = angle == TURN_90 || angle == TURN_270;
    panel_rect_t area = {0, 0, CARD_W, STRIP_H};
    if (sideways) {
        area.x = angle == TURN_90 ? end : top;
        area.width = STRIP_H;
        area.height = CARD_W;
    } else {
        area.y = angle == TURN_180 ? end : top;
    }
    for (int row = 0; row < STRIP_H; ++row) {
        int start = row * CARD_W, step = 1;
        if (angle == TURN_90) {
            start = STRIP_H - 1 - row;
            step = STRIP_H;
        } else if (angle == TURN_180) {
            start = CARD_W * STRIP_H - 1 - start;
            step = -1;
        } else if (angle == TURN_270) {
            start = (CARD_W - 1) * STRIP_H + row;
            step = -STRIP_H;
        }
        for (int x = 0; x < CARD_W; ++x) {
            uint16_t p = *src++;
            dst[start + x * step] = (uint16_t)(p << 8 | p >> 8);
        }
    }
    return area;
}
