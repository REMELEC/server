import copy
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "remelec.py"
spec = importlib.util.spec_from_file_location("composition", SCRIPT)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


@pytest.fixture
def installation(tmp_path):
    secret = tmp_path / "key"
    secret.write_bytes(b"x" * 48)
    secret.chmod(0o600)
    try:
        yield {
            "installation": {"name": "test", "version": 1, "project": "remelec-" + "a" * 24},
            "core": {"version": "0.1.0", "port": 8000, "secret_file": str(secret),
                     "issuer": "local", "audience": "registry"},
            "laboratories": [{"id": "digital", "version": "0.1.0", "port": 8080}],
        }
    finally:
        secret.unlink(missing_ok=True)


def test_compose_is_local_isolated_and_persistent(installation, tmp_path):
    installation["laboratories"].append(
        {"id": "rf", "version": "0.1.0", "port": 8086, "docker_peer": "172.17.0.1"})
    result = cli.compose(installation, tmp_path)
    for service in result["services"].values():
        assert service["pull_policy"] == "never"
        assert service["ports"][0].startswith("127.0.0.1:")
        assert len(service["networks"]) == 1
    assert len(result["networks"]) == 3
    assert result["services"]["rf"]["environment"]["RF_LAB_DOCKER_PEER"] == "172.17.0.1"
    assert result["services"]["digital"]["volumes"] == ["digital-data:/data"]
    assert result["secrets"]["core_key"]["file"] == installation["core"]["secret_file"]


@pytest.mark.parametrize("change, message", [
    (lambda x: x["laboratories"].append({"id": "analog", "version": "0.1.0", "port": 8081}),
     "compatibility is unknown"),
    (lambda x: x["laboratories"].append({"id": "digital", "version": "0.1.0", "port": 8082}),
     "Duplicate laboratory"),
    (lambda x: x["laboratories"][0].update(port=8000), "Port conflict"),
    (lambda x: x["laboratories"][0].update(version="1.0.0"), "version mismatch"),
    (lambda x: x["laboratories"].append({"id": "rf", "version": "0.1.0", "port": 8086}),
     "docker_peer"),
    (lambda x: x["laboratories"].append({"id": "rf", "version": "0.1.0", "port": 8086,
                                         "docker_peer": "8.8.8.8"}), "docker_peer"),
    (lambda x: x["core"].update(version="5.0.0"), "schema"),
])
def test_validation_rejects_bad_selection(installation, tmp_path, change, message):
    change(installation)
    with pytest.raises(cli.Error, match=message):
        cli.validate(installation, tmp_path)


def test_missing_dependency_and_incompatible_range(installation, tmp_path, monkeypatch):
    info = cli.manifest("digital")
    info["dependencies"]["redis"] = "required"
    monkeypatch.setattr(cli, "manifest", lambda name: info)
    with pytest.raises(cli.Error, match="required dependencies unavailable"):
        cli.validate(installation, tmp_path)
    info["dependencies"] = {}
    info["compatibility"]["remelec_core"] = ">=1.0.0"
    with pytest.raises(cli.Error, match="incompatible Core"):
        cli.validate(installation, tmp_path)


