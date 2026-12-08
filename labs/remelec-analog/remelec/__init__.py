"""REMELEC server-side core: configuration, breadboard -> netlist derivation, validator, station mapper, simulator.

Shared by the laboratory application (remelec-lab), the configuration tool and the tests. No web framework here.
The JSON Schemas, the operation catalog and the message catalog are copies of the files in
WP4-firmware-server-interface (T4.2, T4.5); tests/test_sync.py fails if they drift apart.
"""
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
SCHEMA_DIR = PACKAGE_DIR / "schemas"
VERSION = "0.1.0"
