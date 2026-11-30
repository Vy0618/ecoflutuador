# YOLO do EcoFlutuador: execução ONNX em CPU

O programa usa `models/yolo_ecoflutuador/models/best (1).onnx` com OpenCV DNN.
`classes.txt` define a ordem das classes. O checkpoint `best (1).pt` permanece
como fonte do export, mas não é aberto durante a execução. O `requirements.txt`
da raiz contém apenas OpenCV, NumPy, pyserial e PlatformIO; não instala
PyTorch, Ultralytics nem bibliotecas CUDA/NVIDIA.

Na raiz do projeto, com o ambiente virtual ativo:

```bash
python -m pip install -r requirements.txt
python object-ident.py --detector yolo --serial-port /dev/ttyAMA0 --output motors
```

A seção `yolo` do `config.json` fornece caminho do ONNX, caminho de `classes.txt`,
confiança mínima, tamanho de entrada, `device: "cpu"` e classes permitidas.
O ONNX incluído tem entrada fixa de 320×320. Para usar outro tamanho, exporte
um modelo compatível e ajuste o JSON. O programa não lê `config.example.json`.

O detector recebe um frame BGR, preserva a proporção ao criar a entrada quadrada
e devolve `Detection(class_name, confidence, bbox)` nas coordenadas originais.
O modelo tem as classes `bottle`, `can`, `carton`, `paper` e `plastic`; o perfil
de navegação seleciona somente `bottle`. Ele não reconhece `cell phone`.

A inferência roda em processo separado e pode ser reiniciada após travamento.
A validade dos resultados e a comunicação com a ESP32 seguem os prazos da seção
`runtime` do JSON. Consulte o [README principal](../../README.md#seleção-do-detector-ssd-mobilenet-ou-yolo).
