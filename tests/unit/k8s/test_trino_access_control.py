import json
import re
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
VALUES_FILE = REPO_ROOT / "k8s/charts/data/values.yaml"
POWER_PY = REPO_ROOT / "packages/lakehouse_power/power.py"

KNOWN_SECTIONS = {
    "catalogs",
    "queries",
    "impersonation",
    "principals",
    "system_information",
    "authorization",
    "schemas",
    "tables",
    "system_session_properties",
    "catalog_session_properties",
    "functions",
    "procedures",
}
REQUIRED_SECTIONS = KNOWN_SECTIONS - {"principals"}

ALL_TABLE_PRIVS = {"SELECT", "INSERT", "DELETE", "UPDATE", "OWNERSHIP", "GRANT_SELECT"}
OTHER_USERS = ["admin", "airflow", "alpha"]


def _catalog_props(name):
    values = yaml.safe_load(VALUES_FILE.read_text())
    text = values["trino"]["catalogs"][name]
    props = {}
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            k, v = line.split("=", 1)
            props[k.strip()] = v.strip()
    return props


def _access_control():
    values = yaml.safe_load(VALUES_FILE.read_text())
    return values["trino"]["accessControl"]


def _rules():
    ac = _access_control()
    return json.loads(ac["rules"][ac["configFile"]])


@pytest.fixture(scope="module")
def rules():
    return _rules()


def _m(pattern, value):
    return re.fullmatch(pattern if pattern is not None else ".*", value) is not None


def _user_ok(rule, user):
    assert "group" not in rule and "role" not in rule, rule
    return _m(rule.get("user"), user)


_CATALOG_LEVEL = {"none": 0, "read-only": 1, "all": 2, False: 0, True: 2}


def catalog_access(rules, user, catalog):
    chain = list(rules.get("catalogs", [{"allow": "all"}]))
    if "catalogs" in rules:
        chain.append({"catalog": "system", "allow": "all"})
    for r in chain:
        if _user_ok(r, user) and _m(r.get("catalog"), catalog):
            return {0: "none", 1: "read-only", 2: "all"}[_CATALOG_LEVEL[r.get("allow", "none")]]
    return "none"


def _cat_ge(rules, user, catalog, need):
    return _CATALOG_LEVEL[catalog_access(rules, user, catalog)] >= _CATALOG_LEVEL[need]


def _first(section_rules, pred):
    for r in section_rules:
        if pred(r):
            return r
    return None


def table_privileges(rules, user, catalog, schema, table):
    if not _cat_ge(rules, user, catalog, "read-only"):
        return set()
    if schema == "information_schema":
        privs = ALL_TABLE_PRIVS
    else:
        r = _first(
            rules["tables"],
            lambda r: _user_ok(r, user)
            and _m(r.get("catalog"), catalog)
            and _m(r.get("schema"), schema)
            and _m(r.get("table"), table),
        )
        privs = set(r["privileges"]) if r else set()
    if not _cat_ge(rules, user, catalog, "all"):
        privs = privs & {"SELECT", "GRANT_SELECT"}
    return privs


def table_rule_privileges(rules, user, catalog, schema, table):
    r = _first(
        rules["tables"],
        lambda r: _user_ok(r, user)
        and _m(r.get("catalog"), catalog)
        and _m(r.get("schema"), schema)
        and _m(r.get("table"), table),
    )
    return sorted(r["privileges"]) if r else []


def is_schema_owner(rules, user, catalog, schema):
    if not _cat_ge(rules, user, catalog, "all"):
        return False
    r = _first(rules["schemas"], lambda r: _user_ok(r, user) and _m(r.get("catalog"), catalog) and _m(r.get("schema"), schema))
    return bool(r and r.get("owner", False))


def schema_visible(rules, user, catalog, schema):
    if not _cat_ge(rules, user, catalog, "read-only"):
        return False

    def hit(r):
        return _user_ok(r, user) and _m(r.get("catalog"), catalog) and _m(r.get("schema"), schema)

    return (
        any(hit(r) and r.get("owner", False) for r in rules["schemas"])
        or any(hit(r) and r["privileges"] for r in rules["tables"])
        or any(hit(r) and r["privileges"] for r in rules["functions"])
        or any(hit(r) and r["privileges"] for r in rules["procedures"])
    )


def procedure_privileges(rules, user, catalog, schema, procedure):
    if not _cat_ge(rules, user, catalog, "read-only"):
        return set()
    r = _first(
        rules["procedures"],
        lambda r: _user_ok(r, user)
        and _m(r.get("catalog"), catalog)
        and _m(r.get("schema"), schema)
        and _m(r.get("procedure"), procedure),
    )
    return set(r["privileges"]) if r else set()


def function_privileges(rules, user, catalog, schema, function):
    if catalog == "system" and schema == "builtin":
        return {"EXECUTE"}
    if not _cat_ge(rules, user, catalog, "read-only"):
        return set()
    r = _first(
        rules["functions"],
        lambda r: _user_ok(r, user)
        and _m(r.get("catalog"), catalog)
        and _m(r.get("schema"), schema)
        and _m(r.get("function"), function),
    )
    return set(r["privileges"]) if r else set()


