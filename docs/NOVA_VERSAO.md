# Nova versão — contexto e contrato de implementação

> Revisão posterior: retenção alterada para **1 segundo**. Referências a 200 ms
> abaixo são históricas. A suíte atual possui 46 testes; consulte
> [REVISAO_ATUAL.md](REVISAO_ATUAL.md) para correções e limitações.

## Passo 2: dois estados operacionais

| Estado | Inferência | Motores | Transição |
|---|---|---|---|
| Aguardando ultrassom | Inativa | Parados | Nova distância válida maior que zero e abaixo de 15 cm |
| Reconhecimento ativo | Autorizada | Somente conforme o alvo | 30 segundos desde a ativação |

A ESP32 é a única responsável pelos 30 segundos. Leituras durante a janela,
detecções, comandos e ausência de objetos não alteram o prazo. Ao expirar,
é obrigatório parar os motores e informar a espera à Raspberry. Uma leitura
posterior pode abrir nova janela, mesmo que o objeto continue próximo.

`firmware/ControleESP32/RecognitionWindow.h` implementa o timer com `millis()`
recebido como argumento. Não depende de Arduino, UART, sensores ou motores.
O futuro loop deve chamá-lo continuamente. Só deve passar distância quando
houver uma leitura nova; usar o menor valor válido dos três sensores. Sem leitura,
omitir a distância. Não reaproveitar a última leitura para ativar outra janela.
A atualização que encerra uma janela não pode abri-la novamente no mesmo ciclo.

`ecoflutuador/operating_state.py` reflete o estado comunicado pela ESP32.
Começa inativo e não possui temporizador paralelo. Repetições do estado ativo
não criam outra janela. Cada ativação possui um identificador para a futura
integração rejeitar inferências da janela anterior. Autorizar movimento não é
ordenar movimento: sem alvo, o comando deverá continuar sendo parada.

## Escopo e próximos passos

O usuário removeu os módulos e o firmware anteriores e substituiu o script
principal antes deste passo. Essas alterações foram preservadas. Não restaurar
a implementação antiga. Os testes antigos ainda existem, mas dependem de
arquivos removidos e não validam a nova arquitetura.

Os passos 2 a 7 estão implementados: estados, serial, firmware, coordenação,
detectores e navegação. O firmware já compila e `object-ident.py` integra o
fluxo completo. Os relatos abaixo dos passos 2 a 5 registram seu escopo naquela
etapa; as restrições de detector/movimento pendentes foram superadas nos passos
6 e 7. A validação física ainda está pendente. O README antigo ainda descreve partes da versão removida;
este documento é a referência da reconstrução até a revisão final do README.

Validação específica:

```bash
python3 -m unittest discover -s tests -p test_operating_state.py -v
```

Os testes usam eventos e tempos simulados, incluindo o limite exato de 30 s,
ausência de ecos, leitura contínua próxima e estouro do contador de 32 bits.
Não acionam motores nem comprovam funcionamento físico.

Resultado desta etapa: os cinco testes específicos passaram. A checagem geral
de espaços do Git apontou somente espaços finais no `object-ident.py` alterado
pelo usuário; esse arquivo não foi modificado nesta etapa.

## Passo 3: protocolo serial

Implementado em `ecoflutuador/serial_protocol.py`. Esta é uma implementação nova,
sem integração com o script antigo e sem depender de `esp32_link.py` removido.

UART: 115200 baud, ASCII, uma mensagem por linha terminada em `\n` (`\r\n`
também é aceito). A leitura usa `timeout=0`; a escrita tem limite de 100 ms.
Somente a thread que abre a porta pode ler, escrever e fechar. A futura thread
de controle deverá criar o objeto e chamar `poll()` continuamente, mesmo sem
objetos detectados. O protocolo não cria threads ou processos por conta própria.

### Contrato para o firmware do passo 4

