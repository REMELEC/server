"""Circuit data validation and deterministic combinational logic evaluation."""

from collections import defaultdict, deque


GATE_INPUTS = {
    "AND": 2,
    "OR": 2,
    "NOT": 1,
    "NAND": 2,
    "NOR": 2,
    "XOR": 2,
    "XNOR": 2,
    "BUFFER": 1,
}
NODE_TYPES = frozenset({"INPUT", "OUTPUT", *GATE_INPUTS})
MAX_NODES = 128
MAX_CONNECTIONS = 256
MAX_INPUTS = 12


class CircuitFormatError(ValueError):
    """The submitted circuit does not match the supported data model."""

    def __init__(self, message, path="$"):
        super().__init__(message)
        self.message = message
        self.path = path


class CircuitValidationError(ValueError):
    """The circuit is well-formed data but cannot be simulated."""

    def __init__(self, issues):
        super().__init__("; ".join(issue["message"] for issue in issues))
        self.issues = issues


def parse_circuit(payload):
    if not isinstance(payload, dict):
        raise CircuitFormatError("El circuito debe ser un objeto JSON.")
    if set(payload) - {"schema_version", "nodes", "connections"}:
        raise CircuitFormatError("El circuito contiene campos desconocidos.")
    if payload.get("schema_version", "1.0") != "1.0":
        raise CircuitFormatError("schema_version debe ser '1.0'.", "$.schema_version")
    nodes = payload.get("nodes")
    connections = payload.get("connections")
    if not isinstance(nodes, list) or not isinstance(connections, list):
        raise CircuitFormatError("nodes y connections deben ser listas.")
    if len(nodes) > MAX_NODES:
        raise CircuitFormatError(f"El circuito admite como máximo {MAX_NODES} componentes.", "$.nodes")
    if len(connections) > MAX_CONNECTIONS:
        raise CircuitFormatError(f"El circuito admite como máximo {MAX_CONNECTIONS} conexiones.",
                                 "$.connections")

    clean_nodes = []
    ids = set()
    for index, node in enumerate(nodes):
        path = f"$.nodes[{index}]"
        if not isinstance(node, dict):
            raise CircuitFormatError("Cada componente debe ser un objeto.", path)
        if set(node) - {"node_id", "type", "label", "x", "y", "value"}:
            raise CircuitFormatError("El componente contiene campos desconocidos.", path)
        node_id = node.get("node_id")
        kind = node.get("type")
        label = node.get("label")
        if not isinstance(node_id, str) or not node_id or len(node_id) > 64:
            raise CircuitFormatError("node_id debe ser texto de 1 a 64 caracteres.", f"{path}.node_id")
        if node_id in ids:
            raise CircuitFormatError("node_id debe ser único.", f"{path}.node_id")
        ids.add(node_id)
        if not isinstance(kind, str) or kind not in NODE_TYPES:
            raise CircuitFormatError("Tipo de componente desconocido.", f"{path}.type")
        if not isinstance(label, str) or not label.strip() or len(label) > 64:
            raise CircuitFormatError("label debe contener de 1 a 64 caracteres.", f"{path}.label")
        x, y = node.get("x", 80), node.get("y", 80)
        if type(x) is not int or type(y) is not int or not (0 <= x <= 880 and 0 <= y <= 540):
            raise CircuitFormatError("La posición debe ser entera y estar dentro del editor.", path)
        clean = {"node_id": node_id, "type": kind, "label": label.strip(), "x": x, "y": y}
        if kind == "INPUT":
            value = node.get("value", False)
            if type(value) is not bool:
                raise CircuitFormatError("El valor de una entrada debe ser booleano.", f"{path}.value")
            clean["value"] = value
        elif "value" in node:
            raise CircuitFormatError("Solo las entradas pueden definir value.", f"{path}.value")
        clean_nodes.append(clean)

    clean_connections = []
    for index, connection in enumerate(connections):
        path = f"$.connections[{index}]"
        if not isinstance(connection, dict) or set(connection) != {"from", "to"}:
            raise CircuitFormatError("Cada conexión debe incluir solo from y to.", path)
        clean = {}
        for side in ("from", "to"):
            endpoint = connection[side]
            if not isinstance(endpoint, dict) or set(endpoint) != {"node_id", "pin"}:
                raise CircuitFormatError("Cada extremo requiere node_id y pin.", f"{path}.{side}")
            if not isinstance(endpoint["node_id"], str) or type(endpoint["pin"]) is not int:
                raise CircuitFormatError("El extremo tiene un node_id o pin inválido.", f"{path}.{side}")
            clean[side] = {"node_id": endpoint["node_id"], "pin": endpoint["pin"]}
        clean_connections.append(clean)
    return {"schema_version": "1.0", "nodes": clean_nodes, "connections": clean_connections}


