#include "question_policy.h"
#include "../src/wake.h"

enum { ARM_MS = 60000, LIVE_MS = 300000, RECORD_MS = 20000 };

static void set_state(question_policy_t *policy, edith_question_state_t next)
{
    if (policy->state != next) {
        policy->prompt_at = 0;
        policy->finish_requested = false;
        policy->send_requested = false;
        policy->ask_pending = false;
        policy->state = next;
        ++policy->generation;
    }
}

void question_policy_tick(question_policy_t *policy, uint64_t now)
{
    if (policy->wireless) {
        bool started = policy->state == EDITH_QUESTION_RECORDING ||
                       policy->state == EDITH_QUESTION_PREPARING ||
                       policy->state == EDITH_QUESTION_WAITING || policy->state == EDITH_QUESTION_SENDING;
        bool notice = policy->state == EDITH_QUESTION_SAVED || policy->state == EDITH_QUESTION_EXPIRED;
        if (notice ? now >= policy->armed_until :
            started ? now >= policy->upload_until :
            now >= policy->armed_until || now >= policy->control_until)
            question_policy_disarm(policy);
        return;
    }
    // Let the last live question finish and start its transfer. The wired
    // bench retains its original hard stop even during a recording.
    if (policy->live && now < policy->armed_until + RECORD_MS + 5000 &&
        (policy->state == EDITH_QUESTION_RECORDING || policy->state == EDITH_QUESTION_WAITING))
        return;
    if (policy->state != EDITH_QUESTION_IDLE && policy->state != EDITH_QUESTION_SENDING &&
        now >= policy->armed_until)
        question_policy_disarm(policy);
}

bool question_policy_arm(question_policy_t *policy, uint64_t now)
{
    question_policy_tick(policy, now);
    if (policy->state != EDITH_QUESTION_IDLE)
        return false;
    policy->armed_at = now;
    policy->armed_until = now + ARM_MS;
    policy->live = false;
    set_state(policy, EDITH_QUESTION_ARMED);
    return true;
}

bool question_policy_live(question_policy_t *policy, uint64_t now)
{
    if (!question_policy_arm(policy, now)) return false;
    policy->live = true;
    policy->armed_until = now + LIVE_MS;
    return true;
}

void question_policy_note_done(question_policy_t *policy, uint64_t now, edith_question_state_t state)
{
    policy->armed_until = policy->control_until = now + 2200;
    set_state(policy, state);
}

void question_policy_note(question_policy_t *policy, uint64_t now, bool full)
{
    if (policy->state != EDITH_QUESTION_IDLE) return;
    policy->wireless = policy->live = true; // isolate from USB, reuse the Opus encoder
    policy->note_only = true;
    policy->armed_at = now;
    policy->armed_until = policy->control_until = policy->upload_until = now + 30000;
    if (full) question_policy_note_done(policy, now, EDITH_QUESTION_ERROR);
    else set_state(policy, EDITH_QUESTION_SHOW_RECORDING);
}

bool question_policy_can_start(const question_policy_t *policy)
{
    return policy->state == EDITH_QUESTION_ARMED || policy->state == EDITH_QUESTION_CANCELLED ||
           policy->state == EDITH_QUESTION_WEAK || policy->state == EDITH_QUESTION_ERROR;
}

bool question_policy_ask(question_policy_t *policy)
{
    if (!policy->wireless || policy->note_only || !policy->ask_pending || policy->plus_raw ||
        policy->minus_raw || !policy->prompt_at || !question_policy_can_start(policy)) return false;
    set_state(policy, EDITH_QUESTION_SHOW_RECORDING);
    return true;
}

bool question_policy_note_tap(question_policy_t *policy)
{
    if (!policy->note_only || !policy->wireless || !question_policy_can_start(policy)) return false;
    set_state(policy, EDITH_QUESTION_SHOW_RECORDING);
    return true;
}

// The caller checks the session and assignment. Repeated offers can renew
// connectivity but never extend a window or interrupt a capture.
bool question_policy_open(question_policy_t *policy, uint64_t now, uint64_t deadline, uint64_t finish)
{
    question_policy_tick(policy, now);
    if (deadline <= now || deadline - now > 3600000 || finish <= deadline ||
        finish - deadline > 120000) return false;
    if (policy->state == EDITH_QUESTION_IDLE) {
        question_policy_arm(policy, now);
        policy->wireless = policy->live = true;
        policy->armed_until = deadline;
        policy->upload_until = finish;
    } else if (!policy->wireless || policy->state == EDITH_QUESTION_SAVED ||
               policy->state == EDITH_QUESTION_EXPIRED) {
        return false;
    }
    policy->control_until = now + 15000;
    return true;
}

// A recovered clip can only wait for upload. There is no open microphone
// window, even when recovery happens during the original submission window.
bool question_policy_resume(question_policy_t *policy, uint64_t now, uint64_t finish)
{
    if (policy->state != EDITH_QUESTION_IDLE || finish <= now || finish - now > 3720000)
        return false;
    policy->wireless = policy->live = true;
    policy->armed_at = policy->armed_until = now;
    policy->upload_until = finish;
    set_state(policy, EDITH_QUESTION_WAITING);
    return true;
}

void question_policy_notice(question_policy_t *policy, uint64_t now, bool saved)
{
    if (policy->state != EDITH_QUESTION_IDLE) return;
    policy->wireless = policy->live = true;
    policy->armed_until = now + 3000;
    set_state(policy, saved ? EDITH_QUESTION_SAVED : EDITH_QUESTION_EXPIRED);
}

