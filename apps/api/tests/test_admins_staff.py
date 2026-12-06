import pytest
from httpx import AsyncClient

from app.db import web_staff_audit as audit_repo


@pytest.mark.asyncio
async def test_me_requires_staff(staff_client):
    client_normal, _ = await staff_client("normal_user", None)
    res = await client_normal.get("/api/v1/admins/me")
    assert res.status_code == 403
    assert res.json()["detail"] == "Not a community staff member"

    client_mod, mod_id = await staff_client("mod_user", "moderator")
    res = await client_mod.get("/api/v1/admins/me")
    assert res.status_code == 200
    data = res.json()
    assert data["user_id"] == mod_id
    assert data["username"] == "mod_user"
    assert data["role"] == "moderator"

    client_lead, lead_id = await staff_client("lead_user", "lead")
    res = await client_lead.get("/api/v1/admins/me")
    assert res.status_code == 200
    data = res.json()
    assert data["user_id"] == lead_id
    assert data["username"] == "lead_user"
    assert data["role"] == "lead"


@pytest.mark.asyncio
async def test_superuser_without_staff_row_is_forbidden(staff_client, conn):
    client_su, _ = await staff_client("super_user", None)

    res = await client_su.get("/api/v1/admins/me")
    assert res.status_code == 403
    assert res.json()["detail"] == "Not a community staff member"


@pytest.mark.asyncio
async def test_moderator_cannot_manage_staff(staff_client):
    client_mod, _ = await staff_client("mod_user2", "moderator")

    res_list = await client_mod.get("/api/v1/admins/staff")
    assert res_list.status_code == 403
    assert res_list.json()["detail"] == "Lead role required"

    res_cand = await client_mod.get("/api/v1/admins/staff/candidates?q=test")
    assert res_cand.status_code == 403
    assert res_cand.json()["detail"] == "Lead role required"

    res_post = await client_mod.post("/api/v1/admins/staff", json={"user_id": 999})
    assert res_post.status_code == 403
    assert res_post.json()["detail"] == "Lead role required"

    res_del = await client_mod.delete("/api/v1/admins/staff/999")
    assert res_del.status_code == 403
    assert res_del.json()["detail"] == "Lead role required"


@pytest.mark.asyncio
async def test_lead_grants_and_revokes_moderator(staff_client, conn):
    client_lead, lead_id = await staff_client("lead_mgr", "lead")
    _, target_id = await staff_client("target_cand", None)

    res = await client_lead.post(
        "/api/v1/admins/staff",
        json={"user_id": target_id},
    )
    assert res.status_code == 201
    data = res.json()
    assert data["user_id"] == target_id
    assert data["role"] == "moderator"
    assert data["granted_by"] == lead_id
    assert data["granted_by_username"] == "lead_mgr"
    assert data["revoked_at"] is None

    res_del = await client_lead.delete(f"/api/v1/admins/staff/{target_id}")
    assert res_del.status_code == 204

    entries = await audit_repo.list_entries(conn, actor_user_id=lead_id)
    assert len(entries) == 2
    actions = [e.action for e in entries]
    assert "staff.grant" in actions
    assert "staff.revoke" in actions

    grant_entry = next(e for e in entries if e.action == "staff.grant")
    assert grant_entry.target_type == "user"
    assert grant_entry.target_id == target_id
    assert grant_entry.actor_kind == "staff"

    revoke_entry = next(e for e in entries if e.action == "staff.revoke")
    assert revoke_entry.target_type == "user"
    assert revoke_entry.target_id == target_id
    assert revoke_entry.actor_kind == "staff"


@pytest.mark.asyncio
async def test_lead_cannot_touch_leads(staff_client):
    client_lead1, lead1_id = await staff_client("lead_one", "lead")
    _, lead2_id = await staff_client("lead_two", "lead")

    res = await client_lead1.post(
        "/api/v1/admins/staff",
        json={"user_id": lead2_id},
    )
    assert res.status_code == 409
    assert res.json()["detail"] == "Lead roles are managed internally"

    res_del_other = await client_lead1.delete(f"/api/v1/admins/staff/{lead2_id}")
    assert res_del_other.status_code == 409
    assert res_del_other.json()["detail"] == "Lead roles are managed internally"

    res_del_self = await client_lead1.delete(f"/api/v1/admins/staff/{lead1_id}")
    assert res_del_self.status_code == 409
    assert res_del_self.json()["detail"] == "Lead roles are managed internally"


