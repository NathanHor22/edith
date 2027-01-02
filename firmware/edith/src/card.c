#include "card.h"
#include <stddef.h>
#include <stdio.h>
#include <string.h>

#define RGB(r,g,b) (((r) >> 3) << 11 | ((g) >> 2) << 5 | ((b) >> 3))
#define PAPER RGB(244, 240, 229)
#define INK RGB(26, 29, 28)
#define RED RGB(216, 53, 21)
#define MUTED RGB(73, 77, 71)
#define GREEN RGB(12, 105, 66)

typedef struct {
    char ch;
    uint8_t advance;
    int8_t dx, dy;
    uint8_t w, h;
    const char *run;
} glyph_t;
#include "../face/face.inc"

typedef struct {
    uint16_t *pixels;
    int top, end;
} strip_t;

static void pixel(strip_t s, int x, int y, uint16_t color, int alpha) {
    if (alpha <= 0 || x < 0 || x >= CARD_W || y < s.top || y >= s.end) return;
    uint16_t *p = s.pixels + (y - s.top) * CARD_W + x;
    if (alpha >= 15) {
        *p = color;
        return;
    }
    int left = 15 - alpha;
    int r = ((*p >> 11) * left + (color >> 11) * alpha + 7) / 15;
    int g = (((*p >> 5) & 63) * left + ((color >> 5) & 63) * alpha + 7) / 15;
    int b = ((*p & 31) * left + (color & 31) * alpha + 7) / 15;
    *p = (uint16_t)(r << 11 | g << 5 | b);
}

static void rect(strip_t s, int x, int y, int w, int h, uint16_t color) {
    for (int j = y < s.top ? s.top : y; j < y + h && j < s.end; ++j)
        for (int i = x; i < x + w; ++i) pixel(s, i, j, color, 15);
}

// Dial geometry in quarter pixels. Fade over the outermost pixel.
static void disk(strip_t s, int cx, int cy, int r, uint16_t color) {
    if (cy + r + 2 < 4 * s.top || cy - r - 2 >= 4 * s.end) return;
    for (int y = (cy - r - 2) / 4; y <= (cy + r + 2) / 4; ++y) {
        for (int x = (cx - r - 2) / 4; x <= (cx + r + 2) / 4; ++x) {
            int dx = 4 * x - cx, dy = 4 * y - cy;
            int d = (r + 2) * (r + 2) - dx * dx - dy * dy;
            pixel(s, x, y, color, (15 * d) / (8 * r));
        }
    }
}

static void dial(strip_t s, int index) {
    for (int i = 0; i <= 60; ++i) {
        int r = i % 15 == 0 ? 13 : i % 3 == 0 ? 8 : 5;
        disk(s, 478 + normal[i][0] * 101 / 256, 450 + normal[i][1] * 101 / 256,
             r, i == index ? RED : INK);
    }
    for (int d = 89; d <= 107; ++d)
        disk(s, 478 + normal[index][0] * d / 256, 450 + normal[index][1] * d / 256, 6, RED);
}

static const glyph_t *find(const glyph_t *font, char c) {
    while (font->ch && font->ch != c) ++font;
    return font;
}

static int width(const glyph_t *font, const char *text, int spacing) {
    int w = 0;
    for (; *text; ++text) w += find(font, *text)->advance + spacing;
    return w - spacing;
}

static void letter(strip_t s, const glyph_t *g, int x, int y, uint16_t color) {
    x += g->dx;
    y += g->dy;
    if (!g->w || y >= s.end || y + g->h <= s.top) return;
    const unsigned char *run = (const unsigned char *)g->run;
    int col = 0, end = y + g->h;
    while (y < end && y < s.end) {
        unsigned v = *run++;
        int n = (v & 15) + 1;
        while (n--) {
            if (v >> 4) pixel(s, x + col, y, color, (int)(v >> 4));
            if (++col == g->w) {
                col = 0;
                ++y;
            }
        }
    }
}

