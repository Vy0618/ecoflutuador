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
serial têm responsabilidades separadas. A visão continua ativa enquanto os
motores aguardam o sensor ou a recuperação da comunicação. Uma distância válida
menor que 15 cm libera os movimentos por uma janela de 30 segundos.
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

### Arquitetura

O programa lê e valida o `config.json` uma vez ao iniciar. O campo `detector`
escolhe `ssd_mobilenet` (padrão) ou `yolo`; `--detector` pode sobrescrever essa
escolha. A configuração efetiva é compartilhada com o controle e com o processo
de inferência. Reinícios automáticos reutilizam esse mesmo conjunto de valores.

No reconhecimento ao vivo, o trabalho é dividido em quatro partes:

1. **Captura:** uma thread lê a câmera continuamente, mantendo somente o frame
   mais recente, seu número de sequência e o instante da captura.
2. **Inferência:** um processo separado, iniciado com `spawn`, carrega o detector
   selecionado. Processa uma imagem por vez e devolve detecções com dimensões,
   sequência, instante de captura e tempo de processamento. Frames intermediários
   não formam uma fila de espera.
3. **Controle:** a thread `controle-uart` concentra a navegação e todo acesso à
   serial. Aceita resultados recentes, acompanha o sensor, solicita parada quando
   a decisão vence e recupera a conexão automaticamente.
4. **Supervisão e vídeo:** o ciclo principal recebe resultados sem esperar pela
   inferência, atualiza a janela, reinicia o processo do modelo quando necessário
   e tenta reabrir a câmera após falhas de captura.

SSD e YOLO devolvem o mesmo contrato `Detection`: classe, confiança e caixa
`(x1, y1, x2, y2)`, com centro calculado a partir da caixa. O SSD usa a preparação
proporcional e restauração de coordenadas; o YOLO recebe BGR original, cria a entrada quadrada com padding e restaura
as coordenadas após a inferência ONNX. A navegação usa `detection_types` da seção do modelo
selecionado: o perfil SSD inclui `bottle` e `cell phone`, e o perfil YOLO, `bottle`.

A câmera pode exibir vídeo durante a espera, mas a inferência e as caixas
aguardam `INICIAR:1`. O controle exige conexão pronta, sensor liberado e
uma decisão com menos de 2,5 s desde a captura. Após reconectar ou mudar a janela
do sensor, resultados de imagens anteriores à transição são descartados.
A ESP32 mantém o PWM, a janela de 30 s e o watchdog de 3 s localmente.

O modo `--image` é diferente: carrega o modelo, processa uma imagem e salva o
resultado no processo principal, sem câmera, controlador serial ou recuperação
contínua. Ele é útil para comparar os detectores.

| Arquivo ou pasta | Responsabilidade |
|---|---|
| `object-ident.py` | Argumentos, leitura inicial da configuração, desenho e modo de imagem estática |
| `config.py` / `config.json` | Validação, seleção do detector, caminhos e prazos |
| `ecoflutuador/runtime.py` | Supervisão ao vivo, encaminhamento de frames/resultados, vídeo e recuperação da câmera |
| `ecoflutuador/camera.py` | Captura em thread, frame mais recente e instante de captura |
| `ecoflutuador/inference.py` | Processo de inferência, limite de uma tarefa e reinício após falhas/travamentos |
| `ecoflutuador/control.py` | Navegação, validade das decisões, proprietário único da UART e reconexão |
| `ecoflutuador/detection/factory.py` | Criação do SSD/YOLO com parâmetros do JSON e preparação específica de cada modelo |
| `ecoflutuador/detection/types.py` | Contrato `Detection` compartilhado |
| `ecoflutuador/detection/ssd_mobilenet_detector.py` | Inferência SSD e filtros de classe/confiança |
| `models/yolo_ecoflutuador/yolo_detector.py` | Inferência YOLO e filtros de classe/confiança |
| `ecoflutuador/image_processing.py` | Redução proporcional e restauração de caixas no fluxo SSD |
| `ecoflutuador/regions.py` / `navigation.py` | Associação geométrica, seleção de alvo, histerese e decisão de movimento/parada |
| `ecoflutuador/esp32_link.py` | Protocolo UART, confirmações, heartbeat e rastreamento das mensagens |
| `ecoflutuador/command_log.py` | Registros JSONL com rotação e escrita protegida entre threads |
| `models/ssd_ecoflutuador/` / `models/yolo_ecoflutuador/models/` | Pesos e arquivos auxiliares dos modelos |
| `firmware/ControleESP32/` | Firmware Arduino, sensores, ESCs e configuração do PlatformIO |
| `tests/` | Testes de configuração, visão, controle, recuperação e firmware simulado |
| `docs/` | Guias técnicos e registros históricos; alguns descrevem versões anteriores |