def validate_circuit(circuit):
    issues = []

    def issue(code, message, path):
        issues.append({"code": code, "message": message, "path": path})

    nodes = {node["node_id"]: node for node in circuit["nodes"]}
    incoming = defaultdict(list)
    adjacency = defaultdict(set)
    connected_sources = set()
    seen_connections = set()
    for index, connection in enumerate(circuit["connections"]):
        source, target = connection["from"], connection["to"]
        path = f"connections[{index}]"
        source_node = nodes.get(source["node_id"])
        target_node = nodes.get(target["node_id"])
        if source_node is None:
            issue("unknown_source", "La conexión parte de un componente inexistente.", path)
            continue
        if target_node is None:
            issue("unknown_target", "La conexión llega a un componente inexistente.", path)
            continue
        identity = (source["node_id"], source["pin"], target["node_id"], target["pin"])
        if identity in seen_connections:
            issue("duplicate_connection", "La conexión está duplicada.", path)
            continue
        seen_connections.add(identity)
        if source["pin"] != 0:
            issue("invalid_output_pin", "Las puertas tienen una única salida (pin 0).", path)
        if source_node["type"] in {"OUTPUT"}:
            issue("invalid_source", "Una salida no puede alimentar otra conexión.", path)
        if target_node["type"] == "INPUT":
            issue("invalid_target", "Una entrada no puede recibir conexiones.", path)
        pin_count = 1 if target_node["type"] == "OUTPUT" else GATE_INPUTS.get(target_node["type"], 0)
        if target["pin"] < 0 or target["pin"] >= pin_count:
            issue("invalid_input_pin", "La conexión apunta a una entrada inexistente.", path)
        if source["node_id"] == target["node_id"]:
            issue("self_connection", "Un componente no puede conectarse a sí mismo.", path)
        incoming[(target["node_id"], target["pin"])].append(source["node_id"])
        connected_sources.add(source["node_id"])
        adjacency[source["node_id"]].add(target["node_id"])

    inputs = [node for node in circuit["nodes"] if node["type"] == "INPUT"]
    outputs = [node for node in circuit["nodes"] if node["type"] == "OUTPUT"]
    if not inputs:
        issue("missing_input", "Añade al menos una entrada.", "nodes")
    if len(inputs) > MAX_INPUTS:
        issue("too_many_inputs", f"La tabla de verdad admite hasta {MAX_INPUTS} entradas.", "nodes")
    if not outputs:
        issue("missing_output", "Añade al menos una salida.", "nodes")
    labels = defaultdict(list)
    for node in circuit["nodes"]:
        if node["type"] in {"INPUT", "OUTPUT"}:
            labels[node["label"].casefold()].append(node["node_id"])
        if node["type"] == "INPUT" and node["node_id"] not in connected_sources:
            issue("unconnected_input", f"La entrada «{node['label']}» no está conectada.",
                  f"nodes.{node['node_id']}")
        if node["type"] == "OUTPUT" and len(incoming[(node["node_id"], 0)]) != 1:
            issue("unconnected_output", f"La salida «{node['label']}» debe tener exactamente una conexión.",
                  f"nodes.{node['node_id']}")
        for pin in range(GATE_INPUTS.get(node["type"], 0)):
            count = len(incoming[(node["node_id"], pin)])
            if count != 1:
                issue("unconnected_gate_input" if count == 0 else "multiple_drivers",
                      f"La puerta «{node['label']}» necesita una conexión en la entrada {pin + 1}."
                      if count == 0 else
                      f"La entrada {pin + 1} de «{node['label']}» tiene varios conductores.",
                      f"nodes.{node['node_id']}.inputs[{pin}]")
    for label, node_ids in labels.items():
        if len(node_ids) > 1:
            issue("duplicate_label", f"La etiqueta «{label}» está repetida.", "nodes")

    indegree = {node_id: 0 for node_id in nodes}
    for source, targets in adjacency.items():
        for target in targets:
            if target in indegree:
                indegree[target] += 1
    queue = deque(node_id for node_id, degree in indegree.items() if degree == 0)
    order = []
    while queue:
        node_id = queue.popleft()
        order.append(node_id)
        for target in adjacency[node_id]:
            indegree[target] -= 1
            if indegree[target] == 0:
                queue.append(target)
    if len(order) != len(nodes):
        issue("cycle", "El circuito contiene un ciclo y no es combinacional.", "connections")

    return {"valid": not issues, "issues": issues, "order": order}


