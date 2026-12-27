idf_component_register(
    SRCS main.c wake.c card.c name_card.c journal.c store.c power.c ../radio/radio.c
         ../audio/edith_audio.c ../audio/audio_policy.c
         ../question/edith_question.c ../question/question_policy.c
         ../venue_link/venue_link.c ../venue_link/venue_protocol.c
         ../venue_link/venue_live.c ../venue_link/venue_usb_config.c
    INCLUDE_DIRS . ../radio ../audio ../question ../venue_link
    PRIV_REQUIRES esp_driver_gpio esp_driver_i2c esp_driver_spi esp_lcd esp_timer esp_app_format vfs
                  esp_driver_sdmmc sdmmc fatfs bt esp_hw_support esp_driver_i2s mbedtls
                  esp_wifi esp_netif esp_event esp_http_client json esp_adc esp_driver_usb_serial_jtag)