| Direção | Mensagem | Comportamento |
|---|---|---|
| Raspberry → ESP32 | `s` | Parar, inclusive antes da configuração |
| Raspberry → ESP32 | `CONFIG:MOTORES:1` | Configurar motores com ativação ultrassônica |
| Raspberry → ESP32 | `CONFIG:OLED:1` | Teste visual sem PWM, com ativação ultrassônica |
| ESP32 → Raspberry | `CONFIG_REQUIRED` | Boot concluído ou linha inválida antes da configuração; solicita configuração |
| ESP32 → Raspberry | `CONFIG_OK:MOTORES:1` ou `CONFIG_OK:OLED:1` | Confirmar exatamente o modo recebido |
| ESP32 → Raspberry | `ARMING` | Preparação da saída em andamento |
| ESP32 → Raspberry | `READY` | Saída pronta após configuração |
| ESP32 → Raspberry | `INICIAR:0` / `INICIAR:1` | Informar estado inicial e cada transição da janela |
| Raspberry → ESP32 | `a`, `w`, `d` | Atualizar o movimento, somente em janela ativa |
| ESP32 → Raspberry | `CMD_OK:<comando>` | Diagnóstico opcional, sem espera no Python |
| ESP32 → Raspberry | `TIMEOUT:s` | Watchdog parou motores; reconhecimento pode continuar |
| ESP32 → Raspberry | `ERROR:<motivo>` | Erro explícito, exige parada e deve ser apresentado |

A Raspberry envia `s` e a configuração ao abrir a porta. Se a abertura reiniciar
a ESP32, responde ao pedido `CONFIG_REQUIRED` enviando a configuração novamente.
A inicialização exige a confirmação exata e depois `READY` em até oito segundos.
O estado recebido antes da confirmação da configuração é ignorado. O firmware
deve enviar o estado após `CONFIG_OK` (preferencialmente depois de `READY`).
O firmware aceita configuração repetida enquanto parado, sem reiniciar
continuamente a preparação dos ESCs. O timeout inicial não é renovado.

Durante operação não há espera, timeout ou tentativa de reenviar baseada em
`CMD_OK`. A próxima decisão é responsabilidade do controle; ACK ausente não
encerra o reconhecimento. `send()` retornar true significa somente que todos
os bytes foram escritos, não que o motor executou o movimento.

Cada movimento recebe `activation_id`, obtido de `link.gate` junto da decisão.
Antes de transmitir, o protocolo lê estados pendentes. Se a janela terminou ou
mudou, rejeita a decisão antiga. `INICIAR:0` também solicita `s`. A ESP32 deverá
parar localmente ao expirar e rejeitar movimentos fora da janela. O prazo de
200 ms e a cadência de comandos serão implementados no controle, no passo 7.

Mensagens parciais são acumuladas. Linhas maiores que 128 bytes são descartadas
até a próxima quebra de linha; linhas desconhecidas não alteram o estado. Cada
`poll()` lê no máximo 4096 bytes e devolve as linhas recebidas para o futuro log.
Falhas de leitura/escrita, configuração divergente, reinício da placa e erros
explícitos solicitam parada e desabilitam a autorização. Sem conexão física,
a execução da parada depende do watchdog local implementado no passo 4.

Teste específico (13 testes, sem hardware):

```bash
python3 -m unittest discover -s tests -p test_serial_protocol.py -v
```

Cobre configuração, fragmentação, 100 envios sem ACK, resposta atrasada,
mudança de janela durante envio, sincronização após linha inválida, timeout
inicial, escrita incompleta, erro explícito, propriedade única da UART e saída
sem confirmação. O módulo ainda não deve ser anunciado como aplicação completa
nem como validado na Raspberry/ESP32.


## Passo 4: firmware implementado e verificado

Arquivos em `firmware/ControleESP32/`:

- `ControleESP32.ino`: configuração, parser serial, estados, watchdog e OLED.
- `RecognitionWindow.h`: janela fixa de 30 segundos do passo 2.
- `UltrasonicSensors.h`: TRIG compartilhado, acompanhamento simultâneo dos três
  ECHOs e menor distância válida. Cada medição dura no máximo 30 ms; não há
  três esperas sequenciais. As distâncias são apagadas antes de cada medição.
- `Motors.h`: PWM de 50 Hz, pulsos de 1000–1300 us para a potência de referência
  de 30%, rampa de 15 us por atualização de 20 ms e parada imediata em 1000 us.
- `platformio.ini`: ESP32 Dev Module, perfis `esp32` (UART2) e `esp32-usb`.

