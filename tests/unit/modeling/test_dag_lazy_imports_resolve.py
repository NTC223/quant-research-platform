from __future__ import annotations

import ast
import importlib
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
DAG_DIR = REPO_ROOT / "infra" / "airflow" / "dags"
REPO_PREFIXES = ("packages.", "pipelines.", "common.", "alpha_dsl.", "alpha_engine.")


def _repo_imports() -> list[tuple[str, int, str, str]]:
    out = []
    for path in sorted(DAG_DIR.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                if node.module.startswith(REPO_PREFIXES):
                    for alias in node.names:
                        out.append((path.name, node.lineno, node.module, alias.name))
    return out


IMPORTS = _repo_imports()


def test_found_some_imports() -> None:
    assert any(m == "packages.common.catalog_curated_guard" for _, _, m, _ in IMPORTS)


@pytest.mark.parametrize(("dag", "line", "module", "name"), IMPORTS, ids=lambda v: str(v))
def test_dag_import_resolves(dag: str, line: int, module: str, name: str) -> None:
    try:
        mod = importlib.import_module(module)
    except ModuleNotFoundError as exc:
        if exc.name and not exc.name.startswith(tuple(p.rstrip(".") for p in REPO_PREFIXES)):
            pytest.skip(f"thiếu thư viện ngoài {exc.name}")
        raise
    assert hasattr(mod, name), f"{dag}:{line} import `{name}` từ {module} nhưng tên này không tồn tại"