static void label(strip_t s, const glyph_t *font, const char *text,
                  int cx, int baseline, int spacing, uint16_t color) {
    int x = cx - (width(font, text, spacing) + 1) / 2;
    for (; *text; ++text) {
        const glyph_t *g = find(font, *text);
        letter(s, g, x, baseline, color);
        x += g->advance + spacing;
    }
}

// Provisional single-cell voltage curve. A battery run must calibrate it
// under real load. Never infer charge from USB presence or charger state.
int card_charge(int mv) {
    static const int curve[] = {3300, 3560, 3680, 3730, 3770, 3810, 3860, 3920, 3990, 4080, 4200};
    if (mv < 2500 || mv > 4400) return -1;
    if (mv <= curve[0]) return 0;
    for (int i = 1; i <= 10; ++i)
        if (mv < curve[i])
            return (i-1)*10 + (mv-curve[i-1])*10 / (curve[i]-curve[i-1]);
    return 100;
}

static void charge_mark(strip_t s, int x, int y, charge_indicator_t indicator, uint16_t tone) {
    if (indicator == CHARGE_FULL) {
        for (int i = 0; i < 6; ++i) disk(s, (x+i)*4, (y+i)*4, 7, tone);
        for (int i = 0; i < 11; ++i) disk(s, (x+5+i)*4, (y+5-i)*4, 7, tone);
    } else if (indicator == CHARGE_ACTIVE) {
        for (int i = 0; i < 10; ++i) {
            rect(s, x+9-i, y-9+i, 2+i, 1, tone);
            rect(s, x+4, y+1+i, 11-i, 1, tone);
        }
    }
}

void card_battery(uint16_t *buf, int y0, int rows, int percent,
                  charge_indicator_t indicator, bool dock) {
    strip_t s = {buf, y0, y0+rows};
    bool valid = percent >= 0 && percent <= 100;
    char level[8] = "?";
    if (valid) snprintf(level, sizeof level, "%d%%", percent);

    // Only an unassigned, idle desk badge can give the entire screen to power.
    if (dock && valid && indicator != CHARGE_NONE) {
        rect(s, 0, y0, CARD_W, rows, PAPER);
        rect(s, 70, 79, 94, 46, INK);
        rect(s, 165, 92, 6, 20, INK);
        rect(s, 74, 83, 86, 38, PAPER);
        rect(s, 77, 86, 80, 32, MUTED);
        rect(s, 77, 86, (80*percent+99)/100, 32, GREEN);
        charge_mark(s, 82, 101, indicator, PAPER);
        label(s, small, level, indicator == CHARGE_CHECK ? 117 : 128, 108, 0, PAPER);
        const char *status = indicator == CHARGE_FULL ? "Fully charged" :
                             indicator == CHARGE_CHECK ? "Checking" : "Charging";
        label(s, headline, status, 120, 167, -1, INK);
        return;
    }
    if (y0 >= 36 || y0+rows <= 8) return;
    rect(s, 149, 8, 84, 28, PAPER);
    uint16_t tone = !valid ? MUTED : percent <= 15 ? RGB(174,34,15) : INK;
    label(s, small, level, 200 - (width(small, level, 0) + 1)/2, 29, 0, tone);
    if (indicator == CHARGE_ACTIVE || indicator == CHARGE_FULL) {
        charge_mark(s, 209, 21, indicator, GREEN);
    } else {
        rect(s, 205, 15, 22, 15, tone);
        rect(s, 227, 19, 3, 7, tone);
        rect(s, 207, 17, 18, 11, PAPER);
        if (valid) rect(s, 209, 19, (14*percent+99)/100, 7, tone);
    }
}

// Each key keeps its side. A passive receipt has no key bar.
static void keys(strip_t s, const char *left, const char *right) {
    const char *text[2] = {left, right};
    for (int i = 0; i < 2; ++i) {
        if (!text[i]) continue;
        const glyph_t *font = width(caption, text[i], 0) <= 110 ? caption : body;
        int x = i * 120;
        rect(s, x, 194, 120, 46, i ? INK : RGB(222, 219, 207));
        label(s, font, text[i], x+60, 223, 0, i ? PAPER : INK);
    }
}

