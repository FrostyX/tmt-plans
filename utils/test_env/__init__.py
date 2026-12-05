"""
Test environment navigation helpers.
"""

from importlib import import_module
from pathlib import Path

from ._base import TestEnv, logger

__all__ = [
    "TestEnv",
]

DIR = Path(__file__).parent

# Try to import all submodules so that they are registered in TestEnv
for module in DIR.glob("*.py"):
    if module.name.startswith("_"):
        continue
    try:
        import_module(f".{module.stem}", package=__name__)
    except ImportError as exc:
        logger.info("Could not load module '%s' because of '%s'", module.name, exc.msg)
