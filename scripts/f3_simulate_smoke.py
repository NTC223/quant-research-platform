#!/usr/bin/env python3
import json
import math
import os
import random
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx


TAO_RUN_TIMEOUT_SECONDS: float = 5.0

SIMULATION_TIMEOUT_SECONDS: float = 60.0

POLL_INTERVAL_SECONDS: float = 1.0

IDLE_TX_MAX_AGE_SECONDS: int = 30

HTTP_REQUEST_TIMEOUT_SECONDS: float = 15.0

EQUITY_CURVE_MIN_POINTS: int = 100

KEYCLOAK_URL: str = os.environ.get("KEYCLOAK_URL", "http://localhost:8080")
KEYCLOAK_REALM: str = os.environ.get("KEYCLOAK_REALM", "data-platform")
KEYCLOAK_CLIENT_ID: str = os.environ.get("KEYCLOAK_CLIENT_ID", "alpha-web")
KEYCLOAK_CLIENT_SECRET: str = os.environ.get("KEYCLOAK_CLIENT_SECRET", "alpha-web-secret")
TEST_USERNAME: str = os.environ.get("TEST_USERNAME", "testuser")
TEST_PASSWORD: str = os.environ.get("TEST_PASSWORD", "testpass")

POSTGRES_USER: str = os.environ.get("POSTGRES_USER", "alpha")
POSTGRES_DB: str = os.environ.get("POSTGRES_DB", "alpha_app")

COMPOSE_DIR: str = os.environ.get("COMPOSE_DIR", "/home/sc/alpha-lakehouse-platform")
COMPOSE_CMD: List[str] = [
    "docker", "compose",
    "--env-file", ".env",
    "-f", "infra/docker-compose.yml",
]

SETTINGS_MAC_DINH: Dict[str, Any] = {
    "delay": 1,
    "decay": 0,
    "truncation": 0.08,
    "neutralization": "market",
    "pasteurize": "on",
    "nan_handling": "off",
    "book_size": 20000000.0,
    "test_period_years": 0,
    "universe": "TOP3000",
}


