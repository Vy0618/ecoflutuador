# Revisão do EcoFlutuador — 1 de dezembro de 2026

## Escopo e histórico

Revisados os módulos Python ativos, firmware, configuração, testes e histórico
Git. A base é `b5a2e9f` (reconstrução); comparada com `632a09a` (simplificação)
e `fdc6574` (correções de ativação). No firmware não foi necessária alteração.
O histórico confirma que o código anterior aguardava CMD_OK por até um segundo
no envio de movimento; esse mecanismo não existe na arquitetura atual.

A solicitação atual de permanência de um segundo substitui os 200 ms anteriores.
Ela foi aplicada ao comando após a última detecção válida concluída. A janela
ultrassônica continua fixa em 30 segundos, controlada somente pela ESP32.
Os documentos históricos que mencionam 200 ms descrevem a configuração anterior.

## Problemas e correções

| Encontrado | Correção |
|---|---|
| Configuração ainda retinha movimento por 200 ms | `target_hold_ms=1000` no JSON; teste de limite em 999/1001 ms |
| Resultado de inferência lenta podia renovar movimento de uma imagem antiga | Rejeição de captura com idade igual ou superior ao prazo de retenção; verificação de ordem captura/conclusão/recepção |
| Dono da UART era único apenas dentro de uma execução | Abertura POSIX exclusiva com PySerial; teste em pseudoterminal de segunda abertura e liberação após fechar |
| Imagem completa voltava pela fila de respostas | A resposta contém apenas metadados/detecções; o processo principal conserva o frame enviado |
| OpenCV podia utilizar vários threads internos de processamento | Processo de inferência limitado a um thread OpenCV; não há mudança de modelo |
| Interface redesenhava a cada ciclo do controle | Atualização visual limitada a 10 Hz; controle permanece com intervalo solicitado de 20 ms |
| Descoberta geral misturava arquiteturas incompatíveis | Testes antigos preservados em `tests/legacy/`, sem importação pela descoberta padrão |

Não foram acrescentados reconectores, retries, novos estados ou dependências.
Não foram removidos watchdog, validação da configuração inicial, rejeição de
janelas antigas ou parada ao encerrar. O frame de resposta mantém a mesma
interface pública, mas não atravessa novamente o canal entre processos.

## Recursos e concorrência

- Thread principal: única proprietária da UART; processa estados, decisões,
  saída serial e interface gráfica. A checagem de proprietário continua ativa.
- Thread de câmera: única leitora da câmera; lock curto apenas para entregar
  frame/erro. `VideoCapture.read()` fica fora do lock e fora da thread serial.
- Um processo de inferência: criado na primeira ativação e mantido entre janelas.
  Uma tarefa por vez; nenhuma inicialização repetida a cada frame ou sensor.
- Filas do multiprocessing possuem threads internas de transporte; nenhuma
  acessa a UART. A fila de entrada continua transportando uma imagem por tarefa;
  a resposta não transporta mais a imagem completa.
- ESP32: um loop, uma porta operacional, três ECHOs medidos juntos. A espera
  máxima da medição é 30 ms no total, não 30 ms por sensor.

Não foi identificado ciclo de aquisição de locks no caminho do controle. As
esperas de saída do processo e da câmera são limitadas e acontecem depois da
solicitação de parada/fechamento da UART. Inferência silenciosamente travada
continua ocupada, mas não impede o controle de expirar o comando; não há restart
automático. Erro explícito ou morte do processo encerra com solicitação de parada.

Limites preservados: escrita serial pode esperar até 100 ms; abertura do driver
e chamadas nativas da câmera/GUI não possuem garantia de tempo real. Reduzir
redesenhos não elimina a possibilidade de travamento de GUI. Em operação sem
necessidade de vídeo, usar `--no-display` remove esse caminho. O watchdog da
ESP32 é a proteção independente se o processo principal deixar de enviar.
Exclusão POSIX impede outra instância cooperante; não prova ausência de serviços
externos que ignorem o bloqueio da porta.

## Por que os motores podem parar