static void prompt(strip_t s, const char *heading, const char *detail, bool has_keys) {
    int mid = has_keys ? 111 : 124;
    const glyph_t *font = width(headline,heading,-1) <= 220 ? headline : caption;
    label(s, font, heading, 120, mid + (detail[0] ? -6 : 10), -1, INK);
    if (detail[0])
        label(s, width(caption,detail,0) <= 220 ? caption : body, detail, 120, mid+32, 0, MUTED);
}

void card_meeting(uint16_t *buf, int y0, int rows, meet_view_t meeting) {
    strip_t s = {buf, y0, y0 + rows};
    rect(s, 0, y0, CARD_W, rows, PAPER);
    int seconds = meeting.seconds > 30 ? 30 : meeting.seconds;
    if (meeting.state == MEET_COMPARE || meeting.state == MEET_WAIT) {
        bool waiting = meeting.state == MEET_WAIT;
        label(s, mark, waiting ? "WAITING" : "MATCH CODE", 120, 63, 2, INK);
        unsigned value = meeting.code;
        for (int i = 3; i >= 0; --i, value /= 10) {
            int x = 40 + i * 40;
            char digit[] = {(char)('0' + value % 10), 0};
            rect(s, x, 75, 38, 58, INK);
            label(s, wheel, digit, x + 19, 124, 0, PAPER);
        }
        label(s, body, waiting ? "For the other badge" :
              meeting.durable ? "Save if codes match" : "Same on both?", 120, 162, 0, MUTED);
        if (waiting) keys(s, "Cancel", NULL);
        else keys(s, "Skip", meeting.durable ? "Save" : "Connect");
        return;
    }
    if (meeting.memory) label(s, mark, "MEMORY ON", 120, 63, 2, RED);
    if (meeting.memory && meeting.state == MEET_SAVED) {
        label(s, title, "Listening", 120, 116, -1, INK);
        label(s, body, "Contact saved", 120, 153, 0, MUTED);
        keys(s, "Stop", NULL);
        return;
    }
    if (meeting.state == MEET_LINKED) {
        label(s, title, "Connected", 120, 116, -1, INK);
        char remaining[] = "00 s left";
        remaining[0] = (char)('0' + seconds / 10);
        remaining[1] = (char)('0' + seconds % 10);
        label(s, body, seconds ? remaining : "Checking", 120, 153, 0, MUTED);
        if (seconds) keys(s, "Undo", NULL);
        return;
    }
    const char *heading = meeting.state == MEET_CANCELLED ? "Skipped" :
                          meeting.state == MEET_SAVED ? "Saved" :
                          meeting.state == MEET_PENDING ? "Pending" :
                          meeting.state == MEET_UNDONE ? "Undone" :
                          meeting.state == MEET_CANCELLING ? "Cancelling" :
                          meeting.state == MEET_FINISHED ? "Confirmed" : "Link lost";
    const char *detail = !meeting.durable ? "Test only" :
                         meeting.state == MEET_SAVED ? "Sync at desk" :
                         meeting.state == MEET_PENDING ? "Check at desk" : "No details shared";
    prompt(s, heading, detail, false);
}

void card_introduction(uint16_t *buf, int y0, int rows, const intro_t *intro) {
    static const char *const symbols[] = {"Circle", "Triangle", "Square", "Diamond", "Star"};
    static const char *const questions[] = {"How do you approach it?", "What would you test first?",
        "What do you offer?", "What do you check first?", "What have you learned?", "How do you track progress?",
        "Where do you need help?", "What matters most?", "What are you building?"};
    static const char *const topics[] = {"Customer interviews", "Pricing experiments", "Pilot design",
        "Partner outreach", "Sales handoffs", "Retention metrics", "Prototype testing", "Accessibility reviews",
        "Supply planning", "Customer onboarding", "Measurement plans", "Procurement"};
    strip_t s = {buf, y0, y0 + rows};
    rect(s, 0, y0, CARD_W, rows, PAPER);
    char match[24];
    snprintf(match, sizeof match, "%s %04u", symbols[intro->symbol], (unsigned)intro->code);
    label(s, width(headline,match,-1) <= 220 ? headline : caption, match, 120, 83, -1, INK);
    const char *topic = topics[intro->topic];
    label(s, width(caption,topic,-1) <= 220 ? caption : body, topic, 120, 126, -1, INK);
    label(s, body, questions[intro->reason], 120, 157, 0, MUTED);
    keys(s, "Dismiss", NULL);
}