Pinagem atual: UART RX16/TX17, ESCs13/14, TRIG21, ECHOs19/35/32,
OLED SDA23/SCL22, endereço 0x3C. Os ECHOs necessitam adequação de nível para
3,3 V. Após configurar OLED, o modo não gera PWM; ausência do OLED não impede
o modo motores. O boot sempre prepara os ESCs com pulso de parada antes de
conhecer o modo solicitado pelo Python.

A inicialização prepara os dois ESCs em 1000 us durante três segundos antes de
abrir a serial ou inicializar sensores e tela. A primeira configuração de motores
reaproveita esse preparo, confirma o modo e envia READY. Só então uma leitura
nova pode ativar a janela. Configurar OLED remove o PWM e libera READY; voltar
a motores reinicia o preparo de três segundos. Repetir a mesma configuração
preserva o prazo de preparação e a janela. Configuração em movimento solicita
parada e informa erro. Linha inválida antes da configuração mantém parada e
solicita CONFIG_REQUIRED para recuperação na mesma conexão; após configurar,
continua gerando ERROR:COMANDO_INVALIDO.

A UART processa mensagens sem esperar confirmações da Raspberry. Um comando
válido atualiza o movimento e a ESP32 emite CMD_OK apenas como diagnóstico.
Fora da janela, movimentos são rejeitados. Ao expirar a janela, a ESP32 para e
publica INICIAR:0 antes de permitir ativação por leitura posterior. Não é
necessário afastar o objeto para permitir uma nova janela.

O watchdog para os motores após três segundos sem comando válido, informa
TIMEOUT:s e mantém a janela. A tolerância de 200 ms por perda visual continua
reservada ao controle Python do passo 7. A medição dos sensores tem espera
limitada a 30 ms; a atuação dos temporizadores ocorre nas passagens do loop,
com pequena latência de leitura e atualização do OLED, sem promessa de tempo real.

### Verificação do passo 4

Comando de compilação (não grava placa):

```bash
pio run -d firmware/ControleESP32 -e esp32 -e esp32-usb
```

Ambos os perfis compilaram com sucesso com espressif32 7.0.1 e Arduino-ESP32
2.0.17. Uso aproximado: 22 KB RAM e 308 KB flash. Neste ambiente foi necessário
usar `PLATFORMIO_CORE_DIR=/tmp/ecoflutuador-pio` para não escrever no cache global
somente para leitura; isso não é requisito do projeto.

Simulação com `python3 -m unittest discover -s tests -p test_new_firmware.py -v`:
oito cenários passaram (motores, OLED, falha de OLED e falha de PWM, nos pares
core2/UART2 e core3/USB). Verifica preparação, configuração repetida, ecos
simultâneos, ausência de eco, direções, rampa, watchdog, janela fixa, reativação,
parser parcial/inválido e desligamento de PWM na troca de modo. Core3 foi
verificado por simulação das APIs; a compilação real utilizou core2.

Uma expectativa incorreta do teste OLED foi corrigida: repetir configuração
não apaga a janela. Não foi alterado o contrato para satisfazer o teste.

### Revisão dos passos 2 e 3

Os cinco testes de estados passaram, incluindo expiração exata no relógio
simulado e rollover de 32 bits. Os 13 testes seriais passaram, incluindo 100
envios sem ACK. Na integração com o firmware, READY repetido foi tornado
idempotente no Python; não cria nova janela nem é considerado reinício.
CONFIG_REQUIRED durante operação e ARMING inesperado ainda informam reinício.

Não foram executados os testes antigos que dependem da arquitetura removida.
Não houve gravação de firmware, acionamento de motores ou validação física.
O programa completo de visão e navegação ainda depende dos passos 5 a 7.


## Passo 5: JSON, caminhos e coordenação Python

Implementado em `object-ident.py`, `ecoflutuador/configuration.py`,
`ecoflutuador/camera.py` e `ecoflutuador/runtime.py`. O script antigo com caminhos
`/home/eco/Desktop/Object_Detection_Files/` foi substituído. A pasta encontrada
no repositório é `models/`, no plural; os arquivos não foram movidos.

