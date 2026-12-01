#include <cassert>
#include <initializer_list>
#include <limits>
#include "RecognitionWindow.h"

int main() {
  RecognitionWindow window;
  assert(!window.active());
  for (float distance : {-1.0f, 0.0f, 15.0f, 20.0f,
                         std::numeric_limits<float>::quiet_NaN()}) {
    assert(!window.update(100, distance));
    assert(!window.active());
  }
  assert(window.update(100, 14.9f));
  assert(window.active());
  // Novos ecos não renovam o prazo. Nenhum comando/detecção participa do timer.
  assert(!window.update(20000, 5.0f));
  assert(!window.update(30099, 5.0f));
  assert(window.active());
  assert(window.update(30100, 5.0f));
  assert(!window.active());
  // A leitura recebida ao expirar não abre duas transições no mesmo ciclo.
  assert(!window.update(30101));
  assert(window.update(30200, 5.0f));
  assert(window.active());
  // Ausência de novos ecos não cancela a janela, nem impede sua expiração.
  assert(!window.update(60199));
  assert(window.update(60200));
  assert(!window.update(90000));

  RecognitionWindow rollover;
  const uint32_t start = UINT32_MAX - 10000;
  assert(rollover.update(start, 10.0f));
  assert(!rollover.update(start + uint32_t{29999}));
  assert(rollover.active());
  assert(rollover.update(start + uint32_t{30000}));
  assert(!rollover.active());
}
