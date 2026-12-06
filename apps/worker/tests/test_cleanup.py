from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_second_mock_is_gone() -> None:
    assert not (REPO_ROOT / "apps/worker/app/services/backtest_service.py").exists()


def test_clickhouse_removed_from_api_and_worker() -> None:
    assert "clickhouse" not in (REPO_ROOT / "apps/api/app/core/config.py").read_text().lower()
    assert "clickhouse-driver" not in (REPO_ROOT / "apps/api/pyproject.toml").read_text()
    assert not (REPO_ROOT / "apps/worker/app/services/clickhouse.py").exists()
    assert "clickhouse" not in (REPO_ROOT / "apps/worker/app/config.py").read_text().lower()
    assert "clickhouse-driver" not in (REPO_ROOT / "apps/worker/pyproject.toml").read_text()


def test_clickhouse_removed_from_compose_and_infra() -> None:
    assert "clickhouse" not in (REPO_ROOT / "infra/docker-compose.yml").read_text().lower()
    assert "clickhouse" not in (REPO_ROOT / "infra/.env.example").read_text().lower()
    assert not (REPO_ROOT / "infra/clickhouse").exists()
    assert "platform.clickhouse" not in (REPO_ROOT / "k8s/charts/platform/templates/_helpers.tpl").read_text()
