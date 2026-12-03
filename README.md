# EcoFlutuador

## 1. Introdução

O EcoFlutuador é uma embarcação destinada a localizar garrafas flutuantes e conduzi-las até uma rede de coleta.
A Raspberry Pi 5 analisa imagens de uma câmera USB com SSD MobileNet V3 ou YOLO.
A ESP32 lê três sensores ultrassônicos e controla dois motores por ESCs.
O reconhecimento é autorizado pela proximidade e permanece ativo por 30 segundos.
O objetivo é operar com intervenção humana mínima e código simples, dividido por responsabilidade.
O fluxo está implementado e testado em software; a validação física do protótipo ainda está pendente.

## 2. Recursos utilizados

| Recurso | Utilização |
|---|---|
| Raspberry Pi 5 e câmera USB | Captura de imagens e reconhecimento |
| ESP32-WROOM-32 e três HC-SR04 | Ativação por proximidade e controle da janela |
| Dois motores brushless e dois ESCs | Propulsão e direção |
| OLED SSD1306 128 × 64 | Exibição de estado, comando e distâncias |
| Rede | Coleta passiva |
| Python, OpenCV e NumPy | Captura, execução dos modelos e processamento das detecções |
| PySerial | Comunicação UART a 115200 baud |
| PlatformIO e Arduino-ESP32 | Compilação e gravação do firmware |
| Adafruit SSD1306, GFX e BusIO | Controle do OLED e comunicação com o display |
| `threading` e `multiprocessing` | Captura e inferência separadas do controle serial |
| `unittest` e simulação C++ | Testes sem acionar hardware |

As dependências Python estão em [`requirements.txt`](requirements.txt). As do firmware estão em [`platformio.ini`](firmware/ControleESP32/platformio.ini).

Os modelos executam em **CPU**, sem CUDA, NVIDIA, PyTorch ou Ultralytics:

- **SSD MobileNet V3:** `models/ssd_ecoflutuador/`; classes atuais: `bottle` e `cell phone` para testes.
- **YOLO ONNX:** `models/yolo_ecoflutuador/models/`; classe selecionada: `bottle`.

O [`config.json`](config.json) centraliza câmera, caminhos, detector e navegação. É carregado automaticamente da raiz do projeto. Caminhos relativos são resolvidos pela pasta do JSON; argumentos explícitos prevalecem sobre seus valores. Apenas o detector selecionado é carregado.

## 3. Tabela de portas e conexões

| Origem | Destino | Função |
|---|---|---|
| Raspberry GPIO14/TX — pino físico 8 | ESP32 GPIO16/RX2 | Comandos UART |
| Raspberry GPIO15/RX — pino físico 10 | ESP32 GPIO17/TX2 | Respostas UART |
| Raspberry GND — por exemplo, pino físico 6 | ESP32 GND | Referência elétrica comum |
| ESP32 GPIO21 | TRIG dos três HC-SR04 | Disparo compartilhado |
| ECHO do HC-SR04 1 | ESP32 GPIO19 | Distância 1 |
| ECHO do HC-SR04 2 | ESP32 GPIO35 | Distância 2 |
| ECHO do HC-SR04 3 | ESP32 GPIO32 | Distância 3 |
| ESP32 GPIO13 | Sinal do ESC esquerdo | PWM do motor esquerdo |
| ESP32 GPIO14 | Sinal do ESC direito | PWM do motor direito |
| ESP32 GPIO23 | OLED SDA | Dados I²C |
| ESP32 GPIO22 | OLED SCL | Clock I²C |
| ESP32 3V3 / GND | OLED VCC / GND | Alimentação; endereço I²C `0x3C` |
| Câmera USB | USB da Raspberry | Imagens |
| USB de dados do computador/Raspberry | USB da ESP32 | Gravação e comunicação no perfil de bancada |

Cada ECHO dos HC-SR04 exige adaptação individual de 5 V para 3,3 V; os ECHOs não devem ser unidos. Os sensores usam alimentação de 5 V. Raspberry, ESP32, sensores e referências dos ESCs precisam compartilhar GND. A alimentação de potência dos ESCs é separada dos sinais; fonte, conectores e ligações físicas devem corresponder à montagem.

O padrão do programa é `/dev/ttyAMA0`, com UART a 115200 baud. Confirme se essa porta está associada aos pinos utilizados na configuração da Raspberry. O perfil `esp32` usa UART2; `esp32-usb` usa USB/UART0 para bancada.

## 4. Comandos úteis

Raspberry Pi e laptop Linux usam o mesmo `object-ident.py` e o mesmo
[`config.json`](config.json). Em ambos os casos, a comunicação com a ESP32 é
serial a 115200 baud: pelos GPIOs na Raspberry ou pelo USB no laptop.