static void compact_identity(strip_t s, const name_card_t *card, edith_question_view_t view) {
    if (!card || !card->visible) {
        if (view.backed) prompt(s, "Question pending", "Keep badge on", false);
        else prompt(s, "EDITH", "Check in at desk", false);
        return;
    }
    for (int row = 0; row < NAME_H; row++) {
        int y = 80 + row;
        if (y < s.top || y >= s.end) continue;
        const uint8_t *p = card->bytes + 4 + row * NAME_STRIDE;
        for (int x = 0; x < NAME_W; ++x)
            pixel(s, (CARD_W - NAME_W) / 2 + x, y, INK,
                  x % 2 ? p[x / 2] & 15 : p[x / 2] >> 4);
    }
    if (view.backed) label(s, caption, "Question pending", 120, 164, 0, MUTED);
    if (view.agenda) keys(s, NULL, "Agenda");
    else if (!view.backed) label(s, caption, "Hold to discover", 120, 218, 0, MUTED);
}

static void counter(strip_t s, int seconds, bool live) {
    label(s, mark, "RECORDING", 129, 58, 2, INK);
    disk(s, 62 * 4, 53 * 4, 25, RED);
    for (int i = 0; i < 2; ++i) {
        int x = 70 + i * 51;
        rect(s, x, 69, 49, 65, INK);
        rect(s, x, 69, 49, 3, RGB(9, 12, 11));
        rect(s, x, 132, 49, 2, MUTED);
        char digit[] = {(char)('0' + (i ? seconds % 10 : seconds / 10)), 0};
        label(s, wheel, digit, x + 25, 122, 0, PAPER);
    }
    label(s, body, "Seconds left", 120, 163, 0, MUTED);
    keys(s, "Cancel", live ? "Send" : "Finish");
}

typedef struct {
    const char *heading, *detail, *left, *right;
} message_t;

void card_stage(uint16_t *buf, int y0, int rows, stage_mode_t mode, unsigned value, bool live_only, bool board_only) {
    strip_t s = {buf, y0, y0 + rows};
    rect(s, 0, y0, CARD_W, rows, PAPER);
    char detail[36] = {0};
    const char *heading = "", *tip = "", *plus = NULL, *minus = NULL;
    switch (mode) {
    case ST_READY:
        heading = "Press to ask";
        tip = board_only ? "Your name will show" : live_only ? "Live mic for 1 min" : "";
        plus = live_only || board_only ? "Ask" : "Ask live";
        minus = live_only || board_only ? "Dismiss" : "Anonymous";
        break;
    case ST_JOIN: heading = "Joining"; minus = "Cancel"; break;
    case ST_WAIT:
        heading = value == 1 ? "You are next" : "In line";
        if (value > 1) snprintf(detail, sizeof detail, "Position %u", value);
        minus = "Leave";
        break;
    case ST_CALL:
        heading = "Your turn"; plus = "Speak"; minus = "Skip";
        snprintf(detail, sizeof detail, "Start within %u sec", value);
        break;
    case ST_LIVE:
    case ST_ANON:
        heading = mode == ST_LIVE ? "LIVE" : board_only ? "Recording" : "Anonymous recording";
        if (mode == ST_ANON) {
            plus = board_only ? "Post" : "Send";
            minus = "Discard";
        }
        snprintf(detail, sizeof detail, "%u:%02u", value / 60, value % 60);
        break;
    case ST_LIMIT:
        heading = "Mic off"; plus = board_only ? "Post" : "Send"; minus = "Discard";
        snprintf(detail, sizeof detail, "Discard in %u sec", value);
        break;
    case ST_POST:
        heading = value ? "Queued" : "Posting";
        if (value) snprintf(detail, sizeof detail, "Position %u", value);
        minus = "Cancel";
        break;
    case ST_OK: heading = "Posted on the board"; break;
    case ST_FAILED: heading = "Try again"; break;
    case ST_DONE: heading = "Mic off"; break;
    case ST_IDLE: return;
    }
    if (mode == ST_LIVE || mode == ST_ANON) {
        label(s, caption, heading, 120, 69, 0, RED);
        label(s, wheel, detail, 120, 129, 0, value <= 10 ? RED : INK);
        label(s, body, "Speak from 5-10 cm", 120, 166, 0, MUTED);
    } else {
        prompt(s, heading, detail[0] ? detail : tip, plus || minus);
    }
    if (mode == ST_LIVE) {
        // Both physical keys immediately stop the live microphone.
        rect(s, 0, 194, CARD_W, 46, INK);
        label(s, caption, "Finish", 120, 223, 0, PAPER);
    } else keys(s, minus, plus);
}

