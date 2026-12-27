#include "edith_meeting_mbedtls.h"

#include "mbedtls/md.h"

bool edm_mbedtls_hmac(void *ctx, const uint8_t *message, size_t length,
                      uint8_t mac[EDM_MAC_LEN])
{
    const mbedtls_md_info_t *info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
    return ctx && info && mbedtls_md_hmac(info, ctx, EDM_MAC_LEN, message, length, mac) == 0;
}
