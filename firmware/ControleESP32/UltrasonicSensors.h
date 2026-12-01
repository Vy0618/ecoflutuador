#pragma once
#include <Arduino.h>

class UltrasonicSensors {
 public:
  void begin() {
    pinMode(21, OUTPUT);
    digitalWrite(21, LOW);
    for (uint8_t pin : pins_) pinMode(pin, INPUT);
  }

  // TRIG compartilhado: os três ECHOs precisam ser acompanhados juntos.
  // Uma única espera limitada a 30 ms, inclusive quando não há nenhum eco.
  float measure() {
    bool rising[3] = {}, finished[3] = {}, waitLow[3];
    uint32_t starts[3] = {};
    for (int i = 0; i < 3; ++i) {
      distances[i] = -1.0f;
      waitLow[i] = digitalRead(pins_[i]) == HIGH;
    }
    digitalWrite(21, LOW);
    delayMicroseconds(2);
    digitalWrite(21, HIGH);
    delayMicroseconds(10);
    digitalWrite(21, LOW);
    const uint32_t started = micros();
    int pending = 3;
    while (pending && static_cast<uint32_t>(micros() - started) < 30000) {
      const uint32_t now = micros();
      for (int i = 0; i < 3; ++i) {
        if (finished[i]) continue;
        const bool high = digitalRead(pins_[i]) == HIGH;
        if (waitLow[i]) {
          if (!high) waitLow[i] = false;
        } else if (!rising[i] && high) {
          starts[i] = now;
          rising[i] = true;
        } else if (rising[i] && !high) {
          const uint32_t duration = now - starts[i];
          if (duration > 0) distances[i] = duration * 0.01715f;
          finished[i] = true;
          --pending;
        }
      }
      if (pending) delayMicroseconds(1);
    }
    float nearest = -1.0f;
    for (float distance : distances) {
      if (distance > 0 && (nearest < 0 || distance < nearest)) nearest = distance;
    }
    return nearest;
  }

  float distances[3] = {-1, -1, -1};

 private:
  const uint8_t pins_[3] = {19, 35, 32};
};