O `config.json` da raiz é carregado uma única vez, independentemente da pasta
atual do terminal. `--config` escolhe outro JSON. Caminhos de modelos relativos
são resolvidos a partir da pasta desse JSON e convertidos em caminhos absolutos.
Somente os arquivos do detector selecionado são exigidos. Os argumentos
`--detector`, `--serial-port`, `--output`, `--camera-index` e `--no-display`
substituem apenas os valores explicitamente fornecidos. O JSON registra também
os parâmetros de detecção e retenção que serão usados nos passos 6 e 7.
Não existe leitura de um segundo JSON dentro das pastas dos modelos.

Verificar a configuração efetiva sem abrir câmera, UART ou modelo:

```bash
python object-ident.py --check-config
python object-ident.py --detector yolo --check-config
```

Acompanhar câmera e ativação ultrassônica (nesta etapa, apenas comandos de parada):

```bash
python object-ident.py --detector ssd_mobilenet --serial-port /dev/ttyAMA0 --output motors
```

Para SSH sem janela, acrescentar `--no-display`; `--duration 20` encerra após
20 segundos. Também é possível encerrar com Ctrl+C, Q, Esc ou fechar a janela.
O terminal informa o arquivo JSON, detector selecionado, configuração da placa
e mudanças de estado. A janela identifica explicitamente que detecção e
navegação estão pendentes; não desenha caixas fictícias.

A captura roda em uma thread própria, mantendo somente a imagem mais recente.
A thread principal abre e controla sozinha a UART, consulta a ESP32 e atualiza
a interface. A câmera pode mostrar vídeo durante a espera, mas apenas frames
novos capturados na janela ativa são disponibilizados à futura inferência.
Cada entrega informa o identificador da janela. Não há segundo timer de 30 s.

O coordenador continua sem frames e sem ACK. Nesta etapa envia somente `s` a
cada 100 ms, inclusive enquanto aguarda o sensor após READY. Erros explícitos
são apresentados; ao sair, solicita parada e fecha a UART antes de aguardar a
câmera. Não há supervisor de reinício. Se o driver da câmera bloquear a captura,
o fechamento espera até dois segundos e informa o problema.

Validação: 11 testes passaram com:

```bash
python3 -m unittest discover -s tests -p test_stage5.py -v
```

Incluem os caminhos reais de SSD/YOLO, execução do comando em outro diretório,
JSON alternativo, prioridade dos argumentos, seleção de frames por janela,
ausência de frames/ACK, duração limitada e ordem de fechamento dos recursos.
Não foi aberto hardware real. A seleção do detector já existe, mas os pesos
não são carregados nesta etapa. A execução do modelo e os movimentos serão
integrados nos passos 6 e 7, respectivamente.


## Passo 6: SSD e YOLO integrados

`ecoflutuador/detection/factory.py` escolhe somente o modelo configurado.
`ssd.py` implementa MobileNet V3 em OpenCV CPU e a fábrica reutiliza o detector
ONNX de `models/yolo_ecoflutuador/yolo_detector.py`. Ambos retornam o mesmo
`Detection`: classe, confiança e caixa (x1, y1, x2, y2) na imagem original.
O SSD usa escala 1/127,5, média 127,5 e troca BGR/RGB. O YOLO usa letterbox e
restaura as coordenadas removendo padding e escala. Não foram adicionados CUDA,
PyTorch ou Ultralytics.

`ecoflutuador/inference.py` cria um único processo na primeira autorização dos
sensores. Ele fica carregado entre janelas, sem reinícios automáticos. Há no
máximo uma imagem em processamento; novas imagens não formam fila crescente.
Uma inferência já iniciada pode terminar após expirar a janela, mas o resultado
é descartado e nenhuma nova imagem é enviada enquanto aguarda ultrassom.
O carregamento inicial consome parte da primeira janela de 30 segundos.

A interface desenha caixas uma única vez, sobre o próprio frame analisado,
e remove resultados antigos após 500 ms ou mudança de janela. Esse prazo é
somente visual e não modifica a validade de 200 ms dos comandos. Resultados
vazios são normais; erros explícitos do modelo são apresentados e solicitam
parada ao encerrar. O mesmo JSON carregado pelo programa é passado ao processo.

