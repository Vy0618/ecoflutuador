# Validação e entrega — passos 9 e 10

> Revisão posterior: retenção alterada para **1 segundo**. Referências a 200 ms
> abaixo são históricas. A suíte atual possui 46 testes; consulte
> [REVISAO_ATUAL.md](REVISAO_ATUAL.md) para correções e limitações.

## Resultado do passo 9

Verificação realizada em 1 de dezembro de 2026, no ambiente de desenvolvimento.

| Verificação executada | Resultado |
|---|---|
| Estados e janela fixa | 5 testes passaram |
| Protocolo serial | 13 testes passaram |
| Firmware simulado | 1 teste passou, com 8 cenários internos |
| JSON, caminhos, câmera e coordenação | 11 testes passaram |
| SSD/YOLO e processo de inferência | 5 testes passaram |
| Navegação e validade dos comandos | 9 testes passaram |
| Total | **44 testes passaram, sem falhas** |

A verificação inclui uma inferência real com os pesos de cada modelo em imagem
sintética, na CPU deste computador. Isso demonstra carregamento e execução,
não precisão em ambiente marítimo ou desempenho na Raspberry.

Os testes verificam: espera pelo sensor; janela fixa de 30 s; direção pelas
caixas; chegada pela linha inferior; perda curta e prolongada; prazo de 200 ms;
repetição e descarte de resultados; ausência de ACK; imagens indisponíveis;
configuração por JSON; encerramento com parada e propriedade única da UART.

O firmware já havia compilado no passo 4 para os perfis `esp32` e `esp32-usb`
com PlatformIO e Arduino-ESP32 2.0.17. Essa evidência foi preservada: o firmware
não mudou desde aquela compilação e não foi recompilado nesta verificação.
A simulação exercita as interfaces dos cores 2 e 3; não equivale a compilar
para o core 3 nem testar a placa física.

Para repetir somente a suíte da nova versão, com o ambiente ativado:

```bash
python scripts/test_new_version.py
```

O comando retorna código diferente de zero se houver falha. Requer as
dependências de `requirements.txt` e `g++` para a simulação C++. Sem `g++`,
os testes nativos aparecem como ignorados; isso não é aprovação do firmware.
Os testes legados permanecem preservados, mas não integram esta suíte porque
referenciam a arquitetura removida.

## Entrega do passo 10

O README apresenta introdução, recursos, pinagem, instalação, gravação,
comandos e esquema do fluxo. `NOVA_VERSAO.md` registra as decisões de cada etapa.
Este documento registra a evidência disponível e o roteiro físico pendente.

Não houve gravação de placa, acesso à câmera real, acionamento de motores ou
ensaio na água. O passo 8 foi detalhado na conversa, mas o sistema de registros
em arquivo proposto nele não foi implementado: atualmente há mensagens no
terminal e indicação de comando na janela/OLED. Não presumir a existência de
um arquivo de log automático.

## Preparação da validação física

1. Atualizar os arquivos na Raspberry e instalar `requirements.txt` no ambiente
   virtual. Conferir o JSON com `python object-ident.py --check-config`.
2. Verificar se os caminhos absolutos mostrados apontam para os modelos presentes
   na Raspberry. O padrão serial é `/dev/ttyAMA0`; conferir o mapeamento UART
   do sistema e garantir que nenhum outro programa use a mesma porta.
3. Conferir a pinagem do README. Com a alimentação desligada, verificar GND
   comum e adaptação individual dos ECHOs para 3,3 V. Fazer a montagem e os
   testes de propulsão com uma pessoa responsável pelo equipamento.
4. Compilar e gravar o firmware do passo 4 pelo USB, usando o perfil `esp32`
   para a comunicação operacional via UART2. Identificar a porta com
   `pio device list`; o caminho USB de gravação não é `/dev/ttyAMA0`.
5. Começar com a alimentação de potência dos motores desligada e saída OLED.
   Não usar hélices girando livremente como primeiro teste de software.

## Primeiro ensaio: câmera, sensores e comandos sem PWM

```bash
python object-ident.py --detector ssd_mobilenet --serial-port /dev/ttyAMA0 --output oled
```

