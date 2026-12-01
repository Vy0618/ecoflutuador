# EcoFlutuador V4.1 — Reconhecimento de garrafas e navegação

## Introdução ao projeto

O EcoFlutuador usa uma câmera para localizar garrafas e orientar a embarcação
até a região de coleta passiva pela rede. O computador ou a Raspberry Pi 5
executa o reconhecimento com SSD MobileNet V3 ou com o YOLO treinado do projeto
e escolhe o comando de movimento.
A ESP32-WROOM-32 recebe esse comando e controla os motores brushless por ESCs.
A tela OLED SSD1306 mostra os comandos e as distâncias medidas pelos sensores.

O V4.1 é o projeto principal, iniciado por `object-ident.py` na raiz do repositório.
Os módulos Python ficam no pacote `ecoflutuador/`. Na montagem final,
a câmera USB fica conectada à Raspberry Pi 5. Captura, inferência e controle
serial têm responsabilidades separadas. A câmera pode mostrar vídeo enquanto os motores aguardam o sensor. Uma distância válida
menor que 15 cm libera a inferência e os movimentos. A janela permanece ativa por 30 segundos fixos; após 200 ms sem nova detecção,
somente os motores param. Ao terminar a janela, aguarda outra leitura do sensor.
Sem serial, o programa executa visão e decisões sem acionar a ESP32.

