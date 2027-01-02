#include "drain.h"
#include <stdio.h>
#include <string.h>
#include <fcntl.h>
#ifdef _WIN32
#include <io.h>
#define open _open
#define close _close
#define fdopen _fdopen
#define BINARY_FLAG _O_BINARY
#else
#include <unistd.h>
#define BINARY_FLAG 0
#endif

#define LIMIT_MS (36u * 3600000u)

bool drain_step(drain_t *run, drain_row_t *row, uint32_t ms, uint32_t lit,
                int mv, int charging, bool reconnected) {
    if (!run->id || ms < 5000) return false;
    if (reconnected) {
        mv = run->last_mv;
        charging = run->last_status;
    } else {
        run->last_mv = mv;
        run->last_status = charging;
    }
    char kind = reconnected ? 'U' : charging == 1 ? 'C' : ms >= LIMIT_MS ? 'T' : 'S';
    if (kind == 'S' && run->last && ms - run->last < 60000) return false;
    *row = (drain_row_t){run->id, ms, lit, mv, charging, kind};
    run->last = ms;
    if (kind != 'S') run->id = 0;
    return true;
}

// Each run owns a fresh 8.3 file. No overwrite, append only after verifying
// its header. Each checkpoint is closed separately by the storage worker.
bool drain_file(const char *directory, const drain_row_t *row) {
    char path[96], header[48], line[80];
    if (!row->id || strlen(directory) > 75) return false;
    snprintf(path, sizeof path, "%s/%08X.CSV", directory, (unsigned)row->id);
    snprintf(header, sizeof header, "EDITH-DRAIN-1,%08X\n", (unsigned)row->id);
    if (row->kind == 'A') {
        int fd = open(path, O_WRONLY | O_CREAT | O_EXCL | BINARY_FLAG, 0600);
        if (fd < 0) return false;
        FILE *file = fdopen(fd, "wb");
        if (!file) { close(fd); return false; }
        bool ok = fputs(header, file) >= 0;
        return fclose(file) == 0 && ok;
    }
    bool read_only = row->kind == 'R';
    FILE *file = fopen(path, read_only ? "rb" : "r+b");
    if (!file) return false;
    bool ok = fgets(line, sizeof line, file) && !strcmp(header, line);
    if (ok && read_only) {
        unsigned rows = 0;
        while (fgets(line, sizeof line, file)) {
            unsigned ms, lit;
            int mv, charging;
            char kind, end;
            if (++rows > 2163 || sscanf(line, "%c,%u,%u,%d,%d%c", &kind, &ms, &lit,
                                        &mv, &charging, &end) != 6 || end != '\n' ||
                !kind || !strchr("SUCT", kind) || lit > ms || ms > LIMIT_MS + 60000 ||
                (mv != -1 && (mv < 2500 || mv > 4400)) || charging < -1 || charging > 1) {
                ok = false;
                break;
            }
            printf("D %08X %c %u %u %d %d\n", (unsigned)row->id, kind, ms, lit, mv, charging);
        }
        if (ferror(file)) ok = false;
        if (ok) printf("D %08X ROWS %u\n", (unsigned)row->id, rows);
    } else if (ok) {
        ok = fseek(file, 0, SEEK_END) == 0 &&
             fprintf(file, "%c,%u,%u,%d,%d\n", row->kind, (unsigned)row->ms,
                     (unsigned)row->lit, row->mv, row->charging) > 0;
    }
    return fclose(file) == 0 && ok;
}