| Ação | Resultado esperado |
|---|---|
| Iniciar sem objeto próximo dos sensores | Estado aguardando ultrassom; vídeo pode aparecer, mas sem inferência ou movimento |
| Aproximar um objeto a menos de 15 cm do sensor 1 | Nova janela de reconhecimento; início do carregamento do modelo na primeira janela |
| Repetir com sensores 2 e 3, em janelas separadas | Cada sensor deve conseguir autorizar o reconhecimento |
| Apresentar garrafa à esquerda, centro e direita | Comandos `d`, `w` e `a`, respectivamente, observados na janela/OLED |
| Ocultar brevemente a garrafa | Último comando mantido até o prazo de 200 ms desde a última detecção concluída |
| Manter garrafa oculta por mais tempo | Comando `s`; reconhecimento continua ativo |
| Reapresentar garrafa antes do fim da janela | Movimento volta a ser solicitado quando houver nova detecção válida |
| Levar o centro da caixa até a linha inferior | Evento de chegada e comando `s`; não é confirmação de coleta física |
| Afastar o objeto dos sensores antes de terminar a janela | Ao completar 30 s, retorna à espera e permanece nela |
| Fazer uma nova aproximação | Outra janela é autorizada, sem criar outro processo do detector |
| Encerrar com Ctrl+C ou pela janela | Solicitação de parada e fechamento dos recursos |

A janela começa com a autorização da ESP32, não com a primeira caixa desenhada.
Se o objeto permanecer perto do ultrassom, uma nova leitura pode reabrir a janela
logo após o encerramento. Isso é esperado e não indica renovação da janela anterior.

O olho humano e a atualização do OLED não medem com precisão 200 ms. Para
validar esse tempo fisicamente, registrar os instantes das detecções e comandos
ou medir os sinais com equipamento apropriado. Os testes de software usam
relógio controlado; não comprovam a latência real de todo o sistema.

Repetir uma vez com `--detector yolo`, usando garrafas. O perfil SSD também
permite celular para testes; o YOLO configurado aceita apenas `bottle`.

## Segundo ensaio: propulsão supervisionada

Depois da aprovação do ensaio sem PWM, preparar um local controlado, com acesso
à interrupção da alimentação e sem pessoas próximas das partes móveis. Respeitar
as condições de operação dos motores/ESCs, inclusive eventual refrigeração em água.

```bash
python object-ident.py --detector ssd_mobilenet --serial-port /dev/ttyAMA0 --output motors
```

Conferir preparação dos ESCs, ausência de movimento antes da autorização,
correspondência entre comandos e motores, parada por perda do alvo, chegada,
fim da janela e encerramento. A direção física depende da montagem; se estiver
invertida, interromper o ensaio e corrigir a correspondência antes de continuar.

O watchdog de três segundos foi exercitado em simulação. Qualquer teste físico
de perda de comunicação deve ser planejado com a propulsão controlada, sem
manipular fios energizados. Nunca interpretar envio de `s` como prova de parada
física: confirmar o comportamento observado.

## Registro de aceitação

Preencher após o ensaio, sem marcar itens como aprovados por antecipação:

| Item | Resultado observado |
|---|---|
| Data, versão do código e firmware gravado | Pendente |
| Configuração utilizada e modelo | Pendente |
| Ativação individual dos três sensores | Pendente |
| Janela de 30 s e reativação | Pendente |
| SSD e YOLO nas imagens reais | Pendente |
| Comandos e sentidos físicos dos motores | Pendente |
| Perda breve/prolongada e continuidade do reconhecimento | Pendente |
| Chegada pela linha inferior | Pendente |
| Encerramento e watchdog | Pendente |
| Intervalo real entre detecções na Raspberry | Pendente |

Inferências separadas por mais de 200 ms podem causar pausas dos motores entre
resultados. Registrar esse intervalo antes de alterar parâmetros. Precisão de
detecção, efeitos de reflexos/ondas e coleta pela rede continuam sendo critérios
experimentais, não comprovados pela compilação ou pela suíte de testes.
