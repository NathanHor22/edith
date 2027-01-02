idf_component_register(
    SRCS main.c stage.c stage_policy.c podium.c conversation.c wake.c rotation.c agenda.c card.c name_card.c assignment.c shortlist.c outbox.c journal.c store.c drain.c charge.c power.c fleet_wifi.c update.c qa_link.c
         ../radio/radio.c ../radio/scout.c ../radio/peer_link.c ../radio/meet_flow.c ../pair/edith_pair.c
         ../audio/edith_audio.c ../audio/audio_policy.c ../audio/voice_opus.c ../audio/cues.c
         ../question/edith_question.c ../question/question_policy.c ../question/recovery.c
         ../venue_link/venue_link.c ../venue_link/venue_protocol.c
         ../venue_link/venue_live.c ../venue_link/venue_usb_config.c
    INCLUDE_DIRS . ../radio ../audio ../question ../venue_link
    PRIV_REQUIRES esp_driver_gpio esp_driver_i2c esp_driver_spi esp_lcd esp_timer esp_app_format vfs
                  esp_driver_sdmmc sdmmc fatfs bt esp_hw_support esp_driver_i2s mbedtls
                  esp_wifi esp_netif esp_event esp_http_client json esp_adc esp_driver_usb_serial_jtag
                  bootloader_support nvs_flash lwip esp_pm app_update)

if(DEFINED ENV{EDITH_UNIT_DIR})
    file(TO_CMAKE_PATH "$ENV{EDITH_UNIT_DIR}" unit_dir)
    if(NOT EXISTS "${unit_dir}/edith_unit.h")
        message(FATAL_ERROR "Missing private edith_unit.h")
    endif()
    target_include_directories(${COMPONENT_LIB} PRIVATE "${unit_dir}")
    target_compile_definitions(${COMPONENT_LIB} PRIVATE EDITH_ENROLLED=1)
    if(DEFINED ENV{EDITH_UPDATE_DIR})
        file(TO_CMAKE_PATH "$ENV{EDITH_UPDATE_DIR}" update_dir)
        if(NOT EXISTS "${update_dir}/edith_verifier.h")
            message(FATAL_ERROR "Missing release verification key")
        endif()
        target_include_directories(${COMPONENT_LIB} PRIVATE "${update_dir}")
        target_compile_definitions(${COMPONENT_LIB} PRIVATE EDITH_UPDATES=1)
    endif()
endif()
