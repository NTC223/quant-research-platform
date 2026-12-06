import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DBT_DIR = ROOT / "analytics" / "dbt"
MODELS_DIR = DBT_DIR / "models"
MACROS_DIR = DBT_DIR / "macros"
PROJECT_FILE = DBT_DIR / "dbt_project.yml"
DAGS_DIR = ROOT / "infra" / "airflow" / "dags"
PIPELINES_DIR = ROOT / "pipelines"

CONFIG_BLOCK_RE = re.compile(r"\{\{\s*config\s*\((.*?)\)\s*\}\}", re.DOTALL)
MATERIALIZED_INCREMENTAL_RE = re.compile(r"materialized\s*=\s*['\"]incremental['\"]")
FULL_REFRESH_FALSE_RE = re.compile(r"\bfull_refresh\s*=\s*(false|False)\b")
COMMENT_RE = re.compile(r"\{#.*?#\}|--[^\n]*", re.DOTALL)
FULL_REFRESH_TRUE_PATTERNS = [
    re.compile(r"\bfull_refresh\s*=\s*(true|True)\b"),
    re.compile(r"(?:\+\s*)?\bfull_refresh\s*:\s*(true|True)\b"),
]


def test_all_incremental_models_have_full_refresh_false_in_config() -> None:
    incremental_models = []
    missing_full_refresh = []

    for sql_file in sorted(MODELS_DIR.rglob("*.sql")):
        content = sql_file.read_text(encoding="utf-8")
        for match in CONFIG_BLOCK_RE.finditer(content):
            config_body = COMMENT_RE.sub("", match.group(1))
            if MATERIALIZED_INCREMENTAL_RE.search(config_body):
                incremental_models.append(sql_file)
                if not FULL_REFRESH_FALSE_RE.search(config_body):
                    missing_full_refresh.append(sql_file.relative_to(ROOT).as_posix())

    assert len(incremental_models) == 25, (
        f"Kỳ vọng tìm thấy 25 model incremental, nhưng tìm thấy {len(incremental_models)}"
    )
    assert not missing_full_refresh, (
        f"Các model sau có materialized='incremental' nhưng thiếu full_refresh=false trong config(...):\n"
        + "\n".join(missing_full_refresh)
    )


def test_no_file_under_dbt_has_full_refresh_true() -> None:
    target_files = []
    if PROJECT_FILE.is_file():
        target_files.append(PROJECT_FILE)
    target_files.extend(sorted(MODELS_DIR.rglob("*")))
    target_files.extend(sorted(MACROS_DIR.rglob("*")))

    offenders = []
    for path in target_files:
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for pattern in FULL_REFRESH_TRUE_PATTERNS:
            if pattern.search(text):
                offenders.append(f"{path.relative_to(ROOT).as_posix()} khớp {pattern.pattern}")

    assert not offenders, (
        "Phát hiện file trong analytics/dbt kích hoạt full_refresh=true:\n" + "\n".join(offenders)
    )


def test_dags_and_pipelines_have_no_full_refresh_flag() -> None:
    offenders = []
    target_py_files = sorted(DAGS_DIR.rglob("*.py")) + sorted(PIPELINES_DIR.rglob("*.py"))

    for py_file in target_py_files:
        if not py_file.is_file():
            continue
        text = py_file.read_text(encoding="utf-8")
        if "--full-refresh" in text:
            offenders.append(py_file.relative_to(ROOT).as_posix())

    assert not offenders, (
        "Phát hiện file DAG hoặc pipeline chứa '--full-refresh':\n" + "\n".join(offenders)
    )