void question_policy_disarm(question_policy_t *policy)
{
    // The uploader owns the WAV until its completion callback. A sent question
    // cannot be recalled by the wearer or a serial disarm.
    if (policy->state == EDITH_QUESTION_SENDING && !policy->wireless) return;
    policy->wireless = false;
    policy->note_only = false;
    policy->control_until = policy->upload_until = 0;
    policy->armed_at = policy->armed_until = 0;
    policy->live = false;
    policy->recording_at = policy->recording_until = 0;
    set_state(policy, EDITH_QUESTION_IDLE);
}

void question_policy_buttons(question_policy_t *policy, uint64_t now, bool plus, bool minus)
{
    question_policy_tick(policy, now);
    if (plus != policy->plus_raw) {
        if (plus) {
            // Even a press too brief to debounce can be half of a private
            // gesture. Withdraw room consent on contact, before filtering.
            policy->ask_pending = false;
            policy->ask_blocked = policy->plus_changed &&
                now - policy->plus_changed <= BUTTON_DEBOUNCE_MS + NOTE_SECOND_TAP_MS;
        }
        policy->plus_changed = now;
        policy->plus_raw = plus;
    }
    if (minus != policy->minus_raw) {
        policy->minus_changed = now;
        policy->minus_raw = minus;
    }
    bool new_plus = false, new_minus = false;
    if (plus != policy->plus_down && now - policy->plus_changed >= BUTTON_DEBOUNCE_MS) {
        policy->plus_down = plus;
        new_plus = plus && policy->plus_changed > policy->armed_at;
    }
    if (minus != policy->minus_down && now - policy->minus_changed >= BUTTON_DEBOUNCE_MS) {
        policy->minus_down = minus;
        new_minus = minus;
    }
    if (new_plus || minus) policy->ask_pending = false;
    if (new_minus && (policy->state == EDITH_QUESTION_SHOW_RECORDING ||
                      policy->state == EDITH_QUESTION_RECORDING ||
                      policy->state == EDITH_QUESTION_PREPARING ||
                      policy->state == EDITH_QUESTION_WAITING)) {
        set_state(policy, EDITH_QUESTION_CANCELLED);
    } else if (new_plus && !minus && policy->live && !policy->wireless && policy->state == EDITH_QUESTION_WAITING) {
        policy->send_requested = true;
    } else if (new_plus && !minus && policy->state == EDITH_QUESTION_RECORDING &&
               policy->plus_changed > policy->recording_at) {
        policy->finish_requested = true;
    } else if (new_plus && !minus && !policy->note_only && question_policy_can_start(policy)) {
        // The USB bench keeps its single-press behaviour. On the wearable a
        // question waits until this cannot be the first half of a private note.
        if (!policy->wireless) set_state(policy, EDITH_QUESTION_SHOW_RECORDING);
        else policy->ask_pending = !policy->ask_blocked && policy->prompt_at &&
                                   policy->plus_changed > policy->prompt_at;
    }
}

void question_policy_visible(question_policy_t *policy, uint64_t now, uint32_t generation)
{
    question_policy_tick(policy, now);
    if (policy->state == EDITH_QUESTION_SHOW_RECORDING && policy->generation == generation) {
        policy->recording_at = now;
        policy->recording_until = now + RECORD_MS;
        set_state(policy, EDITH_QUESTION_RECORDING);
    }
}

void question_policy_finish(question_policy_t *policy, uint64_t now,
                            uint32_t generation, edith_question_state_t state)
{
    question_policy_tick(policy, now);
    if ((policy->state == EDITH_QUESTION_RECORDING || policy->state == EDITH_QUESTION_PREPARING) &&
        policy->generation == generation) {
        set_state(policy, state);
        policy->send_requested = policy->live && !policy->wireless && state == EDITH_QUESTION_WAITING;
    }
}

void question_policy_saved(question_policy_t *policy)
{
    if (policy->state == EDITH_QUESTION_WAITING)
        set_state(policy, EDITH_QUESTION_SAVED);
}

bool question_policy_send(question_policy_t *policy)
{
    if (policy->state != EDITH_QUESTION_WAITING) return false;
    set_state(policy, EDITH_QUESTION_SENDING);
    return true;
}

void question_policy_complete(question_policy_t *policy, uint64_t now, bool delivered)
{
    if (policy->state != EDITH_QUESTION_SENDING) return;
    set_state(policy, delivered ? EDITH_QUESTION_SAVED : EDITH_QUESTION_WAITING);
    if (delivered && policy->live)
        policy->armed_until = now + 3000;
    question_policy_tick(policy, now);
}

void question_policy_unheard(question_policy_t *policy, uint64_t now)
{
    if (!policy->wireless || policy->state != EDITH_QUESTION_SENDING) return;
    set_state(policy, EDITH_QUESTION_WEAK);
    question_policy_tick(policy, now);
}

edith_question_view_t question_policy_view(question_policy_t *policy, uint64_t now)
{
    question_policy_tick(policy, now);
    uint64_t end = policy->armed_until;
    if (policy->state == EDITH_QUESTION_SHOW_RECORDING && (policy->live || now + RECORD_MS < end))
        end = now + RECORD_MS;
    if (policy->state == EDITH_QUESTION_RECORDING && (policy->live || policy->recording_until < end))
        end = policy->recording_until;
    return (edith_question_view_t){
        .state = policy->send_requested ? EDITH_QUESTION_SENDING : policy->state,
        .generation = policy->generation,
        .live = policy->live,
        .wireless = policy->wireless,
        .seconds_left = end > now ? (unsigned)((end - now + 999) / 1000) : 0,
    };
}