Os cinco testes do passo 6 passaram: contrato/filtragem SSD, recuperação de
coordenadas YOLO, autorização por janela, processo único e execução dos dois
modelos reais em imagem sintética. Não medem precisão marítima nem latência
na Raspberry.

## Passo 7: navegação e permanência curta

`ecoflutuador/navigation.py` seleciona a maior caixa inicialmente e associa o
alvo seguinte pela mesma classe e centro mais próximo dentro de 90 pixels.
Após três resultados consecutivos sem associação, libera a referência para
selecionar outro alvo. Não usa rastreador neural ou previsão de posição.

As regiões são os terços horizontais da imagem. Alvo à esquerda solicita `d`
(motor direito), alvo central `w` (ambos), alvo à direita `a` (motor esquerdo).
Uma margem de histerese de 3% reduz alternâncias próximas das divisórias.
O centro atingindo 80% da altura marca chegada e solicita `s`. A chegada fica
retida para a mesma aproximação e só é liberada após perder o alvo pelo número
de resultados configurado, ou ao mudar a janela. É chegada visual, não prova
de captura física pela rede.

`Coordinator.accept()` em `runtime.py` aplica somente resultados novos da
janela atual. A validade do comando termina 200 ms após a conclusão da última
detecção do alvo. Repetir resultado ou receber detecção vazia não renova esse
prazo. Ao vencer, muda para `s`, mantendo reconhecimento e janela ativos.
Uma nova detecção válida permite retomar movimento. O prazo também é conferido
na camada serial após ler eventos pendentes e antes de escrever o movimento.

O controle solicita atualização a cada 20 ms e reenvia o comando atual a cada
100 ms. Mudança de direção ou expiração solicita envio no próximo ciclo sem
esperar a cadência de 100 ms. Essas são cadências solicitadas, sujeitas ao
escalonamento e à escrita serial; não são garantias de tempo real. Se o modelo
leva mais de 200 ms entre resultados, os motores podem parar entre detecções.

Parâmetros no JSON: `navigation.target_hold_ms`, `target_max_distance_px`,
`target_missing_frames`, `horizontal_hysteresis_ratio` e
`display.bottom_zone_ratio`. Nenhum deles renova os 30 segundos da ESP32.

Executar o fluxo com SSD:

```bash
python object-ident.py --detector ssd_mobilenet --serial-port /dev/ttyAMA0 --output motors
```

Com YOLO, trocar apenas `--detector yolo`. Para teste visual sem PWM, usar
`--output oled`; a ativação ultrassônica continua obrigatória. O firmware do
passo 4 precisa estar gravado na placa. `--check-config` continua disponível
para conferir os caminhos sem acessar hardware.

Verificação conjunta:

```bash
.venv/bin/python -m unittest discover -s tests -p 'test_stage[567].py' -v
```

Passaram 25 testes: 11 do passo 5, cinco do passo 6 e nove do passo 7.
O passo 7 cobre direções, histerese, seleção persistente, chegada única,
200 ms desde a última detecção, ausência prolongada, resultado repetido,
reativação e vencimento do comando durante leitura serial.
Nenhuma placa ou motor foi acionado nesta implementação. A avaliação física
permanece necessária antes de considerar o fluxo validado no protótipo.


## Passos 9 e 10: validação e documentação

Em 1 de dezembro de 2026, os 44 testes direcionados da nova versão passaram.
O teste de firmware inclui oito cenários internos. Não foi necessário alterar
código de execução para corrigir falhas nesta rodada. A compilação dos dois
perfis do firmware aprovada no passo 4 continua aplicável, sem alterações nele.

Criado `scripts/test_new_version.py` para executar a suíte da reconstrução sem
misturar os testes legados. README atualizado com esse comando. Resultados,
limitações, roteiro sem PWM, ensaio de propulsão e ficha de aceitação estão em
[VALIDACAO_NOVA_VERSAO.md](VALIDACAO_NOVA_VERSAO.md).

A documentação e a preparação do ensaio estão concluídas. A validação física
não foi executada. O passo 8 não foi implementado como uma etapa adicional;
não há arquivo de log automático conforme a proposta detalhada na conversa.
