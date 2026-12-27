idf_component_register(
    SRCS "main.c" "touch.c" "../../edith/src/card.c"
    PRIV_INCLUDE_DIRS "../../edith/src"
    PRIV_REQUIRES esp_driver_gpio esp_driver_i2c esp_driver_spi esp_timer
)
