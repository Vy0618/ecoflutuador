"""Estado recebido da ESP32; a Raspberry não possui um segundo timer de janela."""
from enum import Enum


class OperatingState(Enum):
    WAITING = "aguardando_ultrassom"
    ACTIVE = "reconhecimento_ativo"


class RecognitionGate:
    """Autoriza inferência e movimentos somente durante a janela da ESP32.

    `activation_id` identifica cada janela para a futura integração descartar
    resultados produzidos em janelas anteriores. Repetições do estado ativo
    não iniciam outra janela nem outra instância do modelo.
    """

    def __init__(self):
        self.state = OperatingState.WAITING
        self.activation_id = 0

    @property
    def recognition_enabled(self):
        return self.state is OperatingState.ACTIVE

    @property
    def movement_allowed(self):
        # Autorização não é ordem de movimento: sem alvo, os motores param.
        return self.state is OperatingState.ACTIVE

    def update(self, active: bool) -> bool:
        """Recebe o estado da ESP32 e informa se houve transição."""
        if type(active) is not bool:
            raise ValueError("O estado de ativação deve ser booleano")
        next_state = OperatingState.ACTIVE if active else OperatingState.WAITING
        if next_state is self.state:
            return False
        self.state = next_state
        if active:
            self.activation_id += 1
        return True
