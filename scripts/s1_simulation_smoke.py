#!/usr/bin/env python3
import json
import os
import random
import re
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx


TAO_RUN_TIMEOUT_SECONDS: float = 5.0

SIMULATION_TIMEOUT_SECONDS: float = 60.0

POLL_INTERVAL_SECONDS: float = 1.0

AUTH_ME_TIMEOUT_SECONDS: float = 5.0

IDLE_TX_MAX_AGE_SECONDS: int = 30

HTTP_REQUEST_TIMEOUT_SECONDS: float = 15.0

KAFKA_LAG_TIMEOUT_SECONDS: float = 15.0

KAFKA_LAG_POLL_INTERVAL_SECONDS: float = 1.0

KEYCLOAK_URL: str = os.environ.get("KEYCLOAK_URL", "http://localhost:8080")
KEYCLOAK_REALM: str = os.environ.get("KEYCLOAK_REALM", "data-platform")
KEYCLOAK_CLIENT_ID: str = os.environ.get("KEYCLOAK_CLIENT_ID", "alpha-web")
KEYCLOAK_CLIENT_SECRET: str = os.environ.get("KEYCLOAK_CLIENT_SECRET", "alpha-web-secret")
KEYCLOAK_ADMIN: str = os.environ.get("KEYCLOAK_ADMIN", "admin")
KEYCLOAK_ADMIN_PASSWORD: str = os.environ.get("KEYCLOAK_ADMIN_PASSWORD", "admin")
TEST_USERNAME: str = os.environ.get("TEST_USERNAME", "testuser")
TEST_PASSWORD: str = os.environ.get("TEST_PASSWORD", "testpass")

POSTGRES_USER: str = os.environ.get("POSTGRES_USER", "alpha")
POSTGRES_DB: str = os.environ.get("POSTGRES_DB", "alpha_app")

COMPOSE_DIR: str = "/home/sc/alpha-lakehouse-platform"
COMPOSE_CMD: List[str] = [
    "docker", "compose",
    "--env-file", ".env",
    "-f", "infra/docker-compose.yml",
]

KAFKA_CONSUMER_GROUPS_CLI: str = "/opt/kafka/bin/kafka-consumer-groups.sh"
KAFKA_BOOTSTRAP_SERVER: str = "localhost:9092"
KAFKA_GROUP: str = "simulation-workers"
KAFKA_TOPICS: Tuple[str, ...] = ("simulation.jobs.created", "submission.jobs")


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


def doc_kafka_lag() -> Dict[str, int]:
    cmd = [
        "exec", "-T", "kafka",
        KAFKA_CONSUMER_GROUPS_CLI,
        "--bootstrap-server", KAFKA_BOOTSTRAP_SERVER,
        "--describe", "--group", KAFKA_GROUP,
    ]
    r = run_compose_cmd(cmd, timeout=15.0)
    if r.returncode != 0:
        raise RuntimeError(f"Lỗi gọi kafka-consumer-groups.sh: {r.stderr.strip()}")

    lag_map: Dict[str, int] = {}
    for line in r.stdout.splitlines():
        line = line.strip()
        if not line or line.startswith("GROUP"):
            continue
        parts = line.split()
        if len(parts) >= 6 and parts[0] == KAFKA_GROUP:
            topic = parts[1]
            lag_str = parts[5]
            try:
                lag_val = int(lag_str)
            except ValueError:
                lag_val = 0
            lag_map[topic] = lag_map.get(topic, 0) + lag_val

    return lag_map


