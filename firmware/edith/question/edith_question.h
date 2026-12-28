#ifndef EDITH_QUESTION_H
#define EDITH_QUESTION_H

#include <stdio.h>
#include "driver/i2c_master.h"
#include "esp_err.h"
#include "question_policy.h"

/* Call once with the existing live I2C bus. Keep USB output live for the worker. */
esp_err_t edith_question_init(i2c_master_bus_handle_t bus, FILE *usb_out);
/* Feed the current raw physical levels every UI iteration, before USB commands. */
void edith_question_buttons(bool plus_down, bool minus_down);
// Physical gesture on the active identity card only. Never a remote command.
bool edith_note_begin(uint32_t generation);
void edith_question_single_tap(uint32_t generation);
/* Complete ASCII line, excluding newline. Returns false for non-Q commands. */
bool edith_question_usb_line(const char *line);
bool edith_question_checking(void);
bool edith_question_clear_idle(void);
// Signed desk return only. Reissuing the same name must preserve a pending clip.
bool edith_question_return(void);
void edith_question_suspend_recovery(void);
edith_question_view_t edith_question_view(void);
/* Only after drawing the recording indicator and position prompt to the live LCD. */
void edith_question_visible(uint32_t generation);
void edith_question_prompt(uint32_t generation, bool visible);
// Authenticated staff transport. There is deliberately no recording command.
size_t edith_question_reply_capacity(const char *command);
size_t edith_question_remote(const char *command, uint64_t challenge_ms, uint64_t expires_ms,
                             uint8_t *reply, size_t capacity);

#endif
