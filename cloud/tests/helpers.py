"""Utilidad compartida para cargar cada Lambda `handler.py` sin colisiones entre paquetes."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FUNCTIONS_DIR = PROJECT_ROOT / "cloud" / "functions"


def load_lambda_module(handler_folder: str) -> ModuleType:
    """Carga dinámicamente `cloud/functions/<handler_folder>/handler.py` con nombre único."""
    module_name = f"campuspulse_cloud_{handler_folder}"
    if module_name in sys.modules:
        return sys.modules[module_name]

    file_path = FUNCTIONS_DIR / handler_folder / "handler.py"
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module
