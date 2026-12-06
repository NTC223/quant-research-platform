import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]

for candidate in (Path("/opt/airflow/dags"), _REPO_ROOT / "infra" / "airflow" / "dags"):
    if candidate.is_dir():
        path = str(candidate)
        if path not in sys.path:
            sys.path.insert(0, path)
        break
