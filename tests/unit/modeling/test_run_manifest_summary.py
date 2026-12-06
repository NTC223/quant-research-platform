from dataclasses import dataclass

from pipelines.modeling.run_manifest_summary import summarize_task_instances


@dataclass
class FakeTaskInstance:
    task_id: str
    state: str | None


def test_excludes_the_manifest_writer_s_own_task_instance():
    instances = [
        FakeTaskInstance("dbt_build_standardize", "success"),
        FakeTaskInstance("write_run_manifest", None),
    ]

    outputs, failures = summarize_task_instances(instances, current_task_id="write_run_manifest")

    assert [output["task_id"] for output in outputs] == ["dbt_build_standardize"]
    assert failures == []


def test_classifies_mixed_states_success_failed_upstream_failed_skipped():
    instances = [
        FakeTaskInstance("dbt_build_standardize", "success"),
        FakeTaskInstance("dbt_build_curated", "failed"),
        FakeTaskInstance("dbt_test", "upstream_failed"),
        FakeTaskInstance("stamp_build_id", "upstream_failed"),
        FakeTaskInstance("catalog_curated_guard", "skipped"),
        FakeTaskInstance("write_run_manifest", "running"),
    ]

    outputs, failures = summarize_task_instances(instances, current_task_id="write_run_manifest")

    assert {output["task_id"] for output in outputs} == {
        "dbt_build_standardize",
        "dbt_build_curated",
        "dbt_test",
        "stamp_build_id",
        "catalog_curated_guard",
    }
    assert {output["task_id"]: output["state"] for output in outputs} == {
        "dbt_build_standardize": "success",
        "dbt_build_curated": "failed",
        "dbt_test": "upstream_failed",
        "stamp_build_id": "upstream_failed",
        "catalog_curated_guard": "skipped",
    }
    assert {failure["task_id"] for failure in failures} == {
        "dbt_build_curated",
        "dbt_test",
        "stamp_build_id",
    }
    assert {failure["task_id"]: failure["state"] for failure in failures} == {
        "dbt_build_curated": "failed",
        "dbt_test": "upstream_failed",
        "stamp_build_id": "upstream_failed",
    }


def test_all_success_run_has_no_failures():
    instances = [
        FakeTaskInstance("dbt_build_standardize", "success"),
        FakeTaskInstance("dbt_build_curated", "success"),
        FakeTaskInstance("dbt_test", "success"),
        FakeTaskInstance("stamp_build_id", "success"),
        FakeTaskInstance("catalog_curated_guard", "success"),
        FakeTaskInstance("write_run_manifest", "running"),
    ]

    outputs, failures = summarize_task_instances(instances, current_task_id="write_run_manifest")

    assert len(outputs) == 5
    assert failures == []


def test_real_airflow_task_instance_state_enum_values_classify_the_same_as_plain_strings():
    class StrEnumLike(str):
        pass

    failed_state = StrEnumLike("failed")
    success_state = StrEnumLike("success")
    instances = [
        FakeTaskInstance("a", failed_state),
        FakeTaskInstance("b", success_state),
    ]

    outputs, failures = summarize_task_instances(instances, current_task_id="z")

    assert len(outputs) == 2
    assert [failure["task_id"] for failure in failures] == ["a"]


class FakeResponse:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def raise_for_status(self):
        import requests

        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")

    def json(self):
        return self._payload


def test_token_request_prefers_client_credentials():
    from pipelines.modeling.run_manifest_summary import api_token_request

    body = api_token_request(
        {"AIRFLOW_API_CLIENT_SECRET": "s3cr3t", "AIRFLOW_API_ADMIN_PASSWORD": "pw"}
    )

    assert body == {
        "grant_type": "client_credentials",
        "client_id": "airflow",
        "client_secret": "s3cr3t",
    }
    assert "username" not in body
    assert "password" not in body


def test_token_request_falls_back_to_password_for_compose():
    from pipelines.modeling.run_manifest_summary import api_token_request

    body = api_token_request({"AIRFLOW_API_ADMIN_PASSWORD": "pw"})

    assert body == {"username": "admin", "password": "pw"}


def test_token_request_missing_both_raises():
    import pytest

    from pipelines.modeling.run_manifest_summary import api_token_request

    with pytest.raises(KeyError):
        api_token_request({})


def test_fetch_task_instances_posts_body_verbatim(monkeypatch):
    import requests

    from pipelines.modeling.run_manifest_summary import fetch_task_instances

    calls = {}

    def fake_post(url, json=None, timeout=None):
        calls["post"] = {"url": url, "json": json}
        return FakeResponse(200, {"access_token": "tok"})

    def fake_get(url, headers=None, timeout=None):
        calls["get"] = {"url": url, "headers": headers}
        return FakeResponse(
            200, {"task_instances": [{"task_id": "dbt_test", "state": "success"}]}
        )

    monkeypatch.setattr(requests, "post", fake_post)
    monkeypatch.setattr(requests, "get", fake_get)
    token_request = {
        "grant_type": "client_credentials",
        "client_id": "airflow-pipeline",
        "client_secret": "s3cr3t",
    }

    result = fetch_task_instances("http://api:8080", "dag", "run1", token_request)

    assert calls["post"]["url"] == "http://api:8080/auth/token"
    assert calls["post"]["json"] == token_request
    assert calls["get"]["headers"] == {"Authorization": "Bearer tok"}
    assert [(ti.task_id, ti.state) for ti in result] == [("dbt_test", "success")]


def test_fetch_task_instances_raises_on_token_error(monkeypatch):
    import pytest
    import requests

    from pipelines.modeling.run_manifest_summary import fetch_task_instances

    monkeypatch.setattr(
        requests, "post", lambda url, json=None, timeout=None: FakeResponse(403, {})
    )

    with pytest.raises(requests.HTTPError):
        fetch_task_instances("http://api:8080", "dag", "run1", {"username": "admin", "password": "x"})


def test_fetch_task_instances_raises_on_task_instances_error(monkeypatch):
    import pytest
    import requests

    from pipelines.modeling.run_manifest_summary import fetch_task_instances

    monkeypatch.setattr(
        requests, "post",
        lambda url, json=None, timeout=None: FakeResponse(200, {"access_token": "tok"}),
    )
    monkeypatch.setattr(
        requests, "get",
        lambda url, headers=None, timeout=None: FakeResponse(500, {}),
    )

    with pytest.raises(requests.HTTPError):
        fetch_task_instances("http://api:8080", "dag", "run1", {"username": "admin", "password": "x"})


def test_build_plan_metrics_flattens_the_plan_and_gate():
    from pipelines.modeling.run_manifest_summary import build_plan_metrics

    plan = {"run_date": "2026-10-21", "full_refresh": False, "reasons": [], "recompute_from": "2026-09-01",
            "allow_missing": ["fred.series_observations"], "missing_allowed": ["fred.series_observations"],
            "load_log": {"sharadar.stocks": {"rows_refused": 3}}}
    gate = {"full_refresh": True, "reasons": ["lịch giao dịch đã đổi"]}
    metrics = build_plan_metrics(plan, gate)
    assert "build_plan:full_refresh" not in metrics
    assert metrics["build_plan:reasons"] == "lịch giao dịch đã đổi"
    assert metrics["build_plan:recompute_from"] == "2026-09-01"
    assert metrics["build_plan:missing_allowed"] == "fred.series_observations"
    assert metrics["raw_load_log:sharadar.stocks:rows_refused"] == "3"


def test_build_plan_metrics_tolerates_a_failed_plan():
    from pipelines.modeling.run_manifest_summary import build_plan_metrics

    assert build_plan_metrics(None, None) == {}
