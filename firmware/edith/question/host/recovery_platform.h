// Host-only NVS and card fault injection. Real files and mbedTLS run on Windows.
#pragma once
#include <direct.h>
#include <io.h>
#include <sys/stat.h>
#define FOLDER "EDITH044"
#define allocate(n) malloc(n)
#define mkdir(path, mode) _mkdir(path)
#define open(path, flags, ...) _open(path, (flags) | _O_BINARY, _S_IREAD | _S_IWRITE)
#define read _read
#define write test_write
#define fsync test_fsync
#define close _close
#define unlink _unlink
#define ESP_OK 0
#define ESP_ERR_NVS_NOT_FOUND 1
#define NVS_READWRITE 2
typedef int nvs_handle_t;
typedef int esp_err_t;
void esp_fill_random(void *buf, size_t len);
int test_write(int fd, const void *data, unsigned bytes);
int test_fsync(int fd);
int nvs_open(const char *name, int mode, int *handle);
int nvs_get_blob(int handle, const char *key, void *dst, size_t *n);
int nvs_set_blob(int handle, const char *key, const void *src, size_t n);
int nvs_commit(int handle);
int nvs_erase_key(int handle, const char *key);
