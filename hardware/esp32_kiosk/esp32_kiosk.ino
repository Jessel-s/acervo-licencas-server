#include <Arduino.h>

#ifndef RELAY_GPIO
#define RELAY_GPIO 6
#endif

#ifndef RELAY_ACTIVE_LOW
#define RELAY_ACTIVE_LOW 1
#endif

#ifndef RELAY_PULSE_MS
#define RELAY_PULSE_MS 1200
#endif

constexpr uint32_t UNLOCK_PULSE_MS = RELAY_PULSE_MS;
constexpr size_t MAX_COMMAND_LENGTH = 32;
bool relayActive = false;
uint32_t relayStartedAt = 0;
String commandBuffer;

constexpr uint8_t RELAY_ON_LEVEL = RELAY_ACTIVE_LOW ? LOW : HIGH;
constexpr uint8_t RELAY_OFF_LEVEL = RELAY_ACTIVE_LOW ? HIGH : LOW;

void processCommand(String command) {
  command.trim();
  command.toUpperCase();
  if (command == "PING") {
    Serial.println("PONG ACERVO-KIOSK");
    return;
  }
  if (command == "OPEN") {
    if (!relayActive) {
      relayActive = true;
      relayStartedAt = millis();
      digitalWrite(RELAY_GPIO, RELAY_ON_LEVEL);
    }
    Serial.println("OK OPEN");
    return;
  }
  if (command == "STATUS") {
    Serial.println(relayActive ? "STATUS OPEN_PULSE" : "STATUS LOCKED");
    return;
  }
  Serial.println("ERR UNKNOWN_COMMAND");
}

void setup() {
  Serial.begin(115200);
  digitalWrite(RELAY_GPIO, RELAY_OFF_LEVEL);
  pinMode(RELAY_GPIO, OUTPUT);

  commandBuffer.reserve(MAX_COMMAND_LENGTH);
  Serial.println("READY ACERVO-KIOSK");
}

void loop() {
  while (Serial.available() > 0) {
    const char character = static_cast<char>(Serial.read());
    if (character == '\n') {
      processCommand(commandBuffer);
      commandBuffer = "";
    } else if (character != '\r') {
      if (commandBuffer.length() < MAX_COMMAND_LENGTH) {
        commandBuffer += character;
      } else {
        commandBuffer = "";
        Serial.println("ERR COMMAND_TOO_LONG");
      }
    }
  }

  if (relayActive && static_cast<uint32_t>(millis() - relayStartedAt) >= UNLOCK_PULSE_MS) {
    digitalWrite(RELAY_GPIO, RELAY_OFF_LEVEL);
    relayActive = false;
    Serial.println("LOCKED");
  }
}