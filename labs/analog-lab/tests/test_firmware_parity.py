"""T4.5 V4: the validator's copy of the firmware rules (remelec/validator/firmware_rules.py) against the firmware itself.

firmware/lib/remelec_core/src/safety.c and stack.c are compiled into a shared library and called through ctypes on
random relay configurations; both must give the same rule and the same detail. Then every practice template, mapped
onto the station, must pass the C check. Skipped where the firmware sources or a C compiler are missing (the image).
"""
import ctypes
import os
import random
import shutil
import subprocess
from pathlib import Path

import pytest

from remelec.validator import firmware_rules as fr

FIRMWARE = Path(__file__).resolve().parents[4] / "firmware"


@pytest.fixture(scope="module")
def safety_c(tmp_path_factory):
    cc = shutil.which("cc") or shutil.which("gcc")
    src = FIRMWARE / "lib/remelec_core/src"
    if not cc or not (src / "safety.c").is_file():
        pytest.skip("firmware sources or C compiler not available")
    out = tmp_path_factory.mktemp("fw") / "libsafety.so"
    env = dict(os.environ)
    sdk = Path("/Library/Developer/CommandLineTools/SDKs/MacOSX26.sdk")
    if sdk.is_dir():
        env.setdefault("SDKROOT", str(sdk))
    subprocess.run([cc, "-shared", "-fPIC", "-O1", "-I", str(FIRMWARE / "include"), "-I", str(src),
                    str(src / "safety.c"), str(src / "stack.c"), "-o", str(out)], check=True, env=env)
    lib = ctypes.CDLL(str(out))
    lib.safety_rule.restype = ctypes.c_char_p
    return lib


class State(ctypes.Structure):
    _fields_ = [("coils", ctypes.c_uint64 * fr.STACK_POSITIONS)]


def c_check(lib, connections, present, range_relay=True):
    s = State()
    for c in connections:
        pos, term, bus = fr.parse(c)
        lib.stack_set(ctypes.byref(s), pos, term, bus, True)
    if range_relay:
        s.coils[0] |= 1 << 40                          # ACQ_BIT_RANGE_I, energised at power-up
    pres = (ctypes.c_bool * fr.STACK_POSITIONS)(*[p in present for p in range(fr.STACK_POSITIONS)])
    detail = ctypes.c_int(0)
    r = lib.safety_check(ctypes.byref(s), pres, ctypes.byref(detail))
    return lib.safety_rule(r).decode(), detail.value


def random_connections(rng):
    all_conns = [f"{p}:{t}:{b}" for p in range(fr.STACK_POSITIONS) for t in fr.terminals(p) for b in range(1, 11)]
    k = rng.choice([1, 3, 8, 20, 40, 59, 60, 61, 80])
    picked = set(rng.sample(all_conns, min(k, len(all_conns))))
    if rng.random() < 0.3:                             # bias towards the source rules
        b = rng.randint(1, 10)
        picked |= {f"1:AFG_OUT:{b}", f"1:PSU_OUT:{b}"} if rng.random() < 0.5 else {f"1:{rng.choice(['AFG_OUT', 'PSU_OUT'])}:10"}
    return sorted(picked)


def test_python_rules_match_the_firmware(safety_c):
    rng = random.Random(4)
    seen = set()
    for _ in range(6000):
        conns = random_connections(rng)
        present = {0, 1} | {p for p in range(2, 9) if rng.random() < 0.6}
        want = c_check(safety_c, conns, present)
        got = fr.check(conns, present, ground_bus=10, spare_coils=1)
        assert got == want, (conns, present)
        seen.add(want[0])
    assert seen == {"ok", "absent_board", "too_many_coils", "sources_together", "source_on_ground"}


def test_every_template_passes_the_firmware(safety_c, cfg, library, inventory):
    """The mapped plan of every practice template is accepted by the firmware's check."""
    from remelec.validator import validate
    present = {0, 1} | {int(p) for p in inventory["positions"]}
    checked = 0
    for pid, practice in cfg.practices.items():
        for t in practice.data.get("templates", []):
            out = validate(practice.template(t["id"]), library=library, mode="real", practice=practice,
                           inventory=inventory, electrical=False)
            if out.plan is None:
                continue                               # refused before mapping (e.g. ground, WP2 W1)
            assert c_check(safety_c, out.plan["connections"], present) == ("ok", 0), (pid, t["id"])
            checked += 1
    assert checked > 0
