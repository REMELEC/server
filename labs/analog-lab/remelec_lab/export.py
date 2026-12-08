"""Export what the platform needs from this experiment, as data (T4.3, O1):

  lde.json       LDE laboratories (one per practice and mode) and resources (simulator slots, and station slots
                 when the hardware profile is on), for lde-config/laboratories.yml and resources.yml
  stations.json  this experiment's stations for the adapter: operations catalog, safe operation, experiments,
                 capabilities (parts each station holds), in service or not

    python -m remelec_lab.export --out DIR [--hardware] [--sim-slots 60] [--lab-url http://remelec-lab:5000]

The platform's scripts/build_config.py merges the exports of every experiment; no platform code changes per experiment.
"""
import argparse
import json
from pathlib import Path

from analog_lab import PACKAGE_DIR
from analog_lab import config as remelec_config

HERE = Path(__file__).resolve().parent
EXPERIMENT = "remelec-analog"


def build(cfg, hardware, sim_slots, lab_url, password_env):
    labs, resources = {}, {}
    real_stations = [sid for sid, st in cfg.stations.items() if st.get("in_service")]
    sim_names = [f"remelec-sim-{k}" for k in range(1, sim_slots + 1)]
    slot_names = [f"remelec-slot-{k}" for k in range(1, len(real_stations) + 1)]
    for p in sorted(cfg.practices.values(), key=lambda p: (p.mode != "sim", p.id)):     # the simulator first
        d = p.data
        if not p.listed or (p.mode == "real" and not hardware):
            continue
        labs[d["lde_laboratory"]] = {
            "display_name": d["title"]["es"],
            "description": (d.get("summary") or d["title"])["es"],
            "category": "Reales" if p.mode == "real" else "Simulados",
            "keywords": ["electrónica analógica", "REMELEC", "simulador" if p.mode == "sim" else "estación real"],
            "max_time": d.get("max_time_s", 1800),
            "image": "/static/remelec/icons/" + ("modular.png" if p.mode == "real" else "remote.png"),
            "resources": slot_names if p.mode == "real" else sim_names,
        }
    login = {"login": "remelec_lab", "password": "${" + password_env + "}"}
    for name in sim_names:
        resources[name] = {"url": lab_url, "features": ["remelec-analog", "simulator"],
                           "healthchecks": {"readiness": {"type": "json-success", "url": f"{lab_url}/health/sim", "timeout": 5, "idle_only": True}},
                           **login}
    if hardware:
        for k, name in enumerate(slot_names, start=1):
            resources[name] = {"url": lab_url, "features": ["remelec-analog", "station"],
                               "healthchecks": {"readiness": {"type": "json-success", "url": f"{lab_url}/health/slot/{k}", "timeout": 5, "idle_only": True}},
                               **login}
    return {"laboratories": labs, "resources": resources}


def stations(cfg):
    catalog = json.loads((PACKAGE_DIR / "operations.json").read_text(encoding="utf-8"))
    experiments = sorted({p.data["lde_laboratory"] for p in cfg.practices.values() if p.mode == "real" and p.listed})
    out = []
    for sid, st in sorted(cfg.stations.items()):
        out.append({
            "station_id": sid,
            "experiment_family": EXPERIMENT,
            "experiments": experiments,
            "in_service": bool(st.get("in_service")),
            # T4.2 Security: the transport of the station; the broker's credentials are generated from it
            "security": st.get("security", "psk"),
            "capabilities": sorted(cfg.inventory_parts(sid)),
            "safe_operation": catalog["safe_operation"],
            "safe_parameters": catalog["safe_parameters"],
            "safe_timeout_seconds": catalog["safe_timeout_seconds"],
            "operations": {n: {"parameters": o["parameters"], "timeout_seconds": o["timeout_seconds"]}
                           for n, o in catalog["operations"].items()},
            "experiment_operations": {lab: catalog["experiments"]["remelec-analog"] for lab in experiments},
        })
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True)
    ap.add_argument("--hardware", action="store_true")
    ap.add_argument("--sim-slots", type=int, default=60)
    ap.add_argument("--lab-url", default="http://remelec-lab:5000")
    ap.add_argument("--password-env", default="REMELEC_LAB_PASSWORD")
    ap.add_argument("--config", default=str(HERE / "resources" / "config"))
    ap.add_argument("--practices", default=str(HERE / "resources" / "practices"))
    a = ap.parse_args(argv)
    cfg = remelec_config.load(a.config, a.practices)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "lde.json").write_text(json.dumps(build(cfg, a.hardware, a.sim_slots, a.lab_url, a.password_env), indent=2, ensure_ascii=False))
    (out / "stations.json").write_text(json.dumps({"stations": stations(cfg)}, indent=2, ensure_ascii=False))
    print(f"{EXPERIMENT}: exported to {out}")


if __name__ == "__main__":
    main()
