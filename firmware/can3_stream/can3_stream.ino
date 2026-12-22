// ESP32 / Arduino, same legacy TWAI API as the working two-channel sketch.
#include <Arduino.h>
#include "driver/twai.h"
#include "radio_config.h"

#if CAN3_RADIO_ENABLED
HardwareSerial Radio(2);
#endif

#define CAN_TX_PIN GPIO_NUM_4
#define CAN_RX_PIN GPIO_NUM_5

// The stream sends IDs only. The diagnostic sketch also prints channel names.
constexpr uint32_t channelIds[] = {
  0x001, 0x002, 0x003, 0x004, 0x005, 0x006, 0x007, 0x008, 0x009,
  0x010, 0x011, 0x012, 0x013, 0x014, 0x015, 0x016, 0x017, 0x018, 0x019,
  0x020, 0x021, 0x022, 0x023, 0x024, 0x025, 0x026, 0x027
};
constexpr size_t N = sizeof(channelIds) / sizeof(channelIds[0]);
struct Reading {
  uint32_t count = 0, lastMs = 0;
  uint8_t bytes[2] = {0, 0};
};
Reading readings[N];
portMUX_TYPE mux = portMUX_INITIALIZER_UNLOCKED;
bool ready = false;

void receiveTask(void *) {
  twai_message_t msg;
  for (;;) {
    if (twai_receive(&msg, pdMS_TO_TICKS(100)) != ESP_OK) continue;
    if (msg.rtr || msg.extd || msg.data_length_code != 2) continue;
    size_t match = 0;
    while (match < N && channelIds[match] != msg.identifier) ++match;
    if (match == N) continue;
    uint32_t now = millis();
    portENTER_CRITICAL(&mux);
    Reading &r = readings[match];
    ++r.count;
    r.lastMs = now;
    r.bytes[0] = msg.data[0]; r.bytes[1] = msg.data[1];
    portEXIT_CRITICAL(&mux);
  }
}

void setup() {
  Serial.begin(115200);
  delay(1000);
#if CAN3_RADIO_ENABLED
  Radio.begin(CAN3_RADIO_BAUD, SERIAL_8N1, CAN3_RADIO_RX_PIN, CAN3_RADIO_TX_PIN);
  if (!Radio) { Serial.println("Radio UART initialization failed"); return; }
  Serial.printf("Radio UART ready: RX=%d TX=%d baud=%lu (RF link not yet verified)\n",
                CAN3_RADIO_RX_PIN, CAN3_RADIO_TX_PIN, (unsigned long)CAN3_RADIO_BAUD);
#endif
  // Retain NORMAL mode from the working setup so the ESP32 acknowledges frames.
  twai_general_config_t general = TWAI_GENERAL_CONFIG_DEFAULT(CAN_TX_PIN, CAN_RX_PIN, TWAI_MODE_NORMAL);
  general.rx_queue_len = 128;
  twai_timing_config_t timing = TWAI_TIMING_CONFIG_1MBITS();
  twai_filter_config_t filter = TWAI_FILTER_CONFIG_ACCEPT_ALL();
  esp_err_t err = twai_driver_install(&general, &timing, &filter);
  if (err != ESP_OK) { Serial.printf("Install failed: %d\n", err); return; }
  err = twai_start();
  if (err != ESP_OK) { Serial.printf("Start failed: %d\n", err); return; }
  if (xTaskCreate(receiveTask, "can3-rx", 4096, nullptr, 2, nullptr) != pdPASS) {
    Serial.println("Cannot create CAN receive task"); twai_stop(); return;
  }
  ready = true;
  Serial.printf("CAN3 stream ready: latest samples every %lu ms\n",
                (unsigned long)CAN3_STREAM_INTERVAL_MS);
}

void loop() {
  if (!ready) { delay(1000); return; }
  static uint32_t sentCount[N] = {};
  delay(CAN3_STREAM_INTERVAL_MS);
  Reading snapshot[N];
  portENTER_CRITICAL(&mux);
  for (size_t i = 0; i < N; ++i) snapshot[i] = readings[i];
  portEXIT_CRITICAL(&mux);
  uint32_t now = millis();
  for (size_t i = 0; i < N; ++i) {
    const Reading &r = snapshot[i];
    if (!r.count || r.count == sentCount[i] || now - r.lastMs > 2000) continue;
    sentCount[i] = r.count;
    char line[64];
    int length = snprintf(line, sizeof(line), "{\"can_id\":%lu,\"data\":\"%02X%02X\"}\n",
                          (unsigned long)channelIds[i], unsigned(r.bytes[0]), unsigned(r.bytes[1]));
    if (length <= 0 || size_t(length) >= sizeof(line)) continue;
    Serial.write(reinterpret_cast<const uint8_t *>(line), size_t(length));
#if CAN3_RADIO_ENABLED
    // Only machine-readable frames go over the radio; diagnostics stay on USB.
    Radio.write(reinterpret_cast<const uint8_t *>(line), size_t(length));
#endif
  }
}