O JSON anterior tinha intervalo mínimo de inferência de 100 ms e retenção de
apenas 200 ms. A frequência real pode ser menor e provocar parada entre imagens;
essa é uma causa plausível no código, não um diagnóstico físico confirmado.
Além disso, perda de associação do alvo (distância máxima 90 pixels), chegada,
fim dos 30 s e watchdog de 3 s são causas previstas de parada. PWM, alimentação,
interferência e mapeamento UART não foram medidos nesta revisão.

Uma imagem que leve mais de um segundo para chegar como resultado agora é
rejeitada; o prazo de retenção não deve mascarar uma decisão obsoleta. Não há
ACK obrigatório para cada movimento. Uma falha explícita de leitura/escrita
invalida a autorização, solicita parada e termina com erro, liberando a porta
para uma nova execução. Não há loop infinito de reconexão.

Perda física total de UART pode impedir que `s` chegue: nesse caso a ESP32 para
pelo watchdog. Perda unilateral apenas do retorno pode não gerar exceção no
Python; o firmware continua sendo responsável por rejeitar comandos fora da
janela e parar ao expirar. Não foi acrescentado heartbeat/reconector para
ocultar essa limitação ou tratar ACK ausente como erro fatal.

## Fluxo resultante

Inicializar JSON e configurar ESP32 → aguardar ultrassom → leitura válida abaixo
de 15 cm autoriza 30 s → executar somente o modelo selecionado → aceitar resultado
novo e atual → calcular direção → reter comando por até 1 s sem nova detecção →
parar somente motores se prazo vencer → continuar reconhecimento até fim da janela.
Chegada pela linha inferior para motores; nova janela exige nova leitura válida.
Uma nova detecção válida pode retomar movimento dentro da mesma janela.

## Verificação e limitações

A primeira descoberta geral executou 64 testes e apresentou uma falha e 42 erros
(incluindo subtestes), provenientes dos testes legados: imports removidos,
assinaturas antigas e protocolo anterior. Esses arquivos foram preservados em
`tests/legacy/`, não adaptados artificialmente para aprovar a nova implementação.

Depois da separação e das correções, a descoberta da suíte atual passou com
**46 testes**, incluindo os oito cenários internos da simulação do firmware.
Cobertura: UART sem ACK, confirmação atrasada, escrita parcial, erro explícito,
exclusão de segunda abertura em pseudoterminal, ausência de frames/detecções,
janela fixa, retenção de um segundo, imagens obsoletas, fechamento e execução
real dos dois modelos em CPU com imagem sintética.

```bash
python -m unittest discover -s tests
# ou
python scripts/test_new_version.py
```

Não houve recompilação do firmware porque ele não foi alterado; sua lógica foi
novamente exercitada pelos testes C++. A aprovação anterior de compilação dos
perfis UART2/USB permanece registrada em NOVA_VERSAO.md.

Não havia portas ttyAMA/ttyUSB/ttyACM disponíveis neste ambiente. Nenhum teste
físico foi realizado, placa gravada ou motor acionado. Seguir o roteiro de
VALIDACAO_NOVA_VERSAO.md, agora com retenção de um segundo: primeiro saída OLED
sem alimentação de potência dos motores; depois teste controlado com uma pessoa
responsável pelo equipamento e propulsão desacoplada ou adequadamente contida.
Imobilizar o casco não elimina o risco de hélices em movimento.

A estabilidade física, a precisão marítima e os tempos reais na Raspberry ainda
precisam ser medidos. Não é possível garantir ausência absoluta de deadlocks ou
starvation em drivers nativos apenas com revisão e testes simulados.

## Arquivos modificados

- `config.json`: retenção de um segundo.
- `ecoflutuador/runtime.py`: rejeição de imagens antigas e frequência da GUI.
- `ecoflutuador/inference.py`: resposta leve e um thread interno OpenCV.
- `ecoflutuador/serial_protocol.py`: abertura exclusiva da porta.
- `tests/test_stage7.py`, `tests/test_serial_protocol.py`: regressões novas/atualizadas.
- `tests/legacy/`: testes históricos realocados com nota de contexto.
- `README.md`, `docs/NOVA_VERSAO.md`, `docs/VALIDACAO_NOVA_VERSAO.md` e este
  relatório: atualização do comportamento e resultados.
