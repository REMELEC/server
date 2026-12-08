#!/usr/bin/env python3
"""Local, fail-closed composition of the repository's versioned modules."""
from __future__ import annotations

import argparse
import copy
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

import yaml
from jsonschema import Draft202012Validator, ValidationError
from semantic_version import NpmSpec, Version

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCHEMA = json.loads((HERE / "installation.schema.json").read_text())
MANIFEST_SCHEMA = json.loads((ROOT / "shared/contracts/schemas/lab-manifest.schema.json").read_text())
PORTS = {"analog": 8081, "digital": 8080, "rf": 8086}
PRIVATE = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))


class Error(Exception):
    pass


class UniqueLoader(yaml.SafeLoader):
    pass


def mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, str) or key in result:
            raise Error(f"Invalid or duplicate configuration key: {key!r}")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)


def read_yaml(path):
    try:
        return yaml.load(path.read_text(encoding="utf-8"), Loader=UniqueLoader)
    except (OSError, yaml.YAMLError) as exc:
        raise Error(f"Cannot read {path}: {exc}") from exc


def write_atomic(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(path.name + ".new")
    created = False
    identity = None
    try:
        with open(pending, "x", encoding="utf-8") as file:
            created = True
            info = os.fstat(file.fileno())
            identity = (info.st_dev, info.st_ino)
            file.write(text)
            file.flush()
            os.fsync(file.fileno())
        os.replace(pending, path)
        created = False
    finally:
        if created and identity is not None:
            try:
                info = pending.stat(follow_symlinks=False)
                if (info.st_dev, info.st_ino) == identity:
                    pending.unlink(missing_ok=True)
            except FileNotFoundError:
                pass


def save_config(path, data):
    write_atomic(path, yaml.safe_dump(data, sort_keys=False))


def manifest(lab):
    path = ROOT / "labs" / f"{lab}-lab" / "manifest/lab.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        Draft202012Validator(MANIFEST_SCHEMA).validate(data)
    except (OSError, ValueError, ValidationError) as exc:
        raise Error(f"Invalid {lab} manifest: {exc}") from exc
    return data


def validate(data, base):
    errors = sorted(Draft202012Validator(SCHEMA).iter_errors(data), key=lambda e: str(list(e.path)))
    if errors:
        error = errors[0]
        raise Error(f"Installation schema {'.'.join(map(str, error.path))}: {error.message}")
    core = data["core"]
    secret = Path(core["secret_file"])
    if not secret.is_absolute():
        secret = base / secret
    secret = secret.resolve()
    try:
        stat = secret.stat()
        if not secret.is_file() or stat.st_mode & 0o077:
            raise Error("Core secret must be a regular file with no group/other permissions")
        if len(secret.read_bytes().strip()) < 32:
            raise Error("Core secret must contain at least 32 bytes")
    except OSError as exc:
        raise Error(f"Cannot read Core secret file: {exc}") from exc
    ids, ports = set(), {core["port"]}
    for lab in data["laboratories"]:
        name = lab["id"]
        if name in ids:
            raise Error(f"Duplicate laboratory: {name}")
        ids.add(name)
        if lab["port"] in ports:
            raise Error(f"Port conflict: {lab['port']}")
        ports.add(lab["port"])
        info = manifest(name)
        if info["id"] != f"remelec-{name}" or info["version"] != lab["version"]:
            raise Error(f"{name}: manifest id or selected version mismatch")
        try:
            compatible = NpmSpec(info["compatibility"]["remelec_core"]).match(Version(core["version"]))
        except ValueError as exc:
            raise Error(f"{name}: Core compatibility is unknown or invalid") from exc
        if not compatible or info["compatibility"]["api"] != "v1" or info["status"] == "planned":
            raise Error(f"{name}: incompatible Core, API or laboratory status")
        missing = [k for k, v in info.get("dependencies", {}).items() if v == "required"]
        if missing:
            raise Error(f"{name}: required dependencies unavailable: {', '.join(missing)}")
        if name == "rf":
            try:
                peer = ipaddress.IPv4Address(lab.get("docker_peer", ""))
                subnet = ipaddress.ip_network(f"{peer}/24", strict=False)
                if not any(peer in network for network in PRIVATE) or peer in (
                    subnet.network_address, subnet.broadcast_address
                ):
                    raise ValueError()
            except ValueError as exc:
                raise Error("rf: explicit single private IPv4 docker_peer is required") from exc
        elif "docker_peer" in lab:
            raise Error(f"{name}: docker_peer is only supported for RF")
        deploy = info.get("deployment", {})
        expected = f"remelec-{name}-lab:{lab['version']}"
        if deploy.get("image") != expected or type(deploy.get("port")) is not int:
            raise Error(f"{name}: missing or unexpected versioned local deployment image/port")
    return secret


def compose(data, base):
    secret = validate(data, base)
    core = data["core"]
    common = {"pull_policy": "never", "restart": "unless-stopped",
              "cap_drop": ["ALL"], "security_opt": ["no-new-privileges:true"],
              "mem_limit": "512m", "pids_limit": 128}
    services = {
        "core": {**common, "image": f"remelec-core:{core['version']}",
                 "ports": [f"127.0.0.1:{core['port']}:8000"],
                 "environment": {
                     "REMELEC_CORE_MANIFEST_SCHEMA": "/app/lab-manifest.schema.json",
                     "REMELEC_CORE_REGISTRY_DB": "/data/registry.sqlite3",
                     "REMELEC_CORE_AUTH_KEY_FILE": "/run/secrets/core_key",
                     "REMELEC_CORE_AUTH_ISSUER": core["issuer"],
                     "REMELEC_CORE_AUTH_AUDIENCE": core["audience"],
                     "REMELEC_CORE_VERSION": core["version"],
                     "REMELEC_CORE_API_VERSION": "v1", "REMELEC_CORE_DEPENDENCIES": ""},
                 "secrets": ["core_key"], "volumes": ["core-data:/data"], "networks": ["core-net"]}}
    networks = {"core-net": {}}
    for lab in data["laboratories"]:
        name = lab["id"]
        info = manifest(name)
        service = {**common, "image": info["deployment"]["image"],
                   "ports": [f"127.0.0.1:{lab['port']}:{info['deployment']['port']}"],
                   "volumes": [f"{name}-data:/data"], "networks": [f"{name}-net"]}
        if name == "rf":
            service["environment"] = {"RF_LAB_HOST": "0.0.0.0", "RF_LAB_DOCKER_PEER": lab["docker_peer"]}
        services[name] = service
        networks[f"{name}-net"] = {}
        if name == "rf":
            subnet = ipaddress.ip_network(f"{lab['docker_peer']}/24", strict=False)
            networks[f"{name}-net"]["ipam"] = {
                "config": [{"subnet": str(subnet), "gateway": lab["docker_peer"]}]}
    return {"name": data["installation"]["project"], "services": services,
            "networks": networks,
            "volumes": {f"{name}-data": {} for name in ("core", "digital", "rf")},
            "secrets": {"core_key": {"file": str(secret).replace("$", "$$")}}}


def encoded(data):
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def run(args, *, capture=False):
    try:
        return subprocess.run(args, check=True, text=True, capture_output=capture)
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = getattr(exc, "stderr", None) or str(exc)
        raise Error(f"Command failed ({args[0]}): {detail.strip()}") from exc


def pinned(document):
    result = copy.deepcopy(document)
    for service in result["services"].values():
        image = service["image"]
        image_id = run(["docker", "image", "inspect", "--format", "{{.Id}}", image], capture=True).stdout.strip()
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", image_id):
            raise Error(f"Invalid local image ID for {image}")
        service["image"] = image_id
    return result


def deploy(document, directory):
    state = directory / ".remelec"
    state.mkdir(mode=0o700, parents=True, exist_ok=True)
    applied = state / "applied.json"
    candidate = state / "candidate.json"
    with open(state / "lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = json.loads(applied.read_text()) if applied.exists() else None
        if previous and previous["name"] != document["name"]:
            raise Error("Installation project differs from the previously deployed project")
        result = pinned(document)
        write_atomic(candidate, encoded(result))
        command = ["docker", "compose", "-f", str(candidate), "up", "-d", "--force-recreate",
                   "--pull", "never", "--remove-orphans", "--wait", "--wait-timeout", "90"]
        try:
            run(command)
        except Error as original:
            if previous:
                try:
                    run(["docker", "compose", "-f", str(applied), "up", "-d", "--force-recreate",
                         "--pull", "never", "--remove-orphans", "--wait", "--wait-timeout", "90"])
                except Error as rollback:
                    raise Error(f"Update failed: {original}; rollback also failed: {rollback}") from original
                raise Error(f"Update failed; previous deployment restored: {original}") from original
            raise Error(f"Initial deploy failed; partial containers may remain: {original}") from original
        write_atomic(applied, encoded(result))
        write_atomic(state / "desired.json", encoded(document))
        candidate.unlink()


def check_running_containers(applied, entries):
    if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
        raise Error("Docker returned an invalid status response")
    expected = applied["services"]
    actual = {}
    for entry in entries:
        name = entry.get("Service")
        if not isinstance(name, str) or name not in expected:
            raise Error(f"Unexpected container service: {name}")
        if name in actual:
            raise Error(f"Multiple containers for service: {name}")
        actual[name] = entry
    failed = [name for name in expected
              if name not in actual or actual[name].get("State") != "running"
              or actual[name].get("Health") != "healthy"]
    if failed:
        raise Error(f"Services missing, stopped or unhealthy: {', '.join(failed)}")
    ids = set()
    inspect_format = ('{{.Image}} {{.State.Status}} '
                      '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}} '
                      '{{index .Config.Labels "com.docker.compose.project"}} '
                      '{{index .Config.Labels "com.docker.compose.service"}}')
    for name, service in expected.items():
        container = actual[name].get("ID")
        image = service.get("image")
        if not isinstance(container, str) or not re.fullmatch(r"[0-9a-f]{12,64}", container) or container in ids:
            raise Error(f"Invalid or duplicate container ID for service: {name}")
        if not isinstance(image, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
            raise Error(f"Missing pinned image ID for service: {name}")
        ids.add(container)
        inspected = run(["docker", "inspect", "--type", "container", "--format", inspect_format, container],
                        capture=True).stdout.split()
        if len(inspected) != 5:
            raise Error(f"Invalid container inspection for service: {name}")
        real_image, state, health, project, inspected_service = inspected
        if project != applied["name"] or inspected_service != name:
            raise Error(f"Container identity differs for service: {name}")
        if state != "running" or health != "healthy":
            raise Error(f"Container stopped or unhealthy for service: {name}")
        if real_image != image:
            raise Error(f"Container image differs from deployed image for service: {name}")


def parser():
    p = argparse.ArgumentParser(prog="remelec")
    p.add_argument("--file", default="remelec.yaml", help="installation configuration")
    sub = p.add_subparsers(dest="command", required=True)
    init = sub.add_parser("init")
    init.add_argument("name")
    init.add_argument("--profile", choices=["minimal", "analog", "electronics", "rf", "full"], default="minimal")
    init.add_argument("--secret-file", required=True)
    init.add_argument("--rf-peer")
    add = sub.add_parser("add-lab")
    add.add_argument("lab", choices=list(PORTS))
    add.add_argument("--port", type=int)
    add.add_argument("--rf-peer")
    remove = sub.add_parser("remove-lab")
    remove.add_argument("lab", choices=list(PORTS))
    for command in ("list-labs", "validate", "build", "config", "deploy", "update", "status"):
        sub.add_parser(command)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    path = Path(args.file).resolve()
    try:
        if args.command == "init":
            if path.exists():
                raise Error(f"Configuration already exists: {path}")
            profile = read_yaml(HERE / "profiles" / f"{args.profile}.yaml")
            data = {"installation": {"name": args.name, "version": 1, "project": "remelec-" + secrets.token_hex(12)},
                    "core": {"version": "0.1.0", "port": 8000, "secret_file": args.secret_file,
                             "issuer": "remelec-local", "audience": "remelec-registry"},
                    "laboratories": profile["laboratories"]}
            if args.rf_peer:
                for lab in data["laboratories"]:
                    if lab["id"] == "rf":
                        lab["docker_peer"] = args.rf_peer
            errors = list(Draft202012Validator(SCHEMA).iter_errors(data))
            if errors:
                raise Error(f"Installation schema: {errors[0].message}")
            save_config(path, data)
            print(f"Created {path}; run validate before deployment.")
            return 0
        data = read_yaml(path)
        errors = list(Draft202012Validator(SCHEMA).iter_errors(data))
        if errors:
            raise Error(f"Installation schema: {errors[0].message}")
        if args.command == "add-lab":
            if any(lab["id"] == args.lab for lab in data["laboratories"]):
                raise Error(f"{args.lab} already selected")
            lab = {"id": args.lab, "version": "0.1.0",
                   "port": args.port if args.port is not None else PORTS[args.lab]}
            if args.rf_peer:
                lab["docker_peer"] = args.rf_peer
            data["laboratories"].append(lab)
            validate(data, path.parent)
            save_config(path, data)
        elif args.command == "remove-lab":
            labs = data["laboratories"]
            if not any(lab["id"] == args.lab for lab in labs):
                raise Error(f"{args.lab} is not selected")
            data["laboratories"] = [lab for lab in labs if lab["id"] != args.lab]
            save_config(path, data)
            print("Desired state changed; run update. Persistent volumes are retained.")
        elif args.command == "list-labs":
            selected = {lab["id"] for lab in data["laboratories"]}
            for name in PORTS:
                print(f"{name}: {'selected' if name in selected else 'available'}")
        elif args.command == "status":
            applied = path.parent / ".remelec/applied.json"
            if not applied.exists():
                raise Error("No successful deployment recorded; partial containers may exist")
            old = json.loads(applied.read_text())
            if old["name"] != data["installation"]["project"]:
                raise Error("Installation project differs from deployed project")
            output = run(["docker", "compose", "-f", str(applied), "ps", "-a", "--format", "json"],
                         capture=True).stdout.strip()
            try:
                entries = json.loads(output) if output.startswith("[") else [
                    json.loads(line) for line in output.splitlines() if line.strip()]
            except ValueError as exc:
                raise Error("Docker returned an invalid status response") from exc
            print(encoded(entries), end="")
            check_running_containers(old, entries)
            desired_path = applied.parent / "desired.json"
            if not desired_path.exists() or json.loads(desired_path.read_text()) != compose(data, path.parent):
                raise Error("Desired configuration differs from the deployed configuration; run update")
            print("Deployment healthy and matches desired configuration.")
        else:
            document = compose(data, path.parent)
            if args.command == "validate":
                print("Installation valid.")
            elif args.command == "config":
                print(encoded(document), end="")
            elif args.command == "build":
                target = path.parent / "compose.generated.json"
                write_atomic(target, encoded(document))
                print(f"Generated {target}")
            else:
                deploy(document, path.parent)
                print("Deployment healthy; volumes retained.")
        return 0
    except (Error, OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
