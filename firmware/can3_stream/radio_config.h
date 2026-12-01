#pragma once

// WIP car-side selection: RX18 <- radio TX; TX19 -> radio RX.
// Verify the car wiring physically; ground-side pins alone do not establish it.
#ifndef CAN3_RADIO_ENABLED
#define CAN3_RADIO_ENABLED 1
#endif

// Configured radio pins; car-side physical verification is pending. CAN stays on GPIO4/5.
// GPIO16/17 are not suitable for this WROVER's PSRAM configuration.
#ifndef CAN3_RADIO_RX_PIN
#define CAN3_RADIO_RX_PIN 18
#endif
#ifndef CAN3_RADIO_TX_PIN
#define CAN3_RADIO_TX_PIN 19
#endif

// RFD SERIAL_SPEED=115 means 115200 baud. This is UART speed, not AIR_SPEED.
#ifndef CAN3_RADIO_BAUD
#define CAN3_RADIO_BAUD 115200
#endif

// Latest-value output interval; 100 ms is at most 10 updates/channel/second.
#ifndef CAN3_STREAM_INTERVAL_MS
#define CAN3_STREAM_INTERVAL_MS 100
#endif

#if CAN3_STREAM_INTERVAL_MS < 1
#error "CAN3_STREAM_INTERVAL_MS must be positive"
#endif

#if CAN3_RADIO_ENABLED
#if CAN3_RADIO_RX_PIN < 0 || CAN3_RADIO_TX_PIN < 0
#error "Select confirmed free radio RX/TX GPIOs in radio_config.h before enabling radio output"
#endif
#if CAN3_RADIO_RX_PIN == CAN3_RADIO_TX_PIN
#error "Radio RX and TX must use different GPIOs"
#endif
#if CAN3_RADIO_RX_PIN == 16 || CAN3_RADIO_RX_PIN == 17 || CAN3_RADIO_TX_PIN == 16 || CAN3_RADIO_TX_PIN == 17
#error "GPIO16/17 are reserved for PSRAM on this ESP32-WROVER setup"
#endif
#if CAN3_RADIO_RX_PIN == 4 || CAN3_RADIO_RX_PIN == 5 || CAN3_RADIO_TX_PIN == 4 || CAN3_RADIO_TX_PIN == 5
#error "Radio GPIOs must not overlap the existing CAN pins 4/5"
#endif
#if CAN3_RADIO_RX_PIN == 1 || CAN3_RADIO_RX_PIN == 3 || CAN3_RADIO_TX_PIN == 1 || CAN3_RADIO_TX_PIN == 3
#error "Radio GPIOs must not overlap the USB/debug UART pins 1/3"
#endif
#if (CAN3_RADIO_RX_PIN >= 6 && CAN3_RADIO_RX_PIN <= 11) || (CAN3_RADIO_TX_PIN >= 6 && CAN3_RADIO_TX_PIN <= 11)
#error "Radio GPIOs must not overlap flash pins 6–11"
#endif
#if CAN3_RADIO_TX_PIN > 33 || CAN3_RADIO_RX_PIN > 39
#error "Select valid ESP32 UART GPIOs; GPIO34–39 cannot be used as TX"
#endif
#endif