As instruções de instalação, setup e testes estão em
[Setup e testes](#setup-e-testes--ecoflutuador-v41).

Para estudar os arquivos e a comunicação serial, consulte o
[guia de estudo do código](docs/guias/estudo_do_codigo.md).

## Bibliotecas utilizadas

### Programa Python

| Dependência | Uso | Restrição no `requirements.txt` |
|---|---|---|
| `opencv-python` | Webcam, SSD e YOLO ONNX via `cv2.dnn`, desenho e janela | `>=4.14,<5` |
| `numpy` | Arrays de imagem e dados da inferência | `>=1.24,<3` |
| `pyserial` | Comunicação serial com a ESP32 | `>=3.5,<4` |
| `platformio` | Compilação e gravação do firmware | `>=6.1.19,<7` |

O único arquivo de dependências Python é o `requirements.txt` da raiz.
O YOLO usa um arquivo ONNX executado pelo OpenCV em CPU. A instalação não
inclui PyTorch, Ultralytics, CUDA nem bibliotecas NVIDIA.
O ambiente local de desenvolvimento usa Python 3.12. Na Raspberry, use um
sistema 64 bits (aarch64) e um Python compatível com os pacotes listados.
A biblioteca padrão fornece `multiprocessing`, `threading`, `queue`, `dataclasses`,
`json`, `logging`, `argparse`, `pathlib`, `time` e `unittest`, entre outros módulos.
O SSD em formato TensorFlow também é executado pelo OpenCV e não requer
o pacote Python TensorFlow.

### Firmware e ferramentas

| Biblioteca ou ferramenta | Uso |
|---|---|
| Arduino-ESP32 | UART, temporização, leitura simultânea dos três HC-SR04 e PWM LEDC dos ESCs |
| `Wire` | Barramento I²C do OLED; acompanha o core Arduino |
| Adafruit SSD1306 | Controle da tela 128×64 |
| Adafruit GFX Library | Texto e desenho na tela |
| Adafruit BusIO | Dependência das bibliotecas Adafruit |
| Arduino IDE ou PlatformIO | Compilação e gravação da ESP32 |
| `unittest` e `g++` | Testes Python e simulação nativa do firmware |

A compilação foi validada com Espressif32 7.0.1 e Arduino-ESP32 2.0.17.
O código contempla as APIs 2.x e 3.x; o caminho 3.x foi exercitado na simulação.

## Fluxos e funcionamento

Há dois estados normais:

```mermaid
stateDiagram-v2
    [*] --> AguardandoUltrassom
    AguardandoUltrassom --> ReconhecimentoAtivo: INICIAR:1
    ReconhecimentoAtivo --> AguardandoUltrassom: INICIAR:0 após 30 s
```

A ESP32 é a única responsável pelos 30 segundos. Comandos dos motores e
leituras adicionais dos sensores não renovam esse prazo. Após o vencimento,
ela para e aguarda uma nova leitura válida abaixo de 15 cm em qualquer sensor.

Durante a espera, a câmera pode mostrar vídeo, mas o modelo não processa frames.
Na primeira ativação, carrega-se o detector escolhido por `--detector`. Ele fica
carregado para as próximas janelas, processando frames apenas quando autorizado.
O carregamento inicial faz parte da primeira janela de 30 s.

Cada resultado novo com alvo atualiza a direção. Uma perda breve mantém o
último comando por **200 ms desde a conclusão da última detecção**, conforme
`navigation.target_hold_ms`. Reenvios, resultados vazios e frames repetidos
não renovam esse prazo. Ao vencer, somente os motores param; o reconhecimento
continua até acabar a janela. Se aparecer outro alvo, os motores podem retomar.

O **centro da bounding box** atingindo ou atravessando a linha inferior marca o
objetivo como detectado: a tela mostra `OBJETIVO DETECTADO`, o log recebe
`objeto_detectado` e os motores param. Isso é uma confirmação visual, não um
sensor de coleta física. A janela de reconhecimento continua aberta.

| Módulo | Responsabilidade |
|---|---|
| `object-ident.py` | Argumentos, config.json, desenho e imagem estática |
| `ecoflutuador/runtime.py` | Câmera, janela e entrega dos frames quando ativo |
| `ecoflutuador/inference.py` | Um único processo do modelo, uma imagem por vez |
| `ecoflutuador/navigation.py` | Selecionar alvo e calcular direção pela caixa |
| `ecoflutuador/control.py` | Tolerância de 200 ms e único escritor da UART |
| `ecoflutuador/esp32_link.py` | Configuração da ESP32, envio e respostas seriais |
| `firmware/ControleESP32/ControleESP32.ino` | Ultrassons, janela fixa e PWM |

Não há rearme por perda do alvo, reconexão automática, supervisores de reinício
do modelo ou câmera, nem limite extra de idade de resultado. Cada resultado
precisa ser de um frame novo, capturado na janela atual. A inferência fica em
processo separado para não bloquear o envio dos comandos.

O controle transmite o comando atual a cada 100 ms durante a janela, inclusive
`s` quando não há alvo. Mantêm-se as confirmações da serial, a parada ao fechar
o programa e o watchdog de 3 s na ESP32. `TIMEOUT:s` informa uma parada dos
motores; não encerra o reconhecimento. Erros reais de porta, configuração ou
modelo são informados, sem tentativas automáticas de reconexão.

O perfil solicita inferências a cada 100 ms. Se a Raspberry não produzir uma
nova detecção em 200 ms, os motores podem parar entre resultados; o programa
continua ativo. A duração real precisa ser medida no protótipo.

## Hardware utilizado

| Componente | Função |
|---|---|
| Raspberry Pi 5 | Executar o reconhecimento e a decisão na embarcação |
| Computador | Desenvolver e testar o reconhecimento e a comunicação USB |
| Câmera USB | Fornecer as imagens ao computador ou à Raspberry |
| ESP32-WROOM-32 | Receber comandos e controlar os ESCs ou a tela OLED |
| Dois motores brushless | Propulsão e correção da trajetória |
| Dois ESCs | Acionar os motores a partir dos sinais PWM da ESP32 |
| OLED SSD1306 128×64, I²C `0x3C` | Exibir comandos no teste visual sem motores |
| Três HC-SR04 | Liberar a janela de reconhecimento e movimento pela proximidade em qualquer sensor |
| Rede de coleta | Coleta passiva na parte inferior da embarcação |
| Cabos USB, fios UART e alimentação dos ESCs | Programação, comunicação e alimentação da montagem |

A montagem final usa UART entre a Raspberry e a ESP32. No firmware, a UART2
está configurada em GPIO 16 para RX e GPIO 17 para TX, normalmente identificados
como **RX2** e **TX2** na placa. A UART0 é usada no teste por USB. A correspondência
entre GPIOs e funções UART está no
[datasheet do ESP32-WROOM-32](https://documentation.espressif.com/esp32-wroom-32_datasheet_en.html).

O motor esquerdo usa o ESC 1, com sinal no GPIO 12; o motor direito usa o ESC 2,
com sinal no GPIO 13. O OLED usa **SDA no GPIO23** e **SCL no GPIO22**,
conforme a montagem confirmada e os diagramas de hardware.
Os ESCs exigem alimentação de potência própria e referência de GND com a ESP32;
os detalhes da ligação física ainda precisam ser confirmados.

O [HC-SR04 clássico](https://cdn.sparkfun.com/datasheets/Sensors/Proximity/HCSR04.pdf)
usa alimentação de 5 V e pode entregar
[ECHO de 5 V](https://learn.adafruit.com/ultrasonic-sonar-distance-sensors/pinouts).
**Cada ECHO precisa de seu próprio divisor ou conversor de nível antes dos
GPIOs 19, 35 e 32**, que usam lógica de 3,3 V. Os ECHOs não são unidos entre si.
A fonte real dos sensores permanece pendente. O
[guia de hardware](docs/HARDWARE.md#hc-sr04-ligações-previstas) descreve as
ligações previstas; os diagramas anteriores continuam mostrando apenas os
sete jumpers Raspberry–ESP32–OLED, sem o sensor.

### Documentação de hardware

O [guia de hardware](docs/HARDWARE.md) reúne as tabelas de pinagem, todos os GPIOs
utilizados, os diagramas SVG e Mermaid e as orientações elétricas para a montagem
Raspberry Pi–ESP32–OLED. Ele distingue a numeração BCM dos pinos físicos da
Raspberry e documenta a ligação do OLED com SCL22/SDA23.

Os procedimentos de instalação, gravação e execução continuam no
[guia de testes](#setup-e-testes--ecoflutuador-v41).

## Setup e testes — EcoFlutuador V4.1

Este guia reúne a instalação, a configuração e os testes do reconhecimento,
do OLED e dos motores, no computador e na Raspberry Pi 5 com ESP32-WROOM-32.
A apresentação, o funcionamento, o hardware e as fontes estão no
[README principal](README.md).

### Conexões dos cabos

Na Raspberry, os números **GPIO/BCM** são diferentes dos números físicos do
conector. Na ESP32, os números abaixo identificam seus GPIOs.

A pinagem atual do firmware é: **TRIG21 comum, ECHOs 19/35/32, SDA23, SCL22, ESC1 no
GPIO12 e ESC2 no GPIO13**. A UART permanece em **RX2/GPIO16 e TX2/GPIO17**.
Se a montagem usa uma pinagem diferente da indicada acima, desligue a alimentação,
mova os fios conforme as tabelas abaixo e regrave o firmware usando o perfil
correspondente à sua conexão, conforme as instruções de gravação deste guia.

#### ESP32 — OLED

| ESP32 / conexão | Pino do OLED | Função |
|---|---|---|
| GPIO22 / D22 | SCL | Clock I²C |
| GPIO23 / D23 | SDA | Dados I²C |
| 3V3 | VCC | Alimentação de 3,3 V |
| Emenda de GND compartilhado | GND | Derivação 1 do cabo comum |

#### ESP32 — Três sensores ultrassônicos HC-SR04

| ESP32 / fonte / conexão | Pino do HC-SR04 | Função ou observação |
|---|---|---|
| GPIO21 | TRIG dos três sensores | Pulso de medição comum enviado pela ESP32 |
| GPIO19, **após adaptação para 3,3 V** | ECHO do sensor 1 | Resposta individual; `Dist1` no OLED |
| GPIO35, **após adaptação para 3,3 V** | ECHO do sensor 2 | Resposta individual; `Dist2` no OLED |
| GPIO32, **após adaptação para 3,3 V** | ECHO do sensor 3 | Resposta individual; `Dist3` no OLED |
| Fonte de 5 V compartilhada | VCC dos três sensores | Fonte e cabo reais: a confirmar |
| Emenda de GND compartilhado | GND dos três sensores | Derivação 2 do cabo comum |

VCC, GND e TRIG são comuns aos três sensores; cada ECHO segue separado até
seu GPIO, com adaptação individual de 5 V para 3,3 V.

#### ESP32 — ESCs

| ESP32 / conexão | ESC | Função ou observação |
|---|---|---|
| GPIO12 | Entrada de sinal do ESC 1 / motor esquerdo | PWM; identificação física do fio a confirmar |
| GPIO13 | Entrada de sinal do ESC 2 / motor direito | PWM; segundo ESC previsto no código, montagem a confirmar |
| Emenda de GND compartilhado | GND de referência do ESC informado | Derivação 3 do cabo comum |
| GND comum com a ESP32 | GND de referência do segundo ESC, se instalado | Derivação física a confirmar |

#### Raspberry Pi 5 — ESP32

| Raspberry Pi 5 | ESP32 | Função |
|---|---|---|
| GPIO14 / TX — **físico 8** | RX2 / GPIO16 | Comandos UART da Raspberry para a ESP32 |
| GPIO15 / RX — **físico 10** | TX2 / GPIO17 | Respostas UART da ESP32 para a Raspberry |
| GND — por exemplo, **físico 6** | GND comum | Pino físico efetivamente utilizado: a confirmar |

O GND entre a Raspberry e a ESP32 estabelece a referência elétrica comum dos
sinais UART de 3,3 V e o caminho de retorno da corrente desses sinais. Ele não
alimenta a ESP32. Mantenha essa referência comum mesmo com fontes separadas.

#### GNDs compartilhados

| Origem | Ligação | Destino |
|---|---|---|
| GND do OLED | Derivação 1 | Emenda comum |
| GNDs dos três HC-SR04 unidos | Derivação 2 | Mesma emenda comum |
| GND de referência do ESC informado | Derivação 3 | Mesma emenda comum |
| Emenda dos GNDs | **Um único cabo** | **Ponto de GND da montagem — destino físico a confirmar** |

Os GNDs do OLED, dos três sensores e da referência dos ESCs são unidos em uma
emenda e seguem por um único cabo.
O destino desse cabo foi descrito como
“uma porta USB”; falta confirmar se isso significa um **pino GND da ESP32** ou
o **GND de uma conexão USB**. As tabelas não pressupõem essa ligação. Todos esses
GNDs devem compartilhar a referência elétrica da ESP32 e da Raspberry.

#### ESCs — Motores e alimentação de potência

| Origem | Destino | Observação |
|---|---|---|
| Fonte/bateria dos motores | Entrada de alimentação dos ESCs | Tensão, conectores e cabos dependem dos ESCs; a confirmar |
| Saída para motor do ESC 1 | Motor brushless esquerdo | Ordem e identificação dos fios: a confirmar |
| Saída para motor do ESC 2, se instalado | Motor brushless direito | Ordem e identificação dos fios: a confirmar |

As conexões de potência dos ESCs são separadas dos fios de sinal e de referência
listados acima. Os detalhes elétricos estão em [HARDWARE.md](docs/HARDWARE.md).

#### USB e alimentação das placas

| Origem | Cabo | Destino | Função ou observação |
|---|---|---|---|
| Câmera USB | USB | Porta USB da Raspberry Pi 5 | Captura de imagens |
| Computador ou Raspberry | USB de dados | Conector USB da ESP32 | Gravação; também comunica no perfil `esp32-usb` |
| Fonte da Raspberry | Alimentação | Entrada de alimentação da Raspberry Pi 5 | Fonte e cabo reais: a confirmar |
| Fonte da ESP32 | Alimentação | Entrada de alimentação da ESP32 | Forma de alimentação real: a confirmar |

**Execute todos os comandos na raiz do projeto**, mesmo que este documento
tenha sua versão original dentro de `docs/`. A câmera é USB e o vídeo é exibido por padrão;
`--no-display` permite executar sem janela.

Na execução com `--output motors`, o comportamento atual exige a janela de
ativação do sensor para iniciar a inferência e movimentar os motores.
Sem serial, a câmera e a detecção também funcionam continuamente.

### Conteúdo

- [Conexões dos cabos](#conexões-dos-cabos)
- [Instalação](#instalação)
- [Seleção do detector](#seleção-do-detector-ssd-mobilenet-ou-yolo)
- [Execução com motores](#execução-com-motores)
- [Teste apenas do reconhecimento](#teste-apenas-do-reconhecimento)
- [Teste no computador com ESP32](#teste-no-computador-com-esp32)
- [Setup na Raspberry Pi 5 com ESP32](#setup-na-raspberry-pi-5-com-esp32)
- [Configuração do reconhecimento](#configuração-do-reconhecimento)
- [Comandos úteis](#comandos-úteis)
- [Recuperação autônoma](#recuperação-autônoma-e-validade-das-decisões)
- [Logs e acompanhamento](#logs-e-acompanhamento)
- [Validação e próximos passos](#validação-e-próximos-passos)

### Instalação

#### 1. Preparar o computador

Instale o Git e o Python 3 com suporte a ambientes virtuais. O ambiente local
validado usa Python 3.12.3. Para testar o reconhecimento ao vivo, conecte uma
câmera USB; a ESP32 só é necessária para os testes de comunicação e controle.

No Ubuntu/Debian ou Raspberry Pi OS:

```bash
sudo apt update
sudo apt install -y git python3 python3-venv python3-pip libgl1 libglib2.0-0
git --version
python3 --version
```

No Windows, instale o Git e o Python 3.12, incluindo o launcher `py`, e abra
um novo PowerShell. Confira as instalações:

```powershell
git --version
py --version
```

#### 2. Clonar o repositório

No terminal, escolha a pasta onde deseja guardar o projeto e execute:

```bash
git clone https://github.com/Vy0618/ecoflutuador.git
cd ecoflutuador
```

Os comandos acima também funcionam no PowerShell. Execute os próximos passos
nessa pasta, que contém `object-ident.py`, `config.json` e `requirements.txt`.
Os arquivos do modelo já estão versionados em `models/`; não é necessário
baixar os pesos separadamente nem instalar o pacote Python TensorFlow.

#### 3. Criar o ambiente e instalar as dependências

No Linux ou na Raspberry Pi:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
```

No Windows, em PowerShell:

```powershell
py -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pip check
```

Crie um ambiente novo em cada máquina; não copie a pasta `.venv` de outro
computador. Os comandos usam o interpretador do ambiente diretamente, sem
precisar ativá-lo.

Nos demais comandos deste guia, o Windows usa `.venv\Scripts\python.exe` no
lugar de `.venv/bin/python`, e uma porta como `COM3` no lugar de `/dev/ttyUSB0`.

#### 4. Fazer a primeira execução

Com a câmera conectada, execute no Linux ou na Raspberry Pi:

```bash
.venv/bin/python object-ident.py --duration 20
```

No Windows:

```powershell
.venv\Scripts\python.exe object-ident.py --duration 20
```

O programa abre o vídeo e executa o reconhecimento por 20 segundos, sem
precisar da ESP32. Se houver mais de uma câmera, acrescente `--camera-index 1`
para testar outro dispositivo. Em uma sessão sem interface gráfica, acrescente
`--no-display`; a câmera continua necessária.

A visualização precisa do OpenCV com suporte gráfico e de uma sessão gráfica
acessível. O mesmo `opencv-python` atende aos modos com vídeo e headless.

Para continuar com a placa, siga a instalação das ferramentas abaixo e o
[teste no computador com ESP32](#teste-no-computador-com-esp32). Para a montagem
na Raspberry com UART pelos GPIOs, siga o
[setup na Raspberry Pi 5](#setup-na-raspberry-pi-5-com-esp32).

#### Firmware e ferramentas

O PlatformIO Core está incluído no `requirements.txt` da raiz e é instalado
junto com as dependências Python. Ative o ambiente virtual para usar o `pio`:

```bash
source .venv/bin/activate
python -m pip install -r requirements.txt
.venv/bin/pio --version
```

No Windows, ative o ambiente com `.venv\Scripts\Activate.ps1` no PowerShell.
O PlatformIO baixa as ferramentas e bibliotecas Arduino/ESP32 declaradas em
`firmware/ControleESP32/platformio.ini` quando o firmware é compilado. Essas
bibliotecas não são pacotes pip.

Neste ambiente, `pio` sem caminho resolve para `/usr/bin/pio` (PlatformIO
4.3.4) e falha com `AttributeError: 'PlatformioCLI' object has no attribute
'resultcallback'`. Use `.venv/bin/pio` no Linux/Raspberry ou
`.venv\Scripts\pio.exe` no Windows. Isso seleciona a instalação funcional
sem alterar os pacotes do sistema.
Na Arduino IDE, instale o core Arduino-ESP32, selecione **ESP32 Dev Module**
e instale Adafruit SSD1306 e Adafruit GFX Library com suas dependências.

### Seleção do detector: SSD MobileNet ou YOLO

O SSD MobileNet continua como padrão. O modelo treinado em
`models/yolo_ecoflutuador/models/best (1).onnx` pode ser selecionado como alternativa,
sem alterar o firmware ou a lógica de navegação. No ambiente virtual ativo:

```bash
python -m pip install -r requirements.txt
python object-ident.py --detector yolo --serial-port /dev/ttyAMA0 --output motors
```

Para usar o SSD explicitamente:

```bash
python object-ident.py --detector ssd_mobilenet --serial-port /dev/ttyAMA0 --output motors
```

O programa carrega automaticamente o `config.json` ao lado de `config.py`,
na raiz do projeto, independentemente da pasta de onde o comando é executado.
Para escolher outro arquivo, use `--config /caminho/perfil.json`. Caminhos de
pesos e rótulos relativos são resolvidos a partir da pasta desse JSON.
As seções `ssd_mobilenet` e `yolo` fornecem os parâmetros ao detector selecionado;
o processo separado recebe a mesma configuração já validada. O evento `configuracao` no log registra o caminho
absoluto do arquivo e os parâmetros efetivamente utilizados.

A leitura acontece ao iniciar o programa. Depois de editar o JSON, reinicie a
execução para aplicar as alterações. `models/yolo_ecoflutuador/config.example.json`
é apenas um exemplo e não é carregado pelo programa principal. Ao integrar os
módulos em outro programa, use `create_detector(load_config())`; instanciar
`YoloDetector()` diretamente usa os padrões do construtor, sem ler o JSON.

O argumento `--detector` prevalece sobre o campo `detector` do `config.json`.
Sem esse campo nem argumento, configurações antigas continuam usando SSD.
Somente os arquivos do modelo selecionado são exigidos. Os dois detectores
executam pelo OpenCV em CPU; `requirements.txt` não inclui PyTorch,
Ultralytics nem pacotes CUDA/NVIDIA. O arquivo `.pt` foi preservado apenas como
checkpoint de origem e não é carregado pelo programa.

A seção `yolo` do JSON define `model_path` (relativo ao arquivo de configuração),
`labels_path`, `confidence_threshold`, `image_size`, `device` e
`detection_types`. `device` deve ser `cpu`. O ONNX incluído foi exportado com
entrada fixa de 320×320; outro tamanho exige um ONNX exportado para esse tamanho. O perfil
incluído usa CPU, entrada de 320 pixels, confiança mínima de 0,45 e somente
`bottle`. As classes selecionadas são conferidas com os nomes dos pesos;
`cell phone` pertence ao perfil SSD e não deve ser copiada para este YOLO.

O YOLO recebe o frame BGR original, redimensiona com padding para preservar
a proporção e restaura as caixas para a imagem recebida; o redimensionamento da seção
`image_processing` permanece específico do fluxo SSD. Ambos devolvem o mesmo
contrato `Detection` à seleção de alvo, às regiões e à comunicação UART.

Para verificar uma imagem sem câmera nem motores:

```bash
python object-ident.py --detector yolo --image foto.jpg --image-output resultado-yolo.jpg
```

O intervalo mínimo entre inferências é 100 ms; a velocidade real depende do modelo
e da Raspberry. O processo separado impede que a inferência bloqueie a UART.
Após 200 ms da última detecção concluída, somente os motores param.
O watchdog e a janela fixa de 30 segundos continuam no firmware.
A integração não comprova a precisão em ambiente marítimo; compare os modelos
nas mesmas imagens representativas.

### Execução com motores

Na Raspberry Pi com a UART pelos GPIOs descrita neste guia, ative o ambiente
virtual (`source .venv/bin/activate`) e execute na raiz do projeto:

```bash
python object-ident.py --serial-port /dev/ttyAMA0 --output motors
```

| Argumento | Função |
|---|---|
| `--serial-port /dev/ttyAMA0` | Seleciona a UART da Raspberry conectada à ESP32 pelos GPIOs |
| `--output motors` | Seleciona explicitamente o controle dos ESCs e motores |

**Inclua sempre `--output motors` para acionar os motores.** Essa saída não é
selecionada automaticamente: o código atual ainda assume OLED quando o
argumento é omitido. As opções `--output oled`, `--ultrasonic` e
`--no-ultrasonic` são obsoletas para este procedimento e não devem ser
acrescentadas ao comando. A implementação ainda as aceita por compatibilidade.

Com `--output motors`, o comportamento atual ativa o reconhecimento após uma
leitura abaixo de 15 cm em qualquer HC-SR04; comandos válidos mantêm a janela ativa.
Não é necessário acrescentar um argumento de ultrassônico.

Use o perfil `esp32` no firmware para a comunicação UART2. A porta
`/dev/ttyUSB0` corresponde à conexão por cabo USB, usada na gravação do firmware
ou no teste no computador com perfil `esp32-usb`; ela não corresponde à ligação
GPIO da Raspberry deste guia.

O OLED continua mostrando o comando e `Dist1`/`Dist2`/`Dist3` durante a operação
com motores. Sem leitura válida, a linha do sensor mostra `sem eco`.
Para acesso SSH sem janela, acrescente `--no-display`; esse argumento controla
apenas o vídeo no computador.

#### Ligações da saída

| Componente | ESP32-WROOM-32 |
|---|---|
| OLED SDA | GPIO 23 (`OLED_SDA`, valor atual do firmware) |
| OLED SCL | GPIO 22 |
| OLED GND | GND |
| OLED VCC | 3,3 V, com módulo compatível com essa alimentação |
| Sinal do ESC 1 / motor esquerdo | GPIO 12 |
| Sinal do ESC 2 / motor direito | GPIO 13 |
| Referência dos ESCs | GND comum com a ESP32 |
| TRIG dos três HC-SR04 | GPIO21 comum |
| ECHO do HC-SR04 1 (`Dist1`) | Adaptação de nível de 5 V para 3,3 V → GPIO19 |
| ECHO do HC-SR04 2 (`Dist2`) | Adaptação de nível de 5 V para 3,3 V → GPIO35 |
| ECHO do HC-SR04 3 (`Dist3`) | Adaptação de nível de 5 V para 3,3 V → GPIO32 |

Para o modo motores, os GPIOs fornecem sinais aos ESCs; os ESCs e motores usam
alimentação própria. Faça o primeiro teste de acionamento sem hélices. A parada
`s` aplica o pulso mínimo de 1000 µs aos ESCs; ela não corta a alimentação elétrica.

A tela usa I²C nos pinos SDA23/SCL22, conforme a
[API I²C do Arduino-ESP32](https://docs.espressif.com/projects/arduino-esp32/en/latest/api/i2c.html).
Mais detalhes da tela estão no [guia OLED](docs/TESTE_OLED.md).
Os HC-SR04 não precisam estar conectados no teste OLED padrão.
O HC-SR04 clássico usa VCC de 5 V; a fonte real ainda precisa ser definida.
Não conecte ECHO de 5 V diretamente aos GPIOs 19, 35 ou 32.
Confira GND, alimentação e adaptação
nas [ligações previstas do sensor](docs/HARDWARE.md#hc-sr04-ligações-previstas).

#### Seleção do canal de comunicação

A saída OLED/motores e o canal de comunicação são escolhas independentes:

| Cenário | Perfil PlatformIO | Canal de comandos |
|---|---|---|
| Computador ou Raspberry com cabo USB conectado à ESP32 | `esp32-usb` | UART0 pelo conversor USB da placa |
| Raspberry com fios nos GPIOs | `esp32` | UART2 da ESP32: RX2 (GPIO 16), TX2 (GPIO 17) |

Com PlatformIO, mantenha o valor padrão `ECO_SERIAL_USB=0` no sketch; o perfil
`esp32-usb` define `1` na compilação. Pela Arduino IDE, altere essa definição para
`1` no teste USB ou `0` na montagem com UART2. Grave novamente depois de mudar.

No perfil UART2, o cabo USB continua servindo para gravação. Os comandos e as
respostas do protocolo passam por RX2/TX2 (GPIOs 16/17).

### Teste apenas do reconhecimento

Conecte a câmera USB ao computador, instale as dependências e execute:

```bash
.venv/bin/python object-ident.py
```

A janela deve mostrar a câmera, as bounding boxes, as regiões, a garrafa
selecionada e o comando decidido. O terminal registra as decisões aceitas
pelo controle; inferências vencidas são identificadas no JSONL.
Sem `--serial-port`, as decisões ficam no terminal e no arquivo de log, sem
depender do HC-SR04.

Para outra câmera ou uma execução limitada:

```bash
.venv/bin/python object-ident.py --camera-index 1 --duration 20
```

Para executar sem janela:

```bash
.venv/bin/python object-ident.py --no-display --duration 20
```

Para uma imagem estática, sem abrir a câmera:

```bash
.venv/bin/python object-ident.py --image foto.jpg --image-output resultado.jpg
```

Nesse caso, `--image` e `--image-output` são usados juntos. O antigo
`--image foto.jpg --output resultado.jpg` continua aceito. O programa salva a imagem
com as anotações e encerra essa execução. Para usar YOLO, acrescente
`--detector yolo`. No modo ao vivo, encerre o vídeo com `q`, `Esc`, fechando a janela ou `Ctrl+C`.

### Teste no computador com ESP32

#### 1. Preparar e gravar a ESP32

Conecte os ESCs e o OLED conforme a tabela de saída e use `--output motors`
no comando Python. Conecte a ESP32 ao computador com
um cabo USB de dados. Liste as portas:

```bash
.venv/bin/python -m serial.tools.list_ports
```

Compile e grave o perfil **USB**, substituindo a porta pelo dispositivo listado:

```bash
.venv/bin/pio run --project-dir firmware/ControleESP32 --environment esp32-usb
.venv/bin/pio run --project-dir firmware/ControleESP32 --environment esp32-usb --target upload --upload-port /dev/ttyUSB0
```

Na Arduino IDE, use `ECO_SERIAL_USB=1` antes de gravar. No Windows, a porta de
gravação e execução pode ser, por exemplo, `COM3`.

#### 2. Executar o reconhecimento com a comunicação

Feche o monitor serial da Arduino IDE ou do PlatformIO, conecte a webcam ao
computador e execute:

```bash
python object-ident.py --serial-port /dev/ttyUSB0 --output motors
```

O programa consulta a placa, solicita parada, envia `CONFIG:MOTORES:1`,
exige `CONFIG_OK:MOTORES:1`, espera `READY` e confirma outra parada. A preparação
da saída leva cerca de três segundos. O controle dos motores aguarda
`INICIAR:1`, enviado após o disparo do sensor, e opera enquanto houver alvo válido.
A câmera pode exibir vídeo durante a espera; a inferência aguarda `INICIAR:1`.
Isso vale para USB e UART2; é preciso gravar o firmware atualizado.

A câmera continua aberta e a janela mostra as linhas e a parada enquanto
espera. Não é necessário reiniciar o Python a cada disparo do sensor.

#### 3. Conferir o comportamento

Durante a janela de operação dos motores, apresente um alvo configurado à esquerda, no meio e à direita:
os comandos esperados são `d`, `w` e `a`. Faça o centro da caixa
alcançar a linha horizontal: o comando deve virar `s`. O ponto verde marca esse
centro; somente a ponta da caixa cruzar a linha não deve parar. Retire o alvo e
confira a parada. Se houver mais
de uma garrafa, o alvo destacado deve permanecer acompanhado sem trocar apenas
porque outra caixa ficou maior.

As classes de `ssd_mobilenet.detection_types` também são usadas pela navegação.
Para testar com celular, use `cell phone`. Depois de alcançar a faixa inferior,
retire o alvo por três inferências aceitas para liberar outro teste; o tempo
depende do desempenho do detector;
enquanto a mesma aproximação estiver encerrada, `s` permanece esperado.

Somente com a ativação por proximidade habilitada, aproxime um objeto abaixo
de 15 cm de qualquer sensor. Repita o teste separadamente nos três sensores,
conferindo também `Dist1`, `Dist2` e `Dist3` no OLED.
Retire o alvo da câmera: após cerca de 200 ms sem nova detecção, confira `s`.
O reconhecimento deve continuar até os 30 segundos, quando chega `INICIAR:0`.
Uma nova leitura válida pode abrir outra janela. Sem eco válido, nenhuma janela começa.

O mesmo teste aceita `--no-display` e `--duration 20`. Para testar comandos
manualmente, sem a câmera, use o monitor serial descrito em [Comandos úteis](#comandos-úteis).

### Setup na Raspberry Pi 5 com ESP32

#### 1. Instalar o projeto e a câmera

Para o teste com vídeo, use Raspberry Pi OS de 64 bits com Desktop. A instalação
abaixo parte dessa edição. Clone o repositório e crie o ambiente na Pi.
Ambientes virtuais são vinculados ao sistema onde foram
criados; prepare um novo `.venv` na Raspberry, conforme a
[documentação do Python](https://docs.python.org/3/library/venv.html).

No terminal da Pi, instale o Git e o suporte a venv, clone o repositório e entre
na pasta do projeto antes de criar o ambiente:

```bash
sudo apt update
sudo apt install -y git python3-venv
git clone https://github.com/Vy0618/ecoflutuador.git
cd ecoflutuador
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
```

Conecte a câmera USB à Pi. Primeiro confira apenas o reconhecimento:

```bash
.venv/bin/python object-ident.py --duration 20
```

Em SSH ou console sem sessão gráfica, acrescente `--no-display`. O Raspberry
Pi OS Lite também exige esse argumento e pode precisar das bibliotecas nativas
do OpenCV que a edição Desktop já fornece; a receita acima não valida sua
instalação no Lite. Ajuste `--camera-index` se a webcam não for o índice zero.

#### 2. Preparar a ESP32 e ligar a UART

Use explicitamente `--output motors` no comando Python.
Grave o perfil
**UART2** pelo cabo USB da ESP32, usando o computador de programação ou a Pi:

```bash
.venv/bin/pio run --project-dir firmware/ControleESP32 --environment esp32 --target upload --upload-port /dev/ttyUSB0
```

Na Arduino IDE, use `ECO_SERIAL_USB=0`. A porta USB acima serve para gravar;
a comunicação da Pi em operação usa a UART dos GPIOs.

| Raspberry Pi 5 | ESP32-WROOM-32 |
|---|---|
| GPIO 14 / TX, pino físico 8 | RX2 / GPIO 16 |
| GPIO 15 / RX, pino físico 10 | TX2 / GPIO 17 |
| GND, por exemplo pino físico 6 | GND |

Na ESP32, os GPIOs 16/17 costumam estar identificados como RX2/TX2 na placa.
Cruze TX com RX e compartilhe GND. Use sinais UART TTL de **3,3 V**. A numeração
GPIO e a posição física do conector são diferentes. Os pinos da Pi podem ser
conferidos no [mapa do conector](https://gpiozero.readthedocs.io/en/stable/cli_pinout.html),
e a configuração RX/TX da ESP32 na
[API UART](https://docs.espressif.com/projects/arduino-esp32/en/latest/api/serial.html).
O fio de retorno ESP32→Pi é necessário para as confirmações.

A alimentação da ESP32 pode vir de sua conexão USB, enquanto a comunicação
com a Pi passa pelos fios UART. A câmera permanece conectada à Pi. O OLED ou
os ESCs ficam conectados à ESP32 conforme a seção de saída.

#### 3. Habilitar a UART dos GPIOs da Pi 5

Abra:

```bash
sudo raspi-config
```

Em **Interface Options → Serial Port**, responda **No** para o login/console
serial e **Yes** para habilitar o hardware serial. Edite
`/boot/firmware/config.txt`:

```bash
sudo nano /boot/firmware/config.txt
```

Em uma seção ativa para a Pi 5, como `[all]`, adicione a linha abaixo se ainda
não estiver presente. Ela habilita a UART nos GPIOs 14/15:

```ini
dtoverlay=uart0-pi5
```

Reinicie e confira a porta:

```bash
sudo reboot
```

Depois de reconectar:

```bash
ls -l /dev/ttyAMA0
readlink -f /dev/serial0
```

Use `/dev/ttyAMA0` para a ligação deste guia e confirme sua presença. Na Pi 5,
`/dev/serial0` pode apontar para `/dev/ttyAMA10`, no conector de depuração.
A configuração e os dispositivos estão descritos na
[documentação de UART da Raspberry](https://www.raspberrypi.com/documentation/computers/configuration.html#configure-uarts)
e no [overlay oficial uart0-pi5](https://github.com/raspberrypi/firmware/blob/master/boot/overlays/README).

Se a porta pertencer ao grupo `dialout` e ocorrer erro de permissão:

```bash
sudo usermod -a -G dialout "$USER"
```

Faça novo login para aplicar o grupo.

#### 4. Confirmar a ligação e executar

Antes da câmera com comandos, consulte a ESP32 e confirme somente a parada:

```bash
.venv/bin/python - <<'PY'
from ecoflutuador.esp32_link import Esp32Link

link = Esp32Link('/dev/ttyAMA0', output='motors')
try:
    print('ESP32 pronta; parada inicial confirmada.')
finally:
    link.close()
PY
```

Esse exemplo configura os motores e confirma a preparação dos ESCs sem
solicitar movimento. O programa de reconhecimento reaplica o modo escolhido
em seus argumentos ao iniciar.

Depois execute com vídeo:

```bash
python object-ident.py --serial-port /dev/ttyAMA0 --output motors
```

Ou headless, adequado ao acesso SSH:

```bash
python object-ident.py --serial-port /dev/ttyAMA0 --output motors --no-display
```

Confira a sequência `d → w → a → s` e a parada cerca de 200 ms após perder o alvo.
Aproxime um objeto abaixo de 15 cm de qualquer um dos três HC-SR04 e confira
`INICIAR:0` ao terminar a janela de 30 segundos. Para testar só a câmera, execute
sem `--serial-port` e sem `--output motors`. A preparação completa também está no
[guia físico](docs/TESTE_FISICO_RPI5.md).

### Configuração do reconhecimento

Todos os parâmetros são lidos do `config.json` ao iniciar. `--detector` substitui
apenas o seletor do modelo. SSD reconhece as classes COCO, incluindo `bottle` e
`cell phone`; o YOLO atual possui `bottle`, `can`, `carton`, `paper` e `plastic`,
com apenas `bottle` habilitado no perfil.

| Campo | Valor atual | Uso |
|---|---|---|
| `detector` | `ssd_mobilenet` | Modelo padrão |
| `ssd_mobilenet` / `yolo` | Seções do JSON | Pesos, classes e confiança |
| `detection_interval_ms` | `100` | Intervalo mínimo solicitado entre inferências |
| `navigation.target_hold_ms` | `200` | Prazo do comando desde a última detecção concluída |
| `display.bottom_zone_ratio` | `0.8` | Linha inferior em 80% da altura |
| `navigation.target_max_distance_px` | `90` | Associação do alvo por centro |
| `navigation.target_min_iou` | `0.1` | Associação por sobreposição |
| `navigation.target_missing_frames` | `3` | Ausências para liberar referência do alvo |
| `navigation.horizontal_hysteresis_ratio` | `0.03` | Margem entre regiões |
| `runtime.control_interval_s` | `0.02` | Frequência de atualização do controle |

A janela de 30 s e o limiar de 15 cm ficam no firmware da ESP32. As opções
antigas `result_max_age_s`, timeouts de inferência e parâmetros de retry foram
retirados do fluxo ativo.

### Comandos úteis

#### Reconhecimento e diagnóstico

```bash
# Ver argumentos
.venv/bin/python object-ident.py --help

# Usar outro perfil e outra câmera
.venv/bin/python object-ident.py --config config.json --camera-index 1

# Motores pela UART da Raspberry, sem janela, durante 20 segundos
python object-ident.py --serial-port /dev/ttyAMA0 --output motors --no-display --duration 20

# Usar outro arquivo de log
.venv/bin/python object-ident.py --log-file logs/teste.jsonl

# Listar portas e conferir dependências
.venv/bin/python -m serial.tools.list_ports
.venv/bin/python -m pip check

# Ativar o ambiente; depois, python aponta para o venv
source .venv/bin/activate
```

`--display` solicita explicitamente o vídeo, que já é o padrão. O modo de
imagem estática usa `--image` com `--image-output` (ou o antigo `--output`) e
não aceita `--serial-port`.

#### Monitor serial e comandos manuais

Com o perfil USB gravado, feche o reconhecimento e abra:

```bash
.venv/bin/python -m serial.tools.miniterm /dev/ttyUSB0 115200 --eol LF
```

Na Pi com o perfil UART2, substitua a porta por `/dev/ttyAMA0`. A placa anuncia
`CONFIG_REQUIRED` ao ligar. Envie `CONFIG:OLED:0` para OLED contínuo,
`CONFIG:OLED:1` para OLED com sensor, `CONFIG:MOTORES:1` para motores com sensor
ou `CONFIG:MOTORES:0` para motores sem sensor. Aguarde a confirmação exata
`CONFIG_OK:<saida>:<sensor>` e depois `READY`. Envie `?` para consultar o estado.
Somente com a ativação por proximidade habilitada, dispare qualquer um dos
três HC-SR04 antes de enviar movimentos.
Envie `a`, `w`, `d` ou `s`,
sempre com Enter. `Ctrl+]` fecha o miniterm; envie `s` antes de sair.
O monitor serial da Arduino IDE também pode ser usado com **115200 baud** e
**nova linha** no perfil USB. Use um programa por vez na mesma porta.

| Mensagem | Função |
|---|---|
| `?` | Consulta prontidão e `INICIAR:0/1`; aplica parada |
| `CONFIG_REQUIRED` | Aguarda configuração do modo; OLED e medição já iniciados, sem PWM |
| `CONFIG:OLED:0` / `CONFIG:OLED:1` | Teste OLED sem/com ativação por proximidade |
| `CONFIG:MOTORES:0` / `CONFIG:MOTORES:1` | Motores sem/com ativação por proximidade |
| `CONFIG_OK:<saida>:<sensor>` | Confirmação exata do modo aplicado; depois aguarde `READY` |
| `ARMING` / `READY` | Inicialização em andamento / firmware pronto |
| `a`, `w`, `d`, `s` | Movimentos e parada |
| `CMD_OK:<comando>` | Confirmação de aceitação |
| `CAPS:HEARTBEAT` | Anúncio de suporte ao heartbeat |
| `h` / `HB_OK` | Renovação do timeout sem mudar o movimento |
| `TIMEOUT:s` | Parada após três segundos sem comandos válidos; não encerra o reconhecimento |
| `ERROR:<motivo>` | Erro informado pelo firmware |
| `INICIAR:1` / `INICIAR:0` | Liberado / aguardando o sensor; sem ultrassônico, a liberação é contínua |

Com ultrassônico habilitado e fora da janela, `a/w/d` provocam parada e resposta `INICIAR:0`, sem `CMD_OK`
para o movimento. `s` e `h` continuam aceitos quando a placa está pronta;
`h` não libera movimentos. Firmware antigo sem suporte a `CONFIG` é rejeitado
pelo Python; grave a versão atual antes de usar os novos argumentos.

Os três HC-SR04 são lidos em todos os modos a cada 100 ms, com um único pulso
TRIG e acompanhamento simultâneo dos ECHOs por até 30 ms no total.
Quando a ativação por proximidade está habilitada, uma distância válida abaixo
de 15 cm em qualquer sensor libera a janela. A ESP32 encerra os movimentos
localmente após 30 s fixos; movimentos não renovam a janela. `INICIAR:1/0` são
mensagens enviadas pela ESP32, não comandos manuais para forçar a liberação.

A configuração é mantida apenas em RAM e reaplicada pelo Python a cada execução.
Para trocar o modo, encerre o programa e inicie novamente com os argumentos desejados.

Na inicialização, o Python espera até oito segundos por `READY` e um segundo
por confirmação. Durante a operação, espera até 100 ms por confirmação de comando,
limitados também pela validade da detecção.
Repete o comando atual a cada 100 ms durante a janela ativa.
Somente uma nova detecção renova o prazo de 200 ms; depois envia parada. Para este teste, grave o
firmware atualizado, que informa a liberação contínua ou pelo HC-SR04.

Uma confirmação de comando ausente durante a operação solicita `s`, registra
`serial_confirmacao_ausente` e mantém o reconhecimento ativo. O próximo ciclo
pode transmitir a decisão ainda válida. Falhas de abertura/escrita da porta,
erros explícitos da placa e falhas na configuração inicial continuam encerrando
o controle com solicitação de parada.
A ausência de detecção não é tratada como falha serial. Quando a serial está
totalmente indisponível, o watchdog da ESP32 aplica a parada. Comandos inválidos
também param os motores. No modo manual, sem novas mensagens, a parada ocorre
após três segundos.

#### Compilação e testes de software

```bash
# Compilar UART2 sem gravar
.venv/bin/pio run --project-dir firmware/ControleESP32 --environment esp32

# Compilar USB sem gravar
.venv/bin/pio run --project-dir firmware/ControleESP32 --environment esp32-usb

# Executar testes sem câmera, serial ou motores físicos
.venv/bin/python -B -m unittest discover -s tests -v
```

O firmware usa 50 Hz, resolução de 16 bits e pulsos de 1000–2000 µs. A potência
inicial é 30% por ESC, com alvo de 1300 µs. O armamento leva três segundos e a
rampa muda 15 µs a cada 20 ms. `POTENCIA_ESC1` e `POTENCIA_ESC2` ajustam os alvos;
a configuração JSON ajusta o reconhecimento.

#### Problemas comuns

| Sintoma | Verificação |
|---|---|
| Janela não abre | Sessão gráfica disponível e OpenCV com GUI; em SSH, use `--no-display` |
| Câmera não abre | Conexão USB, permissões e `camera.device_index` / `--camera-index` |
| ESP32 não confirma `READY` | Porta correta, perfil USB/UART2, RX/TX cruzados e GND comum |
| Acesso negado à serial | Grupo da porta e outro programa usando o dispositivo |
| OLED não mostra texto | Alimentação, SDA=23, SCL=22 e endereço `0x3C`; a tela mostra o estado desde a inicialização nos dois modos |
| Motores não acionam | `--output motors`, confirmação `CONFIG_OK`, sensor quando habilitado, alimentação dos ESCs e pinagem |
| Reconhecimento ativo com motores parados | Ausência de alvo por 200 ms é normal; conferir classes e posição da caixa |
| Estado `erro_serial` | Ver `serial_falha`, mensagens RX/TX, perfil do firmware e ligação da UART; reiniciar após corrigir a falha |
| Erro ao iniciar o modelo | Conferir pesos, dependências e memória; não há reinício automático |
| Paradas por timeout | Conferir `TIMEOUT:s`, tempos de confirmação, disponibilidade da UART e atividade do controle |
| Serial pronta, mas sem reconhecimento/movimento | Firmware atualizado, `--output motors` explícito e `INICIAR:1` após uma leitura abaixo de 15 cm |
| Sem confirmação `CONFIG_OK` | Grave o novo firmware e confira se outro programa ocupa a porta |
| Celular aparece na imagem, mas só há `s` | `cell phone` em `detection_types`, programa atualizado, centro da caixa acima da faixa inferior e aproximação anterior já liberada |

GPIO 12 participa da configuração de boot da ESP32. Se a placa deixar de
inicializar com o ESC conectado, confira o nível imposto a esse pino, conforme
o [datasheet do ESP32](https://documentation.espressif.com/esp32_datasheet_en.html).

#### Timeout ao aguardar READY

Se `Esp32Link('/dev/ttyAMA0')` abrir a porta, mas não receber `READY` em oito
segundos, confira o canal usado pela ligação:

- **Raspberry por RX2/TX2:** grave o perfil `esp32`, com o padrão
  `ECO_SERIAL_USB=0`. O perfil `esp32-usb` recebe pelo cabo USB.
- **Cabo USB:** use o perfil `esp32-usb` e a porta USB identificada por
  `serial.tools.list_ports`, como `/dev/ttyUSB0` ou `/dev/ttyACM0`.
- **UART dos GPIOs:** confira o overlay `uart0-pi5`, a porta `/dev/ttyAMA0`,
  TX da Pi → RX2 da ESP32, RX da Pi ← TX2 da ESP32 e GND comum.

Com o reconhecimento fechado, consulte a porta manualmente:

```bash
.venv/bin/python -m serial.tools.miniterm /dev/ttyAMA0 115200 --eol LF
```

Envie `?` e pressione Enter. O firmware responde `CAPS:HEARTBEAT`, `INICIAR:0/1`
e `CONFIG_REQUIRED` se ainda não estiver configurado. Envie `CONFIG:OLED:0`,
aguarde `CONFIG_OK:OLED:0` e depois `READY`. Se já configurado, a consulta retorna
`READY` quando está pronto ou `ARMING` durante a preparação. Sem resposta,
confira firmware, porta, ligação e alimentação. Se aparecer `ERROR:OLED`,
a inicialização da tela falhou. Feche o monitor com `Ctrl+]` antes de repetir
o teste com `Esp32Link`.

### Operação contínua

Sem detecção, o sistema continua em `reconhecimento_ativo` e envia parada aos
motores após 200 ms. Somente `INICIAR:0` encerra a janela normal e muda para
`aguardando_sensor`. A próxima leitura válida dos ultrassons abre outra janela.

Não existe o comando de rearme `r`. Use o firmware deste repositório para obter
a janela fixa de 30 s. A falta de frames ou a demora de uma inferência não
provoca reinício automático; o controle continua processando o estado do sensor.
Erros reais são reportados. `q`, `Esc`, `Ctrl+C` e `--duration` encerram o programa.

### Logs e acompanhamento

Cada resultado aceito e transformado em decisão pelo controle aparece no terminal:

```text
timestamp: 2026-10-12-15-30
regiao: esquerda
objeto: bottle
garrafas_detectadas: 1
comando: d
```

O timestamp usa `AAAA-MM-DD-HH-SS`, sem minutos, no fuso de São Paulo, conforme
o formato solicitado. Sem alvo, a região é `sem_alvo` e o objeto é `nenhum`.
`garrafas_detectadas` conta somente as detecções `bottle`; um celular não incrementa
esse campo. `comando` mostra a decisão
mantida; o controle transmite o comando real a cada 100 ms durante a janela ativa.

O arquivo `logs/recognition.jsonl` guarda dados completos: timestamp UTC, sequência,
evento, caixa, centro, confiança, `ymax`, estado da aproximação e modo de execução.
Inicialização da câmera, serial e erros também ficam nesse arquivo.
O evento inicial `configuracao` informa o JSON carregado e os parâmetros efetivos.
Os eventos operacionais incluem `serial_tx`, `serial_rx` (texto e bytes em hexadecimal),
`serial_confirmacao` (tempo de espera), `serial_falha`, `serial_conectada`,
`estado_controle`, `latencia_deteccao`, `inferencia_concluida` (duração e idade da imagem),
`inferencia_falha` e `deteccao_descartada`. Os eventos de inferência são gravados
mesmo enquanto a saída de motores está desconectada. Uma parada sem confirmação
fica registrada como `serial_parada_nao_confirmada`. A rotação
usa aproximadamente 2 MB por arquivo e conserva três arquivos anteriores.

```bash
tail -f logs/recognition.jsonl
```

### Validação e próximos passos

A suíte de testes cobre FPS, encerramento da câmera, filtros do detector, regiões,
alvo, histerese, parada persistente, logs, serial com falhas, watchdog,
inicialização dos ESCs e firmware OLED sem PWM. Para executar, use
`.venv/bin/python -m unittest discover -s tests`.
Os perfis UART2 e USB compilaram para ESP32 Dev Module. A inferência
com pesos reais de SSD e YOLO ONNX foi verificada em processo separado,
usando uma imagem sintética sem alvo. O modo de imagem estática também foi exercitado.
Os testes cobrem parâmetros personalizados do JSON, independência do diretório
de execução, descarte de resultados antigos, propriedade única da UART,
parada por erro serial, inferência lenta sem reinícios e continuidade sem frames ou detecções.
Os testes nativos cobrem as APIs Arduino-ESP32 2.x e 3.x, os três ECHOs
simultâneos ou sobrepostos, a ativação individual, sensores sem resposta e
a volta do contador de microssegundos.

A resposta física da tela, os ESCs, os motores e o desempenho na Raspberry ainda
precisam ser avaliados. O acompanhamento usa geometria e pode ficar ambíguo com
garrafas sobrepostas ou cruzando trajetórias. A precisão do detector ainda não
foi medida em um conjunto de imagens rotuladas.

Próximas etapas, em ordem de execução:

1. **Comparar SSD e YOLO na Raspberry.** Medir tempo de inferência, idade dos
   resultados e precisão nas mesmas imagens, usando o JSON registrado no log.
2. **Validar controle e comunicação.** Conferir parada por decisão vencida,
   perda de conexão, erro claro e exigência de nova aproximação antes da retomada.
3. **Validar os ESCs e motores em bancada.** Conferir armamento, pulso mínimo,
   potência, rampa e correspondência entre esquerda/direita com a montagem.
4. **Calibrar a navegação na embarcação.** Ajustar margem de histerese, linha
   inferior e potência a partir da trajetória observada e da posição da rede.
5. **Avaliar a detecção.** Registrar cenas de água com diferentes iluminações,
   reflexos, distâncias e oclusões; medir precisão e perdas antes de decidir
   por ajustes de confiança ou substituição/treinamento do modelo.
6. **Avaliar a coleta e a parada física.** Testar a aproximação com a rede e
   definir uma forma independente de confirmar coleta, caso a contagem seja
   necessária. A região inferior continua sendo apenas um indicativo visual.

Guias e registros adicionais:

- [Teste OLED](docs/TESTE_OLED.md).
- [Montagem Raspberry Pi 5 e ESP32](docs/TESTE_FISICO_RPI5.md).
- [Revisão da aproximação autônoma](docs/REVISAO_AUTONOMIA.md).
- [Relatório da sessão](docs/RELATORIO_SESSAO_2026-10-12.md).
- [Migração do V4.1 para a raiz](docs/MIGRACAO_PARA_RAIZ.md).

`.venv/`, `.venv-anterior/`, `logs/`, `__pycache__/` e `.pio/` são arquivos gerados
localmente e ignorados pelo Git. Os documentos antigos da raiz estão preservados
em `docs/historico-raiz/`.

## Fontes consultadas

As referências abaixo foram utilizadas nas orientações de instalação,
comunicação, pinagem e reconhecimento, além da leitura dos arquivos locais e
dos requisitos fornecidos nesta conversa.

### Documentação técnica

| Fonte | Aplicação no projeto |
|---|---|
| [Python — ambientes virtuais com venv](https://docs.python.org/3/library/venv.html) | Criação do ambiente e preparação de um venv próprio na Raspberry |
| [PlatformIO — instalação](https://docs.platformio.org/en/latest/core/installation/index.html) | Instalação do Core e uso pelo terminal do VS Code |
| [PlatformIO — conflitos entre instalações](https://docs.platformio.org/en/latest/core/installation/troubleshooting.html#multiple-platformio-cores-in-a-system) | Diagnóstico do `pio` antigo e seleção da instalação funcional |
| [Arduino-ESP32 — UART](https://docs.espressif.com/projects/arduino-esp32/en/latest/api/serial.html) | Comunicação serial, seleção da UART e configuração dos pinos RX/TX |
| [Arduino-ESP32 — I²C](https://docs.espressif.com/projects/arduino-esp32/en/latest/api/i2c.html) | Ligação do OLED pelos pinos SDA/SCL |
| [Arduino-ESP32 — PWM LEDC](https://docs.espressif.com/projects/arduino-esp32/en/latest/api/ledc.html#ledcdetach) | Configuração do PWM e desconexão dos pinos ao trocar motores por OLED |
| [Espressif — datasheet do ESP32](https://documentation.espressif.com/esp32_datasheet_en.html) | Características dos GPIOs e configuração de boot |
| [Espressif — datasheet do ESP32-WROOM-32](https://documentation.espressif.com/esp32-wroom-32_datasheet_en.html) | Pinagem e funções UART do módulo utilizado |
| [Espressif — ESP32-DevKitC com módulo WROOM](https://docs.espressif.com/projects/esp-idf/en/v4.4.1/esp32/hw-reference/esp32/get-started-devkitc.html) | Referência da placa de desenvolvimento e seus conectores |
| [Raspberry Pi — configuração das UARTs](https://www.raspberrypi.com/documentation/computers/configuration.html#configure-uarts) | Console serial, habilitação da UART e dispositivos da Pi 5 |
| [Raspberry Pi — overlay uart0-pi5](https://github.com/raspberrypi/firmware/blob/master/boot/overlays/README) | Habilitação da UART nos GPIOs 14/15 |
| [Raspberry Pi — GPIO e conector de 40 pinos](https://www.raspberrypi.com/documentation/computers/raspberry-pi.html#gpio-and-the-40-pin-header) | Referência elétrica e ligação dos GPIOs |
| [Raspberry Pi OS — Python](https://www.raspberrypi.com/documentation/computers/os.html#python-on-raspberry-pi) | Instalação de pacotes Python em ambientes virtuais |
| [GPIO Zero — mapa do conector](https://gpiozero.readthedocs.io/en/stable/cli_pinout.html) | Correspondência entre números GPIO e pinos físicos da Raspberry |
| [Adafruit — código da biblioteca SSD1306](https://github.com/adafruit/Adafruit_SSD1306/blob/master/Adafruit_SSD1306.h) | Inicialização e interface da tela OLED |
| [Adafruit — dependências da SSD1306](https://github.com/adafruit/Adafruit_SSD1306/blob/master/library.properties) | Dependência da biblioteca gráfica |
| [Adafruit — dependências da GFX](https://github.com/adafruit/Adafruit-GFX-Library/blob/master/library.properties) | Dependência Adafruit BusIO |
| [OpenCV — instalação dos pacotes Python](https://docs.opencv.org/5.0/py_tutorials/py_setup/py_pip_install/py_pip_install.html) | Referência de instalação e variantes dos pacotes; o projeto usa OpenCV 4.x |
| [PyPI — arquivos do opencv-python 4.14.0.94](https://pypi.org/project/opencv-python/4.14.0.94/) | Verificação das distribuições disponíveis, incluindo Linux ARM64 |
| [Debian — dependências do python3.13-venv](https://packages.debian.org/trixie/python3.13-venv) | Preparação do venv na distribuição Trixie |
| [Linux — driver UVC](https://docs.kernel.org/userspace-api/media/drivers/uvcvideo.html) | Referência para câmeras USB compatíveis com UVC |
| [HC-SR04 — datasheet ElecFreaks](https://cdn.sparkfun.com/datasheets/Sensors/Proximity/HCSR04.pdf) | Alimentação, pulso de disparo e cálculo da distância |
| [Adafruit — sinais do HC-SR04](https://learn.adafruit.com/ultrasonic-sonar-distance-sensors/pinouts) | ECHO de 5 V e adaptação para GPIO de 3,3 V |

### Referências locais e fornecidas pelo usuário

- **Versões V3 e V4:** referências anteriores de reconhecimento, decisão e
  acionamento dos motores, registradas no
  [relatório da sessão](docs/RELATORIO_SESSAO_2026-10-12.md).
- **Modelo e arquivos provenientes do AquaMonitor:** origem, caminhos e hashes
  registrados em [models/origem.json](models/origem.json).
- **Código OLED e requisitos de operação fornecidos nesta conversa:** exemplo
  SSD1306 128×64, regiões de navegação, comandos e montagem Raspberry/ESP32.
- **Implementação atual:** [config.json](config.json),
  [object-ident.py](object-ident.py), [navigation.py](ecoflutuador/navigation.py),
  [esp32_link.py](ecoflutuador/esp32_link.py) e
  [firmware da ESP32](firmware/ControleESP32/ControleESP32.ino), utilizados para
  conferir os comandos e o comportamento descritos neste guia.
- **Verificações de software:** [testes locais](tests/) e resultados registrados
  na [revisão da autonomia](docs/REVISAO_AUTONOMIA.md) e nos guias de teste.