void card_compact(uint16_t *buf, int y0, int rows, edith_question_view_t view, card_discovery_t discovery,
                  const name_card_t *card) {
    strip_t s = {buf, y0, y0 + rows};
    bool recording = view.state == EDITH_QUESTION_RECORDING ||
                     view.state == EDITH_QUESTION_SHOW_RECORDING;
    int seconds = view.seconds_left > 20 ? 20 : (int)view.seconds_left;
    rect(s, 0, y0, CARD_W, rows, PAPER);
    if (recording) {
        counter(s, seconds, view.live);
    } else if (view.state == EDITH_QUESTION_IDLE && !discovery) {
        compact_identity(s, card, view);
    } else {
        static const message_t messages[] = {
            [EDITH_QUESTION_IDLE]      = {"Looking nearby", "No details shared", NULL, NULL},
            [EDITH_QUESTION_ARMED]     = {"Press to ask", "Mic at 5-10 cm", NULL, "Ask"},
            [EDITH_QUESTION_WEAK]      = {"Too quiet", "Move closer", NULL, "Retry"},
            [EDITH_QUESTION_WAITING]   = {"Waiting", "For the venue", "Discard", NULL},
            [EDITH_QUESTION_SAVED]     = {"Question saved", "", NULL, NULL},
            [EDITH_QUESTION_CANCELLED] = {"Discarded", "", NULL, "Retry"},
            [EDITH_QUESTION_ERROR]     = {"Not recorded", "", NULL, "Retry"},
            [EDITH_QUESTION_SENDING]   = {"Sending", "", NULL, NULL},
            [EDITH_QUESTION_PREPARING] = {"Preparing", "Mic off", "Discard", NULL},
            [EDITH_QUESTION_EXPIRED]   = {"Closed", "Check at desk", NULL, NULL},
        };
        message_t msg = messages[view.state];
        if (view.state == EDITH_QUESTION_IDLE && discovery == CARD_VERIFIED)
            msg = (message_t){"Badge found", "No details shared", NULL, NULL};
        if (view.live && view.state == EDITH_QUESTION_ARMED)
            msg.right = "Ask & send";
        if (view.live && view.state == EDITH_QUESTION_WAITING)
            msg = (message_t){"Not sent", "", NULL, "Retry"};
        if (view.wireless && view.state == EDITH_QUESTION_WAITING)
            msg = (message_t){"Queued", view.backed ? "" : "Keep badge on", "Discard", NULL};
        prompt(s, msg.heading, msg.detail, msg.left || msg.right);
        keys(s, msg.left, msg.right);
    }
}

