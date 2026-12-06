def test_alpha_dsl_importable_and_compiles():
    from alpha_dsl import compile_alpha, CompileArtifact
    art = compile_alpha("alpha = rank(close);")
    assert isinstance(art, CompileArtifact)
    assert "close" in art.dependencies["fields"]


def test_compile_and_wrap_valid():
    from app.services.dsl import compile_and_wrap
    wrapped = compile_and_wrap("alpha = rank(close);", alpha_id="1")
    assert wrapped["is_valid"] is True
    assert wrapped["artifact"]["dependencies"]["fields"] == ["close"]
    assert set(wrapped["fingerprint"]) == {"dsl_version", "operator_registry_version", "catalog_version", "source_hash"}


def test_compile_and_wrap_invalid_has_diagnostics_no_artifact():
    from app.services.dsl import compile_and_wrap
    wrapped = compile_and_wrap("alpha = rank(", alpha_id="1")
    assert wrapped["is_valid"] is False
    assert "artifact" not in wrapped
    assert wrapped["diagnostics"] and wrapped["diagnostics"][0]["span"]["line"] >= 1


async def test_validate_endpoint_reports_diagnostics(authed_client):
    r = await authed_client.post("/api/v1/alphas/validate", json={"raw_code": "alpha = rank("})
    assert r.status_code == 200
    body = r.json()
    assert body["is_valid"] is False
    assert body["diagnostics"][0]["span"]["line"] >= 1


async def test_validate_endpoint_ok(authed_client):
    r = await authed_client.post("/api/v1/alphas/validate", json={"raw_code": "alpha = rank(close);"})
    assert r.json()["is_valid"] is True
    assert "close" in r.json()["dependencies"]["fields"]


async def test_create_alpha_compiles_and_stores_artifact(authed_client):
    r = await authed_client.post("/api/v1/alphas/", json={
        "name": "a", "raw_code": "alpha = rank(close);", "code": {}, "tags": []})
    assert r.status_code == 201
    code = r.json()["code"]
    assert code["is_valid"] is True and code["artifact"]["dependencies"]["fields"] == ["close"]


async def test_create_invalid_alpha_saved_as_draft(authed_client):
    r = await authed_client.post("/api/v1/alphas/", json={
        "name": "bad", "raw_code": "alpha = rank(", "code": {}, "tags": []})
    assert r.status_code == 201
    assert r.json()["code"]["is_valid"] is False
    assert r.json()["status"] == "draft"


async def test_create_alpha_ignores_client_sent_code(authed_client):
    r = await authed_client.post("/api/v1/alphas/", json={
        "name": "c", "raw_code": "alpha = rank(close);",
        "code": {"is_valid": False, "bogus": "client-supplied"}, "tags": []})
    assert r.status_code == 201
    code = r.json()["code"]
    assert code["is_valid"] is True
    assert "bogus" not in code


async def test_update_alpha_keeps_formula_and_replaces_name(authed_client):
    r = await authed_client.post("/api/v1/alphas/", json={
        "name": "u", "raw_code": "alpha = rank(close);", "code": {}, "tags": []})
    alpha_id = r.json()["id"]

    r2 = await authed_client.patch(f"/api/v1/alphas/{alpha_id}", json={
        "name": "u-updated"})
    assert r2.status_code == 200
    assert r2.json()["name"] == "u-updated"
    code = r2.json()["code"]
    assert code["is_valid"] is True
    assert code["artifact"]["dependencies"]["fields"] == ["close"]


async def test_catalog_endpoint(authed_client):
    r = await authed_client.get("/api/v1/alphas/catalog")
    assert r.status_code == 200
    body = r.json()
    names = {f["name"] for f in body["fields"]}
    assert "close" in names and "vix" in names
    ops = {o["name"]: o for o in body["operators"]}
    assert ops["rank"]["signature"] == "rank(x, rate=2)" and ops["rank"]["description"]
    assert body["catalog_version"]


