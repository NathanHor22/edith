idf_component_register(
    SRCS main.c wake.c card.c journal.c store.c
    INCLUDE_DIRS .
    PRIV_REQUIRES esp_driver_gpio esp_driver_i2c esp_driver_spi esp_lcd esp_timer esp_app_format vfs
                  esp_driver_sdmmc sdmmc fatfs)
