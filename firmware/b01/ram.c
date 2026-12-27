// B01 batch 001: RAM-only tap counter for Waveshare ESP32-S3-LCD-1.54 (QMI8658, ST7789).
// Loaded and started by the ROM download loader. Never touches SPI flash, NVS or SD.
// I2C, USB and LCD drivers are from the bench probe that passed on this board.
// USB-JTAG EP1. GPIO6 (IMU INT) is input only. GPIO41/42 (I2C) use open drain.
#include "tap.h"
typedef unsigned int u32;
typedef unsigned char u8;
#define REG(a)       (*(volatile u32 *)(a))
#define GPIO(o)      REG(0x60004000u + (o))
#define EP           REG(0x60038000u)
#define CONF         REG(0x60038004u)
#define SCL          (1u << 9)
#define SDA          (1u << 10)
#define TICKS_PER_US 40u  // ROM loader runs the CPU at 40 MHz; the bench trace matched wall time
#define RUN_S        300u // failsafe: return to flash firmware after 5 minutes
static inline u32 ticks(void) {
    u32 t;
    __asm__ volatile("rsr.ccount %0" : "=a"(t));
    return t;
}
// Probe timing kept as tested: at 40 MHz one "us" here is really 2 us.
static void delay(u32 us) {
    u32 t = ticks();
    while ((u32)(ticks() - t) < us * 80u) {
    }
}
static int irq(void) {
    return (GPIO(0x3c) >> 6) & 1;
}
static void pins(void) {
    GPIO(0x28) = (1u << 6); // ENABLE_W1TC
    REG(0x6000901c) = 0x1a00;
    GPIO(0x34) = SDA | SCL;
    GPIO(0x14) = SDA | SCL;
    GPIO(0x118) = 4;
    GPIO(0x11c) = 4;
    GPIO(0x5f8) = 0x500;
    GPIO(0x5fc) = 0x500;
    REG(0x600090a8) = 0x1b00;
    REG(0x600090ac) = 0x1b00;
    GPIO(0x30) = SDA | SCL;
    delay(6000);
}
static inline void hi(u32 x) {
    GPIO(0x14) = x;
}
static inline void lo(u32 x) {
    GPIO(0x18) = x;
}
static inline void half(void) {
    delay(2);
}
static void start(void) {
    hi(SDA);
    half();
    hi(SCL);
    half();
    lo(SDA);
    half();
    lo(SCL);
    half();
}
static void stop(void) {
    lo(SDA);
    half();
    hi(SCL);
    half();
    hi(SDA);
    half();
}
static int send(u8 b) {
    for (int n = 7; n >= 0; n--) {
        if (b & (1 << n))
            hi(SDA);
        else
            lo(SDA);
        half();
        hi(SCL);
        half();
        lo(SCL);
    }
    hi(SDA);
    half();
    hi(SCL);
    half();
    int ok = !(GPIO(0x40) & SDA);
    lo(SCL);
    half();
    return ok;
}
static u8 recv(int last) {
    u8 b = 0;
    hi(SDA);
    for (int j = 0; j < 8; j++) {
        half();
        hi(SCL);
        half();
        b = (b << 1) | !!(GPIO(0x40) & SDA);
        lo(SCL);
    }
    if (!last) lo(SDA);
    half();
    hi(SCL);
    half();
    lo(SCL);
    half();
    hi(SDA);
    return b;
}
static u8 addr;
static u32 errors, drops;
static int write1(u8 reg, u8 val) {
    start();
    int ok = send(addr * 2) && send(reg) && send(val);
    stop();
    errors += !ok;
    return ok;
}
static int readn(u8 reg, u8 *buf, int n) {
    start();
    int ok = send(addr * 2) && send(reg);
    if (ok) {
        start();
        ok = send(addr * 2 + 1);
    }
    if (ok)
        for (int i = 0; i < n; i++)
            buf[i] = recv(i == n - 1);
    stop();
    errors += !ok;
    return ok;
}
static u8 rd(u8 a) {
    u8 b = 0xff;
    readn(a, &b, 1);
    return b;
}
static char buf[64];
static u32 pos;
static void begin(char c) {
    pos = 0;
    buf[pos++] = '@';
    buf[pos++] = c;
}
static void num(u32 x, int n) {
    buf[pos++] = ' ';
    for (int i = n - 1; i >= 0; i--) {
        unsigned v = (x >> (4 * i)) & 15;
        buf[pos++] = v < 10 ? '0' + v : 'a' + v - 10;
    }
}
// Never waits more than ~100 us: with USB data disconnected the FIFO stays full and lines are
// dropped.
static void flush(void) {
    buf[pos++] = '\n';
    u32 st = ticks();
    for (u32 i = 0; i < pos; i++) {
        while (!(CONF & 2))
            if (ticks() - st > 100u * TICKS_PER_US) {
                drops++;
                CONF = 1;
                return;
            }
        EP = (u8)buf[i];
    }
    CONF = 1;
}
static void reset_sensor(void) {
    write1(8, 0);
    write1(0x60, 0xb0);
    delay(48000);
}
static void report(void) {
    begin('I');
    num(addr, 2);
    num(rd(0), 2);
    num(rd(1), 2);
    num(rd(2), 2);
    num(rd(3), 2);
    num(rd(8), 2);
    num(irq(), 1);
    num(errors, 6);
    flush();
}
static void accel(void) {
    reset_sensor();
    write1(2, 0x40);
    write1(8, 0);
    write1(3, 0x24);
    write1(8, 1); // auto-increment, +-8 g, accel on
    delay(32000);
    report();
}
static int get(void) {
    if ((CONF & 4) == 0) return -1;
    return EP & 0xff;
}
// Return to the installed app: clear the forced USB download boot, then a full RTC watchdog reset,
// as esptool 5.7 ESP32S3ROM.hard_reset and watchdog_reset do. A full reset re-reads the straps.
static void boot(void) {
    REG(0x6000812c) &= ~1u;       // RTC_CNTL_OPTION1: clear FORCE_DOWNLOAD_BOOT
    REG(0x600080b0) = 0x50d83aa1; // RTC_CNTL_WDTWPROTECT: unlock
    REG(0x6000809c) = 2000;       // RTC_CNTL_WDTCONFIG1: stage 0 timeout
    REG(0x60008098) = (1u << 31) | (5u << 28) | (1u << 8) | 2; // WDTCONFIG0: enable, full reset
    REG(0x600080b0) = 0;                                       // lock
    __asm__ volatile("memw");
    for (;;) {
    }
}
#include "screen.h"
static void quit(u32 why) {
    lo(BL);
    reset_sensor();
    begin('X');
    num(errors, 8);
    num(why, 1);
    flush();
    delay(60000);
    boot();
}
static u32 now_us, cc_prev, cc_rem;
static u32 clock_us(void) {
    u32 c = ticks();
    cc_rem += c - cc_prev;
    cc_prev = c;
    now_us += cc_rem / TICKS_PER_US;
    cc_rem %= TICKS_PER_US;
    return now_us;
}
static u32 isqrt(u32 v) {
    u32 r = 0;
    for (u32 b = 1u << 15; b; b >>= 1)
        if ((r + b) * (r + b) <= v) r += b;
    return r;
}
static tap_t tap;
void b01(void) {
    __asm__ volatile("rsil a2, 15" ::: "a2", "memory");
    errors = 0;
    delay(120000);
    pins();
    begin('P');
    num(GPIO(0x40) & (SCL | SDA), 3);
    num(irq(), 1);
    flush();
    addr = 0x6b;
    if (rd(0) != 5) addr = 0x6a;
    if (rd(0) != 5) {
        for (int i = 0; i < 15; i++) {
            report();
            delay(110000);
        }
        boot();
    }
    errors = 0;
    report();
    accel();
    screen_start();
    cc_prev = ticks();
    u32 t = clock_us(), mark = t, secs = 0, samples = 0, peak2 = 0, raw = 0, sent = 9, sent_t = t;
    static const unsigned short colors[] = {SLATE, AMBER, MINT, WHITE}; // by tap.state
    tap_init(&tap, t);
    show(0);
    for (;;) {
        int c = get();
        if (c == 'Q') quit(1);
        if (c == 'I') report();
        if (c == 'A') raw = !raw;
        if (c == '0') {
            tap_init(&tap, clock_us());
            show(0);
        }
        if (rd(0x2e) & 1) {
            u8 b[6];
            if (readn(0x35, b, 6)) {
                short x = b[0] | b[1] << 8, y = b[2] | b[3] << 8, z = b[4] | b[5] << 8;
                t = clock_us();
                samples++;
                if (tap_feed(&tap, t, x, y, z)) show(tap.count);
                if (tap.reject) {
                    begin('R');
                    num(tap.reject, 1);
                    num(isqrt(tap.strength2), 4);
                    num(tap.rejects, 4);
                    flush();
                }
                if (tap.strength2 > peak2) peak2 = tap.strength2;
                if (raw) {
                    begin('A');
                    num(t, 8);
                    num(samples, 8);
                    num((u32)x, 4);
                    num((u32)y, 4);
                    num((u32)z, 4);
                    flush();
                }
            }
        }
        status(colors[tap.state]);
        draw_step();
        t = clock_us();
        if (tap.state != sent && t - sent_t >= 100000u) { // at most 10 lines a second
            sent = tap.state;
            sent_t = t;
            begin('S');
            num(sent, 1);
            flush();
        }
        if (t - mark >= 1000000u) {
            mark += 1000000u;
            secs++;
            pulse(secs & 1);
            begin('H');
            num(secs, 4);
            num(tap.count, 4);
            num(samples, 8);
            num(errors, 6);
            num(drops, 6);
            num(isqrt(peak2), 4);
            num(tap.state, 1);
            num(tap.impacts, 4);
            num(tap.rejects, 4);
            flush();
            peak2 = 0;
            if (secs >= RUN_S) quit(2);
        }
    }
}
