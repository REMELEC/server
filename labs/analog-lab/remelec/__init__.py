"""Compatibility namespace for the former electronic-domain imports."""
from importlib import import_module
import sys

from analog_lab import PACKAGE_DIR, SCHEMA_DIR, VERSION

for _name in ("config", "derive", "schemas", "simulator", "validator"):
    _module = import_module(f"analog_lab.{_name}")
    globals()[_name] = _module
    sys.modules[f"{__name__}.{_name}"] = _module

for _name in ("firmware_rules", "mapper", "report", "rules", "spice"):
    sys.modules[f"{__name__}.validator.{_name}"] = import_module(f"analog_lab.validator.{_name}")