def test_manifest_schema_is_enforced(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    path = root / "labs/digital-lab/manifest/lab.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"schema_version": "1.0", "id": "remelec-digital"}')
    monkeypatch.setattr(cli, "ROOT", root)
    with pytest.raises(cli.Error, match="Invalid digital manifest"):
        cli.manifest("digital")


def test_secret_permissions_and_duplicate_yaml(installation, tmp_path):
    Path(installation["core"]["secret_file"]).chmod(0o644)
    with pytest.raises(cli.Error, match="permissions"):
        cli.validate(installation, tmp_path)
    path = tmp_path / "bad.yaml"
    path.write_text("core: {}\ncore: {}\n")
    with pytest.raises(cli.Error, match="duplicate"):
        cli.read_yaml(path)


def test_atomic_write_preserves_preexisting_temporary_file(tmp_path):
    target = tmp_path / "config"
    target.write_text("original")
    pending = tmp_path / "config.new"
    pending.write_text("someone else's data")
    with pytest.raises(FileExistsError):
        cli.write_atomic(target, "new")
    assert target.read_text() == "original"
    assert pending.read_text() == "someone else's data"


def test_atomic_write_cleans_own_temporary_after_replace_failure(tmp_path, monkeypatch):
    target = tmp_path / "config"
    monkeypatch.setattr(cli.os, "replace", lambda *args: (_ for _ in ()).throw(OSError("failed")))
    with pytest.raises(OSError, match="failed"):
        cli.write_atomic(target, "new")
    assert not (tmp_path / "config.new").exists()
    assert not target.exists()


def test_atomic_write_does_not_remove_later_temporary(tmp_path, monkeypatch):
    target = tmp_path / "config"
    pending = tmp_path / "config.new"
    replace = cli.os.replace

    def replace_and_create(source, destination):
        replace(source, destination)
        pending.write_text("new operation")

    monkeypatch.setattr(cli.os, "replace", replace_and_create)
    cli.write_atomic(target, "new")
    assert target.read_text() == "new"
    assert pending.read_text() == "new operation"


def test_atomic_write_preserves_temporary_replaced_before_failure(tmp_path, monkeypatch):
    target = tmp_path / "config"
    pending = tmp_path / "config.new"

    def replace_before_failure(fd):
        pending.unlink()
        pending.write_text("replacement")
        raise OSError("flush failed")

    monkeypatch.setattr(cli.os, "fsync", replace_before_failure)
    with pytest.raises(OSError, match="flush failed"):
        cli.write_atomic(target, "new")
    assert pending.read_text() == "replacement"
    assert not target.exists()


def test_remove_retains_data_and_does_not_run_docker(installation, tmp_path, monkeypatch):
    path = tmp_path / "remelec.yaml"
    cli.save_config(path, installation)
    monkeypatch.setattr(cli, "run", lambda *args, **kwargs: pytest.fail("unexpected Docker call"))
    assert cli.main(["--file", str(path), "remove-lab", "digital"]) == 0
    assert cli.read_yaml(path)["laboratories"] == []


def test_add_rejects_bad_selection_without_changing_configuration(installation, tmp_path):
    installation["laboratories"] = []
    path = tmp_path / "remelec.yaml"
    cli.save_config(path, installation)
    original = path.read_text()
    assert cli.main(["--file", str(path), "add-lab", "analog"]) == 1
    assert path.read_text() == original
    assert cli.main(["--file", str(path), "add-lab", "digital", "--port", "0"]) == 1
    assert path.read_text() == original
    assert cli.main(["--file", str(path), "add-lab", "digital"]) == 0


def test_status_fails_for_unhealthy_service(installation, tmp_path, monkeypatch, capsys):
    document = cli.compose(installation, tmp_path)
    path = tmp_path / "remelec.yaml"
    cli.save_config(path, installation)
    state = tmp_path / ".remelec"
    state.mkdir()
    (state / "applied.json").write_text(json.dumps(document))
    (state / "desired.json").write_text(json.dumps(document))
    output = [{"Service": "core", "State": "running", "Health": "healthy"},
              {"Service": "digital", "State": "exited", "Health": ""}]
    monkeypatch.setattr(cli, "run", lambda *args, **kwargs: SimpleNamespace(stdout=json.dumps(output)))
    assert cli.main(["--file", str(path), "status"]) == 1
    assert "unhealthy" in capsys.readouterr().err


def test_status_fails_when_container_image_differs(installation, tmp_path, monkeypatch, capsys):
    document = cli.compose(installation, tmp_path)
    path = tmp_path / "remelec.yaml"
    cli.save_config(path, installation)
    state = tmp_path / ".remelec"
    state.mkdir()
    applied = copy.deepcopy(document)
    for service in applied["services"].values():
        service["image"] = "sha256:" + "1" * 64
    (state / "applied.json").write_text(json.dumps(applied))
    (state / "desired.json").write_text(json.dumps(document))
    entries = [
        {"ID": "a" * 64, "Service": "core", "State": "running", "Health": "healthy"},
        {"ID": "b" * 64, "Service": "digital", "State": "running", "Health": "healthy"},
    ]

    def run(args, *, capture=False):
        if args[:2] == ["docker", "compose"]:
            return SimpleNamespace(stdout=json.dumps(entries))
        image = "2" if args[-1] == "b" * 64 else "1"
        service = "digital" if image == "2" else "core"
        return SimpleNamespace(stdout=f"sha256:{image * 64} running healthy "
                                     f"{installation['installation']['project']} {service}")

    monkeypatch.setattr(cli, "run", run)
    assert cli.main(["--file", str(path), "status"]) == 1
    assert "image" in capsys.readouterr().err.lower()


def test_status_checks_inspected_identity_and_rejects_extra_containers(installation, tmp_path, monkeypatch):
    applied = cli.compose(installation, tmp_path)
    for service in applied["services"].values():
        service["image"] = "sha256:" + "1" * 64
    entries = [
        {"ID": "a" * 64, "Service": "core", "State": "running", "Health": "healthy"},
        {"ID": "b" * 64, "Service": "digital", "State": "running", "Health": "healthy"},
    ]

    def run(args, *, capture=False):
        service = "core" if args[-1] == "a" * 64 else "digital"
        return SimpleNamespace(stdout=f"sha256:{'1' * 64} running healthy "
                                     f"{applied['name']} {service}")

    monkeypatch.setattr(cli, "run", run)
    cli.check_running_containers(applied, entries)
    with pytest.raises(cli.Error, match="Multiple containers"):
        cli.check_running_containers(applied, entries + [entries[0]])
    with pytest.raises(cli.Error, match="Unexpected container"):
        cli.check_running_containers(applied, entries + [{"Service": "orphan"}])
    with pytest.raises(cli.Error, match="missing"):
        cli.check_running_containers(applied, entries[:1])
    mismatched = copy.deepcopy(entries)
    mismatched[1]["ID"] = mismatched[0]["ID"]
    with pytest.raises(cli.Error, match="duplicate container ID"):
        cli.check_running_containers(applied, mismatched)
    mismatched[1]["ID"] = "a" * 63 + "c"
    monkeypatch.setattr(cli, "run", lambda *args, **kwargs: SimpleNamespace(
        stdout=f"sha256:{'1' * 64} running healthy wrong-project digital"))
    with pytest.raises(cli.Error, match="identity differs"):
        cli.check_running_containers(applied, mismatched)


def test_status_fails_closed_when_inspection_unavailable(installation, tmp_path, monkeypatch):
    applied = cli.compose(installation, tmp_path)
    for service in applied["services"].values():
        service["image"] = "sha256:" + "1" * 64
    entries = [
        {"ID": "a" * 64, "Service": "core", "State": "running", "Health": "healthy"},
        {"ID": "b" * 64, "Service": "digital", "State": "running", "Health": "healthy"},
    ]
    monkeypatch.setattr(cli, "run", lambda *args, **kwargs: (_ for _ in ()).throw(cli.Error("inspect failed")))
    with pytest.raises(cli.Error, match="inspect failed"):
        cli.check_running_containers(applied, entries)


def test_status_fails_if_inspected_state_changes(installation, tmp_path, monkeypatch):
    applied = cli.compose(installation, tmp_path)
    for service in applied["services"].values():
        service["image"] = "sha256:" + "1" * 64
    entries = [
        {"ID": "a" * 64, "Service": "core", "State": "running", "Health": "healthy"},
        {"ID": "b" * 64, "Service": "digital", "State": "running", "Health": "healthy"},
    ]
    monkeypatch.setattr(cli, "run", lambda *args, **kwargs: SimpleNamespace(
        stdout=f"sha256:{'1' * 64} exited unhealthy {applied['name']} core"))
    with pytest.raises(cli.Error, match="stopped or unhealthy"):
        cli.check_running_containers(applied, entries)
    applied["services"]["core"]["image"] = "some-tag:latest"
    with pytest.raises(cli.Error, match="pinned image ID"):
        cli.check_running_containers(applied, entries)


def test_update_failure_rolls_back_pinned_previous_state(installation, tmp_path, monkeypatch):
    document = cli.compose(installation, tmp_path)
    calls = []

    def run(args, *, capture=False):
        calls.append(args)
        if args[:3] == ["docker", "image", "inspect"]:
            return SimpleNamespace(stdout="sha256:" + "1" * 64)
        if len([c for c in calls if "up" in c]) == 2:
            raise cli.Error("unhealthy")
        return SimpleNamespace(stdout="")

    monkeypatch.setattr(cli, "run", run)
    cli.deploy(document, tmp_path)
    applied = tmp_path / ".remelec/applied.json"
    previous = applied.read_text()
    changed = copy.deepcopy(document)
    changed["services"]["core"]["ports"] = ["127.0.0.1:8001:8000"]
    with pytest.raises(cli.Error, match="previous deployment restored"):
        cli.deploy(changed, tmp_path)
    assert applied.read_text() == previous
    assert len([c for c in calls if "up" in c]) == 3
    assert all("--pull" in c and "never" in c for c in calls if "up" in c)
    assert json.loads(previous)["services"]["core"]["image"] == "sha256:" + "1" * 64


def test_failed_initial_deploy_reports_partial_state(installation, tmp_path, monkeypatch):
    document = cli.compose(installation, tmp_path)
    monkeypatch.setattr(cli, "pinned", lambda d: d)
    monkeypatch.setattr(cli, "run", lambda *args, **kwargs: (_ for _ in ()).throw(cli.Error("bad")))
    with pytest.raises(cli.Error, match="partial containers"):
        cli.deploy(document, tmp_path)
    assert not (tmp_path / ".remelec/applied.json").exists()
