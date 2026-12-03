"""Executa somente os testes da reconstrução, sem abrir hardware."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
MODULES = (
    'test_operating_state', 'test_serial_protocol', 'test_new_firmware',
    'test_stage5', 'test_stage6', 'test_stage7', 'test_cli',
)

if __name__ == '__main__':
    suite = unittest.defaultTestLoader.loadTestsFromNames(MODULES)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(0 if result.wasSuccessful() else 1)
