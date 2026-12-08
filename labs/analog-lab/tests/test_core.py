"""Derivation, configuration and local contract checks."""
import json

import pytest
from jsonschema import Draft202012Validator

from conftest import EXPERIMENT, RESOURCES
from remelec import config, derive, schemas
from remelec.validator import validate


def test_packaged_contracts_validate_locally():
    pkg = EXPERIMENT / "src" / "analog_lab"
    for path in (pkg / "schemas").glob("*.json"):
        Draft202012Validator.check_schema(json.loads(path.read_text()))

    operations = json.loads((pkg / "operations.json").read_text())
    assert operations["safe_operation"] in operations["operations"]
    assert set(operations["operations"]) >= {
        operation
        for allowed in operations["experiments"].values()
        for operation in allowed
    }

    messages = json.loads((pkg / "messages.json").read_text())
    assert set(messages["languages"]) == {"en", "es"}
    assert messages["messages"]


def test_legacy_domain_imports_share_canonical_modules():
    import analog_lab.config
    import analog_lab.validator.spice
    import remelec.config
    import remelec.validator.spice

    assert remelec.config is analog_lab.config
    assert remelec.validator.spice is analog_lab.validator.spice


def test_derive_matches_local_golden_netlist():
    board = {
        "schema": "remelec.breadboard/1",
        "board": "remelec-bb30",
        "parts": [{"ref": "R1", "component": "R_1k", "legs": {"1": "a1", "2": "f1"}}],
        "wires": [{"from": "H.PSU", "to": "b1"}, {"from": "H.GND1", "to": "g1"}],
        "sources": {"psu": {"enabled": False}, "afg": {"enabled": False}},
    }
    netlist = derive.derive(board)

    assert [(net["id"], net["fixed"], net["holes"]) for net in netlist["nets"]] == [
        ("N1", ["PSU"], ["a1"]),
        ("GND", ["GND"], ["f1"]),
    ]
    assert netlist["elements"] == [
        {"ref": "R1", "component": "R_1k", "pins": {"1": "N1", "2": "GND"}}
    ]
    assert schemas.errors(netlist) == []


def test_plan_example_follows_from_netlist():
    board = json.loads((RESOURCES / "practices" / "p1-ohm" / "start.breadboard.json").read_text())
    cfg = config.load(RESOURCES / "config", RESOURCES / "practices")
    inventory = cfg.inventories["station-001"]
    practice = cfg.practices["p1-ohm"]
    result = validate(
        board,
        library=cfg.components,
        mode="real",
        practice=practice,
        inventory=inventory,
        electrical=False,
    )

    assert result.plan is not None
    assert set(result.plan["connections"]) == derive.plan_connections(
        derive.derive(board), inventory, result.plan
    )


def test_config_loads_and_checks(cfg):
    assert {"p1-ohm", "p1-ohm-sim", "p2-rc-lowpass-sim", "p3-inverting-amp"} <= set(cfg.practices)
    assert cfg.practice_for_laboratory("remelec-p2-rc-lowpass-sim").mode == "sim"
    assert cfg.inventory_parts("station-001")["R_1k"] == 1
    for p in cfg.practices.values():
        for t in p.data.get("templates", []):
            assert schemas.errors(p.template(t["id"])) == []


def test_config_refuses_bad_inventory(tmp_path):
    import shutil
    shutil.copytree(RESOURCES / "config", tmp_path / "config")
    shutil.copytree(RESOURCES / "practices", tmp_path / "practices")
    inv = tmp_path / "config" / "stations" / "station-001" / "inventory.yaml"
    inv.write_text(inv.read_text().replace("component: R_1k", "component: R_47k"))
    with pytest.raises(config.ConfigError) as err:
        config.load(tmp_path / "config", tmp_path / "practices")
    assert "R_47k" in str(err.value)