Execute os comandos na raiz do projeto. Prepare o ambiente no equipamento que
executará o reconhecimento e mantenha-o ativado:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Selecione a câmera em `config.json`:

```json
"camera": {
  "device_index": 0,
  "width": 640,
  "height": 480,
  "fps": 30
}
```

`device_index` depende da numeração do sistema. Comece com `0` para uma única
webcam na Raspberry ou a câmera integrada do laptop. Uma câmera externa pode
usar `1`, `2` ou outro índice; confira a imagem. `--camera-index 1` substitui
esse valor apenas naquela execução.

### 4.1 Integrado com a Raspberry Pi — serial pelos GPIOs

A câmera fica conectada à Raspberry, que executa reconhecimento e navegação.
A ESP32 usa o firmware **`esp32`**, recebendo comandos pela UART2 nos GPIOs 16/17.
As ligações estão na tabela da seção 3. A porta operacional dos exemplos é
`/dev/ttyAMA0`; confirme o mapeamento da UART na Raspberry.

**Compilar e gravar a ESP32:** execute no equipamento conectado à placa por USB.
Substitua `/dev/ttyUSB0` pela porta indicada na listagem.

```bash
pio device list
pio run -d firmware/ControleESP32 -e esp32
pio run -d firmware/ControleESP32 -e esp32 -t upload --upload-port /dev/ttyUSB0
```

A porta USB acima serve para gravação. Durante a operação deste perfil, os
comandos chegam pela UART2 ligada à Raspberry.

**Executar na Raspberry com SSD e motores:**

```bash
python object-ident.py --detector ssd_mobilenet --serial-port /dev/ttyAMA0 --output motors
```

**Executar com YOLO e motores:**

```bash
python object-ident.py --detector yolo --serial-port /dev/ttyAMA0 --output motors
```

**Executar sem janela, por SSH:**

```bash
python object-ident.py --serial-port /dev/ttyAMA0 --output motors --no-display
```

**Testar comandos e retenção no OLED, sem PWM nos motores:**

```bash
python object-ident.py --serial-port /dev/ttyAMA0 --output oled --diagnostics
```

Os modos `motors` e `oled` dependem da ativação pelos ultrassônicos.

### 4.2 ESP32 conectada ao laptop — serial pelo USB

O laptop executa reconhecimento e navegação com sua câmera integrada ou uma
webcam externa. Conecte a ESP32 ao laptop com um cabo USB de dados e use o
firmware **`esp32-usb`**. Nesse perfil, os comandos passam pelo USB/UART0 da placa.
A Raspberry não participa do teste.

**Identificar a porta, compilar e gravar a ESP32:**

```bash
python object-ident.py --list-ports
pio run -d firmware/ControleESP32 -e esp32-usb
pio run -d firmware/ControleESP32 -e esp32-usb -t upload --upload-port /dev/ttyUSB0
```

Substitua `/dev/ttyUSB0` pela porta listada; ela também pode ser `/dev/ttyACM0`.
Feche o monitor serial antes de executar o Python. Neste cenário, a mesma porta
USB é usada para gravar a placa e, depois, trocar os comandos.

**Testar comandos e retenção no OLED, sem PWM nos motores:**

```bash
python object-ident.py --serial-port /dev/ttyUSB0 --output oled --diagnostics
```

**Executar com SSD e motores:**

```bash
python object-ident.py --detector ssd_mobilenet --serial-port /dev/ttyUSB0 --output motors
```

**Executar com YOLO e motores:**

```bash
python object-ident.py --detector yolo --serial-port /dev/ttyUSB0 --output motors
```

Os ultrassônicos continuam necessários nos modos `oled` e `motors`: a ESP32
mantém a janela de reconhecimento de 30 segundos e as mesmas regras de controle.
Para voltar à ligação com a Raspberry pelos GPIOs, grave novamente o perfil
`esp32`, conforme a seção 4.1.

**Testar apenas a câmera e o reconhecimento no laptop:**

```bash
python object-ident.py --output none
python object-ident.py --output none --detector yolo
```

Esse teste não exige ESP32 nem ultrassônicos. O reconhecimento é contínuo e
não executa navegação ou retenção de comandos. Também pode ser usado na Raspberry.
Mais detalhes estão no [guia de testes no computador](docs/TESTES_NO_COMPUTADOR.md).

**Opções e verificações comuns aos dois cenários:**

| Opção adicional | Efeito |
|---|---|
| `--camera-index 1` | Selecionar outra câmera nesta execução |
| `--duration 20` | Encerrar após 20 segundos |
| `--no-display` | Executar sem janela |
| `--diagnostics` | Mostrar tempos, associação do alvo e retenção nos modos `oled` ou `motors` |
| `--config perfil.json` | Carregar outro JSON |
| `--help` | Listar argumentos |