def query_access(rules, user, mode, owner=None):
    if owner is not None and owner == user and mode in ("view", "kill"):
        return True
    if "queries" not in rules:
        return True
    for r in rules["queries"]:
        if not _user_ok(r, user):
            continue
        has_owner_pat = "queryOwner" in r
        if owner is None:
            owner_ok = not has_owner_pat
        else:
            owner_ok = _m(r.get("queryOwner"), owner)
        if owner_ok:
            return mode in r["allow"]
    return False


def system_information(rules, user, mode):
    for r in rules.get("system_information", []):
        if _user_ok(r, user):
            return mode in r["allow"]
    return False


def system_session_property(rules, user, prop):
    if "system_session_properties" not in rules:
        return True
    r = _first(rules["system_session_properties"], lambda r: _user_ok(r, user) and _m(r.get("property"), prop))
    return bool(r and r["allow"])


def catalog_session_property(rules, user, catalog, prop):
    if not _cat_ge(rules, user, catalog, "read-only"):
        return False
    r = _first(
        rules["catalog_session_properties"],
        lambda r: _user_ok(r, user) and _m(r.get("catalog"), catalog) and _m(r.get("property"), prop),
    )
    return bool(r and r["allow"])


def impersonation(rules, original, new):
    r = _first(rules["impersonation"], lambda r: _m(r.get("original_user"), original) and _m(r["new_user"], new))
    return bool(r and r.get("allow", True))


def authorization(rules, original, new):
    r = _first(rules["authorization"], lambda r: _m(r.get("original_user"), original) and "new_user" in r and _m(r["new_user"], new))
    return bool(r and r.get("allow", True))


def test_access_control_values_shape():
    ac = _access_control()
    assert ac["type"] == "configmap"
    assert ac["refreshPeriod"] == "60s"
    assert ac["configFile"] == "rules.json"
    assert set(ac["rules"]) == {"rules.json"}


def test_rules_use_only_known_sections_and_declare_all(rules):
    assert set(rules) <= KNOWN_SECTIONS, set(rules) - KNOWN_SECTIONS
    assert REQUIRED_SECTIONS <= set(rules), REQUIRED_SECTIONS - set(rules)


def test_query_rules_load_in_trino(rules):
    for r in rules["queries"]:
        assert not ("queryOwner" in r and "execute" in r["allow"]), r


def test_authorization_and_impersonation_rules_load_in_trino(rules):
    for r in rules["authorization"]:
        assert "new_user" in r or "new_role" in r, r
    for r in rules["impersonation"]:
        assert "new_user" in r, r


def test_lakehouse_ro_catalog_is_read_only_copy_of_lakehouse():
    ro = _catalog_props("lakehouse_ro")
    rw = _catalog_props("lakehouse")
    assert ro.get("iceberg.security") == "read_only"
    assert "iceberg.register-table-procedure.enabled" not in ro
    assert "iceberg.security" not in rw
    rw_common = {k: v for k, v in rw.items() if k != "iceberg.register-table-procedure.enabled"}
    ro_common = {k: v for k, v in ro.items() if k != "iceberg.security"}
    assert ro_common == rw_common


def test_superset_catalog_read_only(rules):
    assert catalog_access(rules, "superset", "lakehouse_ro") == "read-only"
    assert catalog_access(rules, "superset", "lakehouse") == "none"
    assert catalog_access(rules, "superset", "hive") == "none"
    assert catalog_access(rules, "superset", "system") == "read-only"


@pytest.mark.parametrize("schema", ["curated", "standardize", "information_schema", "raw"])
def test_superset_nothing_on_writable_lakehouse(rules, schema):
    assert table_privileges(rules, "superset", "lakehouse", schema, "x") == set()
    assert not schema_visible(rules, "superset", "lakehouse", schema)


@pytest.mark.parametrize("schema", ["curated", "standardize", "information_schema"])
def test_superset_select_only_curated_standardize(rules, schema):
    assert table_rule_privileges(rules, "superset", "lakehouse_ro", schema, "x") == ["SELECT"]
    effective = table_privileges(rules, "superset", "lakehouse_ro", schema, "x")
    assert "SELECT" in effective
    assert not effective & {"INSERT", "DELETE", "UPDATE", "OWNERSHIP"}


@pytest.mark.parametrize("schema", ["raw", "default", "fx_a", "fx2_a", "foo_test", "curated_old", "xcurated"])
def test_superset_no_table_access_elsewhere(rules, schema):
    assert table_rule_privileges(rules, "superset", "lakehouse_ro", schema, "x") == []
    assert table_privileges(rules, "superset", "lakehouse_ro", schema, "x") == set()


@pytest.mark.parametrize(
    "catalog,schema",
    [("hive", "curated"), ("hive", "raw"), ("system", "runtime"), ("system", "jdbc"), ("system", "metadata")],
)
def test_superset_no_table_access_other_catalogs(rules, catalog, schema):
    assert table_privileges(rules, "superset", catalog, schema, "x") == set()


