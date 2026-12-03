# Testes no computador Linux

O computador substitui a Raspberry Pi: executa o Python, captura a webcam e
executa SSD ou YOLO em CPU. A ESP32 continua responsável pelos ultrassônicos,
OLED e motores quando esses recursos forem usados.

`object-ident.py` e `config.json` são usados tanto no computador quanto na
Raspberry Pi. Para selecionar a câmera, altere `camera.device_index` no JSON:
`0` indica a primeira câmera e `1` a segunda. A numeração depende do sistema;
ela não indica automaticamente se a câmera é interna ou USB.

A configuração padrão usa `serial.output: "motors"` e `/dev/ttyAMA0` para a
Raspberry. No computador, use `--output none` para testar só o reconhecimento ou
informe a porta USB com `--serial-port`. Esses valores também podem ser salvos
em `serial.output` e `serial.port` no mesmo JSON.

## Preparar

Na pasta do projeto, use Python 3.10 ou superior:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Se o ambiente já estiver instalado, basta ativá-lo. Preserve a pasta `models/`
com os arquivos dos modelos. Não é necessário CUDA, PyTorch ou uma GPU dedicada.

## Apenas reconhecimento

```bash
python object-ident.py --output none
python object-ident.py --output none --detector yolo
```

Com `--output none`, o reconhecimento é contínuo e não abre a serial. A câmera
é selecionada por `camera.device_index`, inicialmente `0`.
Use `--camera-index 1` para outra webcam. A janela mostra as detecções; Q, Esc
ou Ctrl+C encerram. `--duration 20` limita a execução a 20 segundos.
`--no-display` permite executar sem janela, mas ainda exige câmera.

Esse modo não testa navegação nem permanência de comandos.

## ESP32 pelo USB e comandos no OLED

Conecte a ESP32 ao computador com um cabo USB de dados. Liste as portas:

```bash
python object-ident.py --list-ports
```

Nos exemplos abaixo, substitua `/dev/ttyUSB0` pela porta listada, que também
pode ser `/dev/ttyACM0`. Feche o monitor serial antes de executar o programa.

A ESP32 precisa do perfil **esp32-usb**. O perfil padrão `esp32` recebe os
comandos pela UART2 nos pinos 16/17, não pela conexão USB do computador.
Para compilar e gravar o perfil USB:

```bash
pio run -d firmware/ControleESP32 -e esp32-usb
pio run -d firmware/ControleESP32 -e esp32-usb -t upload --upload-port /dev/ttyUSB0
```

Depois execute:

```bash
python object-ident.py --output oled --serial-port /dev/ttyUSB0 --diagnostics
```

Este modo usa os ultrassônicos para liberar os 30 segundos de reconhecimento.
O OLED apresenta os comandos, sem PWM nos motores. O terminal registra os tempos
e a associação do alvo; a retenção padrão é de 1000 ms, configurada em
`config.json`. A opção `--output motors` usa o mesmo controle para os motores.

Se ocorrer erro de permissão na porta, confira o grupo proprietário com
`ls -l /dev/ttyUSB0` e o acesso do seu usuário. Não é preciso executar o programa
inteiro como root. Se aparecer timeout de READY, confira a porta, o cabo de dados
e se o perfil `esp32-usb` foi gravado.

Para voltar à ligação da Raspberry pelos GPIOs, grave novamente o perfil
`esp32`. Só use um programa conectado à mesma porta por vez.

## Conferir configuração e software

```bash
python object-ident.py --check-config
python object-ident.py --detector yolo --check-config
python scripts/test_new_version.py
```

`--config outro.json` permite usar um perfil personalizado; os caminhos dos
modelos são relativos à pasta desse JSON. Argumentos da linha de comando
prevalecem sobre seus valores. `--check-config` não abre câmera nem serial.

O mesmo programa aceita portas COM no Windows e `/dev/cu.*` no macOS, com os
comandos de criação/ativação de ambiente próprios desses sistemas. A validação
automatizada desta versão foi feita no Linux; webcam, USB e motores precisam
ser conferidos no equipamento. Tempos de inferência do computador não representam
necessariamente os tempos da Raspberry Pi.