void card_timer(uint16_t *buf, int y0, int rows, podium_mode_t role, int seconds, bool qa) {
    strip_t s = {buf, y0, y0+rows};
    bool running = role == POD_TIMER;
    uint16_t accent = running && seconds <= 60 ? RED : seconds <= 300 ? RGB(175, 89, 9) : INK;
    unsigned n = (unsigned)(seconds < 0 ? -seconds : seconds);
    char time[24];
    snprintf(time, sizeof time, "%02u:%02u", n/60, n%60);
    rect(s, 0, y0, CARD_W, rows, PAPER);
    label(s, small, running ? seconds <= 0 ? "TIME IS UP" : "ON STAGE" :
        role == POD_UP ? "YOUR TURN" : "UP NEXT", 120, 53, 2, accent);
    label(s, width(wheel, time, 0) <= 222 ? wheel : headline, time, 120, 123, 0, accent);
    label(s, body, running ? (seconds < 0 ? "Overtime" : "Remaining") :
        seconds <= 0 ? "Stand by" : "Until talk", 120, 159, 0, MUTED);
    if (running) keys(s, "End", qa ? "Next" : "Q&A");
    else if (role == POD_UP) keys(s, NULL, "Start talk");
}

static bool split_lines(const glyph_t *font, const char *text, char *first, char *second) {
    // The packet is at most 20 ASCII bytes. Prefer balanced whole words.
    int best = 1000;
    size_t n = strlen(text);
    if (width(font, text, -1) <= 214) {
        memcpy(first, text, n+1);
        second[0] = 0;
        return true;
    }
    char left[21];
    for (size_t i=1; i+1<n; i++) {
        if (text[i] != ' ' && text[i] != '-') continue;
        size_t len = i + (text[i] == '-');
        memcpy(left, text, len);
        left[len] = 0;
        int a = width(font,left,-1), b = width(font,text+i+1,-1);
        int max = a > b ? a : b;
        if (max > 214 || max >= best) continue;
        best = max;
        memcpy(first, left, len+1);
        memcpy(second, text+i+1, n-i);
    }
    return best < 1000;
}

void card_agenda(uint16_t *buf, int y0, int rows, const session_t *item, bool started) {
    strip_t s = {buf, y0, y0 + rows};
    rect(s, 0, y0, CARD_W, rows, PAPER);
    const char *tag = !agenda_online() ? "OFFLINE" : started ? "NOW" :
                      item->moved ? "MOVED" : agenda_next(item) ? "NEXT" : "LATER";
    if (item->moved && agenda_online() && !started) rect(s, 0, 0, 78, 45, RGB(249,206,91));
    label(s, small, tag, 9+width(small,tag,-1)/2, 29, -1, started ? RED : INK);
    label(s, clockface, item->time, 114, 30, -1, INK);
    char first[21], second[21];
    const glyph_t *font = headline;
    if (!split_lines(font,item->title,first,second)) {
        font = caption;
        if (!split_lines(font,item->title,first,second)) {
            // An unbroken wide identifier still needs all its characters.
            memcpy(first, item->title, 10);
            first[10] = 0;
            memcpy(second, item->title+10, sizeof item->title-10);
        }
    }
    int base = second[0] ? 85 : 101;
    label(s,font,first,13+(width(font,first,-1)+1)/2,base,-1,INK);
    if (second[0]) label(s,font,second,13+(width(font,second,-1)+1)/2,base+35,-1,INK);
    const glyph_t *room = width(caption,item->room,0) <= 191 ? caption : body;
    disk(s,80,654,30,INK);
    disk(s,80,654,12,PAPER);
    for (int i=0; i<6; i++) rect(s,15+i,168+i,11-2*i,1,INK);
    label(s,room,item->room,36+(width(room,item->room,-1)+1)/2,173,-1,INK);
    keys(s, "Back", agenda_has_next(item) ? "Next" : NULL);
}

// The touch comparison board has no compact-badge keys.
void card_render(uint16_t *buf, int y0, int rows) {
    strip_t s = {buf, y0, y0 + rows};
    rect(s, 0, y0, CARD_W, rows, PAPER);
    dial(s, 30);
    label(s, mark, "EDITH", 120, 63, 4, INK);
    label(s, name, "Nathan", 120, 123, -1, INK);
    label(s, mark, "DEMO / OFFLINE", 120, 157, 1, MUTED);
}