def test_superset_schema_visibility(rules):
    for s in ["curated", "standardize"]:
        assert schema_visible(rules, "superset", "lakehouse_ro", s), s
    for s in ["raw", "default", "fx_a", "foo_test"]:
        assert not schema_visible(rules, "superset", "lakehouse_ro", s), s
    assert not schema_visible(rules, "superset", "hive", "curated")
    assert schema_visible(rules, "superset", "system", "runtime")
    for s in ["jdbc", "metadata"]:
        assert not schema_visible(rules, "superset", "system", s), s


def test_superset_owns_no_schema(rules):
    for c in ["lakehouse", "lakehouse_ro"]:
        for s in ["curated", "standardize", "raw", "default", "newschema"]:
            assert not is_schema_owner(rules, "superset", c, s), (c, s)


def test_superset_no_procedures(rules):
    for c in ["lakehouse", "lakehouse_ro"]:
        assert procedure_privileges(rules, "superset", c, "system", "register_table") == set(), c
        assert procedure_privileges(rules, "superset", c, "system", "unregister_table") == set(), c
    assert procedure_privileges(rules, "superset", "hive", "system", "drop_stats") == set()
    assert procedure_privileges(rules, "superset", "system", "runtime", "kill_query_x") == set()
    assert procedure_privileges(rules, "superset", "system", "metadata", "kill_query") == set()


def test_superset_can_call_kill_query(rules):
    assert procedure_privileges(rules, "superset", "system", "runtime", "kill_query") == {"EXECUTE"}


def test_superset_no_catalog_functions(rules):
    for c in ["lakehouse", "lakehouse_ro", "system"]:
        assert function_privileges(rules, "superset", c, "system", "table_changes") == set(), c
    assert function_privileges(rules, "superset", "system", "builtin", "sum") == {"EXECUTE"}


def test_superset_no_session_properties(rules):
    assert not system_session_property(rules, "superset", "query_max_memory")
    for c in ["lakehouse", "lakehouse_ro", "system"]:
        assert not catalog_session_property(rules, "superset", c, "compression_codec"), c


def test_superset_no_system_information_impersonation_authorization(rules):
    assert not system_information(rules, "superset", "read")
    assert not system_information(rules, "superset", "write")
    assert not impersonation(rules, "superset", "admin")
    assert not authorization(rules, "superset", "admin")


def test_superset_can_view_own_queries(rules):
    assert query_access(rules, "superset", "execute")
    assert query_access(rules, "superset", "view", owner="superset")
    assert query_access(rules, "superset", "kill", owner="superset")
    assert not query_access(rules, "superset", "view", owner="alpha")
    assert not query_access(rules, "superset", "kill", owner="alpha")


@pytest.mark.parametrize("user", OTHER_USERS)
def test_every_section_has_catch_all_for_other_users(rules, user):
    for c in ["lakehouse", "lakehouse_ro", "hive", "system"]:
        assert catalog_access(rules, user, c) == "all", c
    for c, s in [("lakehouse", "raw"), ("lakehouse", "curated"), ("hive", "default"), ("lakehouse", "newschema")]:
        assert is_schema_owner(rules, user, c, s), (c, s)
        assert schema_visible(rules, user, c, s), (c, s)
        assert table_privileges(rules, user, c, s, "t") == ALL_TABLE_PRIVS, (c, s)
    assert procedure_privileges(rules, user, "hive", "system", "sync_partition_metadata") >= {"EXECUTE"}
    assert function_privileges(rules, user, "lakehouse", "system", "table_changes") == {
        "EXECUTE",
        "GRANT_EXECUTE",
        "OWNERSHIP",
    }
    for mode in ["view", "kill"]:
        assert query_access(rules, user, mode, owner="superset"), mode
        assert query_access(rules, user, mode, owner="someone"), mode
    assert query_access(rules, user, "execute")
    assert system_information(rules, user, "read")
    assert system_information(rules, user, "write")
    assert system_session_property(rules, user, "query_max_memory")
    assert catalog_session_property(rules, user, "lakehouse", "compression_codec")
    assert impersonation(rules, user, "someone")
    assert authorization(rules, user, "someone")


@pytest.mark.parametrize("user", OTHER_USERS)
def test_other_user_can_call_procedures(rules, user):
    assert "EXECUTE" in procedure_privileges(rules, user, "lakehouse", "system", "register_table")


def test_power_reaper_trino_user_keeps_working(rules):
    defaults = set(re.findall(r'os\.environ\.get\("TRINO_USER",\s*"([^"]+)"\)', POWER_PY.read_text()))
    assert defaults, "không tìm thấy mặc định TRINO_USER trong power.py"
    for user in defaults:
        assert user != "superset"
        assert query_access(rules, user, "execute")
        for owner in ["superset", "admin", user]:
            assert query_access(rules, user, "view", owner=owner), owner
        assert system_information(rules, user, "read")
