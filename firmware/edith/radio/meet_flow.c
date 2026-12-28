#include "meet_flow.h"

// Each badge publishes its decision on the current authenticated link. Repeated
// reads are harmless. An acknowledgement means the wearer approved AND this
// badge saw the other approval. Cancellation dominates every in-flight message.
enum { ASK, YES, ACK, FINISH, STORED, CANCEL, UNDO };
enum { CHOICE_MS = 30000, UNDO_MS = 30000, SYNC_MS = 3000 };

void meet_start(meet_flow_t *m, uint32_t now, uint16_t code) {
    *m = (meet_flow_t){.view={MEET_COMPARE, code, CHOICE_MS/1000}, .since=now};
}

bool meet_terminal(const meet_flow_t *m) {
    return m->view.state >= MEET_CANCELLED;
}

static void end(meet_flow_t *m, meet_state_t state) {
    m->view.state = state;
    m->view.seconds = 0;
}

bool meet_vote_valid(uint8_t previous, uint8_t next, uint8_t local) {
    // A wearer gives up their right to cancel once they advertise FINISH.
    // Polling can skip intermediate votes, but cannot reverse that decision.
    return next <= UNDO && next >= previous &&
           !(previous >= FINISH && previous <= STORED && next >= CANCEL && next != local);
}

void meet_step(meet_flow_t *m, uint32_t now, uint8_t peer, bool live, bool plus, bool minus) {
    meet_state_t state = m->view.state;
    if (state == MEET_IDLE || meet_terminal(m)) return;
    if (!meet_vote_valid(m->peer, peer, m->local)) {
        end(m, m->local == STORED ? MEET_PENDING : MEET_LOST);
        return;
    }
    m->peer = peer;
    uint32_t elapsed = now - m->since;
    if (peer >= CANCEL) {
        if (peer > m->local) m->local = peer;
        end(m, m->local == UNDO ? MEET_UNDONE : MEET_CANCELLED);
        return;
    }
    if (!live) {
        end(m, m->local == STORED ? MEET_PENDING : MEET_LOST);
        return;
    }
    if (state == MEET_CANCELLING) {
        if (elapsed >= SYNC_MS) end(m, MEET_LOST);
        return;
    }
    bool linked = state == MEET_LINKED;
    if ((!linked && (minus || elapsed >= CHOICE_MS)) || (linked && minus && elapsed < UNDO_MS)) {
        m->local = linked ? UNDO : CANCEL;
        m->view.state = MEET_CANCELLING;
        m->since = now;
        return;
    }
    if (!linked) {
        // Never accept a peer acknowledgement before our own approval.
        if (peer >= FINISH || (peer == ACK && m->local == ASK)) {
            end(m, MEET_LOST);
            return;
        }
        if (state == MEET_COMPARE && plus) {
            m->local = YES;
            m->view.state = MEET_WAIT;
        }
        if (m->local == YES && peer >= YES) m->local = ACK;
        if (m->local == ACK && peer == ACK) {
            m->view.state = MEET_LINKED;
            m->since = now;
            elapsed = 0;
            linked = true;
        }
    }
    uint32_t window = linked ? UNDO_MS : CHOICE_MS;
    if (elapsed < window) {
        m->view.seconds = (uint8_t)((window - elapsed + 999) / 1000);
    } else {
        m->view.seconds = 0;
        if (m->local < FINISH) m->local = FINISH;
        // Neither side can still undo once both have sent FINISH. Never
        // advertise STORED until a local commit has passed readback.
        if (peer >= FINISH && m->persist) {
            if (m->local != STORED && !m->persist()) {
                end(m, MEET_PENDING);
                return;
            }
            m->local = STORED;
            if (peer == STORED) end(m, MEET_SAVED);
        } else if (peer == FINISH) end(m, MEET_FINISHED);
        if (!meet_terminal(m) && elapsed >= window + SYNC_MS)
            end(m, m->persist ? MEET_PENDING : MEET_LOST);
    }
}