O diagnóstico informa o prazo configurado, o tempo da inferência, a associação
do alvo, imagens rejeitadas por idade e mudanças de comando. As caixas na imagem
mostram detecções do modelo, inclusive as não aceitas para controlar o movimento.

Para conferir configuração e caminhos, sem abrir hardware:

```bash
python object-ident.py --check-config
python object-ident.py --detector yolo --check-config
```

Para executar os testes de software, sem acionar hardware:

```bash
python scripts/test_new_version.py
```

A simulação do firmware requer `g++`. Os testes históricos estão preservados em
`tests/legacy/`, fora da descoberta padrão.

Para encerrar: **Ctrl+C**, **Q**, **Esc** ou fechar a janela. Nos modos com ESP32,
o programa solicita parada antes de fechar a serial.

## 5. Funcionamento atual

```mermaid
flowchart TD
    A[Carregar JSON e configurar ESP32] --> B[Aguardando ultrassom: motores parados e inferência inativa]
    B -->|Nova leitura válida abaixo de 15 cm| C[Reconhecimento ativo por 30 segundos]
    C --> D[Modelo selecionado detecta o alvo]
    D --> E{Resultado}
    E -->|Alvo acima da linha inferior| F[Calcular direção pela posição da caixa]
    E -->|Perda do alvo| G[Manter último comando até 1 segundo desde a última detecção]
    G -->|Prazo vencido| H[Parar somente os motores]
    E -->|Centro alcançou a linha inferior| I[Registrar chegada e solicitar parada]
    F --> J{Janela de 30 segundos terminou?}
    H --> J
    I --> J
    J -->|Não| D
    J -->|Sim| B
```

| Responsável | Comportamento |
|---|---|
| ESP32 | Mede os sensores, controla os 30 segundos e executa os comandos |
| Câmera | Captura em thread própria; guarda somente o frame mais recente |
| Inferência | Um processo, um modelo e uma imagem em processamento por vez |
| Navegação | Seleciona inicialmente a maior caixa e acompanha o alvo pela proximidade do centro |
| Controle Python | Aplica os 1 segundo e mantém um único responsável pela UART |

A câmera pode mostrar vídeo enquanto aguarda o sensor, mas a inferência só começa após autorização. O modelo carrega na primeira janela e permanece carregado entre ativações. Resultados de janelas anteriores são descartados.

A imagem é dividida em três regiões horizontais:

| Posição do alvo | Comando | Ação |
|---|---|---|
| Esquerda | `d` | Motor direito |
| Centro | `w` | Ambos os motores |
| Direita | `a` | Motor esquerdo |
| Sem alvo após o prazo, chegada ou janela encerrada | `s` | Parada |

A linha inferior fica em **80% da altura**. Quando o centro da caixa a alcança, a chegada é registrada e a parada permanece para aquela aproximação. Três resultados consecutivos sem associação liberam a seleção de outro alvo. A chegada visual não comprova que a garrafa entrou na rede.

A ESP32 não prolonga a janela por receber movimentos ou novas leituras. Ao terminar os 30 segundos, para e aguarda outra leitura válida; o objeto pode continuar próximo. O Python não cria um segundo temporizador para essa janela.

A falta de detecção não encerra o reconhecimento. O controle solicita ciclos de 20 ms e reenvia comandos a cada 100 ms, sem esperar `CMD_OK`. Resultados repetidos ou vazios não renovam os 1 segundo. O watchdog da ESP32 para os motores após três segundos sem comando válido, sem cancelar a janela.

O controle consome o resultado disponível antes de enviar o comando de cada
ciclo, revalidando a autorização da ESP32 antes do envio. Isso evita enviar uma
parada por prazo vencido imediatamente antes de consumir uma nova detecção
válida já disponível. O prazo de 1 segundo pertence ao Python; não é enviado
como configuração ao firmware.

Os tempos dependem do processamento e da comunicação: inferências com intervalos maiores que 1 segundo podem provocar pausas entre resultados. Erros explícitos de câmera, modelo, configuração ou UART são apresentados com solicitação de parada.

**Estado da validação:** ambos os modelos executaram em CPU com imagem sintética; os testes de software passaram e o firmware compilou nos perfis UART2 e USB. O comportamento físico e a precisão em ambiente marítimo ainda precisam ser verificados. O histórico da reconstrução está em [NOVA_VERSAO.md](docs/NOVA_VERSAO.md).

O [relatório de validação e roteiro físico](docs/VALIDACAO_NOVA_VERSAO.md) registra a validação anterior e o roteiro físico e os critérios para conferir o protótipo.

A [revisão atual de arquitetura e temporização](docs/REVISAO_ATUAL.md) registra as correções e a retenção de um segundo.
