import re

import pytest

from iam.catalog import BUILTIN_POLICIES
from iam.policy import Decision, PolicyError, action_matches, evaluate, validate_document

ADMIN = ("AdministratorAccess", {"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*"}]})
DE = ("DataEngineerAccess", {"Version": "2026-10-09", "Statement": [{"Sid": "Tools", "Effect": "Allow",
      "Action": ["airflow:Access", "spark:Access"], "Resource": "*"}]})
DENY_VAULT = ("NoVault", {"Version": "2026-10-09", "Statement": [{"Effect": "Deny", "Action": "vault:*", "Resource": "*"}]})

def test_default_deny():            assert evaluate([], "airflow:Access") == Decision(False, None, None, None)
def test_allow_with_reason():       assert evaluate([DE], "airflow:Access") == Decision(True, "DataEngineerAccess", "Tools", "Allow")
def test_deny_wins_over_allow():    assert evaluate([ADMIN, DENY_VAULT], "vault:Access") == Decision(False, "NoVault", "#0", "Deny")
@pytest.mark.parametrize("pattern,action,ok", [
    ("*", "iam:View", True), ("airflow:*", "airflow:Access", True), ("Airflow:ACCESS", "airflow:Access", True),
    ("iam:Manage*", "iam:ManagePolicies", True), ("*:Access", "vault:Access", True), ("*:Access", "keycloak:Admin", False),
    ("airflow:Acc", "airflow:Access", False), ("air.low:Access", "airflow:Access", False)])
def test_action_matches(pattern, action, ok): assert action_matches(pattern, action) is ok
@pytest.mark.parametrize("doc,msg", [
    ({"Version": "2012-10-17", "Statement": []}, "Version"), ({"Version": "2026-10-09", "Statement": []}, "Statement"),
    ({"Version": "2026-10-09", "Statement": [{"Effect": "allow", "Action": "*", "Resource": "*"}]}, "Effect"),
    ({"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": "airlfow:Access", "Resource": "*"}]}, "airlfow:Access"),
    ({"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": "*", "Resource": "arn:x"}]}, "Resource"),
    ({"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": "*", "Resource": "*", "Condition": {}}]}, "Condition"),
    ({"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": [], "Resource": "*"}]}, "Action")])
def test_validate_rejects(doc, msg):
    with pytest.raises(PolicyError, match=re.escape(msg)): validate_document(doc)
def test_builtins_are_valid():
    for doc, _ in BUILTIN_POLICIES.values(): validate_document(doc)
    assert BUILTIN_POLICIES["AdministratorAccess"][1] is True and BUILTIN_POLICIES["DataEngineerAccess"][1] is False


def test_many_stars_evaluate_fast():
    import time

    pattern = "*" * 100 + ":Access"
    doc = {"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": pattern, "Resource": "*"}]}
    validate_document(doc)
    start = time.perf_counter()
    for _ in range(50):
        assert evaluate([("Stars", doc)], "iam:ManagePolicies").allowed is False
    assert time.perf_counter() - start < 1.0


@pytest.mark.parametrize("action", ["airflow:Access", "iam:ManagePolicies", "portal:Access", "keycloak:Admin"])
def test_double_star_behaves_like_single(action):
    for single, double in (("a*s", "a**s"), ("*:Access", "***:Access"), ("iam:*", "iam:**")):
        assert action_matches(double, action) is action_matches(single, action)


def test_pattern_length_capped():
    doc = {"Version": "2026-10-09", "Statement": [{"Effect": "Allow", "Action": "*" + "x" * 128, "Resource": "*"}]}
    with pytest.raises(PolicyError, match="128"):
        validate_document(doc)


def test_rancher_is_admin_only_by_default():
    from iam.catalog import ACTIONS, TILES
    assert "rancher:Access" in ACTIONS
    (tile,) = [t for t in TILES if t.service == "rancher"]
    assert tile.url == "https://rancher.sunstack.org" and tile.action == "rancher:Access"
    de_actions = BUILTIN_POLICIES["DataEngineerAccess"][0]["Statement"][0]["Action"]
    assert "rancher:Access" not in de_actions


def test_gitlab_tile_is_in_data_engineer_access():
    from iam.catalog import ACTIONS, TILES
    assert "gitlab:Access" in ACTIONS
    (tile,) = [t for t in TILES if t.service == "gitlab"]
    assert tile.url == "https://gitlab.sunstack.org" and tile.action == "gitlab:Access"
    de_actions = BUILTIN_POLICIES["DataEngineerAccess"][0]["Statement"][0]["Action"]
    assert "gitlab:Access" in de_actions


def test_teleport_is_admin_only_by_default():
    from iam.catalog import ACTIONS, TILES
    assert "teleport:Access" in ACTIONS
    (tile,) = [t for t in TILES if t.service == "teleport"]
    assert tile.url == "https://teleport.sunstack.org" and tile.action == "teleport:Access"
    de_actions = BUILTIN_POLICIES["DataEngineerAccess"][0]["Statement"][0]["Action"]
    assert "teleport:Access" not in de_actions


def test_superset_tile_and_data_analyst_access():
    from iam.catalog import ACTIONS, TILES
    assert ACTIONS[-1] == "superset:Access"
    services = [t.service for t in TILES]
    assert services.index("superset") == services.index("grafana") + 1
    (tile,) = [t for t in TILES if t.service == "superset"]
    assert tile.url == "https://superset.sunstack.org" and tile.action == "superset:Access"
    doc, locked = BUILTIN_POLICIES["DataAnalystAccess"]
    validate_document(doc)
    assert locked is False
    assert doc["Statement"][0]["Action"] == ["portal:Access", "superset:Access"]
    assert "superset:Access" not in BUILTIN_POLICIES["DataEngineerAccess"][0]["Statement"][0]["Action"]
