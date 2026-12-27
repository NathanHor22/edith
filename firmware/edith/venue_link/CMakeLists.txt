idf_component_register(
    SRCS "venue_link.c" "venue_protocol.c" "venue_live.c" "venue_usb_config.c"
    INCLUDE_DIRS "."
    PRIV_REQUIRES esp_wifi esp_netif esp_event esp_http_client esp_timer esp_hw_support mbedtls json
)
