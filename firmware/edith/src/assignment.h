#pragma once
#include "name_card.h"
#include "shortlist.h"

void assignment_init(void);
void assignment_hint(const char *hint);
bool assignment_suggest(const name_card_t *card, uint32_t now, bool available);
bool assignment_has_records(void);
bool assignment_empty(const name_card_t *card);
void assignment_health(const char *challenge, uint32_t now);
const char *assignment_voice(void);
const char *assignment_partner(void);
const char *assignment_encounter(void);
#ifdef EDITH_ENROLLED
bool assignment_report(const char *challenge, uint32_t now, char output[256]);
#endif
void assignment_tick(name_card_t *card);
const intro_t *assignment_introduction(const name_card_t *card, uint32_t now, bool next, bool close);
bool assignment_allows(const char *line);
void assignment_command(const char *line, name_card_t *card, bool (*redraw)(void));
