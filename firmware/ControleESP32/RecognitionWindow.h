#pragma once
#include <stdint.h>

// Lógica independente de sensores, UART e PWM. A ESP32 é dona do timer.
class RecognitionWindow {
 public:
  enum class State { WaitingForUltrasound, RecognitionActive };
  static constexpr uint32_t DurationMs = 30000;
  static constexpr float TriggerDistanceCm = 15.0f;

  State state() const { return state_; }
  bool active() const { return state_ == State::RecognitionActive; }

  // Chamar a cada loop com millis(). Passar distância SOMENTE quando houver
  // uma leitura nova; -1 representa ausência de leitura válida.
  // Retorna true quando o estado muda. Ao expirar, o chamador deve parar os
  // motores e comunicar a espera, antes de processar uma leitura posterior.
  bool update(uint32_t now, float newDistanceCm = -1.0f) {
    if (active()) {
      if (static_cast<uint32_t>(now - startedAt_) >= DurationMs) {
        state_ = State::WaitingForUltrasound;
        return true;
      }
      return false;  // Leituras durante a janela não renovam seu prazo.
    }
    if (newDistanceCm > 0.0f && newDistanceCm < TriggerDistanceCm) {
      startedAt_ = now;
      state_ = State::RecognitionActive;
      return true;
    }
    return false;
  }

 private:
  State state_ = State::WaitingForUltrasound;
  uint32_t startedAt_ = 0;
};
