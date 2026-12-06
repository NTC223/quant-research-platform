from __future__ import annotations

import ast
from pathlib import Path
import pytest


FORBIDDEN_MODULES = {
    "alpha_engine",
    "alpha_dsl",
    "tests",
    "operator_accuracy.engine_runner",
}


def test_sources_do_not_import_engine_or_dsl():
    repo_root = Path(__file__).resolve().parents[3]
    sources_dir = repo_root / "packages" / "operator_accuracy" / "sources"
    assert sources_dir.exists(), f"Không tìm thấy thư mục sources: {sources_dir}"

    violations: list[str] = []

    for py_file in sources_dir.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    for forbidden in FORBIDDEN_MODULES:
                        if alias.name == forbidden or alias.name.startswith(f"{forbidden}."):
                            violations.append(f"{py_file.name}:{node.lineno} import {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    for forbidden in FORBIDDEN_MODULES:
                        if node.module == forbidden or node.module.startswith(f"{forbidden}."):
                            violations.append(f"{py_file.name}:{node.lineno} from {node.module} import ...")

    assert violations == [], f"Phát hiện vi phạm tính độc lập trong sources:\n" + "\n".join(violations)