### Organização das pastas

```text
.
├── object-ident.py             # Entrada do programa
├── config.py                   # Leitura e validação da configuração
├── config.json                 # Parâmetros e caminhos dos modelos
├── README.md
├── requirements.txt
├── ecoflutuador/                # Módulos da aplicação
│   ├── __init__.py
│   ├── camera.py
│   ├── command_log.py
│   ├── control.py
│   ├── inference.py
│   ├── runtime.py
│   ├── esp32_link.py
│   ├── image_processing.py
│   ├── navigation.py
│   ├── regions.py
│   └── detection/
│       ├── factory.py
│       ├── types.py
│       └── ssd_mobilenet_detector.py
├── docs/
│   ├── guias/estudo_do_codigo.md
│   └── historico/diario.txt
├── firmware/ControleESP32/
├── models/
│   ├── origem.json             # Origem e hashes dos arquivos SSD
│   ├── ssd_ecoflutuador/      # Pesos, grafo e rótulos SSD
│   │   ├── frozen_inference_graph.pb
│   │   ├── ssd_mobilenet_v3_large_coco_2020_01_14.pbtxt
│   │   └── coco.names
│   └── yolo_ecoflutuador/
│       ├── yolo_detector.py
│       ├── types.py            # Reexporta o contrato compartilhado
│       └── models/
│           ├── best (1).onnx   # Modelo usado em CPU
│           ├── classes.txt     # Classes do modelo
│           └── best (1).pt     # Checkpoint original, não usado na execução
├── tests/
└── logs/                       # Gerados durante a execução
```

Os comandos de execução continuam usando `object-ident.py` na raiz. Para importar
os componentes em outros scripts, use `ecoflutuador`, por exemplo
`from ecoflutuador.esp32_link import Esp32Link`.
Os caminhos dos modelos continuam relativos a `config.json`; a configuração e o
log padrão são localizados a partir dos arquivos do projeto, mesmo ao iniciar
o programa de outro diretório.

O reconhecimento executa com os módulos e modelos locais. A origem no AquaMonitor
e as referências às versões anteriores estão registradas em `models/origem.json`
e nos relatórios em `docs/`.

### Fluxograma de execução

```mermaid
flowchart TD
    JSON[config.json e argumentos] --> INIT[Validar e registrar configuracao efetiva]
    INIT --> UI[Supervisao e video no processo principal]
    INIT --> CTRL[Thread controle-uart]
    UI --> CAM[Thread de captura: frame mais recente e timestamp]
    CAM --> MODEL[Processo separado: SSD ou YOLO]
    MODEL --> RESULT[Deteccoes e timestamp da imagem]
    RESULT --> UI
    RESULT --> CTRL
    CTRL --> VALID{"Conexao e sensor prontos?<br/>Imagem recente e posterior a transicao?"}
    VALID -->|Sim| NAV[Navegacao: alvo, regioes e histerese]
    VALID -->|Nao| STOP[Manter ou solicitar parada]
    NAV --> UART[UART: comando ou heartbeat dentro da validade]
    STOP --> UART
    UART --> ESP[ESP32: ESCs, sensores, OLED e watchdog]
    ESP -->|Confirmacoes e estado do sensor| CTRL
    UART -->|Falha| RETRY[Parar, invalidar decisao e reconectar com espera crescente]
    RETRY --> CTRL
    MODEL -->|Falha ou travamento| RESTART[Supervisor reinicia o processo]
    RESTART --> MODEL
```

As setas representam troca de dados entre componentes concorrentes. O vídeo
continua durante a recuperação da serial; a inferência aguarda a liberação do sensor. A validade é conferida
pelo controle mesmo sem uma nova inferência; heartbeat não prolonga a vida da
imagem. Ao encerrar, o sistema solicita parada e libera controle, processo do
modelo, câmera, log e janela.

