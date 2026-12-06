import pytest
from unittest.mock import MagicMock

from lakehouse_power import ensure_awake, wake_cmd
from lakehouse_power.__main__ import main
from lakehouse_power.power import WakeTimeout


def test_disabled_gate_never_calls_kubectl(monkeypatch, capsys):
    monkeypatch.delenv("LAKEHOUSE_POWER_ENABLED", raising=False)

    import subprocess
    mock_run = MagicMock(side_effect=RuntimeError("Subprocess must not be called!"))
    monkeypatch.setattr(subprocess, "run", mock_run)

    assert ensure_awake("spark") is None
    mock_run.assert_not_called()

    exit_code = main(["wake", "spark"])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "disabled" in captured.out

    monkeypatch.setenv("LAKEHOUSE_POWER_ENABLED", "0")
    assert ensure_awake("spark") is None
    mock_run.assert_not_called()

    exit_code = main(["wake", "spark"])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "disabled" in captured.out


def test_wake_cmd():
    assert wake_cmd("spark") == "python -m lakehouse_power wake spark && "
    assert wake_cmd("trino") == "python -m lakehouse_power wake trino && "

    with pytest.raises(ValueError):
        wake_cmd("unknown_component")


def test_cli_reap_all_force_rejected():
    exit_code = main(["reap", "all", "--force"])
    assert exit_code == 2


def test_cli_wake_timeout_exit_1(monkeypatch, capsys):
    monkeypatch.setenv("LAKEHOUSE_POWER_ENABLED", "1")

    from lakehouse_power import power
    monkeypatch.setattr(
        power,
        "wake",
        MagicMock(side_effect=WakeTimeout("timed out waiting for statefulset/spark-master ready")),
    )

    exit_code = main(["wake", "spark"])
    assert exit_code == 1
    captured = capsys.readouterr()
    assert "statefulset/spark-master" in captured.err


def test_reap_all_isolates_errors(monkeypatch, capsys):
    monkeypatch.setenv("LAKEHOUSE_POWER_ENABLED", "1")

    from lakehouse_power import power

    def mock_reap(name, *args, **kwargs):
        if name == "spark":
            return "slept"
        if name == "trino":
            raise RuntimeError("coordinator probe connection broken")
        raise ValueError(f"unknown {name}")

    monkeypatch.setattr(power, "reap", mock_reap)

    exit_code = main(["reap", "all"])
    assert exit_code == 1
    captured = capsys.readouterr()
    assert "spark: slept" in captured.out
    assert "trino: error:" in captured.err


def test_reap_absent_component(monkeypatch, capsys):
    monkeypatch.setenv("LAKEHOUSE_POWER_ENABLED", "1")

    from lakehouse_power import power

    def mock_reap(name, *args, **kwargs):
        if name == "trino":
            return "absent"
        return "slept"

    monkeypatch.setattr(power, "reap", mock_reap)

    exit_code = main(["reap", "trino"])
    assert exit_code == 0
    captured = capsys.readouterr()
    assert "trino: absent" in captured.out
    assert captured.err == ""
