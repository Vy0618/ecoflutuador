# Contexto de trabalho — fluxo simples

Pedido atual: dois estados normais, aguardando ultrassom e reconhecimento ativo
por 30 segundos. A ESP32 controla a janela fixa e informa INICIAR:1/0.
Detecções atualizam direção; falta de alvo por 200 ms para apenas os motores.
O programa continua vivo até terminar a janela, aguardando depois outra leitura
válida dos sensores. O centro da caixa cruzando a linha inferior marca o objetivo
como detectado e solicita parada, sem encerrar o reconhecimento.

Decisões de implementação:
- Preservar pinagem, SSD/YOLO e seleção por --detector.
- Uma única thread escreve na UART; inferência separada para não bloquear envio.
- Retirar rearme `r`, renovação da janela por comandos e supervisores com retries.
- Medir os 200 ms desde a conclusão da última detecção de um frame novo;
  resultado repetido, vazio ou de uma janela anterior não renova o comando.
- Manter parada ao encerrar e watchdog de 3 s na ESP32. TIMEOUT:s para os
  motores, mas não encerra o reconhecimento nem inicia reconexão.
- Intervalo solicitado entre inferências: 100 ms (antes 300 ms, maior que a
  tolerância de 200 ms). A velocidade real depende do modelo e da Raspberry.

Base: origin/versao-funcional (84016db); alterações locais anteriores já existem.
Não usar reset, checkout global ou apagar alterações não relacionadas.

Status: implementação concluída. Validação: 95 testes passaram com
`.venv/bin/python -m unittest discover -s tests`; `git diff --check` sem erros.
Inclui testes de sensor, janela fixa, perda curta, ausência prolongada, linha
inferior, configurações, processo de inferência, UART única e firmware simulado.
Sem teste físico na Raspberry/ESP32 nesta tarefa.

Arquivos principais: control.py concentra os 200 ms; navigation.py calcula
geometria; runtime.py coordena câmera e inferência; inference.py mantém um único
processo sem reinícios automáticos; esp32_link.py não considera TIMEOUT:s fatal.
README e guia de estudo atualizados. O firmware local já contém a janela fixa;
se a placa recebeu uma versão anterior com renovação/rearme, regravar a local.

Limites: carregamento inicial do modelo consome parte da primeira janela.
Inferências mais lentas que 200 ms podem provocar pausas entre resultados.
Ausência de alvo ou de frames não encerra o programa; erros explícitos do modelo,
da câmera ou da UART continuam sendo apresentados e encerram com parada.

Correção posterior: ACK de movimento ausente não é mais fatal. Esp32Link espera
até 100 ms (ou validade restante), solicita s, registra serial_confirmacao_ausente
e retorna ao controle. Configuração inicial continua exigindo confirmação.
Escrita incompleta e erro explícito da placa continuam fatais. Não há alteração
de protocolo nem necessidade de novo firmware especificamente para esta correção.
A causa física da confirmação ausente não foi determinada sem logs/hardware.