A imagem tem três regiões superiores e uma faixa inferior de parada. Na resolução
640×480 com a configuração atual, as linhas ficam em `x=213`, `x=426` e `y=384`.
O cálculo acompanha a resolução real do frame.

| Região do alvo | Comando | Interpretação na ESP32 |
|---|---|---|
| Esquerda | `d` | Somente motor direito: virar à esquerda |
| Meio | `w` | Ambos os motores: avançar |
| Direita | `a` | Somente motor esquerdo: virar à direita |
| Baixo, alvo ausente/inválido ou aproximação encerrada | `s` | Ambos parados |

Os comandos são minúsculos e terminados por nova linha. O centro da bounding box
determina a posição horizontal e vertical. A caixa não precisa caber inteira no terço.
Quando o centro alcança a linha inferior, o sistema encerra a aproximação daquele
alvo e mantém a parada, mesmo se a caixa recuar acima da linha. Apenas a ponta
do objeto entrar na faixa inferior não provoca mais a parada.

A seleção inicial prioriza a maior área, depois confiança e coordenadas para
desempate. Depois o alvo é associado por sobreposição das caixas ou distância
entre centros. A histerese evita trocas excessivas de direção nas divisórias.
Uma perda breve mantém o último movimento pelo prazo `navigation.target_hold_ms`
do `config.json` (1800 ms por padrão), contado desde a primeira inferência que
identifica a perda. `0` desativa a permanência. A referência só é liberada após o prazo e o número
configurado de inferências ausentes. Ao reencontrar o alvo, a contagem é zerada;
uma perda posterior inicia outro prazo. Ausências consecutivas não o reiniciam.

A faixa inferior indica proximidade para a rede. **Ela não confirma coleta
física e não incrementa um contador de garrafas coletadas.**

### Comunicação e parada

A ligação usa 115200 baud, 8N1. O Python consulta a ESP32, solicita parada,
envia o modo, verifica `CONFIG_OK` e aguarda `READY`. Confirma outra parada
antes de autorizar movimentos. Cada comando enviado recebe uma confirmação.
Movimentos iguais são suprimidos; quando uma decisão recente mantém o comando,
o heartbeat renova o timeout no máximo uma vez por segundo.

