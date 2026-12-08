"""Derivation, configuration and copies of the T4.2 / T4.5 files."""
import importlib.util
import json

import pytest

from conftest import EXPERIMENT, REPO, T42, load_example
from remelec import config, derive, schemas


def test_copies_match_wp4():
    """The package carries copies of the T4.2 schemas and catalog and of the T4.5 messages: they must not drift."""
    pkg = EXPERIMENT / "remelec"
    for f in (T42 / "schemas").glob("*.json"):
        assert json.loads(f.read_text()) == json.loads((pkg / "schemas" / f.name).read_text()), f.name
    assert json.loads((T42 / "operations.json").read_text()) == json.loads((pkg / "operations.json").read_text())
    t45 = REPO / "WP4-firmware-server-interface" / "T4.5-validator" / "messages.json"
    assert json.loads(t45.read_text()) == json.loads((pkg / "messages.json").read_text())


def test_derive_matches_reference_on_vectors():
    spec = importlib.util.spec_from_file_location("netlist_ref", T42 / "netlist_ref.py")
    ref = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ref)
    bb = load_example("breadboard-rc-lowpass.json")
    assert derive.derive(bb) == load_example("netlist-rc-lowpass.json") == ref.derive(bb)
    for practice in (EXPERIMENT / "practices").glob("*/start.breadboard.json"):
        doc = json.loads(practice.read_text())
        assert derive.derive(doc) == ref.derive(doc), practice


def test_plan_example_follows_from_netlist():
    nl, inv, plan = load_example("netlist-rc-lowpass.json"), load_example("inventory-station-001.json"), load_example("plan-rc-lowpass.json")
    assert set(plan["connections"]) == derive.plan_connections(nl, inv, plan)


def test_config_loads_and_checks(cfg):
    assert {"p1-ohm", "p1-ohm-sim", "p2-rc-lowpass-sim", "p3-inverting-amp"} <= set(cfg.practices)
    assert cfg.practice_for_laboratory("remelec-p2-rc-lowpass-sim").mode == "sim"
    assert cfg.inventory_parts("station-001")["R_1k"] == 1
    for p in cfg.practices.values():
        for t in p.data.get("templates", []):
            assert schemas.errors(p.template(t["id"])) == []


def test_config_refuses_bad_inventory(tmp_path):
    import shutil
    shutil.copytree(EXPERIMENT / "config", tmp_path / "config")
    shutil.copytree(EXPERIMENT / "practices", tmp_path / "practices")
    inv = tmp_path / "config" / "stations" / "station-001" / "inventory.yaml"
    inv.write_text(inv.read_text().replace("component: R_1k", "component: R_47k"))
    with pytest.raises(config.ConfigError) as err:
        config.load(tmp_path / "config", tmp_path / "practices")
    assert "R_47k" in str(err.value)
