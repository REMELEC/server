"""The firmware's own safety rules (firmware/lib/remelec_core/src/safety.c), in Python (T4.5 V4).

The validator refuses far more than the firmware, but every plan it lets through must also pass the firmware's check,
or the station would refuse it with `safety_refused`. The mapper runs this on every plan as its last step;
tests/test_firmware_parity.py compiles safety.c and compares both on random relay configurations.

Same order and the same detail as the C code: absent board (position), too many coils (count), both sources on one bus
(bus), a source on the ground rail (bus).
"""
STACK_POSITIONS = 9
STACK_BUSES = 10
MAX_COILS_ON = 60
TERMINALS = {0: ("TCH1", "TCH2", "TIP", "TIM"), 1: ("AFG_OUT", "PSU_OUT")}
C10_TERMINALS = ("T1", "T2", "T3", "T4")


def terminals(position):
    return TERMINALS.get(position, C10_TERMINALS)


def parse(connection):
    """'pos:TERMINAL:bus' -> (pos, terminal index, bus), or ValueError."""
    pos, term, bus = connection.split(":")
    pos, bus = int(pos), int(bus)
    if not 0 <= pos < STACK_POSITIONS or not 1 <= bus <= STACK_BUSES:
        raise ValueError(connection)
    return pos, terminals(pos).index(term), bus


def check(connections, present, ground_bus=None, spare_coils=1):
    """(rule, detail) as safety_check() answers; rule "ok" with detail 0 if the firmware accepts it.

    connections: iterable of 'pos:TERMINAL:bus'; present: positions with a board; spare_coils: energised outputs that
    are not matrix relays (the ammeter range relay at power-up)."""
    closed = {parse(c) for c in connections}
    for p in range(STACK_POSITIONS):
        if any(c[0] == p for c in closed) and p not in present:
            return "absent_board", p
    n = len(closed) + spare_coils
    if n > MAX_COILS_ON:
        return "too_many_coils", n
    for b in range(1, STACK_BUSES + 1):
        if (1, 0, b) in closed and (1, 1, b) in closed:
            return "sources_together", b
    if ground_bus and ((1, 0, ground_bus) in closed or (1, 1, ground_bus) in closed):
        return "source_on_ground", ground_bus
    return "ok", 0