O argumento explícito `--output motors` configura os motores pela UART e
habilita a ativação pelo sensor no código atual. A ESP32 anuncia
`CONFIG_REQUIRED` na inicialização e só prepara o acionamento após uma
configuração válida. Consulte [Execução com motores](#execução-com-motores).

Os três HC-SR04 compartilham TRIG no GPIO 21, VCC e GND. Os ECHOs são separados:
sensor 1 no GPIO 19, sensor 2 no GPIO 35 e sensor 3 no GPIO 32.
A ESP32 dispara os três a cada 100 ms e acompanha os ECHOs no mesmo disparo,
com uma única espera máxima de 30 ms para o conjunto. Com a ativação por
proximidade habilitada, uma leitura válida abaixo de 15 cm em **qualquer sensor** envia
`INICIAR:1`, liberando o controle dos movimentos por 30 segundos. Ao expirar,
a ESP32 para localmente e envia `INICIAR:0`; o Python volta à espera. A consulta
`?` também informa esse estado. Isso vale para UART2 e USB, com OLED ou motores;
o modo sem `--serial-port` continua reconhecendo sem depender do sensor.
Leituras próximas durante a janela não reiniciam o prazo. Após o vencimento,
uma nova leitura abaixo de 15 cm pode abrir outra janela, mesmo sem afastar o
objeto. A navegação é reiniciada em cada transição; resultados de inferências
que atravessarem uma transição são descartados.

O controle renova movimentos somente enquanto a decisão visual permanece
válida. Uma falha serial solicita parada e inicia a reconexão automática,
mantendo a visão ativa. Se a comunicação ficar indisponível, o watchdog da
ESP32 aplica a parada após três segundos. Sem um alvo anterior, a decisão é `s`;
se um alvo acompanhado desaparecer, a parada ocorre ao vencer a permanência.
A rotina de controle verifica o vencimento independentemente da inferência. A permanência não adia
a parada na faixa inferior, em falhas ou no fim da janela ultrassônica.

No modo motores, `s` aplica o pulso mínimo de 1000 µs aos dois ESCs. O firmware
usa PWM de 50 Hz, resolução de 16 bits e pulsos de 1000–2000 µs. A potência
inicial é 30% por ESC, com alvo de 1300 µs. Há armamento de três segundos e rampa
não bloqueante de 15 µs a cada 20 ms. No modo OLED, nenhum PWM é gerado.
A tela é inicializada ao ligar e mostra o comando interpretado e as três distâncias
em centímetros nos dois modos: `Dist1`, `Dist2` e `Dist3`, correspondentes aos
ECHOs 19, 35 e 32, respectivamente. Sem leitura válida, a linha daquele sensor
mostra `sem eco`. A menor distância válida é usada para a ativação; sensores
sem resposta não impedem a ativação pelos demais.
Os três HC-SR04 são medidos a cada 100 ms durante a operação.

### Visualização e registros

O vídeo é exibido por padrão e mostra as linhas divisórias, as bounding boxes,
a confiança, o alvo selecionado e o comando atual. O reconhecimento também
pode operar sem janela ou processar uma imagem estática.
Durante a espera pelo HC-SR04, a câmera e as linhas continuam visíveis, com
comando `s`; a inferência e as caixas recentes continuam sendo atualizadas.

O terminal registra timestamp, região, objeto, quantidade de garrafas detectadas
e comando. O arquivo JSONL guarda os dados completos, incluindo caixa, centro,
confiança e estado da aproximação, com rotação de aproximadamente 2 MB e três
arquivos anteriores. A quantidade conta somente `bottle` no quadro, sem confirmar
coleta física. Os exemplos de execução e leitura dos logs estão no
[guia de testes](#logs-e-acompanhamento).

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
30 s do sensor para iniciar a inferência e movimentar os motores.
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
o processo separado recebe a mesma configuração já validada, inclusive nas
reinicializações automáticas. O evento `configuracao` no log registra o caminho
absoluto do arquivo e os parâmetros efetivamente utilizados.

A leitura acontece ao iniciar o programa. Depois de editar o JSON, reinicie a
execução para aplicar as alterações; reconectar a serial ou reiniciar somente
o processo do modelo não relê o arquivo. `models/yolo_ecoflutuador/config.example.json`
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

O intervalo de 300 ms entre detecções não garante esse desempenho. A inferência
roda em um processo separado do controle serial e da janela. Resultados com
mais de 2,5 s desde a captura são descartados; se o modelo não entregar uma
decisão válida, os motores ficam parados e o reconhecimento continua. Meça a
latência na Raspberry: esse limite não deve ser ampliado para mascarar um
modelo lento. O watchdog e a janela dos sensores continuam no firmware.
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
leitura abaixo de 15 cm em qualquer HC-SR04, por uma janela de 30 segundos.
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
`INICIAR:1`, enviado após o disparo do sensor, e opera na janela de 30 s.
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
Ao terminar a janela, confira `INICIAR:0` e a parada, mesmo que ainda haja uma
garrafa na câmera. O firmware rejeita movimentos enquanto aguarda o sensor.
Sem eco válido, nenhuma janela deve começar. Para conferir o vencimento,
execute sem `--duration` ou use um tempo maior que 30 s e afaste o objeto do
sensor após o disparo. Se ele continuar abaixo de 15 cm, a próxima leitura
após o vencimento poderá abrir outra janela. Leituras próximas ou sem eco
durante uma janela não reiniciam nem encerram seu prazo.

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

Confira a sequência `d → w → a → s`, a parada ao perder o alvo e o timeout.
Aproxime um objeto abaixo de 15 cm de qualquer um dos três HC-SR04 e confira
`INICIAR:0` e a parada ao completar 30 s. Para testar só a câmera, execute
sem `--serial-port` e sem `--output motors`. A preparação completa também está no
[guia físico](docs/TESTE_FISICO_RPI5.md).

### Configuração do reconhecimento

Edite [config.json](config.json) e reinicie o programa para aplicar as mudanças.

| Parâmetro | Valor atual | Efeito |
|---|---|---|
| `camera.device_index` | `0` | Índice da webcam |
| `camera.width` / `height` | `640` / `480` | Resolução solicitada |
| `camera.fps` | `30` | FPS solicitado à câmera e limite de atualização do vídeo ao vivo |
| `detector` | `ssd_mobilenet` | Modelo selecionado; pode ser sobrescrito por `--detector` |
| `ssd_mobilenet.confidence_threshold` | `0.45` | Confiança mínima |
| `ssd_mobilenet.input_width` / `input_height` | `320` / `320` | Entrada da rede |
| `ssd_mobilenet.detection_types` | `["bottle", "cell phone"]` | Classes reconhecidas e usadas para navegação |
| `yolo.model_path` | `models/yolo_ecoflutuador/models/best (1).onnx` | Modelo YOLO usado pelo OpenCV |
| `yolo.labels_path` | `models/yolo_ecoflutuador/models/classes.txt` | Nomes das classes na ordem da saída ONNX |
| `yolo.confidence_threshold` | `0.45` | Confiança mínima do YOLO |
| `yolo.image_size` | `320` | Tamanho solicitado para entrada do YOLO |
| `yolo.device` | `cpu` | Único dispositivo aceito pelo detector ONNX |
| `yolo.detection_types` | `["bottle"]` | Classes YOLO usadas para navegação |
| `detection_interval_ms` | `300` | Intervalo mínimo entre inferências |
| `image_processing.enabled` | `true` | Redução proporcional no fluxo SSD |
| `image_processing.max_width` / `max_height` | `640` / `480` | Limites do frame preparado para o SSD |
| `display.bottom_zone_ratio` | `0.8` | Linha horizontal em 80% da altura |
| `navigation.horizontal_hysteresis_ratio` | `0.03` | Margem de troca de região |
| `navigation.target_max_distance_px` | `90` | Distância máxima para associação por centro |
| `navigation.target_min_iou` | `0.1` | Sobreposição mínima para associação |
| `navigation.target_missing_frames` | `3` | Inferências ausentes para liberar o alvo |
| `navigation.target_hold_ms` | `1800` | Prazo máximo do último movimento após perder o alvo, em milissegundos |

Para ajustar a permanência do comando durante uma perda breve, edite
`navigation.target_hold_ms` no `config.json` e reinicie o Python. Por exemplo:

```json
"target_hold_ms": 1800
```

O valor é em milissegundos desde a primeira inferência sem o alvo; `0` desativa a
permanência. Ausências consecutivas não renovam o prazo. Reencontrar o alvo
zera a contagem para uma perda futura. A faixa inferior, falhas e
o encerramento da janela ultrassônica continuam provocando parada imediata.
O JSONL marca a perda breve como `alvo_temporariamente_perdido`. Quando o prazo
vence sem nova decisão válida, `estado_controle` passa para
`aguardando_deteccao_recente`. A idade máxima da imagem pode encurtar a permanência.

FPS e inferência são controles separados: o vídeo é atualizado até 30 vezes
por segundo, e o intervalo de 300 ms permite no máximo cerca de 3,3 inferências
por segundo, se o modelo acompanhar esse ritmo. A captura real depende da
câmera. O processo recebe o frame mais recente ao ficar livre, sem acumular
trabalho. Meça a duração e a idade do resultado na Raspberry; uma imagem com
2,5 s ou mais já não pode autorizar movimento no perfil atual.

Os prazos de validade, controle, reinício e reconexão estão na seção `runtime`.
Os valores e seus efeitos estão em
[Recuperação autônoma](#recuperação-autônoma-e-validade-das-decisões).

Os caminhos do modelo são relativos ao JSON:

```text
models/ssd_ecoflutuador/frozen_inference_graph.pb
models/ssd_ecoflutuador/ssd_mobilenet_v3_large_coco_2020_01_14.pbtxt
models/ssd_ecoflutuador/coco.names
models/yolo_ecoflutuador/models/best (1).onnx
models/yolo_ecoflutuador/models/classes.txt
```

`coco.names` usa um nome por linha, com o ID definido pela posição. A origem e
os hashes dos arquivos SSD estão em [models/origem.json](models/origem.json).
`display` configura a linha inferior; a janela é controlada pelo comando.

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
| `TIMEOUT:s` | Parada após três segundos sem mensagens de movimento/heartbeat |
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
localmente após 30 s; `h` não prolonga essa autorização. `INICIAR:1/0` são
mensagens enviadas pela ESP32, não comandos manuais para forçar a liberação.

A configuração é mantida apenas em RAM e reaplicada pelo Python a cada execução.
Para trocar o modo, encerre o programa e inicie novamente com os argumentos desejados.

O Python espera até oito segundos por `READY` e um segundo por confirmação.
Suprime movimentos repetidos e envia `h` no máximo uma vez por segundo, quando
uma decisão recente mantém o comando. A renovação é feita pela rotina de
controle serial independente, mas somente enquanto a decisão visual permanece
dentro do prazo de validade. Para este teste, grave o
firmware atualizado, que informa a liberação contínua ou pelo HC-SR04.

Falhas de comunicação solicitam `s`, invalidam a decisão e iniciam a reconexão
automática sem encerrar o vídeo. A inferência aguarda novamente o sensor. Quando a serial está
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
| Estado `aguardando_deteccao_recente` | Ver `inferencia_concluida`, `deteccao_descartada` e idade da imagem; o padrão aceita menos de 2,5 s |
| Estado `reconectando` | Ver `serial_falha`, mensagens RX/TX, perfil do firmware e ligação da UART |
| Reinícios frequentes do modelo | Ver `inferencia_falha`, pesos, dependências, memória e duração da inferência |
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

### Recuperação autônoma e validade das decisões

O reconhecimento ao vivo tem três responsabilidades separadas:

- O processo de inferência carrega o SSD ou YOLO e processa uma imagem por vez.
  Ao terminar, recebe o frame mais recente; não há fila acumulada de imagens.
- A rotina `controle-uart` é a única que abre, lê, escreve e fecha a serial.
  Ela acompanha o sensor, atualiza a navegação e verifica a validade da decisão.
- O ciclo principal mantém o vídeo, supervisiona o processo do modelo e tenta
  reabrir a câmera quando a captura falha. Caixas continuam visíveis durante
  uma falha serial; isso não significa autorização de movimento.

O prazo de uma decisão começa na **captura**, não na conclusão da inferência.
Ao vencer, o controle envia parada. Heartbeats não prolongam esse prazo.
O limite de permanência após perder o alvo vem de `navigation.target_hold_ms`
(1,8 s por padrão) e pode ser encurtado pela validade da imagem. O bloqueio da aproximação na faixa inferior
continua ativo até a perda confirmada do alvo ou uma nova janela do sensor.

Uma falha de confirmação, timeout, reinicialização da ESP32 ou erro de protocolo
leva ao estado `reconectando`. O sistema solicita parada, fecha a conexão e
repete o handshake e a configuração. As tentativas usam espera crescente,
limitada a 30 s, sem exigir confirmação humana. Após conectar ou mudar a janela
do sensor, somente uma imagem capturada depois dessa transição pode autorizar
movimento. Decisões pendentes anteriores são descartadas.

A seção `runtime` do `config.json` controla os prazos:

| Campo | Padrão | Uso |
|---|---:|---|
| `result_max_age_s` | 2,5 s | Idade máxima da imagem que autoriza uma decisão; deve ser menor que 3 s |
| `control_interval_s` | 0,05 s | Espera entre ciclos de controle, além do tempo das operações serial |
| `inference_timeout_s` | 10 s | Reinicia o processo se uma inferência não terminar |
| `model_start_timeout_s` | 60 s | Limite para carregar o modelo no processo separado |
| `retry_initial_s` | 1 s | Espera inicial para nova tentativa após falha |
| `retry_max_s` | 30 s | Limite da espera crescente entre tentativas |
| `camera_timeout_s` | 5 s | Tempo sem frame novo antes de tentar reabrir a câmera |

A janela exibe o estado do controle, incluindo `aguardando_sensor`,
`aguardando_deteccao_recente` e `reconectando`. O programa tenta se recuperar
enquanto estiver aberto. `q`, `Esc`, `Ctrl+C` e `--duration` continuam encerrando
a execução. Configuração inválida e falha ao iniciar a interface são reportadas
como erro; a recuperação não altera automaticamente o modelo, o firmware ou a
configuração fornecida.

A confirmação serial ainda tem limite de 1 s. Uma confirmação em andamento
pode atrasar a parada solicitada pelo controle; o watchdog de 3 s permanece
como proteção local da ESP32. Esta aplicação Python não é um controlador de
tempo real. Não há mudança de firmware necessária para usar a recuperação.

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
mantida, inclusive quando um reenvio é suprimido ou substituído por heartbeat.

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
reconexão, reinício de inferência travada e continuidade do vídeo em falhas.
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
2. **Validar recuperação e comunicação.** Conferir parada por decisão vencida,
   perda de conexão, reconexão e exigência de imagem nova antes da retomada.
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
