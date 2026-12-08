import pytest

from rf_lab.__main__ import main


@pytest.mark.parametrize("host", ["0.0.0.0", "192.0.2.1", "::"])
def test_cli_refuses_non_loopback_bind(host):
    with pytest.raises(SystemExit) as error:
        main(["serve", "--host", host])
    assert error.value.code == 2


def test_cli_explicit_docker_mode_passes_exact_peer(monkeypatch, capsys):
    class FakeApp:
        def run(self, **kwargs):
            assert kwargs["host"] == "0.0.0.0"
    def create_app(**kwargs):
        assert kwargs["docker_peer"] == "172.17.0.1"
        return FakeApp()
    monkeypatch.setattr("rf_lab.__main__.create_app", create_app)
    assert main(["serve", "--host", "0.0.0.0", "--docker-peer", "172.17.0.1"]) == 0
    assert "not authentication" in capsys.readouterr().err


def test_cli_docker_peer_requires_explicit_all_interfaces_bind():
    with pytest.raises(SystemExit) as error:
        main(["serve", "--docker-peer", "172.17.0.1"])
    assert error.value.code == 2
