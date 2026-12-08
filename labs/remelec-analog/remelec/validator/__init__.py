"""REMELEC circuit validator and station mapper (T4.5).

validate() takes a breadboard document and returns the validation report, the netlist (derived here: the client's
is never trusted) and, in real mode when it passes, the station plan.
"""
from dataclasses import dataclass

from .. import schemas
from ..derive import canonical_hash, derive
from . import mapper, rules, spice
from .report import Issue, build


@dataclass
class Outcome:
    report: dict
    netlist: dict = None
    plan: dict = None
    dc: dict = None

    @property
    def ok(self):
        return self.report["verdict"] != "refused"


def validate(breadboard, *, library, mode, practice=None, inventory=None, previous_plan=None, lang="es",
             electrical=True):
    errs = schemas.errors(breadboard, "remelec.breadboard/1")
    if errs:
        return Outcome(build([Issue("BB_SCHEMA", "error", {"detail": errs[0][:120]})], canonical_hash(breadboard), mode, lang=lang))
    netlist = derive(breadboard)
    nhash = canonical_hash(netlist)
    pdata = practice.data if practice else {}
    if mode == "real":
        palette = set(_inventory_parts(inventory))
    else:
        palette = set(pdata["palette"]) if pdata.get("palette") else None
    issues = rules.stage1(breadboard, netlist, library, palette, pdata.get("limits"))
    if not any(i.severity == "error" for i in issues):
        issues += rules.stage2(netlist, library)
    dc = None
    if electrical and not any(i.severity == "error" for i in issues) and netlist["elements"]:
        try:
            elec, dc, _ = spice.analyse(netlist, library)
            issues += elec
        except spice.SimulationFailed:
            issues.append(spice.sim_failed_issue(pdata.get("on_simulation_failure", "refuse")))
    plan = None
    if mode == "real" and not any(i.severity == "error" for i in issues):
        map_issues, plan = mapper.map_netlist(netlist, inventory, library, previous_plan)
        issues += map_issues
    nets = [{"id": n["id"], **({"dc_v": round(dc[n["id"]], 6)} if dc and n["id"] in dc else {}),
             **({"bus": plan["buses"][n["id"]]} if plan and n["id"] in plan["buses"] else {})} for n in netlist["nets"]]
    report = build(issues, nhash, mode, nets, lang)
    return Outcome(report, netlist, plan if report["verdict"] != "refused" else None, dc)


def _inventory_parts(inventory):
    for pos in inventory["positions"].values():
        if pos["variant"] == "A":
            yield pos["op_amp"]
        elif pos["variant"] == "P":
            for el in pos["elements"]:
                yield el["component"]
