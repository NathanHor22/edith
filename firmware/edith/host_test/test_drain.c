#include "drain.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

int main(int argc, char **argv) {
    assert(argc == 2);
    const char *dir = argv[1]; // caller supplies a fresh scratch folder
    drain_t run = {0};
    drain_row_t row = {0};
    assert(!drain_step(&run, &row, 10000, 100, 4000, 0, false));
    row.id = run.id = 0x12AB34CDu;
    row.kind = 'A';
    assert(drain_file(dir, &row));
    assert(!drain_file(dir, &row));
    assert(!drain_step(&run, &row, 4900, 0, 4190, 1, false));
    assert(drain_step(&run, &row, 5500, 100, 4090, 0, false));
    assert(row.kind == 'S' && row.mv == 4090 && drain_file(dir, &row));
    assert(!drain_step(&run, &row, 65000, 200, 4060, 0, false));
    assert(drain_step(&run, &row, 65500, 200, 4050, 0, false));
    assert(drain_file(dir, &row));
    // The saved interval remains available before and after termination.
    row.kind = 'R';
    assert(drain_file(dir, &row));
    assert(!drain_step(&run, &row, 90000, 300, 4010, 0, false));
    assert(drain_step(&run, &row, 90800, 500, 4210, 1, true));
    assert(row.kind == 'U' && !run.id && row.mv == 4010 && row.charging == 0);
    assert(drain_file(dir, &row));
    row.kind = 'R';
    assert(drain_file(dir, &row));
    assert(!drain_step(&run, &row, 220000, 600, 4000, 0, false));
    run = (drain_t){.id = 1234};
    assert(drain_step(&run, &row, 6000, 0, 4020, 1, false));
    assert(row.kind == 'C' && !run.id);
    assert(!drain_file(dir, &row)); // missing file
    run = (drain_t){.id = 5678};
    assert(drain_step(&run, &row, 36u*3600000u, 0, -1, -1, false));
    assert(row.kind == 'T' && !run.id);
    puts("Battery checkpoints passed");
    return 0;
}
