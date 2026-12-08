"""Executable introductory exercises with explicit, testable expected logic."""

PRACTICES = {
    "and-gate": {
        "id": "and-gate",
        "title": "Construye una puerta AND",
        "level": "Inicial",
        "description": "Conecta A y B a una puerta AND y lleva su salida a Y.",
        "inputs": 2,
        "outputs": 1,
        "expected": (False, False, False, True),
    },
    "or-gate": {
        "id": "or-gate",
        "title": "Construye una puerta OR",
        "level": "Inicial",
        "description": "Conecta A y B a una puerta OR y lleva su salida a Y.",
        "inputs": 2,
        "outputs": 1,
        "expected": (False, True, True, True),
    },
    "xor-gate": {
        "id": "xor-gate",
        "title": "Construye una puerta XOR",
        "level": "Inicial",
        "description": "La salida será 1 cuando exactamente una entrada valga 1.",
        "inputs": 2,
        "outputs": 1,
        "expected": (False, True, True, False),
    },
    "inverter": {
        "id": "inverter",
        "title": "Construye un inversor",
        "level": "Inicial",
        "description": "Conecta A a NOT y lleva la salida a Y.",
        "inputs": 1,
        "outputs": 1,
        "expected": (True, False),
    },
}


def public_practices():
    return [{key: value for key, value in practice.items() if key != "expected"}
            for practice in PRACTICES.values()]


def check_practice(practice_id, computed_table):
    practice = PRACTICES[practice_id]
    actual = tuple(row["outputs"][next(iter(row["outputs"]))] for row in computed_table["rows"])
    inputs_count = len(computed_table["input_labels"])
    output_count = len(computed_table["output_labels"])
    passed = (inputs_count == practice["inputs"] and output_count == practice["outputs"]
              and actual == practice["expected"])
    return {
        "practice_id": practice_id,
        "passed": passed,
        "message": "¡Correcto! La tabla coincide." if passed else "La tabla no coincide todavía. Revisa las conexiones.",
        "actual": computed_table,
        "expected_outputs": list(practice["expected"]),
    }
