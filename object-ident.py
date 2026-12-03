"""Entrada da nova versão: câmera, UART e reconhecimento SSD/YOLO."""
import argparse
import json
import math
import sys

from ecoflutuador.configuration import DETECTORS, load_config


def main(argv=None):
    parser = argparse.ArgumentParser(description="EcoFlutuador: reconhecimento no computador ou Raspberry Pi")
    parser.add_argument("--config", help="JSON de configuração; padrão: config.json do projeto")
    parser.add_argument("--detector", choices=DETECTORS)
    parser.add_argument("--serial-port")
    parser.add_argument("--output", choices=("motors", "oled", "none"))
    parser.add_argument("--camera-index", type=int, help="Sobrescrever camera.device_index do config.json")
    parser.add_argument("--no-display", action="store_const", const=False, default=None, dest="display")
    parser.add_argument("--duration", type=float, help="Limitar execução a N segundos")
    parser.add_argument("--diagnostics", action="store_true",
                        help="Mostrar tempos, associação do alvo e retenção dos comandos")
    parser.add_argument("--check-config", action="store_true", help="Mostrar configuração efetiva sem abrir hardware")
    parser.add_argument("--list-ports", action="store_true", help="Listar portas seriais sem abrir câmera ou modelos")
    args = parser.parse_args(argv)
    if args.duration is not None and (not math.isfinite(args.duration) or args.duration <= 0):
        parser.error("--duration deve ser positivo e finito")
    try:
        if args.list_ports:
            from serial.tools.list_ports import comports
            ports = sorted(comports(), key=lambda port: port.device)
            for port in ports:
                print(f"{port.device} | {port.description}")
            if not ports:
                print("Nenhuma porta serial encontrada. Conecte a ESP32 por USB e tente novamente.")
            return 0
        config = load_config(args.config, detector=args.detector, serial_port=args.serial_port,
                             output=args.output, camera_index=args.camera_index, display=args.display)
        if args.check_config:
            print(json.dumps(config, indent=2, ensure_ascii=False))
            return 0
        print(f"Configuração: {config['config_file']} | detector selecionado: {config['detector']}")
        if config["serial"]["output"] == "none":
            print("Teste de reconhecimento contínuo, sem saídas para hardware.")
        else:
            print(f"Porta serial: {config['serial']['port']} | saída: {config['serial']['output']}")
            print("Aguardando autorização dos ultrassônicos para reconhecimento e navegação.")
        from ecoflutuador.runtime import run
        run(config, duration=args.duration, diagnostics=args.diagnostics)
        return 0
    except KeyboardInterrupt:
        return 0
    except (OSError, RuntimeError, ValueError, ImportError) as error:
        print(f"Falha: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
