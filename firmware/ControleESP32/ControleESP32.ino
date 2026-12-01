#include <Arduino.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include <string.h>
#include "RecognitionWindow.h"
#include "UltrasonicSensors.h"
#include "Motors.h"

#ifndef ECO_SERIAL_USB
#define ECO_SERIAL_USB 0
#endif
#if ECO_SERIAL_USB
auto& commandSerial = Serial;
#else
auto& commandSerial = Serial2;
#endif

RecognitionWindow window;
UltrasonicSensors sensors;
Motors motors;
Adafruit_SSD1306 display(128, 64, &Wire, -1);
bool displayAvailable = false;
bool configured = false;
bool ready = false;
bool oledOnly = true;
char currentCommand = 's';
uint32_t configuredAt = 0;
uint32_t lastCommandAt = 0;
uint32_t lastMeasurementAt = 0;
uint32_t lastDisplayAt = 0;
constexpr uint32_t ArmingMs = 3000;
constexpr uint32_t WatchdogMs = 3000;

void stopMotors() {
  currentCommand = 's';
  motors.stop();
}

void reportState() {
  commandSerial.println(window.active() ? "INICIAR:1" : "INICIAR:0");
}

void updateWindow(float distance = -1.0f) {
  if (!ready) return;
  if (window.update(millis(), distance)) {
    if (!window.active()) stopMotors();
    reportState();
  }
}

void configure(bool requestOled) {
  if (currentCommand != 's') {
    stopMotors();
    commandSerial.println("ERROR:CONFIG_EM_MOVIMENTO");
    return;
  }
  // Configuração repetida não reinicia preparação nem janela de reconhecimento.
  if (!configured || requestOled != oledOnly) {
    motors.end();
    window = RecognitionWindow();
    ready = configured = false;
    oledOnly = requestOled;
    if (oledOnly ? !displayAvailable : !motors.begin()) {
      commandSerial.println(oledOnly ? "ERROR:OLED" : "ERROR:PWM");
      return;
    }
    configured = true;
    configuredAt = millis();
    ready = oledOnly;
  }
  commandSerial.println(oledOnly ? "CONFIG_OK:OLED:1" : "CONFIG_OK:MOTORES:1");
  commandSerial.println(ready ? "READY" : "ARMING");
  reportState();
}

void handleLine(const char* line) {
  // O tempo pode vencer enquanto uma linha é recebida.
  updateWindow();
  if (strcmp(line, "CONFIG:MOTORES:1") == 0) {
    configure(false);
  } else if (strcmp(line, "CONFIG:OLED:1") == 0) {
    configure(true);
  } else if (strlen(line) == 1 && strchr("awds", line[0])) {
    const char command = line[0];
    if (command != 's' && (!ready || !window.active())) {
      stopMotors();
      reportState();
      return;
    }
    currentCommand = command;
    lastCommandAt = millis();
    if (!oledOnly || command == 's') motors.command(command);
    commandSerial.print("CMD_OK:");
    commandSerial.println(command);
  } else {
    stopMotors();
    commandSerial.println("ERROR:COMANDO_INVALIDO");
  }
}

void readCommands() {
  static char line[32];
  static uint8_t length = 0;
  static bool invalid = false;
  for (int count = 0; count < 64 && commandSerial.available(); ++count) {
    const char byte = static_cast<char>(commandSerial.read());
    if (byte == '\r') continue;
    if (byte == '\n') {
      line[length] = '\0';
      if (invalid) {
        stopMotors();
        commandSerial.println("ERROR:COMANDO_INVALIDO");
      } else if (length) {
        handleLine(line);
      }
      length = 0;
      invalid = false;
    } else if (!invalid && byte != '\0' && length < sizeof(line) - 1) {
      line[length++] = byte;
    } else {
      invalid = true;
    }
  }
}

void updateDisplay() {
  if (!displayAvailable) return;
  display.clearDisplay();
  display.setCursor(0, 0);
  display.setTextSize(1);
  display.println(window.active() ? "RECONHECIMENTO ATIVO" : "AGUARDANDO ULTRASSOM");
  display.print("CMD: ");
  display.println(currentCommand);
  for (int i = 0; i < 3; ++i) {
    display.print("Dist");
    display.print(i + 1);
    display.print(": ");
    if (sensors.distances[i] > 0) {
      display.print(sensors.distances[i], 1);
      display.println(" cm");
    } else {
      display.println("sem eco");
    }
  }
  display.display();
}

void setup() {
  motors.idlePins();
  Serial.begin(115200);
#if !ECO_SERIAL_USB
  commandSerial.begin(115200, SERIAL_8N1, 16, 17);
#endif
  sensors.begin();
  Wire.begin(23, 22);
  displayAvailable = display.begin(SSD1306_SWITCHCAPVCC, 0x3C, true, false);
  if (displayAvailable) {
    display.setTextColor(SSD1306_WHITE);
    display.setTextWrap(false);
    updateDisplay();
  }
  commandSerial.println("CONFIG_REQUIRED");
}

void loop() {
  if (configured && !ready && static_cast<uint32_t>(millis() - configuredAt) >= ArmingMs) {
    ready = true;
    commandSerial.println("READY");
    reportState();
  }
  const bool wasActive = window.active();
  updateWindow();
  readCommands();
  // Ao expirar, publica primeiro a espera. Só outra leitura pode reativar.
  const bool expired = wasActive && !window.active();
  if (!expired && static_cast<uint32_t>(millis() - lastMeasurementAt) >= 100) {
    lastMeasurementAt = millis();
    const float distance = sensors.measure();
    updateWindow(distance);
  }
  if (currentCommand != 's' && static_cast<uint32_t>(millis() - lastCommandAt) >= WatchdogMs) {
    stopMotors();
    commandSerial.println("TIMEOUT:s");
  }
  if (ready && !oledOnly) motors.tick(millis());
  if (static_cast<uint32_t>(millis() - lastDisplayAt) >= 200) {
    lastDisplayAt = millis();
    updateDisplay();
  }
}
