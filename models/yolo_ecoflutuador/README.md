# YOLO para o EcoFlutuador

Este pacote está integrado ao programa `object-ident.py` na raiz. Ele usa os
pesos `models/yolo_ecoflutuador/models/best (1).pt` e compartilha o contrato `Detection` com
`ecoflutuador.detection.types`.

```bash
source .venv/bin/activate
python -m pip install -r requirements.txt
python object-ident.py --detector yolo --serial-port /dev/ttyAMA0 --output motors
```

O perfil ativo está em `config.json`, na seção `yolo`. A opção
`--detector ssd_mobilenet` permite voltar ao SSD. Consulte o
[README principal](../../README.md#seleção-do-detector-ssd-mobilenet-ou-yolo).

## Instalação

No ambiente virtual do projeto de destino, a partir da raiz:

```bash
python -m pip install -r requirements.txt
```

Os pacotes não estão embutidos nesta pasta. O arquivo fixa a versão do
Ultralytics encontrada na origem. PyTorch e torchvision serão resolvidos como
dependências; confirme sua disponibilidade para o sistema da Raspberry.
O requirements do AquaMonitor fixa builds CPU específicos e não foi copiado
integralmente para evitar pressupor o mesmo ambiente no destino.

Referência do ambiente de origem (não é um lock validado na Raspberry):
Ultralytics 8.4.192, torch 2.10.0+cpu, torchvision 0.25.0+cpu,
NumPy 2.5.4 e OpenCV 5.0.0.93. Após validar no destino, registre as versões
resolvidas para reproduzir a instalação.

## Integração

```python
from models.yolo_ecoflutuador import YoloDetector

# Inicialize uma vez, fora do loop de navegação.
detector = YoloDetector(
    confidence_threshold=0.45,
    image_size=320,
    device="cpu",
    allowed_classes=("bottle",),
)

# Dentro do fluxo existente, frame é a imagem BGR original da câmera (640x480).
detections = detector.detect(frame)
for detection in detections:
    cx, cy = detection.centroid
    # Entregue detection à seleção de alvo/navegação já existente.
```

O retorno é `list[Detection]`, com `class_name`, `confidence` (0 a 1),
`bbox=(x1, y1, x2, y2)` e a propriedade `centroid`. Sem objetos, retorna `[]`.
A classe Detection é a mesma usada pela navegação do EcoFlutuador.

Passe o frame original diretamente ao detector. Remova do caminho YOLO o
`blobFromImage`, a normalização e o redimensionamento específicos do SSD.
O Ultralytics prepara a entrada usando `image_size=320` e devolve caixas nas
coordenadas do frame recebido. Assim, recebendo 640x480, a navegação continua
usando essa resolução e não precisa de uma segunda restauração de coordenadas.
Se redimensionar antes de chamar `detect`, as caixas corresponderão à imagem
redimensionada; nesse caso será necessário escalá-las para a imagem original.

O caminho padrão dos pesos é relativo ao módulo, independente do diretório
de execução. Para outros pesos, passe `model_path` explicitamente.
`config.example.json` é uma sugestão de configuração independente de
`ssd_mobilenet`; o adaptador não lê esse arquivo automaticamente. Converta
`allowed_classes` para tupla e passe os campos de `detector` ao construtor.
O intervalo é responsabilidade do loop de captura, não do detector.

## Classes e navegação

Os pesos incluídos são os do AquaMonitor, cujas classes previstas são
`bottle`, `can`, `carton`, `paper` e `plastic`. Para começar com a tarefa
descrita do EcoFlutuador, o exemplo filtra apenas garrafas. O construtor,
sem `allowed_classes`, permite as cinco classes.

Este modelo não fornece a detecção de celulares do SSD COCO. Adicionar
`cell phone` ao filtro não ensina essa classe: é necessário outro checkpoint
que a reconheça ou treinamento apropriado.

`detect(frame)` é síncrono dentro do processo de inferência. No programa
integrado, esse processo é supervisionado separadamente da UART e da janela.
O controle aceita apenas decisões dentro do prazo `runtime.result_max_age_s`,
contado desde a captura. Travamentos do modelo provocam reinício do processo;
falhas da serial provocam parada e reconexão sem fechar a visão. O intervalo
de 300 ms não garante que uma inferência termine nesse prazo.
Consulte a seção de recuperação autônoma do README principal para os limites
configuráveis. Alcançar a faixa inferior continua significando aproximação,
não coleta confirmada.

## Validação no destino

1. Compare SSD e YOLO nas mesmas imagens/vídeos, incluindo ausência de alvo.
2. Confira as caixas sobre o frame original e o centro usado pela navegação.
3. Meça latência após aquecimento, memória e idade dos frames na Raspberry.
4. Verifique que UART e solicitações de parada continuam atendidas durante a inferência.

O pacote não inclui rastreador por cruzamento de linha: o EcoFlutuador já tem
seleção de alvo e navegação próprias. Também não inclui contagens históricas,
documentos de estação ou o monitor HTTP do AquaMonitor.
