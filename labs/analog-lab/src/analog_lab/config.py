"""Configuration of a REMELEC installation, as versioned files (T4.3, "Configuration").

    config/components.yaml                          remelec.components/1
    config/stations/<station_id>/station.yaml       station entry (below)
    config/stations/<station_id>/inventory.yaml     remelec.inventory/1
    practices/<folder>/practice*.yaml               remelec.practice/1, with guide.*.md and *.breadboard.json; a folder
                                                    may hold one file per mode (practice.yaml, practice.sim.yaml)

station.yaml: station_id, in_service (bool), security (psk | cert | plain: the transport, T4.2 Security), optional
certificate_sha256, camera_url, note. The key K is never here: it is a secret of the adapter (station_keys.json).
Everything is checked against its schema and against each other at load; load() raises ConfigError on any problem,
so a service never starts on a broken configuration.
"""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import schemas


class ConfigError(Exception):
    def __init__(self, problems):
        super().__init__("; ".join(problems))
        self.problems = problems


SLOT_TERMINALS = ({"T1", "T2"}, {"T3", "T4"})
TO92_TERMINALS = {"T1", "T2", "T3"}
STATION_KEYS = {"station_id", "in_service", "security", "certificate_sha256", "camera_url", "note"}


@dataclass
class Practice:
    data: dict
    folder: Path

    @property
    def id(self):
        return self.data["id"]

    @property
    def mode(self):
        return self.data["mode"]

    @property
    def listed(self):
        """An entry of the LDE catalogue (default); guided practices offered inside a laboratory are not."""
        return self.data.get("listed", True)

    @property
    def base_id(self):
        return self.id[:-4] if self.id.endswith("-sim") else self.id

    def guide_path(self, lang):
        guides = self.data["guide"]
        return self.folder / guides.get(lang, guides["es"])

    def template(self, template_id):
        for t in self.data.get("templates", []):
            if t["id"] == template_id:
                return json.loads((self.folder / t["file"]).read_text(encoding="utf-8"))
        return None


@dataclass
class Config:
    components: dict = field(default_factory=dict)
    stations: dict = field(default_factory=dict)        # station_id -> station.yaml content
    inventories: dict = field(default_factory=dict)     # station_id -> inventory
    practices: dict = field(default_factory=dict)       # practice id -> Practice

    def guided(self, practice):
        """The practices a laboratory offers as guides inside it, in order: itself first, then its `guides`, each in
        the laboratory's own mode when that variant exists."""
        out = [practice]
        for gid in practice.data.get("guides", []):
            same = self.practices.get(gid + "-sim") if practice.mode == "sim" else None
            p = same or self.practices.get(gid) or self.practices.get(gid + "-sim")
            if p is not None and p not in out:
                out.append(p)
        return out

    def practice_for_laboratory(self, lde_laboratory):
        for p in self.practices.values():
            if p.data["lde_laboratory"] == lde_laboratory:
                return p
        return None

    def inventory_parts(self, station_id):
        """component id -> count held by the station."""
        counts = {}
        for pos in self.inventories[station_id]["positions"].values():
            if pos["variant"] == "A":
                counts[pos["op_amp"]] = counts.get(pos["op_amp"], 0) + 1
            elif pos["variant"] == "P":
                for el in pos["elements"]:
                    counts[el["component"]] = counts.get(el["component"], 0) + 1
        return counts


def _read(path):
    text = path.read_text(encoding="utf-8")
    return json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)