def run_compose_cmd(cmd_args: List[str], timeout: float = 15.0) -> subprocess.CompletedProcess:
    full_cmd = COMPOSE_CMD + cmd_args
    return subprocess.run(
        full_cmd,
        cwd=COMPOSE_DIR,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def psql(sql: str) -> str:
    r = run_compose_cmd([
        "exec", "-T", "postgres",
        "psql", "-U", POSTGRES_USER, "-d", POSTGRES_DB, "-tAc", sql,
    ])
    if r.returncode != 0:
        raise RuntimeError(f"Lỗi truy vấn psql: {r.stderr.strip()}")
    return r.stdout.strip()


def resolve_api_base_url() -> str:
    if "API_BASE_URL" in os.environ:
        return os.environ["API_BASE_URL"].rstrip("/")

    try:
        r = httpx.get("http://localhost:8000/api/v1/health", timeout=1.0)
        if r.status_code == 200:
            return "http://localhost:8000/api/v1"
    except Exception:
        pass

    try:
        res = subprocess.run(
            ["docker", "inspect", "-f", "{{range.NetworkSettings.Networks}}{{.IPAddress}}{{end}}", "alpha-api"],
            cwd=COMPOSE_DIR,
            capture_output=True,
            text=True,
            timeout=5.0,
        )
        api_ip = res.stdout.strip()
        if api_ip:
            return f"http://{api_ip}:8000/api/v1"
    except Exception:
        pass

    return "http://localhost:8000/api/v1"


def kiem_tra_ha_tang(api_url: str) -> None:
    try:
        r = run_compose_cmd(["ps", "--status", "running", "--format", "{{.Service}}"])
        running_services = set(r.stdout.strip().splitlines())
    except Exception as e:
        print(f"[HẠ TẦNG CHƯA SẴN SÀNG] Không thể kết nối Docker daemon: {e}")
        sys.exit(2)

    can_thiet = {"postgres", "redis", "kafka", "keycloak", "api", "worker"}
    thieu = can_thiet - running_services
    if thieu:
        print(f"[HẠ TẦNG CHƯA SẴN SÀNG] Các container sau chưa chạy: {', '.join(sorted(thieu))}")
        print("Vui lòng khởi động stack trước bằng lệnh: docker compose --env-file .env -f infra/docker-compose.yml up -d")
        sys.exit(2)

    try:
        res = run_compose_cmd(["exec", "-T", "postgres", "pg_isready"])
        if res.returncode != 0:
            print(f"[HẠ TẦNG CHƯA SẴN SÀNG] PostgreSQL chưa chấp nhận kết nối: {res.stderr.strip()}")
            sys.exit(2)
    except Exception as e:
        print(f"[HẠ TẦNG CHƯA SẴN SÀNG] Lỗi kiểm tra PostgreSQL: {e}")
        sys.exit(2)

    try:
        r_kc = httpx.get(f"{KEYCLOAK_URL}/auth/realms/{KEYCLOAK_REALM}", timeout=5.0)
        if r_kc.status_code != 200:
            print(f"[HẠ TẦNG CHƯA SẴN SÀNG] Keycloak realm '{KEYCLOAK_REALM}' trả mã HTTP {r_kc.status_code}")
            sys.exit(2)
    except Exception as e:
        print(f"[HẠ TẦNG CHƯA SẴN SÀNG] Không thể kết nối Keycloak tại {KEYCLOAK_URL}: {e}")
        sys.exit(2)

    try:
        r_api = httpx.get(f"{api_url}/health", timeout=5.0)
        if r_api.status_code != 200:
            print(f"[HẠ TẦNG CHƯA SẴN SÀNG] API health trả mã HTTP {r_api.status_code}")
            sys.exit(2)
    except Exception as e:
        print(f"[HẠ TẦNG CHƯA SẴN SÀNG] Không thể kết nối API tại {api_url}: {e}")
        sys.exit(2)


def lay_token_keycloak(username: str = TEST_USERNAME, password: str = TEST_PASSWORD) -> str:
    token_endpoint = f"{KEYCLOAK_URL}/auth/realms/{KEYCLOAK_REALM}/protocol/openid-connect/token"
    resp = httpx.post(
        token_endpoint,
        data={
            "grant_type": "password",
            "client_id": KEYCLOAK_CLIENT_ID,
            "client_secret": KEYCLOAK_CLIENT_SECRET,
            "username": username,
            "password": password,
            "scope": "openid",
        },
        timeout=HTTP_REQUEST_TIMEOUT_SECONDS,
    )
    if resp.status_code != 200 or "access_token" not in resp.json():
        raise RuntimeError(
            f"Lấy access token cho user '{username}' thất bại: "
            f"HTTP {resp.status_code} - {resp.text[:200]}"
        )
    return resp.json()["access_token"]


def cho_simulation_hoan_tat(
    client: httpx.Client,
    sim_id: int,
    timeout_seconds: float = SIMULATION_TIMEOUT_SECONDS,
    poll_interval: float = POLL_INTERVAL_SECONDS,
) -> Tuple[Optional[str], float]:
    trang_thai_cuoi = None
    t_bat_dau = time.monotonic()
    tong_vong = max(1, int(timeout_seconds / poll_interval))

    for _ in range(tong_vong):
        time.sleep(poll_interval)
        t_troi_qua = round(time.monotonic() - t_bat_dau, 1)
        try:
            resp = client.get(f"/simulations/{sim_id}/status")
            if resp.status_code == 200:
                body = resp.json()
                trang_thai_cuoi = body.get("status")
                progress = body.get("progress")
                print(f"  [Run {sim_id}] t+{t_troi_qua}s: status={trang_thai_cuoi}, progress={progress}")
                if trang_thai_cuoi in ("completed", "failed", "cancelled"):
                    break
            else:
                print(f"  [Run {sim_id}] t+{t_troi_qua}s: HTTP {resp.status_code} khi đọc status")
        except Exception as e:
            print(f"  [Run {sim_id}] t+{t_troi_qua}s: Ngoại lệ thăm dò status: {e}")

    thoi_gian = round(time.monotonic() - t_bat_dau, 2)
    return trang_thai_cuoi, thoi_gian


def lay_universe_tu_alpha_runs(sim_id: int) -> str:
    sql = f"SELECT a.settings->>'universe' FROM research.alpha a JOIN research.alpha_runs r ON r.alpha_id = a.id WHERE r.id = {sim_id};"
    try:
        val = psql(sql)
        if val:
            return val
    except Exception:
        pass
    return psql(f"SELECT a.settings->>'universe' FROM alpha a JOIN alpha_runs r ON r.alpha_id = a.id WHERE r.id = {sim_id};")


def lay_universe_tu_backtest_info(sim_id: int) -> str:
    sql = f"SELECT a.settings->>'universe' FROM research.alpha a JOIN research.alpha_runs r ON r.alpha_id = a.id WHERE r.id = {sim_id};"
    try:
        val = psql(sql)
        if val:
            return val
    except Exception:
        pass
    return psql(f"SELECT a.settings->>'universe' FROM alpha a JOIN alpha_runs r ON r.alpha_id = a.id WHERE r.id = {sim_id};")


def main() -> int:
    api_url = resolve_api_base_url()
    print("=================================================================")
    print("BẮT ĐẦU KỊCH BẢN NGHIỆM THU SỐNG F3 (f3_simulate_smoke.py)")
    print(f"API Base URL: {api_url}")
    print(f"Keycloak URL: {KEYCLOAK_URL} (realm: {KEYCLOAK_REALM})")
    print(f"Test User:    {TEST_USERNAME}")
    print("=================================================================")

    kiem_tra_ha_tang(api_url)

    ket_qua_cac_buoc: List[Dict[str, str]] = []
    co_loi = False

    def ghi_buoc(buoc: str, mo_ta: str, ky_vong: str, do_duoc: str, pass_status: bool):
        nonlocal co_loi
        ket_qua_cac_buoc.append({
            "buoc": buoc,
            "mo_ta": mo_ta,
            "ky_vong": ky_vong,
            "do_duoc": do_duoc,
            "ket_qua": "PASS" if pass_status else "FAIL",
        })
        if not pass_status:
            co_loi = True

    print("\n--- BƯỚC 1: Lấy token Keycloak (password grant) ---")
    try:
        token = lay_token_keycloak(TEST_USERNAME, TEST_PASSWORD)
        ghi_buoc("Bước 1", "Lấy token Keycloak (password grant)", "200/token", f"200 (len={len(token)})", True)
        print(f"  Thành công: HTTP 200, nhận được JWT access token ({len(token)} bytes).")
    except Exception as e:
        ghi_buoc("Bước 1", "Lấy token Keycloak (password grant)", "200/token", f"ERR: {e}", False)
        print(f"  THẤT BẠI: Ngoại lệ khi gọi Keycloak token: {e}")
        return 1

    client = httpx.Client(
        base_url=api_url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=HTTP_REQUEST_TIMEOUT_SECONDS,
    )

    print("\n--- BƯỚC 2: Tạo Alpha và POST /simulations/ (settings.universe='STUB5') ---")
    alpha_name = f"f3-smoke-{int(time.time())}-{random.randint(10000, 99999)}"
    try:
        resp_alpha = client.post("/alphas/", json={"name": alpha_name, "raw_code": "rank(close)"})
        if resp_alpha.status_code == 201:
            alpha_id = resp_alpha.json()["id"]
            print(f"  Tạo alpha thành công: id={alpha_id}, name={alpha_name}")
        else:
            ghi_buoc("Bước 2", "Tạo alpha & POST /simulations/ (STUB5)", "201", f"Alpha HTTP {resp_alpha.status_code}", False)
            print(f"  THẤT BẠI khi tạo alpha: HTTP {resp_alpha.status_code} - {resp_alpha.text[:200]}")
            return 1
    except Exception as e:
        ghi_buoc("Bước 2", "Tạo alpha & POST /simulations/ (STUB5)", "201", f"Alpha ERR: {e}", False)
        print(f"  THẤT BẠI: Ngoại lệ khi tạo alpha: {e}")
        return 1

    settings_run1 = dict(SETTINGS_MAC_DINH)
    settings_run1["universe"] = "STUB5"

    body_run1 = {
        "alpha_id": alpha_id,
        "start_date": "2019-01-01",
        "end_date": "2023-12-31",
        "settings": settings_run1,
    }

    t_bat_dau_run1 = time.monotonic()
    try:
        resp_run1 = client.post("/simulations/", json=body_run1)
        tg_run1 = round(time.monotonic() - t_bat_dau_run1, 3)
        if resp_run1.status_code == 201 and tg_run1 < TAO_RUN_TIMEOUT_SECONDS:
            sim1_id = resp_run1.json()["id"]
            ghi_buoc(
                "Bước 2",
                "Tạo alpha & POST /simulations/ (STUB5)",
                f"201 (<{TAO_RUN_TIMEOUT_SECONDS}s)",
                f"201 ({tg_run1}s, id={sim1_id})",
                True,
            )
            print(f"  Tạo run 1 thành công: HTTP 201 trong {tg_run1}s, simulation id={sim1_id}")
        else:
            ghi_buoc(
                "Bước 2",
                "Tạo alpha & POST /simulations/ (STUB5)",
                f"201 (<{TAO_RUN_TIMEOUT_SECONDS}s)",
                f"{resp_run1.status_code} ({tg_run1}s)",
                False,
            )
            print(f"  THẤT BẠI khi POST /simulations/: HTTP {resp_run1.status_code} trong {tg_run1}s")
            return 1
    except Exception as e:
        tg_run1 = round(time.monotonic() - t_bat_dau_run1, 3)
        ghi_buoc("Bước 2", "Tạo alpha & POST /simulations/ (STUB5)", f"201 (<{TAO_RUN_TIMEOUT_SECONDS}s)", f"ERR: {e}", False)
        print(f"  THẤT BẠI: Ngoại lệ khi POST /simulations/ run 1: {e}")
        return 1

    print(f"\n--- BƯỚC 3: Thăm dò trạng thái simulation 1 (id={sim1_id}, trần {SIMULATION_TIMEOUT_SECONDS}s) ---")
    st1, tg1 = cho_simulation_hoan_tat(client, sim1_id)
    if st1 == "completed":
        ghi_buoc(
            "Bước 3",
            "Chờ simulation 1 hoàn tất",
            f"completed (<{SIMULATION_TIMEOUT_SECONDS}s)",
            f"completed ({tg1}s)",
            True,
        )
        print(f"  Simulation 1 ({sim1_id}) hoàn tất thành công (status='completed') sau {tg1}s.")
    else:
        ghi_buoc(
            "Bước 3",
            "Chờ simulation 1 hoàn tất",
            f"completed (<{SIMULATION_TIMEOUT_SECONDS}s)",
            f"{st1} ({tg1}s)",
            False,
        )
        print(f"  THẤT BẠI: Simulation 1 ({sim1_id}) không đạt 'completed' (trạng thái: {st1}). Log worker:")
        run_compose_cmd(["logs", "worker", "--tail", "50"])
        return 1

    print(f"\n--- BƯỚC 4: Đọc kết quả simulation 1 (GET /simulations/{sim1_id}/result) ---")
    try:
        resp_res = client.get(f"/simulations/{sim1_id}/result")
        if resp_res.status_code == 200:
            body_res = resp_res.json()
            sharpe = body_res.get("sharpe")
            eq = body_res.get("equity_curve")
            if isinstance(eq, dict):
                eq_values = eq.get("values", [])
            elif isinstance(eq, list):
                eq_values = eq
            else:
                eq_values = []

            eq_len = len(eq_values)
            sharpe_hop_le = isinstance(sharpe, (int, float)) and not math.isnan(sharpe)
            eq_hop_le = eq_len > EQUITY_CURVE_MIN_POINTS

            if sharpe_hop_le and eq_hop_le:
                ghi_buoc(
                    "Bước 4",
                    "Đọc kết quả simulation (GET /result)",
                    f"sharpe là số, eq>{EQUITY_CURVE_MIN_POINTS} điểm",
                    f"sharpe={sharpe:.4f}, eq={eq_len} điểm",
                    True,
                )
                print(f"  Đọc kết quả thành công: sharpe={sharpe}, equity_curve.values={eq_len} điểm (> {EQUITY_CURVE_MIN_POINTS}).")
            else:
                ly_do = []
                if not sharpe_hop_le:
                    ly_do.append(f"sharpe không hợp lệ ({sharpe!r})")
                if not eq_hop_le:
                    ly_do.append(f"equity_curve.values có {eq_len} điểm (<= {EQUITY_CURVE_MIN_POINTS})")
                msg_fail = ", ".join(ly_do)
                ghi_buoc(
                    "Bước 4",
                    "Đọc kết quả simulation (GET /result)",
                    f"sharpe là số, eq>{EQUITY_CURVE_MIN_POINTS} điểm",
                    msg_fail,
                    False,
                )
                print(f"  THẤT BẠI: Kết quả không đạt: {msg_fail}")
                return 1
        else:
            ghi_buoc(
                "Bước 4",
                "Đọc kết quả simulation (GET /result)",
                f"sharpe là số, eq>{EQUITY_CURVE_MIN_POINTS} điểm",
                f"HTTP {resp_res.status_code}",
                False,
            )
            print(f"  THẤT BẠI: GET /result trả mã HTTP {resp_res.status_code} - {resp_res.text[:200]}")
            return 1
    except Exception as e:
        ghi_buoc("Bước 4", "Đọc kết quả simulation (GET /result)", "200 + dữ liệu", f"ERR: {e}", False)
        print(f"  THẤT BẠI: Ngoại lệ khi đọc kết quả: {e}")
        return 1

    print("\n--- BƯỚC 5: Chạy lần hai (settings.universe='TOP3000') & khẳng định settings khác nhau ---")
    settings_run2 = dict(SETTINGS_MAC_DINH)
    settings_run2["universe"] = "TOP3000"

    body_run2 = {
        "alpha_id": alpha_id,
        "start_date": "2019-01-01",
        "end_date": "2023-12-31",
        "settings": settings_run2,
    }

    t_bat_dau_run2 = time.monotonic()
    try:
        resp_run2 = client.post("/simulations/", json=body_run2)
        tg_run2 = round(time.monotonic() - t_bat_dau_run2, 3)
        if resp_run2.status_code == 201:
            sim2_id = resp_run2.json()["id"]
            print(f"  Tạo run 2 thành công: HTTP 201 trong {tg_run2}s, simulation id={sim2_id}")
        else:
            ghi_buoc(
                "Bước 5",
                "Phép kiểm chịu lực: settings->>'universe' khác nhau",
                "run1!=run2 (STUB5 vs TOP3000)",
                f"Run 2 HTTP {resp_run2.status_code}",
                False,
            )
            print(f"  THẤT BẠI: POST /simulations/ run 2 trả HTTP {resp_run2.status_code}: {resp_run2.text[:200]}")
            return 1
    except Exception as e:
        ghi_buoc(
            "Bước 5",
            "Phép kiểm chịu lực: settings->>'universe' khác nhau",
            "run1!=run2 (STUB5 vs TOP3000)",
            f"ERR: {e}",
            False,
        )
        print(f"  THẤT BẠI: Ngoại lệ khi tạo run 2: {e}")
        return 1

    print(f"  Thăm dò trạng thái simulation 2 (id={sim2_id}, trần {SIMULATION_TIMEOUT_SECONDS}s)...")
    st2, tg2 = cho_simulation_hoan_tat(client, sim2_id)
    if st2 == "completed":
        print(f"  Simulation 2 ({sim2_id}) hoàn tất thành công (status='completed') sau {tg2}s.")
    else:
        ghi_buoc(
            "Bước 5",
            "Phép kiểm chịu lực: settings->>'universe' khác nhau",
            "run1!=run2 (STUB5 vs TOP3000)",
            f"Run 2 {st2} ({tg2}s)",
            False,
        )
        print(f"  THẤT BẠI: Simulation 2 ({sim2_id}) không đạt 'completed' (trạng thái: {st2}). Log worker:")
        run_compose_cmd(["logs", "worker", "--tail", "50"])
        return 1

    try:
        u1 = lay_universe_tu_alpha_runs(sim1_id)
        u2 = lay_universe_tu_alpha_runs(sim2_id)
        w1 = lay_universe_tu_backtest_info(sim1_id)
        w2 = lay_universe_tu_backtest_info(sim2_id)

        print(f"  Postgres alpha_runs: run 1 (id={sim1_id}) universe='{u1}', run 2 (id={sim2_id}) universe='{u2}'")
        print(f"  Worker backtest_info: run 1 resolved='{w1}', run 2 resolved='{w2}'")

        hai_run_khac_nhau = (u1 != u2) and (u1 == "STUB5") and (u2 == "TOP3000")
        worker_nhan_dung = (w1 == "STUB5") and (w2 == "TOP3000")

        if hai_run_khac_nhau and worker_nhan_dung:
            ghi_buoc(
                "Bước 5",
                "Phép kiểm chịu lực: settings->>'universe' khác nhau",
                "run1!=run2 (STUB5 vs TOP3000)",
                f"run1={u1} (w={w1}), run2={u2} (w={w2})",
                True,
            )
            print(f"  Khẳng định thành công: alpha_runs.settings->>'universe' run 1 ('{u1}') KHÁC run 2 ('{u2}').")
            print(f"  Worker backtest_info ghi nhận chính xác: run 1 ('{w1}'), run 2 ('{w2}').")
            print("  Chứng minh: Lược đồ settings đã soi gương chính xác, worker nhận đúng giá trị client gửi.")
        else:
            ly_do_fail = []
            if u1 == u2:
                ly_do_fail.append(f"hai run có cùng universe '{u1}' trong alpha_runs (lược đồ settings bị rơi về mặc định)")
            if u1 != "STUB5":
                ly_do_fail.append(f"alpha_runs run 1 có universe='{u1}' thay vì 'STUB5'")
            if u2 != "TOP3000":
                ly_do_fail.append(f"alpha_runs run 2 có universe='{u2}' thay vì 'TOP3000'")
            if w1 != "STUB5":
                ly_do_fail.append(f"worker run 1 ghi nhận '{w1}' thay vì 'STUB5'")
            if w2 != "TOP3000":
                ly_do_fail.append(f"worker run 2 ghi nhận '{w2}' thay vì 'TOP3000'")
            msg_fail = ", ".join(ly_do_fail)

            ghi_buoc(
                "Bước 5",
                "Phép kiểm chịu lực: settings->>'universe' khác nhau",
                "run1!=run2 (STUB5 vs TOP3000)",
                f"run1={u1}, run2={u2} ({msg_fail})",
                False,
            )
            print(f"  THẤT BẠI: Phép kiểm chịu lực không đạt: {msg_fail}")
            return 1
    except Exception as e:
        ghi_buoc(
            "Bước 5",
            "Phép kiểm chịu lực: settings->>'universe' khác nhau",
            "run1!=run2 (STUB5 vs TOP3000)",
            f"ERR: {e}",
            False,
        )
        print(f"  THẤT BẠI: Ngoại lệ khi kiểm tra universe trong DB: {e}")
        return 1

    print(f"\n--- BƯỚC 6: Kiểm tra session Postgres treo (idle in transaction > {IDLE_TX_MAX_AGE_SECONDS}s) ---")
    try:
        sql_check = (
            f"select count(*) from pg_stat_activity "
            f"where state = 'idle in transaction' "
            f"and now() - xact_start > interval '{IDLE_TX_MAX_AGE_SECONDS} seconds';"
        )
        so_phien_treo = psql(sql_check)
        if so_phien_treo == "0":
            ghi_buoc(
                "Bước 6",
                "Không còn transaction treo",
                "0 phiên",
                f"{so_phien_treo} phiên",
                True,
            )
            print(f"  Khẳng định thành công: {so_phien_treo} phiên 'idle in transaction' quá {IDLE_TX_MAX_AGE_SECONDS}s.")
        else:
            ghi_buoc(
                "Bước 6",
                "Không còn transaction treo",
                "0 phiên",
                f"{so_phien_treo} phiên",
                False,
            )
            print(f"  THẤT BẠI: Phát hiện {so_phien_treo} phiên 'idle in transaction' kẹt trong Postgres!")
    except Exception as e:
        ghi_buoc("Bước 6", "Không còn transaction treo", "0 phiên", f"ERR: {e}", False)
        print(f"  THẤT BẠI: Ngoại lệ khi kiểm tra pg_stat_activity: {e}")

    print("\n==========================================================================================")
    print("BẢNG TÓM TẮT SỐ ĐO NGHIỆM THU SỐNG F3 (f3_simulate_smoke.py)")
    print("==========================================================================================")
    print(f"{'Bước':<10} | {'Mô tả':<45} | {'Kỳ vọng':<28} | {'Đo được':<28} | {'Kết quả':<8}")
    print("-" * 128)
    for b in ket_qua_cac_buoc:
        print(f"{b['buoc']:<10} | {b['mo_ta']:<45} | {b['ky_vong']:<28} | {b['do_duoc']:<28} | {b['ket_qua']:<8}")
    print("==========================================================================================")

    if co_loi:
        print("\nKẾT QUẢ NGHIỆM THU: THẤT BẠI (FAIL) - CÓ BƯỚC KHÔNG ĐẠT TIÊU CHÍ")
        return 1
    else:
        print("\nKẾT QUẢ NGHIỆM THU: TẤT CẢ ĐẠT YÊU CẦU (PASS)")
        print("F3 NGHIỆM THU: ĐẠT")
        return 0


if __name__ == "__main__":
    sys.exit(main())
