import json
import pathlib

import yaml

REALM = pathlib.Path("infra/keycloak/realm-data-platform.json")
COMPOSE = pathlib.Path("infra/docker-compose.yml")

EXPECTED = {
    "bruteForceProtected": True,
    "permanentLockout": False,
    "failureFactor": 5,
    "maxFailureWaitSeconds": 900,
    "minimumQuickLoginWaitSeconds": 60,
    "waitIncrementSeconds": 60,
    "passwordPolicy": "length(8)",
}


def test_realm_json_enables_brute_force_protection_and_password_policy():
    realm = json.loads(REALM.read_text())
    for key, value in EXPECTED.items():
        assert realm.get(key) == value, f"{key}: {realm.get(key)!r} != {value!r}"


def test_security_init_service_applies_same_settings_to_existing_realm():
    compose = yaml.safe_load(COMPOSE.read_text())
    svc = compose["services"]["keycloak-security-init"]
    script = " ".join(svc["entrypoint"])
    assert "kcadm.sh update realms/" in script
    for key, value in EXPECTED.items():
        rendered = str(value).lower() if isinstance(value, bool) else str(value)
        assert f"{key}={rendered}" in script, f"thiếu -s {key}={rendered} trong keycloak-security-init"
    assert svc["profiles"] == ["web", "all"]
    assert svc["depends_on"]["keycloak"]["condition"] == "service_healthy"
