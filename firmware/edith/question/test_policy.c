#include <assert.h>
#include <stdio.h>
#include "question_policy.h"

static void press(question_policy_t *policy, uint64_t time)
{
    question_policy_buttons(policy, time, true, false);
    question_policy_buttons(policy, time + 30, true, false);
}

int main(void)
{
    question_policy_t recovered = {0};
    assert(!question_policy_resume(&recovered, 500, 500));
    assert(!question_policy_resume(&recovered, 500, 3720501));
    assert(question_policy_resume(&recovered, 500, 5200));
    assert(!question_policy_resume(&recovered, 600, 6000));
    assert(recovered.wireless && recovered.live && recovered.state == EDITH_QUESTION_WAITING);
    press(&recovered, 710);
    assert(recovered.state == EDITH_QUESTION_WAITING && !recovered.recording_at);
    assert(question_policy_open(&recovered, 800, 20000, 41000));
    assert(recovered.upload_until == 5200 && recovered.state == EDITH_QUESTION_WAITING);
    assert(question_policy_send(&recovered));
    question_policy_tick(&recovered, 5200);
    assert(recovered.state == EDITH_QUESTION_IDLE);
    assert(question_policy_resume(&recovered, 7000, 9000));
    question_policy_buttons(&recovered, 7010, false, true);
    question_policy_buttons(&recovered, 7050, false, true);
    assert(recovered.state == EDITH_QUESTION_CANCELLED);
    question_policy_tick(&recovered, 7051);
    assert(recovered.state == EDITH_QUESTION_IDLE);
    question_policy_notice(&recovered, 8000, false);
    assert(!question_policy_open(&recovered, 8100, 14000, 35000));
    press(&recovered, 8200);
    assert(recovered.state == EDITH_QUESTION_EXPIRED);
    question_policy_tick(&recovered, 11000);
    question_policy_notice(&recovered, 11100, true);
    assert(recovered.state == EDITH_QUESTION_SAVED);
    question_policy_tick(&recovered, 14100);
    assert(recovered.state == EDITH_QUESTION_IDLE);

    question_policy_t wifi = {0};
    assert(question_policy_open(&wifi, 100, 60100, 105100));
    press(&wifi, 200);  // No rendered prompt, including a wake from sleep.
    assert(wifi.state == EDITH_QUESTION_ARMED);
    wifi.prompt_at = 240;
    press(&wifi, 250);  // Still held.
    assert(wifi.state == EDITH_QUESTION_ARMED);
    question_policy_buttons(&wifi, 300, false, false);
    question_policy_buttons(&wifi, 331, false, false);
    assert(question_policy_open(&wifi, 10000, 70000, 115000));
    assert(wifi.armed_until == 60100 && wifi.upload_until == 105100);
    question_policy_tick(&wifi, 25000);
    assert(wifi.state == EDITH_QUESTION_IDLE);
    assert(!question_policy_open(&wifi, 25000, 24999, 60000));
    assert(question_policy_open(&wifi, 25000, 30000, 75000));
    wifi.prompt_at = 25001;
    press(&wifi, 29000);
    assert(wifi.state == EDITH_QUESTION_ARMED && !question_policy_ask(&wifi));
    question_policy_buttons(&wifi, 29035, false, false);
    assert(question_policy_ask(&wifi));
    assert(wifi.state == EDITH_QUESTION_SHOW_RECORDING);
    question_policy_visible(&wifi, 29050, wifi.generation);
    assert(wifi.recording_until == 49050);
    question_policy_finish(&wifi, 49050, wifi.generation, EDITH_QUESTION_PREPARING);
    assert(wifi.state == EDITH_QUESTION_PREPARING && !question_policy_send(&wifi));
    uint32_t preparing = wifi.generation;
    question_policy_t cancelled = wifi;
    question_policy_buttons(&cancelled, 49060, false, true);
    question_policy_buttons(&cancelled, 49100, false, true);
    assert(cancelled.state == EDITH_QUESTION_CANCELLED);
    question_policy_finish(&cancelled, 49200, preparing, EDITH_QUESTION_WAITING);
    // The room closed during capture. Cancellation cannot reopen it.
    assert(cancelled.state == EDITH_QUESTION_IDLE && !question_policy_send(&cancelled));
    question_policy_t expired = wifi;
    question_policy_finish(&expired, 75000, preparing, EDITH_QUESTION_WAITING);
    assert(expired.state == EDITH_QUESTION_IDLE && !question_policy_send(&expired));
    question_policy_finish(&wifi, 51000, preparing, EDITH_QUESTION_WAITING);
    assert(wifi.wireless && !wifi.send_requested && question_policy_send(&wifi));
    question_policy_tick(&wifi, 74999);
    assert(wifi.state == EDITH_QUESTION_SENDING);
    question_policy_tick(&wifi, 75000);
    assert(wifi.state == EDITH_QUESTION_IDLE && !wifi.wireless);
    assert(question_policy_live(&wifi, 76000));

    question_policy_t live = {0};
    assert(question_policy_live(&live, 10));
    assert(!question_policy_live(&live, 20));
    assert(question_policy_view(&live, 50).live && !live.send_requested);
    press(&live, 100);
    question_policy_visible(&live, 150, live.generation);
    question_policy_finish(&live, 200, live.generation, EDITH_QUESTION_WEAK);
    assert(!live.send_requested);
    question_policy_buttons(&live, 220, false, false);
    question_policy_buttons(&live, 260, false, false);
    press(&live, 300);
    question_policy_visible(&live, 350, live.generation);
    question_policy_finish(&live, 1000, live.generation, EDITH_QUESTION_WAITING);
    assert(live.send_requested && question_policy_send(&live));
    question_policy_complete(&live, 1500, false);
    assert(!live.send_requested && live.state == EDITH_QUESTION_WAITING);
    question_policy_buttons(&live, 1510, false, false);
    question_policy_buttons(&live, 1550, false, false);
    press(&live, 1600);
    assert(live.send_requested && question_policy_send(&live));
    question_policy_complete(&live, 2000, true);
    assert(live.state == EDITH_QUESTION_SAVED && !live.send_requested);
    question_policy_tick(&live, 5000);
    assert(live.state == EDITH_QUESTION_IDLE && !live.live);
    question_policy_buttons(&live, 5010, false, false);
    question_policy_buttons(&live, 5050, false, false);
    assert(question_policy_live(&live, 5100));
    press(&live, 305000);
    question_policy_visible(&live, 305050, live.generation);
    assert(question_policy_view(&live, 305100).seconds_left == 20);
    question_policy_finish(&live, 325050, live.generation, EDITH_QUESTION_WAITING);
    assert(live.send_requested && question_policy_send(&live));
    question_policy_complete(&live, 326000, true);
    assert(live.state == EDITH_QUESTION_SAVED);
    question_policy_disarm(&live);
    assert(question_policy_arm(&live, 340000) && !live.live);

    question_policy_t policy = {0};

    question_policy_buttons(&policy, 95, true, false);
    assert(question_policy_arm(&policy, 100));
    assert(!question_policy_arm(&policy, 200));
    question_policy_buttons(&policy, 125, true, false);
    assert(question_policy_view(&policy, 130).state == EDITH_QUESTION_ARMED);

    question_policy_buttons(&policy, 135, false, false);
    question_policy_buttons(&policy, 165, false, false);
    press(&policy, 200);
    edith_question_view_t show = question_policy_view(&policy, 230);
    assert(show.state == EDITH_QUESTION_SHOW_RECORDING && show.seconds_left == 20);
    question_policy_visible(&policy, 240, show.generation - 1);
    assert(question_policy_view(&policy, 250).state == EDITH_QUESTION_SHOW_RECORDING);
    question_policy_visible(&policy, 260, show.generation);
    edith_question_view_t recording = question_policy_view(&policy, 260);
    assert(recording.state == EDITH_QUESTION_RECORDING && recording.seconds_left == 20);
    assert(question_policy_view(&policy, 5260).seconds_left == 15);
    question_policy_buttons(&policy, 5265, true, false);
    assert(!policy.finish_requested); // original held button cannot end a recording

    question_policy_buttons(&policy, 5300, false, true);
    question_policy_buttons(&policy, 5330, false, true);
    question_policy_finish(&policy, 5400, recording.generation, EDITH_QUESTION_WAITING);
    assert(question_policy_view(&policy, 5400).state == EDITH_QUESTION_CANCELLED);
    question_policy_buttons(&policy, 5410, false, false);
    question_policy_buttons(&policy, 5440, false, false);
    press(&policy, 5500);
    show = question_policy_view(&policy, 5535);
    question_policy_visible(&policy, 5540, show.generation);
    recording = question_policy_view(&policy, 5540);
    question_policy_buttons(&policy, 5570, false, false);
    question_policy_buttons(&policy, 5600, false, false);
    press(&policy, 6400);
    assert(policy.finish_requested && policy.generation == recording.generation);
    question_policy_finish(&policy, 6500, recording.generation, EDITH_QUESTION_WAITING);
    assert(!policy.finish_requested);
    assert(question_policy_view(&policy, 6501).state == EDITH_QUESTION_WAITING);
    question_policy_saved(&policy);
    assert(question_policy_view(&policy, 6501).state == EDITH_QUESTION_SAVED);
    assert(question_policy_view(&policy, 60100).state == EDITH_QUESTION_IDLE);

    question_policy_buttons(&policy, 60105, false, false);
    question_policy_buttons(&policy, 60140, false, false);
    assert(question_policy_arm(&policy, 60150));
    press(&policy, 120100);
    show = question_policy_view(&policy, 120130);
    assert(show.state == EDITH_QUESTION_SHOW_RECORDING && show.seconds_left == 1);
    question_policy_visible(&policy, 120135, show.generation);
    recording = question_policy_view(&policy, 120140);
    assert(recording.state == EDITH_QUESTION_RECORDING);
    assert(question_policy_view(&policy, 120150).state == EDITH_QUESTION_IDLE);
    question_policy_finish(&policy, 120151, recording.generation, EDITH_QUESTION_WAITING);
    assert(question_policy_view(&policy, 120152).state == EDITH_QUESTION_IDLE);
    assert(!question_policy_send(&policy));
    assert(question_policy_arm(&policy, 120200));
    assert(!question_policy_send(&policy));
    policy.state = EDITH_QUESTION_WAITING;
    assert(question_policy_send(&policy));
    assert(!question_policy_send(&policy));
    question_policy_buttons(&policy, 121000, false, true);
    question_policy_buttons(&policy, 121040, false, true);
    question_policy_disarm(&policy);
    assert(policy.state == EDITH_QUESTION_SENDING);
    question_policy_complete(&policy, 121050, false);
    assert(policy.state == EDITH_QUESTION_WAITING);
    assert(question_policy_send(&policy));
    question_policy_complete(&policy, 121200, true);
    assert(policy.state == EDITH_QUESTION_SAVED);
    question_policy_complete(&policy, 121300, false);
    assert(policy.state == EDITH_QUESTION_SAVED);
    policy.state = EDITH_QUESTION_WAITING;
    assert(question_policy_send(&policy));
    assert(!question_policy_arm(&policy, 180500));
    assert(policy.state == EDITH_QUESTION_SENDING);
    question_policy_complete(&policy, 180600, false);
    assert(policy.state == EDITH_QUESTION_IDLE);
    assert(question_policy_arm(&policy, 180700));
    question_policy_complete(&policy, 180710, true);
    assert(policy.state == EDITH_QUESTION_ARMED);
    // Cancel must still win if the wearer changes their mind before the
    // capture worker finishes its last read.
    question_policy_buttons(&policy, 180750, false, false);
    question_policy_buttons(&policy, 180780, false, false);
    press(&policy, 180800);
    question_policy_visible(&policy, 180900, policy.generation);
    recording = question_policy_view(&policy, 180910);
    question_policy_buttons(&policy, 181000, false, false);
    question_policy_buttons(&policy, 181040, false, false);
    press(&policy, 181300);
    assert(policy.finish_requested);
    question_policy_buttons(&policy, 181340, false, true);
    question_policy_buttons(&policy, 181380, false, true);
    question_policy_finish(&policy, 181400, recording.generation, EDITH_QUESTION_WAITING);
    assert(policy.state == EDITH_QUESTION_CANCELLED && !policy.finish_requested);
    puts("question physical consent, visibility, cancellation, countdown and expiry passed");
    return 0;
}