def evaluate(circuit, values=None):
    report = validate_circuit(circuit)
    if not report["valid"]:
        raise CircuitValidationError(report["issues"])
    nodes = {node["node_id"]: node for node in circuit["nodes"]}
    inputs = [node for node in circuit["nodes"] if node["type"] == "INPUT"]
    values = {} if values is None else values
    if not isinstance(values, dict):
        raise CircuitFormatError("inputs debe ser un objeto con valores booleanos.", "$.inputs")
    known_ids = {node["node_id"] for node in inputs}
    if set(values) - known_ids or any(type(value) is not bool for value in values.values()):
        raise CircuitFormatError("Cada entrada debe identificarse por node_id y tener valor booleano.",
                                 "$.inputs")

    incoming = defaultdict(dict)
    for connection in circuit["connections"]:
        incoming[connection["to"]["node_id"]][connection["to"]["pin"]] = connection["from"]["node_id"]
    state = {}
    resolved_inputs = {}
    for node in inputs:
        state[node["node_id"]] = values.get(node["node_id"], node["value"])
        resolved_inputs[node["node_id"]] = state[node["node_id"]]

    for node_id in report["order"]:
        node = nodes[node_id]
        kind = node["type"]
        if kind == "INPUT":
            continue
        args = [state[incoming[node_id][pin]]
                for pin in range(1 if kind == "OUTPUT" else GATE_INPUTS[kind])]
        if kind == "OUTPUT":
            state[node_id] = args[0]
        elif kind == "AND":
            state[node_id] = all(args)
        elif kind == "OR":
            state[node_id] = any(args)
        elif kind == "NOT":
            state[node_id] = not args[0]
        elif kind == "NAND":
            state[node_id] = not all(args)
        elif kind == "NOR":
            state[node_id] = not any(args)
        elif kind == "XOR":
            state[node_id] = args[0] ^ args[1]
        elif kind == "XNOR":
            state[node_id] = not (args[0] ^ args[1])
        elif kind == "BUFFER":
            state[node_id] = args[0]

    outputs = {node["label"]: state[node["node_id"]]
               for node in circuit["nodes"] if node["type"] == "OUTPUT"}
    return {"inputs": resolved_inputs, "outputs": outputs, "nodes": state}


def truth_table(circuit):
    inputs = [node for node in circuit["nodes"] if node["type"] == "INPUT"]
    if len(inputs) > MAX_INPUTS:
        raise CircuitValidationError([{
            "code": "too_many_inputs",
            "message": f"La tabla de verdad admite hasta {MAX_INPUTS} entradas.",
            "path": "nodes",
        }])
    rows = []
    for number in range(1 << len(inputs)):
        assignment = {node["node_id"]: bool(number & (1 << (len(inputs) - index - 1)))
                      for index, node in enumerate(inputs)}
        result = evaluate(circuit, assignment)
        rows.append({"inputs": result["inputs"], "outputs": result["outputs"]})
    return {
        "input_labels": [{"node_id": node["node_id"], "label": node["label"]} for node in inputs],
        "output_labels": [node["label"] for node in circuit["nodes"] if node["type"] == "OUTPUT"],
        "rows": rows,
    }


def logic_analyzer(circuit, samples=16):
    if type(samples) is not int or not 1 <= samples <= 256:
        raise CircuitFormatError("samples debe ser un entero entre 1 y 256.", "$.samples")
    inputs = [node for node in circuit["nodes"] if node["type"] == "INPUT"]
    if len(inputs) > MAX_INPUTS:
        raise CircuitValidationError([{
            "code": "too_many_inputs",
            "message": f"El analizador admite hasta {MAX_INPUTS} entradas.",
            "path": "nodes",
        }])
    series = {node["label"]: [] for node in inputs}
    output_series = {node["label"]: [] for node in circuit["nodes"] if node["type"] == "OUTPUT"}
    for sample in range(samples):
        assignment = {
            node["node_id"]: bool(sample & (1 << (len(inputs) - index - 1)))
            for index, node in enumerate(inputs)
        }
        result = evaluate(circuit, assignment)
        for node in inputs:
            series[node["label"]].append(int(result["inputs"][node["node_id"]]))
        for label in output_series:
            output_series[label].append(int(result["outputs"][label]))
    return {"samples": samples, "time_unit": "step", "signals": {**series, **output_series}}
