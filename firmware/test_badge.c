#include "badge.h"
#include <assert.h>
#include <stdio.h>

static bool append(void *context, const Receipt *receipt) {
    *(Action *)context = receipt->action;
    return true;
}

int main(void) {
    Network n;
    Action saved = NO_ACTION;
    const Uuid assignment = {{1}}, encounter = {{2}};
    network_init(&n, false, append, &saved);
    for (ms_t t = 0; t <= 1000; t += 500)
        network_observe(&n, t, 1, -50);
    assert(network_bind(&n, 1000, 1, assignment, encounter, true));
    assert(!network_receive(&n, 1001, encounter, assignment, TAP));
    assert(saved == NO_ACTION);
    assert(network_tap(&n, 1002) && saved == TAP);
    assert(network_receive(&n, 1003, assignment, encounter, ACCEPT));
    assert(network_status(&n, 1004) == CONNECTED);
    assert(network_undo(&n, 1005) && saved == UNDO);
    assert(network_status(&n, 1006) == CANCELLED);
    Display display = {0};
    display_lift(&display, 2000, 90, 320);
    assert(power_plan(&display, &n, NETWORKING, 2000, false, false).screen);
    assert(!power_plan(&display, &n, NETWORKING, 8000, true, false).microphone);
    assert(power_plan(&display, &n, QA, 8000, true, false).microphone);
    puts("Prototype contact, undo, display and microphone checks passed.");
    return 0;
}
