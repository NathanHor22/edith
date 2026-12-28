#pragma once
#include "name_card.h"

void assignment_init(void);
bool assignment_has_records(void);
void assignment_health(const char *challenge, uint32_t now);
#ifdef EDITH_ENROLLED
const char *assignment_voice(void);
bool assignment_report(const char *challenge, uint32_t now, char output[256]);
#endif
void assignment_tick(name_card_t *card);
bool assignment_allows(const char *line);
void assignment_command(const char *line, name_card_t *card, bool (*redraw)(void));
