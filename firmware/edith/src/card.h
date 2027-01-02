#pragma once
#include <stdint.h>
#include "name_card.h"
#include "charge.h"
#include "agenda.h"
#include "stage_policy.h"
#include "podium.h"
// A negative percentage is an unavailable sample. Supply once per frame.
int card_charge(int millivolts);
// Only the idle, unassigned desk view may replace the entire frame.
typedef enum { BATTERY_CORNER, BATTERY_HOME, BATTERY_DESK } battery_view_t;
void card_battery(uint16_t *buf, int y0, int rows, int percent,
                  charge_indicator_t indicator, battery_view_t screen);
void card_timer(uint16_t *buf, int y0, int rows, podium_mode_t role, int seconds, bool qa);
void card_stage(uint16_t *buf, int y0, int rows, stage_mode_t mode, unsigned value, bool live_only, bool board_only);
#include "shortlist.h"
#include "../radio/meet_flow.h"
#include "../question/question_policy.h"

// The EDITH demo identity card, 240x240 RGB565. Portable C, host tested.
#define CARD_W 240
#define CARD_H 240

// Renders rows y0 .. y0 + rows - 1 into buf (CARD_W * rows pixels, native-endian RGB565).
void card_render(uint16_t *buf, int y0, int rows);
void card_agenda(uint16_t *buf, int y0, int rows, const session_t *item, bool started);
void card_meeting(uint16_t *buf, int y0, int rows, meet_view_t meeting);
void card_introduction(uint16_t *buf, int y0, int rows, const intro_t *intro);

// Compact badge. The current Q&A state always takes priority over discovery.
typedef enum { CARD_IDLE, CARD_DISCOVERY, CARD_VERIFIED } card_discovery_t;
void card_compact(uint16_t *buf, int y0, int rows, edith_question_view_t view, card_discovery_t discovery,
                  const name_card_t *card);
