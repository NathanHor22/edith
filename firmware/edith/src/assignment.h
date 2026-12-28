#pragma once
#include "name_card.h"

void assignment_init(void);
bool assignment_has_records(void);
void assignment_health(const char *challenge, uint32_t now);
void assignment_tick(name_card_t *card);
bool assignment_allows(const char *line);
void assignment_command(const char *line, name_card_t *card, bool (*redraw)(void));
