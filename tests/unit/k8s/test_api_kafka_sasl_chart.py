import re
from pathlib import Path
import shutil
import subprocess
import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]


def _helm_template(
    release: str,
    chart_dir: str,
    ns: str,
    values_file: str = None,
    extra: list[str] = None,
) -> list[dict]:
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    cmd = ["helm", "template", release, str(REPO_ROOT / chart_dir), "-n", ns]
    if values_file:
        cmd.extend(["-f", str(REPO_ROOT / values_file)])
    if extra:
        cmd.extend(extra)
    res = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, check=True)
    return [d for d in yaml.safe_load_all(res.stdout) if d is not None]


def test_api_secret_renders_sasl_keys():
    docs = _helm_template(
        "alpha-platform",
        "k8s/charts/platform",
        "platform",
        extra=["--set", "externalSecrets.enabled=false"],
    )
    api_secrets = [
        d for d in docs
        if d.get("kind") == "Secret" and d.get("metadata", {}).get("name") == "api-secret"
    ]
    assert len(api_secrets) == 1, "Expected exactly 1 api-secret"
    string_data = api_secrets[0].get("stringData", {})
    assert string_data.get("API_KAFKA_SECURITY_PROTOCOL") == "SASL_PLAINTEXT"
    assert string_data.get("API_KAFKA_SASL_MECHANISM") == "SCRAM-SHA-512"
    assert string_data.get("API_KAFKA_SASL_USERNAME") == "alpha-api-user"
    assert "API_KAFKA_SASL_PASSWORD" not in string_data, "Password should not be rendered offline (lookup returns empty)"


def test_api_sasl_password_not_in_values():
    values_path = REPO_ROOT / "k8s/charts/platform/values.yaml"
    with open(values_path, "r", encoding="utf-8") as f:
        values = yaml.safe_load(f)
    api_sasl = values.get("api", {}).get("kafkaSasl", {})
    assert "password" not in api_sasl, "api.kafkaSasl must not store plaintext password directly"
    assert "passwordSecret" in api_sasl
    assert api_sasl["passwordSecret"].get("name") == "alpha-api-user"
    assert api_sasl["passwordSecret"].get("key") == "password"