def check_inventory(name, inv, library, problems):
    for pos, p in inv["positions"].items():
        where = f"{name}: position {pos}"
        if p["variant"] == "A":
            part = library.get(p["op_amp"])
            if not part or part["type"] != "opamp":
                problems.append(f"{where}: {p['op_amp']} is not an op amp of the library")
        elif p["variant"] == "P":
            used = set()
            for el in p["elements"]:
                part = library.get(el["component"])
                if not part:
                    problems.append(f"{where}: unknown component {el['component']}")
                    continue
                own_pins = [x for x in part["pins"] if x not in ("V+", "V-")]
                if set(el["pins"]) != set(own_pins):
                    problems.append(f"{where}: {el['component']} pins {sorted(el['pins'])} != {own_pins}")
                terms = set(el["pins"].values())
                if len(terms) != len(el["pins"]):
                    problems.append(f"{where}: two pins of {el['component']} on one terminal")
                fits = terms in SLOT_TERMINALS if len(terms) == 2 else terms == TO92_TERMINALS
                if not fits:
                    problems.append(f"{where}: {el['component']} on {sorted(terms)} does not fit a P slot")
                if used & terms:
                    problems.append(f"{where}: elements overlap on {sorted(used & terms)}")
                used |= terms


def load(config_dir, practices_dir=None):
    config_dir = Path(config_dir)
    practices_dir = Path(practices_dir) if practices_dir else config_dir.parent / "practices"
    problems = []
    cfg = Config()

    comp_doc = _read(config_dir / "components.yaml")
    problems += [f"components.yaml{e}" for e in schemas.errors(comp_doc, "remelec.components/1")]
    cfg.components = comp_doc.get("components", {}) if isinstance(comp_doc, dict) else {}

    for folder in sorted((config_dir / "stations").glob("*")):
        if not folder.is_dir():
            continue
        sid = folder.name
        station = _read(folder / "station.yaml") or {}
        if station.get("station_id") != sid or not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,31}", sid):
            problems.append(f"stations/{sid}/station.yaml: station_id must be the folder name ({sid})")
        if not isinstance(station.get("in_service"), bool):
            problems.append(f"stations/{sid}/station.yaml: in_service must be true or false")
        station.setdefault("security", "psk")
        if station["security"] not in ("psk", "cert", "plain"):
            problems.append(f"stations/{sid}/station.yaml: security must be psk, cert or plain")
        unknown = set(station) - STATION_KEYS
        if unknown:
            problems.append(f"stations/{sid}/station.yaml: unknown keys {sorted(unknown)}")
        inv = _read(folder / "inventory.yaml")
        problems += [f"stations/{sid}/inventory.yaml{e}" for e in schemas.errors(inv, "remelec.inventory/1")]
        if isinstance(inv, dict) and inv.get("station_id") != sid:
            problems.append(f"stations/{sid}/inventory.yaml: station_id is not {sid}")
        if not problems:
            check_inventory(f"stations/{sid}/inventory.yaml", inv, cfg.components, problems)
        cfg.stations[sid] = station
        cfg.inventories[sid] = inv

    labs = {}
    for f in sorted(practices_dir.glob("*/practice*.yaml")):
        folder = f.parent
        data = _read(f)
        errs = schemas.errors(data, "remelec.practice/1")
        problems += [f"practices/{folder.name}/{f.name}{e}" for e in errs]
        if errs:
            continue
        p = Practice(data, folder)
        if p.id in cfg.practices:
            problems.append(f"practice id {p.id} twice")
        if data["lde_laboratory"] in labs:
            problems.append(f"LDE laboratory {data['lde_laboratory']} used by two practices")
        labs[data["lde_laboratory"]] = p.id
        for lang, guide in data["guide"].items():
            if not (folder / guide).is_file():
                problems.append(f"practices/{folder.name}: missing guide {guide}")
        for part in data.get("requires", {}).get("components", []) + data.get("palette", []):
            if part not in cfg.components:
                problems.append(f"practices/{folder.name}: {part} is not in the component library")
        for t in data.get("templates", []):
            tf = folder / t["file"]
            if not tf.is_file():
                problems.append(f"practices/{folder.name}: missing template {t['file']}")
                continue
            bb = _read(tf)
            problems += [f"practices/{folder.name}/{t['file']}{e}" for e in schemas.errors(bb, "remelec.breadboard/1")]
        cfg.practices[p.id] = p

    for p in cfg.practices.values():
        for gid in p.data.get("guides", []):
            if gid not in cfg.practices and gid + "-sim" not in cfg.practices:
                problems.append(f"practices/{p.folder.name}: guide {gid} is not a practice")

    if problems:
        raise ConfigError(problems)
    return cfg
