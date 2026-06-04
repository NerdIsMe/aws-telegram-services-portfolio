from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType


REPO_ROOT = Path(__file__).resolve().parent.parent


def load_lambda_module(
    module_name: str,
    lambda_dir: Path,
    transient_modules: tuple[str, ...] = ("models", "prompts"),
) -> ModuleType:
    lambda_path = lambda_dir / "lambda_function.py"
    previous_modules = {name: sys.modules.pop(name, None) for name in transient_modules}
    sys.path.insert(0, str(lambda_dir))

    try:
        spec = importlib.util.spec_from_file_location(module_name, lambda_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Unable to create import spec for {lambda_path}")

        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.pop(0)
        for name in transient_modules:
            sys.modules.pop(name, None)
        for name, previous_module in previous_modules.items():
            if previous_module is not None:
                sys.modules[name] = previous_module