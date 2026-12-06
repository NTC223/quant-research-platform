import re
import shutil
import subprocess
import sys
import types
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[3]
CHART = REPO_ROOT / "k8s/charts/superset"
BOOTSTRAP = CHART / "bootstrap"
IMAGE = "192.168.145.90:5000/alpha-lakehouse/superset:6.1.0-1"
GRAFANA_VALUES = REPO_ROOT / "k8s/charts/kube-prometheus-stack/values-override.yaml"
ES_FILE = REPO_ROOT / "k8s/infra/external-secrets/superset.yaml"
WEB_LABELS = {
    "app.kubernetes.io/name": "superset",
    "app.kubernetes.io/instance": "alpha-superset",
    "app.kubernetes.io/component": "web",
}
EXPECTED_ROLES_MAPPING = {
    "superset-viewer": ["Gamma", "bi_reader"],
    "superset-editor": ["Alpha", "sql_lab", "bi_reader"],
    "superset-admin": ["Admin"],
}
DUMMY_SECRETS = {
    "SUPERSET_SECRET_KEY": "dummy-secret-key",
    "DB_PASS": "dummy-db-pass",
    "OAUTH_CLIENT_SECRET": "dummy-oauth-secret",
}


@pytest.fixture(scope="module")
def docs():
    if shutil.which("helm") is None:
        pytest.skip("helm binary not found on host")
    res = subprocess.run(
        ["helm", "template", "alpha-superset", str(CHART), "-n", "superset"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    )
    return [d for d in yaml.safe_load_all(res.stdout) if d]


def _kind(docs, kind):
    return [d for d in docs if d["kind"] == kind]


def _one(docs, kind, name):
    (d,) = [d for d in docs if d["kind"] == kind and d["metadata"]["name"] == name]
    return d


def _pod_specs(docs):
    out = []
    for d in docs:
        if d["kind"] in ("Deployment", "StatefulSet", "Job", "DaemonSet"):
            out.append((d, d["spec"]["template"]["spec"]))
    return out


def _all_containers(spec):
    return spec.get("initContainers", []) + spec["containers"]


def _init_job(docs):
    (job,) = _kind(docs, "Job")
    return job


def _web(docs):
    return _one(docs, "Deployment", "superset")


@pytest.fixture(scope="module")
def config_text(docs):
    sec = _one(docs, "Secret", "superset-config")
    return sec["stringData"]["superset_config.py"]


def _stub_modules():
    class RedisCache:
        def __init__(self, **kw):
            self.kw = kw

    fc = types.ModuleType("flask_caching")
    fcb = types.ModuleType("flask_caching.backends")
    fcr = types.ModuleType("flask_caching.backends.rediscache")
    fcr.RedisCache = RedisCache
    cel = types.ModuleType("celery")
    cels = types.ModuleType("celery.schedules")
    cels.crontab = lambda **kw: ("crontab", kw)
    fab = types.ModuleType("flask_appbuilder")
    fabs = types.ModuleType("flask_appbuilder.security")
    fabm = types.ModuleType("flask_appbuilder.security.manager")
    fabm.AUTH_OAUTH = "AUTH_OAUTH_STUB"
    return {
        "flask_caching": fc, "flask_caching.backends": fcb, "flask_caching.backends.rediscache": fcr,
        "celery": cel, "celery.schedules": cels,
        "flask_appbuilder": fab, "flask_appbuilder.security": fabs, "flask_appbuilder.security.manager": fabm,
    }


@pytest.fixture(scope="module")
def config_ns(config_text):
    es = [d for d in yaml.safe_load_all(ES_FILE.read_text()) if d and d["metadata"]["name"] == "superset-env"][0]
    env = dict(es["spec"]["target"]["template"]["data"])
    env.update(DUMMY_SECRETS)
    mp = pytest.MonkeyPatch()
    for k, v in env.items():
        mp.setenv(k, v)
    for name, mod in _stub_modules().items():
        mp.setitem(sys.modules, name, mod)
    ns: dict = {}
    try:
        exec(compile(config_text, "superset_config.py", "exec"), ns)
    finally:
        mp.undo()
    return ns


def test_image_pinned(docs):
    specs = _pod_specs(docs)
    assert specs
    for d, spec in specs:
        for c in _all_containers(spec):
            assert c["image"] == IMAGE, (d["metadata"]["name"], c["name"], c["image"])
        assert {"name": "regcred"} in spec.get("imagePullSecrets", []), d["metadata"]["name"]


def test_no_bundled_backends(docs):
    names = [d["metadata"]["name"] for d in docs if d["kind"] == "StatefulSet"]
    assert names == [], names
    for d in _kind(docs, "Deployment"):
        n = d["metadata"]["name"]
        assert not re.search(r"postgres|redis|beat|flower|ws|websocket|mcp", n), n
    workers = [d for d in _kind(docs, "Deployment") if d["metadata"]["name"].endswith("-worker")]
    for w in workers:
        assert w["spec"]["replicas"] == 0
    assert {d["metadata"]["name"] for d in _kind(docs, "Deployment")} <= {"superset", "superset-worker"}


def test_web_resources_and_replicas(docs):
    web = _web(docs)
    assert web["spec"]["replicas"] == 1
    spec = web["spec"]["template"]["spec"]
    (c,) = spec["containers"]
    assert c["resources"]["requests"] == {"cpu": "250m", "memory": "1Gi"}
    assert c["resources"]["limits"]["memory"] == "2Gi"
    for _, s in _pod_specs(docs):
        for t in s.get("tolerations", []):
            assert "offload" not in str(t) and "remote" not in str(t)
        assert "offload" not in str(s.get("affinity", {}))


def test_web_pod_labels_for_netpol(docs):
    web = _web(docs)
    labels = web["spec"]["template"]["metadata"]["labels"]
    assert WEB_LABELS.items() <= labels.items()
    assert web["spec"]["selector"]["matchLabels"] == WEB_LABELS
    svc = _one(docs, "Service", "superset")
    assert svc["spec"]["selector"] == WEB_LABELS
    assert [(p["port"], p["name"]) for p in svc["spec"]["ports"]] == [(8088, "http")]


def test_secrets_from_superset_env(docs):
    assert not [d for d in _kind(docs, "Secret") if d["metadata"]["name"] == "superset-env"]
    for d, spec in _pod_specs(docs):
        for c in spec["containers"]:
            refs = [e["secretRef"]["name"] for e in c.get("envFrom", []) if "secretRef" in e]
            assert refs == ["superset-env"], (d["metadata"]["name"], refs)
    values = (CHART / "values.yaml").read_text()
    assert not re.search(r"(?i)(password|secret_key|client_secret)\s*[:=]\s*['\"]?[A-Za-z0-9+/=_-]{8,}", values)
    assert not re.search(r"[A-Fa-f0-9]{32,}|[A-Za-z0-9+/]{40,}={0,2}", values)
    v = yaml.safe_load(values)["superset"]
    assert v["secretEnv"]["create"] is False
    assert v["envFromSecret"] == "superset-env"
    assert "database" not in v
    assert "host" not in v.get("cache", {}) and "port" not in v.get("cache", {})


def test_init_job_runs_bootstrap(docs):
    job = _init_job(docs)
    hooks = job["metadata"]["annotations"]["helm.sh/hook"]
    assert set(hooks.split(",")) == {"post-install", "post-upgrade"}
    spec = job["spec"]["template"]["spec"]
    (c,) = spec["containers"]
    cmd = " ".join(c["command"])
    assert "superset db upgrade" in cmd
    assert "superset init" in cmd
    assert "/app/.venv/bin/python /app/bootstrap/bootstrap.py" in cmd
    assert cmd.index("db upgrade") < cmd.index("superset init") < cmd.index("bootstrap.py")
    assert "create-admin" not in cmd and "load_examples" not in cmd
    assert "BOOTSTRAP_SKIP_TRINO" not in str(job)
    assert spec["activeDeadlineSeconds"] >= 900

    cm_name = "alpha-superset-bootstrap"
    (vol,) = [v for v in spec["volumes"] if v.get("configMap", {}).get("name") == cm_name]
    (mount,) = [m for m in c["volumeMounts"] if m["name"] == vol["name"]]
    assert mount["mountPath"] == "/app/bootstrap"
    paths = {i["path"] for i in vol["configMap"]["items"]}
    sqls = {p for p in paths if p.endswith(".sql")}
    assert len(sqls) == 27
    assert all(p.startswith("datasets/") for p in sqls)
    expected_sql = {f"datasets/{p.name}" for p in (BOOTSTRAP / "datasets").glob("*.sql")}
    assert sqls == expected_sql
    assert {"datasets.yaml", "bootstrap.py", "dataset_spec.py", "acceptance.py", "dashboards.yaml", "dashboard_spec.py"} <= paths

    cm = _one(docs, "ConfigMap", cm_name)
    keys = set(cm["data"])
    assert {i["key"] for i in vol["configMap"]["items"]} == keys
    assert len([k for k in keys if k.endswith(".sql")]) == 27
    assert {"datasets.yaml", "bootstrap.py", "dataset_spec.py", "acceptance.py", "dashboards.yaml", "dashboard_spec.py"} <= keys
    assert cm["data"]["bootstrap.py"] == (BOOTSTRAP / "bootstrap.py").read_text()
    assert not [k for k in keys if "pycache" in k or k.endswith(".pyc")]

    wspec = _web(docs)["spec"]["template"]["spec"]
    assert any(v.get("configMap", {}).get("name") == cm_name for v in wspec["volumes"])


def test_config_overrides(config_text, config_ns):
    assert "AUTH_TYPE = AUTH_OAUTH" in config_text
    assert config_ns["AUTH_TYPE"] == "AUTH_OAUTH_STUB"
    grafana = yaml.safe_load(GRAFANA_VALUES.read_text())["grafana"]["grafana.ini"]["auth.generic_oauth"]
    (prov,) = config_ns["OAUTH_PROVIDERS"]
    assert prov["name"] == "keycloak"
    ra = prov["remote_app"]
    assert ra["client_id"] == "superset"
    assert ra["client_secret"] == DUMMY_SECRETS["OAUTH_CLIENT_SECRET"]
    assert ra["authorize_url"] == grafana["auth_url"]
    assert ra["access_token_url"] == grafana["token_url"]
    assert ra["api_base_url"].rstrip("/") + "/openid-connect/userinfo" == grafana["api_url"]
    assert ra["server_metadata_url"] == "https://login.sunstack.org/realms/internal/.well-known/openid-configuration"
    assert ra["client_kwargs"]["code_challenge_method"] == "S256"
    assert "openid" in ra["client_kwargs"]["scope"].split()
    assert config_ns["AUTH_ROLES_MAPPING"] == EXPECTED_ROLES_MAPPING
    assert config_ns["AUTH_ROLES_SYNC_AT_LOGIN"] is True
    assert config_ns["AUTH_USER_REGISTRATION"] is True
    assert config_ns["ENABLE_PROXY_FIX"] is True
    assert "SECRET_KEY" not in config_ns
    es_keys = [x["secretKey"] for d in yaml.safe_load_all(ES_FILE.read_text()) if d
               and d["metadata"]["name"] == "superset-env" for x in d["spec"]["data"]]
    assert "SUPERSET_SECRET_KEY" in es_keys
    assert config_ns["SQLALCHEMY_DATABASE_URI"] == (
        "postgresql+psycopg2://superset:dummy-db-pass@postgres-service.platform.svc.cluster.local:5432/superset"
    )
    redis4 = "redis://redis.platform.svc.cluster.local:6379/4"
    assert config_ns["CACHE_REDIS_URL"] == redis4
    assert config_ns["CACHE_CONFIG"]["CACHE_REDIS_URL"] == redis4
    assert config_ns["RATELIMIT_STORAGE_URI"] == redis4
    rb = config_ns["RESULTS_BACKEND"].kw
    assert (rb["host"], rb["port"], rb["db"]) == ("redis.platform.svc.cluster.local", 6379, 4)
    gaq = config_ns["GLOBAL_ASYNC_QUERIES_CACHE_BACKEND"]
    assert (gaq["CACHE_REDIS_HOST"], gaq["CACHE_REDIS_PORT"], gaq["CACHE_REDIS_DB"]) == (
        "redis.platform.svc.cluster.local", 6379, 4)
    gaqr = config_ns["GLOBAL_ASYNC_QUERIES_RESULTS_BACKEND"]
    assert (gaqr["host"], gaqr["port"], gaqr["db"]) == ("redis.platform.svc.cluster.local", 6379, 4)


def test_registration_role_public_and_public_empty(config_text, config_ns):
    assert config_ns["AUTH_USER_REGISTRATION_ROLE"] == "Public"
    assert config_ns.get("PUBLIC_ROLE_LIKE") is None
    assert 'AUTH_USER_REGISTRATION_ROLE = "Public"' in config_text
    assert "AUTH_USER_REGISTRATION_ROLE_JMESPATH" not in config_ns


def test_host_alias_login(docs):
    grafana = yaml.safe_load(GRAFANA_VALUES.read_text())["grafana"]["hostAliases"]
    assert grafana and any("login.sunstack.org" in h["hostnames"] for h in grafana)
    web = _web(docs)["spec"]["template"]["spec"]
    assert web["hostAliases"] == grafana
    assert _init_job(docs)["spec"]["template"]["spec"]["hostAliases"] == grafana


def test_runs_as_image_user(docs):
    for d, spec in _pod_specs(docs):
        assert spec["securityContext"]["runAsUser"] == 1000, d["metadata"]["name"]


def test_helmignore_excludes_pycache():
    lines = (CHART / ".helmignore").read_text().splitlines()
    assert "__pycache__/" in lines and "*.pyc" in lines
