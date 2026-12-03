#pragma once
#include <Arduino.h>
#include <esp_arduino_version.h>

class Motors {
 public:
  void idlePins() {
    for (uint8_t pin : pins_) {
      pinMode(pin, OUTPUT);
      digitalWrite(pin, LOW);
    }
  }

  bool begin() {
    bool success = true;
    for (uint8_t i = 0; i < 2; ++i) {
#if ESP_ARDUINO_VERSION_MAJOR >= 3
      const bool attached = ledcAttach(pins_[i], 50, 16);
#else
      const bool attached = ledcSetup(i, 50, 16) > 0;
      if (attached) ledcAttachPin(pins_[i], i);
#endif
      attached_[i] = attached;
      success = success && attached;
    }
    if (!success) {
      end();
      return false;
    }
    enabled_ = true;
    stop();
    return true;
  }

  void end() {
    stop();
    for (uint8_t i = 0; i < 2; ++i) {
      if (!attached_[i]) continue;
#if ESP_ARDUINO_VERSION_MAJOR >= 3
      ledcDetach(pins_[i]);
#else
      ledcDetachPin(pins_[i]);
#endif
      attached_[i] = false;
    }
    enabled_ = false;
    idlePins();
  }

  void stop() {
    current_[0] = current_[1] = target_[0] = target_[1] = 1000;
    if (enabled_) write();
  }

  void command(char command) {
    if (command == 's') {
      stop();
      return;
    }
    // Mesma potência de referência anterior: 30%, pulso de 1300 us.
    target_[0] = (command == 'a' || command == 'w') ? 1300 : 1000;
    target_[1] = (command == 'd' || command == 'w') ? 1300 : 1000;
  }

  void tick(uint32_t now) {
    if (!enabled_ || static_cast<uint32_t>(now - lastRamp_) < 20) return;
    lastRamp_ = now;
    bool changed = false;
    for (int i = 0; i < 2; ++i) {
      if (current_[i] == target_[i]) continue;
      changed = true;
      current_[i] += current_[i] < target_[i] ? min(15, target_[i] - current_[i])
                                           : -min(15, current_[i] - target_[i]);
    }
    if (changed) write();
  }

 private:
  void write() {
    for (uint8_t i = 0; i < 2; ++i) {
      const uint32_t duty = (static_cast<uint32_t>(current_[i]) * 65536u + 10000u) / 20000u;
#if ESP_ARDUINO_VERSION_MAJOR >= 3
      ledcWrite(pins_[i], duty);
#else
      ledcWrite(i, duty);
#endif
    }
  }
  // Sinais dos ESCs: motor esquerdo no GPIO13, direito no GPIO14.
  const uint8_t pins_[2] = {13, 14};
  bool enabled_ = false;
  bool attached_[2] = {};
  int current_[2] = {1000, 1000};
  int target_[2] = {1000, 1000};
  uint32_t lastRamp_ = 0;
};