def dang_ky_user_moi_keycloak() -> Tuple[str, str]:
    reg_rand = random.randint(10000, 99999)
    reg_username = f"s1_smoke_{int(time.time())}_{reg_rand}"
    reg_email = f"{reg_username}@example.com"
    reg_password = f"SmokePass_{reg_rand}!"

    with httpx.Client(follow_redirects=True, timeout=HTTP_REQUEST_TIMEOUT_SECONDS) as kc_client:
        r_start = kc_client.get(f"{KEYCLOAK_URL}/oauth2/start")
        auth_url = str(r_start.url)

        if "login-actions/registration" not in auth_url:
            r_login = kc_client.get(auth_url)
            m_reg = re.search(r'href="([^"]*registration[^"]*)"', r_login.text)
            if not m_reg:
                raise RuntimeError("Không tìm thấy liên kết đăng ký (registration) trong trang đăng nhập Keycloak.")
            reg_url = m_reg.group(1).replace("&amp;", "&")
            if reg_url.startswith("/"):
                reg_url = KEYCLOAK_URL.rstrip("/") + reg_url
        else:
            reg_url = auth_url

        r_reg = kc_client.get(reg_url)
        m_act = re.search(r'action="([^"]*)"', r_reg.text)
        if not m_act:
            raise RuntimeError("Không tìm thấy thuộc tính action trong form đăng ký Keycloak.")
        action_url = m_act.group(1).replace("&amp;", "&")
        if action_url.startswith("/"):
            action_url = KEYCLOAK_URL.rstrip("/") + action_url

        post_data = {
            "firstName": "S1Smoke",
            "lastName": "User",
            "email": reg_email,
            "username": reg_username,
            "password": reg_password,
            "password-confirm": reg_password,
        }
        r_post = kc_client.post(action_url, data=post_data)

        if "VERIFY_EMAIL" in str(r_post.url) or "required-action" in str(r_post.url):
            run_compose_cmd([
                "exec", "-T", "keycloak", "/opt/keycloak/bin/kcadm.sh", "config", "credentials",
                "--server", "http://localhost:8080/auth",
                "--realm", "master",
                "--user", KEYCLOAK_ADMIN,
                "--password", KEYCLOAK_ADMIN_PASSWORD,
            ])
            res_uid = run_compose_cmd([
                "exec", "-T", "keycloak", "/opt/keycloak/bin/kcadm.sh", "get", "users",
                "-r", KEYCLOAK_REALM,
                "-q", f"username={reg_username}",
                "--fields", "id",
                "--format", "csv",
                "--noquotes",
            ])
            user_id = res_uid.stdout.strip()
            if not user_id:
                raise RuntimeError(f"Không tìm thấy ID của user mới '{reg_username}' trong Keycloak.")

            run_compose_cmd([
                "exec", "-T", "keycloak", "/opt/keycloak/bin/kcadm.sh", "update", f"users/{user_id}",
                "-r", KEYCLOAK_REALM,
                "-s", "emailVerified=true",
                "-s", "requiredActions=[]",
            ])

        return reg_username, reg_password