@pytest.mark.asyncio
async def test_revoked_moderator_gets_403_on_next_request(staff_client):
    client_lead, _ = await staff_client("lead_focus2", "lead")
    client_mod, mod_id = await staff_client("mod_focus2", "moderator")

    res_before = await client_mod.get("/api/v1/admins/me")
    assert res_before.status_code == 200

    res_del = await client_lead.delete(f"/api/v1/admins/staff/{mod_id}")
    assert res_del.status_code == 204

    res_after = await client_mod.get("/api/v1/admins/me")
    assert res_after.status_code == 403
    assert res_after.json()["detail"] == "Not a community staff member"


@pytest.mark.asyncio
async def test_candidates_requires_two_chars(staff_client):
    client_lead, _ = await staff_client("lead_cand_check", "lead")

    res_short = await client_lead.get("/api/v1/admins/staff/candidates?q=a")
    assert res_short.status_code == 422

    res_ok = await client_lead.get("/api/v1/admins/staff/candidates?q=ab")
    assert res_ok.status_code == 200
    assert "items" in res_ok.json()


@pytest.mark.asyncio
async def test_grant_conflicts_and_not_found(staff_client):
    client_lead, _ = await staff_client("lead_edge", "lead")
    client_mod, mod_id = await staff_client("mod_edge", "moderator")

    res_404 = await client_lead.post(
        "/api/v1/admins/staff",
        json={"user_id": 99999999},
    )
    assert res_404.status_code == 404

    res_409 = await client_lead.post(
        "/api/v1/admins/staff",
        json={"user_id": mod_id},
    )
    assert res_409.status_code == 409
    assert res_409.json()["detail"] == "Already a moderator"


@pytest.mark.asyncio
async def test_delete_non_existent_or_inactive_staff_returns_404(staff_client):
    client_lead, _ = await staff_client("lead_del_edge", "lead")
    _, user_id = await staff_client("plain_user_edge", None)

    res = await client_lead.delete(f"/api/v1/admins/staff/{user_id}")
    assert res.status_code == 404

    res_ghost = await client_lead.delete("/api/v1/admins/staff/88888888")
    assert res_ghost.status_code == 404


@pytest.mark.asyncio
async def test_staff_list_includes_terms_and_order(staff_client):
    client_lead, lead_id = await staff_client("lead_terms_ord", "lead")
    _, cand_regrant = await staff_client("mod_regrant", None)
    _, cand_active = await staff_client("mod_active_only", None)
    _, cand_former = await staff_client("mod_former_only", None)

    res = await client_lead.post("/api/v1/admins/staff", json={"user_id": cand_former})
    assert res.status_code == 201
    res = await client_lead.delete(f"/api/v1/admins/staff/{cand_former}")
    assert res.status_code == 204

    res = await client_lead.post("/api/v1/admins/staff", json={"user_id": cand_regrant})
    assert res.status_code == 201
    res = await client_lead.delete(f"/api/v1/admins/staff/{cand_regrant}")
    assert res.status_code == 204

    res = await client_lead.post("/api/v1/admins/staff", json={"user_id": cand_active})
    assert res.status_code == 201

    res = await client_lead.post("/api/v1/admins/staff", json={"user_id": cand_regrant})
    assert res.status_code == 201

    res = await client_lead.get("/api/v1/admins/staff")
    assert res.status_code == 200
    items = res.json()["items"]

    regrant_items = [it for it in items if it["user_id"] == cand_regrant]
    assert len(regrant_items) == 1
    regrant_staff = regrant_items[0]
    assert "terms" in regrant_staff
    assert len(regrant_staff["terms"]) == 2
    assert regrant_staff["terms"][0]["revoked_at"] is None
    assert regrant_staff["terms"][0]["role"] == "moderator"
    assert regrant_staff["terms"][1]["revoked_at"] is not None
    assert regrant_staff["terms"][1]["role"] == "moderator"

    user_ids = [it["user_id"] for it in items]
    idx_lead = user_ids.index(lead_id)
    idx_regrant = user_ids.index(cand_regrant)
    idx_active = user_ids.index(cand_active)
    idx_former = user_ids.index(cand_former)

    assert idx_lead < idx_regrant
    assert idx_lead < idx_active
    assert idx_regrant < idx_former
    assert idx_active < idx_former


@pytest.mark.asyncio
async def test_grant_response_has_terms(staff_client):
    client_lead, lead_id = await staff_client("lead_grant_terms", "lead")
    _, cand_id = await staff_client("cand_grant_terms", None)

    res = await client_lead.post(
        "/api/v1/admins/staff",
        json={"user_id": cand_id},
    )
    assert res.status_code == 201
    data = res.json()
    assert data["user_id"] == cand_id
    assert "terms" in data
    assert len(data["terms"]) == 1
    term = data["terms"][0]
    assert term["role"] == "moderator"
    assert term["granted_by"] == lead_id
    assert term["granted_by_username"] == "lead_grant_terms"
    assert term["revoked_at"] is None
    assert term["revoked_by"] is None

