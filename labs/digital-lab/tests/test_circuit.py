import itertools

import pytest

from digital_lab.circuit import (
    CircuitFormatError,
    CircuitValidationError,
    evaluate,
    logic_analyzer,
    parse_circuit,
    truth_table,
    validate_circuit,
)


def circuit_for(gate, count=None):
    count = count or (1 if gate in {"NOT", "BUFFER"} else 2)
    nodes = [{"node_id": f"in-{index}", "type": "INPUT", "label": chr(65 + index),
              "x": 20, "y": 30 + index * 50, "value": False}
             for index in range(count)]
    nodes.extend([
        {"node_id": "gate", "type": gate, "label": f"G-{gate}", "x": 300, "y": 100},
        {"node_id": "out", "type": "OUTPUT", "label": "Y", "x": 700, "y": 100},
    ])
    connections = [
        {"from": {"node_id": f"in-{index}", "pin": 0},
         "to": {"node_id": "gate", "pin": index}}
        for index in range(count)
    ]
    connections.append({"from": {"node_id": "gate", "pin": 0},
                        "to": {"node_id": "out", "pin": 0}})
    return {"schema_version": "1.0", "nodes": nodes, "connections": connections}


@pytest.mark.parametrize("gate", ["AND", "OR", "NOT", "NAND", "NOR", "XOR", "XNOR", "BUFFER"])
def test_all_basic_gate_truth_functions(gate):
    circuit = circuit_for(gate)
    count = len([node for node in circuit["nodes"] if node["type"] == "INPUT"])
    for combination in itertools.product((False, True), repeat=count):
        inputs = {f"in-{index}": value for index, value in enumerate(combination)}
        actual = evaluate(circuit, inputs)["outputs"]["Y"]
        if gate == "AND":
            expected = all(combination)
        elif gate == "OR":
            expected = any(combination)
        elif gate == "NOT":
            expected = not combination[0]
        elif gate == "NAND":
            expected = not all(combination)
        elif gate == "NOR":
            expected = not any(combination)
        elif gate == "XOR":
            expected = combination[0] ^ combination[1]
        elif gate == "XNOR":
            expected = not (combination[0] ^ combination[1])
        else:
            expected = combination[0]
        assert actual is expected


def test_table_and_analyzer_are_calculated_from_circuit():
    circuit = circuit_for("XOR")
    table = truth_table(circuit)
    assert [row["outputs"]["Y"] for row in table["rows"]] == [False, True, True, False]
    trace = logic_analyzer(circuit, samples=4)
    assert trace["signals"] == {"A": [0, 0, 1, 1], "B": [0, 1, 0, 1], "Y": [0, 1, 1, 0]}


def test_validator_detects_cycles_unconnected_inputs_and_multiple_drivers():
    cycle = circuit_for("AND")
    cycle["nodes"].append({"node_id": "not", "type": "NOT", "label": "N", "x": 500, "y": 200})
    cycle["connections"] = [
        {"from": {"node_id": "in-0", "pin": 0}, "to": {"node_id": "gate", "pin": 0}},
        {"from": {"node_id": "not", "pin": 0}, "to": {"node_id": "gate", "pin": 1}},
        {"from": {"node_id": "gate", "pin": 0}, "to": {"node_id": "not", "pin": 0}},
        {"from": {"node_id": "gate", "pin": 0}, "to": {"node_id": "out", "pin": 0}},
    ]
    codes = {item["code"] for item in validate_circuit(cycle)["issues"]}
    assert {"cycle", "unconnected_input"} <= codes
    with pytest.raises(CircuitValidationError):
        evaluate(cycle)

    drivers = circuit_for("AND")
    drivers["connections"].append(
        {"from": {"node_id": "in-1", "pin": 0}, "to": {"node_id": "gate", "pin": 0}}
    )
    assert "multiple_drivers" in {item["code"] for item in validate_circuit(drivers)["issues"]}


@pytest.mark.parametrize("mutate,code", [
    (lambda c: c["connections"][0]["to"].update(pin=8), "invalid_input_pin"),
    (lambda c: c["connections"][0]["from"].update(pin=1), "invalid_output_pin"),
    (lambda c: c["connections"][0]["from"].update(node_id="missing"), "unknown_source"),
    (lambda c: c["connections"].append(c["connections"][0].copy()), "duplicate_connection"),
])
def test_invalid_connections_are_reported_without_simulating(mutate, code):
    circuit = circuit_for("AND")
    mutate(circuit)
    assert code in {item["code"] for item in validate_circuit(circuit)["issues"]}


@pytest.mark.parametrize("payload", [
    None,
    [],
    {"nodes": "not-a-list", "connections": []},
    {"nodes": [], "connections": [], "unexpected": True},
    {"schema_version": "9.0", "nodes": [], "connections": []},
    {"nodes": [{"node_id": "x", "type": "INPUT", "label": "X", "x": True, "y": 0}],
     "connections": []},
    {"nodes": [{"node_id": "x", "type": "INPUT", "label": "X", "x": 0, "y": 0, "value": 1}],
     "connections": []},
])
def test_adversarial_circuit_data_is_rejected(payload):
    with pytest.raises(CircuitFormatError):
        parse_circuit(payload)


def test_duplicate_ids_and_duplicate_port_labels_are_rejected_or_reported():
    circuit = circuit_for("AND")
    circuit["nodes"][1]["node_id"] = "in-0"
    with pytest.raises(CircuitFormatError):
        parse_circuit(circuit)
    circuit = circuit_for("AND")
    circuit["nodes"][1]["label"] = "a"
    assert "duplicate_label" in {issue["code"] for issue in validate_circuit(circuit)["issues"]}


@pytest.mark.parametrize("samples", [0, -1, 257, True, "8"])
def test_analyzer_rejects_unbounded_or_noninteger_sample_counts(samples):
    with pytest.raises(CircuitFormatError):
        logic_analyzer(circuit_for("AND"), samples)


def test_input_values_require_known_node_ids_and_boolean_values():
    circuit = circuit_for("NOT")
    with pytest.raises(CircuitFormatError):
        evaluate(circuit, {"in-0": 1})
    with pytest.raises(CircuitFormatError):
        evaluate(circuit, {"missing": True})