def dang_nhap_keycloak(username: str, password: str) -> str:
    token_endpoint = f"{KEYCLOAK_URL}/auth/realms/{KEYCLOAK_REALM}/protocol/openid-connect/token"
    r_tok = httpx.post(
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
    if r_tok.status_code != 200 or "access_token" not in r_tok.json():
        raise RuntimeError(
            f"Lấy access token cho user '{username}' thất bại: "
            f"HTTP {r_tok.status_code} - {r_tok.text[:200]}"
        )
    return r_tok.json()["access_token"]


def main() -> int:
    api_url = resolve_api_base_url()
    print("=================================================================")
    print("BẮT ĐẦU KỊCH BẢN NGHIỆM THU SỐNG S1 (s1_simulation_smoke.py)")
    print(f"API Base URL: {api_url}")
    print(f"Keycloak URL: {KEYCLOAK_URL} (realm: {KEYCLOAK_REALM})")
    print(f"Test User:    {TEST_USERNAME}")
    print("=================================================================")

    kiem_tra_ha_tang(api_url)

    print("\n--- Chuẩn bị danh tính mới qua Keycloak (chưa đăng nhập) ---")
    try:
        new_username, new_password = dang_ky_user_moi_keycloak()
        print(f"  Đã đăng ký trước danh tính mới: {new_username} (chưa đăng nhập)")
    except Exception as e:
        print(f"  THẤT BẠI: Không thể đăng ký user mới qua Keycloak: {e}")
        return 1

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

    print("\n--- BƯỚC 1: Lấy access token từ Keycloak (password grant) ---")
    token_url = f"{KEYCLOAK_URL}/auth/realms/{KEYCLOAK_REALM}/protocol/openid-connect/token"
    token = None
    try:
        resp_tok = httpx.post(
            token_url,
            data={
                "grant_type": "password",
                "client_id": KEYCLOAK_CLIENT_ID,
                "client_secret": KEYCLOAK_CLIENT_SECRET,
                "username": TEST_USERNAME,
                "password": TEST_PASSWORD,
                "scope": "openid",
            },
            timeout=HTTP_REQUEST_TIMEOUT_SECONDS,
        )
        if resp_tok.status_code == 200 and "access_token" in resp_tok.json():
            token = resp_tok.json()["access_token"]
            ghi_buoc("Bước 1", "Lấy token Keycloak (password grant)", "200/token", f"200 (len={len(token)})", True)
            print(f"  Thành công: HTTP 200, nhận được JWT access token ({len(token)} bytes).")
        else:
            ghi_buoc("Bước 1", "Lấy token Keycloak (password grant)", "200/token", f"{resp_tok.status_code}", False)
            print(f"  THẤT BẠI: HTTP {resp_tok.status_code} - {resp_tok.text[:200]}")
            return 1
    except Exception as e:
        ghi_buoc("Bước 1", "Lấy token Keycloak (password grant)", "200/token", f"ERR: {e}", False)
        print(f"  THẤT BẠI: Ngoại lệ khi gọi Keycloak token: {e}")
        return 1

    client = httpx.Client(
        base_url=api_url,
        headers={"Authorization": f"Bearer {token}"},
        timeout=HTTP_REQUEST_TIMEOUT_SECONDS,
    )

    print("\n--- BƯỚC 2: Tạo Alpha và POST /simulations/ ---")
    alpha_name = f"s1-smoke-{int(time.time())}-{random.randint(10000, 99999)}"
    try:
        resp_alpha = client.post("/alphas/", json={"name": alpha_name, "raw_code": "rank(close)"})
        if resp_alpha.status_code == 201:
            alpha_id = resp_alpha.json()["id"]
            ghi_buoc("Bước 2a", "Tạo alpha (POST /alphas/)", "201", f"201 (id={alpha_id})", True)
            print(f"  Tạo alpha thành công: id={alpha_id}, name={alpha_name}")
        else:
            ghi_buoc("Bước 2a", "Tạo alpha (POST /alphas/)", "201", f"{resp_alpha.status_code}", False)
            print(f"  THẤT BẠI khi tạo alpha: {resp_alpha.status_code} - {resp_alpha.text[:200]}")
            return 1
    except Exception as e:
        ghi_buoc("Bước 2a", "Tạo alpha (POST /alphas/)", "201", f"ERR: {e}", False)
        print(f"  THẤT BẠI: Ngoại lệ khi tạo alpha: {e}")
        return 1

    t_bat_dau_tao_run = time.monotonic()
    try:
        resp_run = client.post(
            "/simulations/",
            json={
                "alpha_id": alpha_id,
                "universe": "SP500",
                "start_date": "2019-01-01",
                "end_date": "2023-12-31",
            },
        )
        thoi_gian_tao_run = round(time.monotonic() - t_bat_dau_tao_run, 3)
        if resp_run.status_code == 201 and thoi_gian_tao_run < TAO_RUN_TIMEOUT_SECONDS:
            sim_id = resp_run.json()["id"]
            ghi_buoc(
                "Bước 2b",
                "Tạo run (POST /simulations/)",
                f"201 (<{TAO_RUN_TIMEOUT_SECONDS}s)",
                f"201 ({thoi_gian_tao_run}s, id={sim_id})",
                True,
            )
            print(f"  Tạo run thành công: HTTP 201 trong {thoi_gian_tao_run}s, simulation id={sim_id}")
        else:
            ghi_buoc(
                "Bước 2b",
                "Tạo run (POST /simulations/)",
                f"201 (<{TAO_RUN_TIMEOUT_SECONDS}s)",
                f"{resp_run.status_code} ({thoi_gian_tao_run}s)",
                False,
            )
            print(f"  THẤT BẠI: HTTP {resp_run.status_code} trong {thoi_gian_tao_run}s (vượt ngưỡng hoặc sai mã HTTP)")
            return 1
    except Exception as e:
        thoi_gian_tao_run = round(time.monotonic() - t_bat_dau_tao_run, 3)
        ghi_buoc("Bước 2b", "Tạo run (POST /simulations/)", f"201 (<{TAO_RUN_TIMEOUT_SECONDS}s)", f"ERR sau {thoi_gian_tao_run}s: {e}", False)
        print(f"  THẤT BẠI: Lỗi hoặc timeout khi POST /simulations/: {e}")
        return 1

    print("\n--- BƯỚC 2c (Hồi quy): Khẳng định đăng nhập/xác thực không bị chặn khi run đang chạy ---")
    print("  [LƯU Ý DỮ LIỆU] Bước 2c sử dụng danh tính MỚI TINH chưa từng đăng nhập để kích hoạt JIT provisioning (insert into users).")
    print("  [LƯU Ý DỮ LIỆU] Mỗi lần chạy sẽ để lại một dòng user mới trong 'research.users' (đây là cái giá phải trả để bước này có ý nghĩa, không xoá để bảo toàn DB).")
    try:
        new_token = dang_nhap_keycloak(new_username, new_password)
    except Exception as e:
        ghi_buoc(
            "Bước 2c",
            "Đăng nhập không bị chặn (GET /auth/me)",
            f"200 (<{AUTH_ME_TIMEOUT_SECONDS}s)",
            f"ERR đăng nhập: {e}",
            False,
        )
        print(f"  THẤT BẠI: Không thể đăng nhập lần đầu cho user mới '{new_username}' qua Keycloak: {e}")
        return 1

    t_bat_dau_me = time.monotonic()
    try:
        resp_me = httpx.get(
            f"{api_url}/auth/me",
            headers={"Authorization": f"Bearer {new_token}"},
            timeout=AUTH_ME_TIMEOUT_SECONDS,
        )
        thoi_gian_me = round(time.monotonic() - t_bat_dau_me, 3)

        sim_st = "unknown"
        try:
            r_st = client.get(f"/simulations/{sim_id}/status")
            if r_st.status_code == 200:
                sim_st = r_st.json().get("status", "unknown")
        except Exception:
            pass

        user_in_db = psql(f"select count(*) from research.users where username = '{new_username}';")

        if (
            resp_me.status_code == 200
            and thoi_gian_me < AUTH_ME_TIMEOUT_SECONDS
            and resp_me.json().get("username") == new_username
            and user_in_db == "1"
        ):
            ghi_buoc(
                "Bước 2c",
                "Đăng nhập không bị chặn (GET /auth/me)",
                f"200 (<{AUTH_ME_TIMEOUT_SECONDS}s)",
                f"200 ({thoi_gian_me}s)",
                True,
            )
            if sim_st == "completed":
                print(
                    f"  GET /auth/me thành công: HTTP 200 trong {thoi_gian_me}s "
                    f"(user={new_username}, run_status='completed' [CẢNH BÁO: run đã hoàn tất trước khi đo, phép đo yếu hơn dự định])"
                )
            else:
                print(f"  GET /auth/me thành công: HTTP 200 trong {thoi_gian_me}s (user={new_username}, run_status='{sim_st}')")
            print(f"  [LƯU Ý DỮ LIỆU] Xác nhận JIT provisioning thành công: đã tạo 1 dòng mới cho '{new_username}' trong research.users.")
        else:
            ly_do_fail = []
            if resp_me.status_code != 200:
                ly_do_fail.append(f"HTTP {resp_me.status_code}")
            if thoi_gian_me >= AUTH_ME_TIMEOUT_SECONDS:
                ly_do_fail.append(f"thời gian {thoi_gian_me}s >= {AUTH_ME_TIMEOUT_SECONDS}s")
            if resp_me.status_code == 200 and resp_me.json().get("username") != new_username:
                ly_do_fail.append(f"sai username ({resp_me.json().get('username')} != {new_username})")
            if user_in_db != "1":
                ly_do_fail.append(f"không tìm thấy user trong research.users (count={user_in_db})")
            msg_fail = ", ".join(ly_do_fail)

            ghi_buoc(
                "Bước 2c",
                "Đăng nhập không bị chặn (GET /auth/me)",
                f"200 (<{AUTH_ME_TIMEOUT_SECONDS}s)",
                f"{resp_me.status_code} ({thoi_gian_me}s)",
                False,
            )
            print(f"  THẤT BẠI: GET /auth/me thất bại ({msg_fail})")
            return 1
    except Exception as e:
        thoi_gian_me = round(time.monotonic() - t_bat_dau_me, 3)
        ghi_buoc(
            "Bước 2c",
            "Đăng nhập không bị chặn (GET /auth/me)",
            f"200 (<{AUTH_ME_TIMEOUT_SECONDS}s)",
            f"ERR: {e}",
            False,
        )
        print(f"  THẤT BẠI: Ngoại lệ khi gọi GET /auth/me: {e}")
        return 1

    print(f"\n--- BƯỚC 3: Thăm dò trạng thái simulation {sim_id} (trần {SIMULATION_TIMEOUT_SECONDS}s) ---")
    trang_thai_cuoi = None
    t_bat_dau_poll = time.monotonic()
    tong_vong = int(SIMULATION_TIMEOUT_SECONDS / POLL_INTERVAL_SECONDS)

    for i in range(tong_vong):
        time.sleep(POLL_INTERVAL_SECONDS)
        t_troi_qua = round(time.monotonic() - t_bat_dau_poll, 1)
        try:
            resp_st = client.get(f"/simulations/{sim_id}/status")
            if resp_st.status_code == 200:
                body_st = resp_st.json()
                trang_thai_cuoi = body_st.get("status")
                progress = body_st.get("progress")
                print(f"  t+{t_troi_qua}s: status={trang_thai_cuoi}, progress={progress}")
                if trang_thai_cuoi in ("completed", "failed", "cancelled"):
                    break
            else:
                print(f"  t+{t_troi_qua}s: Lỗi HTTP {resp_st.status_code} khi đọc status")
        except Exception as e:
            print(f"  t+{t_troi_qua}s: Ngoại lệ thăm dò status: {e}")

    thoi_gian_chay_sim = round(time.monotonic() - t_bat_dau_poll, 2)
    if trang_thai_cuoi == "completed":
        ghi_buoc(
            "Bước 3",
            "Chờ simulation kết thúc",
            f"completed (<{SIMULATION_TIMEOUT_SECONDS}s)",
            f"completed ({thoi_gian_chay_sim}s)",
            True,
        )
        print(f"  Simulation {sim_id} hoàn tất thành công (status='completed') sau {thoi_gian_chay_sim}s.")
    else:
        ghi_buoc(
            "Bước 3",
            "Chờ simulation kết thúc",
            f"completed (<{SIMULATION_TIMEOUT_SECONDS}s)",
            f"{trang_thai_cuoi} ({thoi_gian_chay_sim}s)",
            False,
        )
        print(f"  THẤT BẠI: Simulation {sim_id} không đạt 'completed' (trạng thái: {trang_thai_cuoi}). Log worker:")
        run_compose_cmd(["logs", "worker", "--tail", "50"])
        return 1

    print(f"\n--- BƯỚC 4: Đọc kết quả simulation (GET /simulations/{sim_id}/result) ---")
    try:
        resp_res = client.get(f"/simulations/{sim_id}/result")
        if resp_res.status_code == 200:
            body_res = resp_res.json()
            cac_truong_can = ("equity_curve", "daily_returns", "sharpe", "max_drawdown")
            thieu_truong = [t for t in cac_truong_can if t not in body_res or body_res[t] is None]
            eq_len = len(body_res.get("equity_curve", []))

            if not thieu_truong and eq_len > 0:
                ghi_buoc(
                    "Bước 4",
                    "Đọc kết quả simulation",
                    "200 + đủ 4 trường + len>0",
                    f"200 (equity_curve={eq_len} điểm)",
                    True,
                )
                print(f"  Đọc kết quả thành công: đủ 4 trường, equity_curve có {eq_len} điểm, sharpe={body_res.get('sharpe')}")
            else:
                ly_do = f"thiếu {thieu_truong}" if thieu_truong else "equity_curve rỗng"
                ghi_buoc("Bước 4", "Đọc kết quả simulation", "200 + đủ 4 trường + len>0", f"200 nhưng {ly_do}", False)
                print(f"  THẤT BẠI: Kết quả không hợp lệ: {ly_do}")
                return 1
        else:
            ghi_buoc("Bước 4", "Đọc kết quả simulation", "200", f"{resp_res.status_code}", False)
            print(f"  THẤT BẠI: GET /result trả mã HTTP {resp_res.status_code} - {resp_res.text[:200]}")
            return 1
    except Exception as e:
        ghi_buoc("Bước 4", "Đọc kết quả simulation", "200", f"ERR: {e}", False)
        print(f"  THẤT BẠI: Ngoại lệ khi đọc kết quả: {e}")
        return 1

    print(f"\n--- BƯỚC 5: Kiểm tra LAG của consumer group simulation-workers (trần {KAFKA_LAG_TIMEOUT_SECONDS}s) ---")
    t_bat_dau_lag = time.monotonic()
    lag_created = -1
    lag_sub = -1
    lag_dat_chuan = False

    while True:
        try:
            lag_map = doc_kafka_lag()
            lag_created = lag_map.get("simulation.jobs.created", -1)
            lag_sub = lag_map.get("submission.jobs", -1)
            t_troi_qua_lag = round(time.monotonic() - t_bat_dau_lag, 1)
            print(f"  t+{t_troi_qua_lag}s: simulation.jobs.created={lag_created}, submission.jobs={lag_sub}")

            if lag_created == 0 and lag_sub == 0:
                lag_dat_chuan = True
                break
        except Exception as e:
            t_troi_qua_lag = round(time.monotonic() - t_bat_dau_lag, 1)
            print(f"  t+{t_troi_qua_lag}s: Ngoại lệ khi đọc Kafka LAG: {e}")

        if time.monotonic() - t_bat_dau_lag >= KAFKA_LAG_TIMEOUT_SECONDS:
            break
        time.sleep(KAFKA_LAG_POLL_INTERVAL_SECONDS)

    thoi_gian_cho_lag = round(time.monotonic() - t_bat_dau_lag, 2)
    if lag_dat_chuan:
        ghi_buoc(
            "Bước 5",
            "Kafka LAG consumer group",
            "LAG 0 (cả 2 topic)",
            f"LAG 0 (created={lag_created}, sub={lag_sub})",
            True,
        )
        print(f"  Khẳng định LAG 0 thành công trên cả hai topic sau {thoi_gian_cho_lag}s.")
    else:
        ghi_buoc(
            "Bước 5",
            "Kafka LAG consumer group",
            "LAG 0 (cả 2 topic)",
            f"created={lag_created}, sub={lag_sub}",
            False,
        )
        print(
            f"  THẤT BẠI: Hết trần {KAFKA_LAG_TIMEOUT_SECONDS}s mà LAG vẫn > 0 "
            f"(simulation.jobs.created={lag_created}, submission.jobs={lag_sub})"
        )

    print("\n--- BƯỚC 6: Kiểm tra session Postgres treo (idle in transaction > 30s) ---")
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
    print("BẢNG TÓM TẮT SỐ ĐO NGHIỆM THU SỐNG S1")
    print("==========================================================================================")
    print(f"{'Bước':<10} | {'Mô tả':<38} | {'Kỳ vọng':<22} | {'Đo được':<22} | {'Kết quả':<8}")
    print("-" * 110)
    for b in ket_qua_cac_buoc:
        print(f"{b['buoc']:<10} | {b['mo_ta']:<38} | {b['ky_vong']:<22} | {b['do_duoc']:<22} | {b['ket_qua']:<8}")
    print("==========================================================================================")

    if co_loi:
        print("\nKẾT QUẢ NGHIỆM THU: THẤT BẠI (FAIL) - CÓ BƯỚC KHÔNG ĐẠT TIÊU CHÍ")
        return 1
    else:
        print("\nKẾT QUẢ NGHIỆM THU: TẤT CẢ ĐẠT YÊU CẦU (PASS)")
        print("S1 NGHIỆM THU: ĐẠT")
        return 0


if __name__ == "__main__":
    sys.exit(main())