async def test_update_alpha_without_raw_code_keeps_existing_compiled_code(authed_client):
    r = await authed_client.post("/api/v1/alphas/", json={
        "name": "k", "raw_code": "alpha = rank(close);", "code": {}, "tags": []})
    alpha_id = r.json()["id"]
    original_code = r.json()["code"]

    r2 = await authed_client.patch(f"/api/v1/alphas/{alpha_id}", json={
        "name": "k-renamed"})
    assert r2.status_code == 200
    assert r2.json()["code"] == original_code


async def test_patch_raw_code_or_settings_returns_422(authed_client):
    r = await authed_client.post("/api/v1/alphas/", json={
        "name": "test-patch-forbid", "raw_code": "alpha = rank(close);", "tags": []})
    alpha_id = r.json()["id"]

    r_patch_code = await authed_client.patch(f"/api/v1/alphas/{alpha_id}", json={
        "raw_code": "alpha = rank(open);"})
    assert r_patch_code.status_code == 422

    r_patch_settings = await authed_client.patch(f"/api/v1/alphas/{alpha_id}", json={
        "settings": {"decay": 3}})
    assert r_patch_settings.status_code == 422


async def test_create_alpha_compiles_outputs_under_own_alpha_id(authed_client):
    r = await authed_client.post("/api/v1/alphas/", json={
        "name": "test-final-key", "raw_code": "rank(close)", "tags": []})
    assert r.status_code in (200, 201)
    body = r.json()
    alpha_id = body["id"]
    code = body["code"]
    assert code["is_valid"] is True
    expected_output_key = f"{alpha_id}.final"
    outputs = code["artifact"]["dag"]["outputs"]
    assert expected_output_key in outputs


async def test_create_alpha_response_surfaces_top_level_is_valid(authed_client):
    r = await authed_client.post("/api/v1/alphas/", json={
        "name": "top-level-valid", "raw_code": "alpha = rank(close);", "code": {}, "tags": []})
    assert r.status_code == 201
    body = r.json()
    assert body["is_valid"] is True
    assert body["is_valid"] == body["code"]["is_valid"]

    r2 = await authed_client.post("/api/v1/alphas/", json={
        "name": "top-level-invalid", "raw_code": "alpha = rank(", "code": {}, "tags": []})
    assert r2.status_code == 201
    body2 = r2.json()
    assert body2["is_valid"] is False
    assert body2["is_valid"] == body2["code"]["is_valid"]


async def test_create_alpha_without_code_field_still_derives_code(authed_client):
    r = await authed_client.post("/api/v1/alphas/", json={
        "name": "no-code-field", "raw_code": "alpha = rank(close);", "tags": []})
    assert r.status_code == 201
    body = r.json()
    assert body["code"]["is_valid"] is True
    assert body["code"]["artifact"]["dependencies"]["fields"] == ["close"]


async def test_update_alpha_null_raw_code_does_not_null_column(authed_client):
    r = await authed_client.post("/api/v1/alphas/", json={
        "name": "null-raw-code", "raw_code": "alpha = rank(close);", "code": {}, "tags": []})
    alpha_id = r.json()["id"]

    r2 = await authed_client.patch(f"/api/v1/alphas/{alpha_id}", json={"raw_code": None})
    assert r2.status_code == 422


async def test_trung_ten_van_tao_duoc_hai_alpha_khac_id(authed_client):
    body1 = {"name": "trung-ten", "raw_code": "alpha = rank(close);", "code": {}, "tags": []}
    dau = await authed_client.post("/api/v1/alphas/", json=body1)
    assert dau.status_code == 201

    body2 = {"name": "trung-ten", "raw_code": "alpha = rank(volume);", "code": {}, "tags": []}
    lai = await authed_client.post("/api/v1/alphas/", json=body2)
    assert lai.status_code == 201, f"phải tạo được, nhận {lai.status_code}"
    assert lai.json()["id"] != dau.json()["id"]
    assert lai.json()["name"] == dau.json()["name"] == "trung-ten"
