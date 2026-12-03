#include <cassert>
#include <cmath>
#include <string>
#include "ControleESP32.ino"

void send(const std::string& message) {
  for (char byte : message) commandSerial.input.push_back(byte);
  loop();
}

void measure() {
  testClock += 100;
  loop();
}

void checkPulses(int left, int right) {
  const auto duty = [](int pulse) { return (pulse * 65536u + 10000u) / 20000u; };
#if TEST_CORE_VERSION >= 3
  assert(testDuty[13] == duty(left) && testDuty[14] == duty(right));
#else
  assert(testDuty[0] == duty(left) && testDuty[1] == duty(right));
#endif
}

int main(int argc, char** argv) {
  const std::string scenario = argc > 1 ? argv[1] : "motors";
  if (scenario == "oled_failed") display.initialize = false;
  if (scenario == "pwm_failed") {
    testPwmFailures[1] = testPwmFailures[14] = true;
  }
  setup();
  assert(!configured && !ready && !window.active());
  assert(testPwmCalls == 0);
  assert(commandSerial.baud == 115200);
#if ECO_SERIAL_USB
  assert(&commandSerial == &Serial);
#else
  assert(commandSerial.rxPin == 16 && commandSerial.txPin == 17);
#endif
  assert(Wire.sda == 23 && Wire.scl == 22);
  assert(testPinModes[21] == OUTPUT && testPinModes[19] == INPUT);
  assert(testPinModes[35] == INPUT && testPinModes[32] == INPUT);
  send("w\n");
  assert(currentCommand == 's');

  const bool oled = scenario == "oled" || scenario == "oled_failed";
  const std::string configuration = oled ? "CONFIG:OLED:1\n" : "CONFIG:MOTORES:1\n";
  send(configuration.substr(0, 8));
  assert(!configured);
  send(configuration.substr(8));
  if (scenario == "oled_failed" || scenario == "pwm_failed") {
    assert(!ready && !configured);
    assert(!testPwmAttached[13] && !testPwmAttached[14]);
    assert(commandSerial.output.find(scenario == "oled_failed" ? "ERROR:OLED" : "ERROR:PWM") != std::string::npos);
    return 0;
  }
  assert(configured);
  const uint32_t preparation = configuredAt;
  send(configuration);
  assert(configuredAt == preparation);
  if (!oled) {
    assert(!ready);
    checkPulses(1000, 1000);
    testClock = preparation + 3000;
    loop();
  }
  assert(ready && !window.active());
  assert(commandSerial.output.find("READY\n") != std::string::npos);

  // Nenhum eco: não ativa e não bloqueia indefinidamente.
  const uint32_t before = micros();
  sensors.measure();
  assert(micros() - before <= 30020);
  for (float distance : sensors.distances) assert(distance < 0);

  // Ecos simultâneos, inclusive sensores 2/3 terminando antes do sensor 1.
  testPerPinEcho = true;
  testEchoDurations[19] = 1800;
  testEchoDurations[35] = 700;
  testEchoDurations[32] = 1200;
  measure();
  assert(testTriggerWidthUs == 10);
  assert(std::fabs(sensors.distances[1] - 12.005f) < .02f);
  assert(std::fabs(sensors.distances[2] - 20.58f) < .02f);
  assert(window.active());
  const uint32_t activatedAt = millis();
  for (int pin : {19, 35, 32}) testEchoDurations[pin] = 0;

  send("a\n");
  for (int i = 0; i < 25; ++i) { testClock += 20; loop(); }
  assert(currentCommand == 'a');
  if (!oled) checkPulses(1300, 1000);
  send("d\n");
  for (int i = 0; i < 25; ++i) { testClock += 20; loop(); }
  if (!oled) checkPulses(1000, 1300);
  send("w\n");
  for (int i = 0; i < 25; ++i) { testClock += 20; loop(); }
  if (!oled) checkPulses(1300, 1300);

  // O Python reenvia durante a retenção. Repetições não reiniciam a rampa
  // nem fazem o firmware parar após um segundo por conta própria.
  for (int i = 0; i < 12; ++i) {
    testClock += 100;
    send("w\n");
    assert(currentCommand == 'w');
    if (!oled) checkPulses(1300, 1300);
  }
  send("s\n");
  assert(window.active() && currentCommand == 's');
  if (!oled) checkPulses(1000, 1000);
  send("w\n");
  testClock = lastCommandAt + 3000;
  loop();
  assert(currentCommand == 's' && window.active());
  assert(commandSerial.output.find("TIMEOUT:s") != std::string::npos);
  if (!oled) checkPulses(1000, 1000);

  // Movimento e leituras contínuas não renovam os 30 segundos.
  testEchoDurations[32] = 700;
  testClock = activatedAt + 29000;
  send("w\n");
  assert(window.active());
  testClock = activatedAt + 30000;
  commandSerial.output.clear();
  loop();
  assert(!window.active() && currentCommand == 's');
  assert(commandSerial.output.find("INICIAR:0") != std::string::npos);
  assert(commandSerial.output.find("INICIAR:1") == std::string::npos);
  measure();
  assert(window.active());
  send("w\n");
  send(std::string(50, 'x') + "\ns\r\n");
  assert(currentCommand == 's');
  assert(commandSerial.output.find("ERROR:COMANDO_INVALIDO") != std::string::npos);
  assert(commandSerial.output.find("CMD_OK:s") != std::string::npos);
  if (oled) assert(testPwmCalls == 0);
  else checkPulses(1000, 1000);

  // Trocar para OLED deve remover os sinais PWM dos dois ESCs.
  send("CONFIG:OLED:1\n");
  assert(ready && oledOnly);
  assert(window.active() == oled);  // Repetição do mesmo modo preserva a janela.
  assert(!testPwmAttached[13] && !testPwmAttached[14]);
  assert(display.shown.find("Dist") != std::string::npos);
}
