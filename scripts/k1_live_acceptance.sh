#!/usr/bin/env bash

set -euo pipefail

COOKIE_JAR=$(mktemp)
cleanup() {
    rm -f "${COOKIE_JAR}"
}
trap cleanup EXIT

BASE_URL="${BASE_URL:-http://localhost:8080}"
KEYCLOAK_ADMIN="${KEYCLOAK_ADMIN:-admin}"
KEYCLOAK_ADMIN_PASSWORD="${KEYCLOAK_ADMIN_PASSWORD:?KEYCLOAK_ADMIN_PASSWORD is required}"
KEYCLOAK_REALM="${KEYCLOAK_REALM:-data-platform}"
TEST_USERNAME="${TEST_USERNAME:-testuser}"
TEST_PASSWORD="${TEST_PASSWORD:-testpass}"
TEST_EMAIL="${TEST_EMAIL:-testuser@example.com}"
POSTGRES_USER="${POSTGRES_USER:-alpha}"
POSTGRES_DB="${POSTGRES_DB:-alpha_app}"
COMPOSE_CMD="docker compose --env-file .env -f infra/docker-compose.yml"

echo "================================================================="
echo "BẮT ĐẦU KỊCH BẢN NGHIỆM THU SỐNG K1 (k1_live_acceptance.sh)"
echo "Base URL: ${BASE_URL}"
echo "Test User: ${TEST_USERNAME} (${TEST_EMAIL})"
echo "================================================================="

STEP1_STATUS="CHƯA_CHẠY"
STEP2_STATUS="CHƯA_CHẠY"
STEP3_STATUS="CHƯA_CHẠY"
STEP4_STATUS="CHƯA_CHẠY"
STEP5_STATUS="CHƯA_CHẠY"
STEP6_STATUS="CHƯA_CHẠY"

echo ""
echo "--- BƯỚC 1: Cấu hình user thử trong Keycloak realm '${KEYCLOAK_REALM}' ---"

$COMPOSE_CMD exec -T keycloak /opt/keycloak/bin/kcadm.sh config credentials \
    --server http://localhost:8080/auth \
    --realm master \
    --user "${KEYCLOAK_ADMIN}" \
    --password "${KEYCLOAK_ADMIN_PASSWORD}"

EXISTING_USERS=$($COMPOSE_CMD exec -T keycloak /opt/keycloak/bin/kcadm.sh get users \
    -r "${KEYCLOAK_REALM}" \
    -q username="${TEST_USERNAME}" \
    --fields id --format csv --noquotes)

if [ -z "${EXISTING_USERS}" ]; then
    echo "Tạo mới user '${TEST_USERNAME}'..."
    $COMPOSE_CMD exec -T keycloak /opt/keycloak/bin/kcadm.sh create users \
        -r "${KEYCLOAK_REALM}" \
        -s username="${TEST_USERNAME}" \
        -s enabled=true \
        -s email="${TEST_EMAIL}" \
        -s emailVerified=true
else
    echo "User '${TEST_USERNAME}' đã tồn tại, dùng lại tài khoản."
fi

$COMPOSE_CMD exec -T keycloak /opt/keycloak/bin/kcadm.sh set-password \
    -r "${KEYCLOAK_REALM}" \
    --username "${TEST_USERNAME}" \
    --new-password "${TEST_PASSWORD}"

STEP1_STATUS="200"
echo "Bước 1 hoàn thành thành công."

echo ""
echo "--- BƯỚC 2: GET endpoint authorization & bóc form action URL ---"

START_HEADERS=$(curl -s -i -c "${COOKIE_JAR}" -b "${COOKIE_JAR}" "${BASE_URL}/oauth2/start")
AUTH_URL=$(echo "${START_HEADERS}" | grep -i '^Location:' | tr -d '\r' | awk '{print $2}' || true)

if [ -z "${AUTH_URL}" ]; then
    echo "Cảnh báo: Không nhận được Location từ /oauth2/start, dùng authorization URL trực tiếp."
    AUTH_URL="${BASE_URL}/auth/realms/${KEYCLOAK_REALM}/protocol/openid-connect/auth?approval_prompt=force&client_id=alpha-web&redirect_uri=${BASE_URL}/oauth2/callback&response_type=code&scope=openid+email+profile"
fi

echo "Authorization URL: ${AUTH_URL}"

LOGIN_HTML_RESP=$(curl -s -w "\n%{http_code}" -c "${COOKIE_JAR}" -b "${COOKIE_JAR}" "${AUTH_URL}")
LOGIN_HTTP_CODE=$(echo "${LOGIN_HTML_RESP}" | tail -n 1)
LOGIN_HTML=$(echo "${LOGIN_HTML_RESP}" | sed '$d')

if [ "${LOGIN_HTTP_CODE}" != "200" ]; then
    echo "LỖI: GET authorization endpoint trả mã HTTP ${LOGIN_HTTP_CODE}"
    STEP2_STATUS="${LOGIN_HTTP_CODE}"
else
    ACTION_URL=$(echo "${LOGIN_HTML}" | grep -o 'action="[^"]*"' | head -n 1 | sed 's/action="//;s/"$//' | sed 's/&amp;/\&/g' || true)
    if [ -n "${ACTION_URL}" ]; then
        echo "Bóc được Action URL: ${ACTION_URL}"
        STEP2_STATUS="200"
    else
        echo "LỖI: Không tìm thấy thuộc tính action trong form đăng nhập HTML."
        STEP2_STATUS="PARSE_ERROR"
    fi
fi

echo ""
echo "--- BƯỚC 3: POST thông tin đăng nhập & theo chuyển hướng về /oauth2/callback ---"

if [ "${STEP2_STATUS}" = "200" ] && [ -n "${ACTION_URL:-}" ]; then
    POST_OUTPUT=$(curl -s -w "\n%{http_code}\n%{url_effective}" -L \
        -c "${COOKIE_JAR}" -b "${COOKIE_JAR}" \
        --data-urlencode "username=${TEST_USERNAME}" \
        --data-urlencode "password=${TEST_PASSWORD}" \
        "${ACTION_URL}")

    STEP3_STATUS=$(echo "${POST_OUTPUT}" | tail -n 2 | head -n 1)
    FINAL_CALLBACK_URL=$(echo "${POST_OUTPUT}" | tail -n 1)
    echo "Mã trạng thái sau chuỗi chuyển hướng: ${STEP3_STATUS}"
    echo "URL chặng cuối: ${FINAL_CALLBACK_URL}"
else
    echo "Bỏ qua Bước 3 do Bước 2 không lấy được action URL."
    STEP3_STATUS="SKIPPED"
fi

echo ""
echo "--- BƯỚC 4: GET /api/v1/auth/me với cùng cookie jar ---"

ME_OUTPUT=$(curl -s -w "\n%{http_code}" -c "${COOKIE_JAR}" -b "${COOKIE_JAR}" "${BASE_URL}/api/v1/auth/me")
STEP4_STATUS=$(echo "${ME_OUTPUT}" | tail -n 1)
ME_BODY=$(echo "${ME_OUTPUT}" | sed '$d')

echo "Mã trạng thái HTTP: ${STEP4_STATUS}"
echo "Body phản hồi:"
echo "${ME_BODY}"

echo ""
echo "--- BƯỚC 5: Đếm users có keycloak_id IS NULL trong PostgreSQL ---"

NULL_COUNT_RAW=$($COMPOSE_CMD exec -T postgres psql -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" -t -A \
    -c "select count(*) from research.users where keycloak_id is null;" || true)
STEP5_COUNT=$(echo "${NULL_COUNT_RAW}" | tr -d '[:space:]')

echo "Số lượng user có keycloak_id is null: ${STEP5_COUNT}"

echo ""
echo "--- BƯỚC 6: Luồng TỰ ĐĂNG KÝ bằng curl & kiểm tra phiên thật ---"

REG_COOKIE_JAR=$(mktemp)
REG_RAND=$(( RANDOM % 90000 + 10000 ))
REG_USERNAME="reg_test_${REG_RAND}"
REG_EMAIL="${REG_USERNAME}@example.com"
REG_PASSWORD="RegPass_${REG_RAND}!"
REG_USER_ID=""

echo "Tài khoản đăng ký thử: ${REG_USERNAME} (${REG_EMAIL})"

REG_START_HEADERS=$(curl -s -i -c "${REG_COOKIE_JAR}" -b "${REG_COOKIE_JAR}" "${BASE_URL}/oauth2/start")
REG_AUTH_URL=$(echo "${REG_START_HEADERS}" | grep -i '^Location:' | tr -d '\r' | awk '{print $2}' || true)
if [ -z "${REG_AUTH_URL}" ]; then
    REG_AUTH_URL="${BASE_URL}/auth/realms/${KEYCLOAK_REALM}/protocol/openid-connect/auth?approval_prompt=force&client_id=alpha-web&redirect_uri=${BASE_URL}/oauth2/callback&response_type=code&scope=openid+email+profile"
fi

REG_LOGIN_HTML=$(curl -s -c "${REG_COOKIE_JAR}" -b "${REG_COOKIE_JAR}" "${REG_AUTH_URL}")
REG_PAGE_HREF=$(echo "${REG_LOGIN_HTML}" | grep -o 'href="[^"]*registration[^"]*"' | head -n 1 | sed 's/href="//;s/"$//' | sed 's/&amp;/\&/g' || true)

if [ -z "${REG_PAGE_HREF}" ]; then
    echo "LỖI: Không tìm thấy liên kết đăng ký (registration) trong trang đăng nhập."
    STEP6_STATUS="NO_REG_LINK"
else
    if [[ "${REG_PAGE_HREF}" =~ ^/ ]]; then
        REG_PAGE_URL="${BASE_URL}${REG_PAGE_HREF}"
    else
        REG_PAGE_URL="${REG_PAGE_HREF}"
    fi
    echo "URL trang đăng ký: ${REG_PAGE_URL}"

    REG_PAGE_HTML=$(curl -s -c "${REG_COOKIE_JAR}" -b "${REG_COOKIE_JAR}" "${REG_PAGE_URL}")
    REG_ACTION_URL=$(echo "${REG_PAGE_HTML}" | grep -o 'action="[^"]*"' | head -n 1 | sed 's/action="//;s/"$//' | sed 's/&amp;/\&/g' || true)

    if [ -z "${REG_ACTION_URL}" ]; then
        echo "LỖI: Không bóc được action URL từ form đăng ký."
        STEP6_STATUS="NO_ACTION_URL"
    else
        if [[ "${REG_ACTION_URL}" =~ ^/ ]]; then
            REG_ACTION_URL="${BASE_URL}${REG_ACTION_URL}"
        fi
        echo "Action URL đăng ký: ${REG_ACTION_URL}"

        POST_REG_OUTPUT=$(curl -s -w "\n%{http_code}\n%{url_effective}" -L \
            -c "${REG_COOKIE_JAR}" -b "${REG_COOKIE_JAR}" \
            --data-urlencode "firstName=Reg" \
            --data-urlencode "lastName=Test" \
            --data-urlencode "email=${REG_EMAIL}" \
            --data-urlencode "username=${REG_USERNAME}" \
            --data-urlencode "password=${REG_PASSWORD}" \
            --data-urlencode "password-confirm=${REG_PASSWORD}" \
            "${REG_ACTION_URL}")

        REG_FINAL_URL=$(echo "${POST_REG_OUTPUT}" | tail -n 1)
        REG_POST_CODE=$(echo "${POST_REG_OUTPUT}" | tail -n 2 | head -n 1)
        echo "Mã trạng thái sau POST đăng ký: ${REG_POST_CODE}"
        echo "URL sau POST: ${REG_FINAL_URL}"

        if echo "${REG_FINAL_URL}" | grep -q 'required-action.*VERIFY_EMAIL'; then
            echo "Keycloak dừng ở required-action VERIFY_EMAIL. Mô phỏng xác minh email qua kcadm..."
            REG_USER_ID=$($COMPOSE_CMD exec -T keycloak /opt/keycloak/bin/kcadm.sh get users \
                -r "${KEYCLOAK_REALM}" -q username="${REG_USERNAME}" --fields id --format csv --noquotes || true)
            if [ -n "${REG_USER_ID}" ]; then
                $COMPOSE_CMD exec -T keycloak /opt/keycloak/bin/kcadm.sh update "users/${REG_USER_ID}" \
                    -r "${KEYCLOAK_REALM}" -s emailVerified=true -s 'requiredActions=[]'
                FOLLOW_REG_OUTPUT=$(curl -s -w "\n%{http_code}\n%{url_effective}" -L \
                    -c "${REG_COOKIE_JAR}" -b "${REG_COOKIE_JAR}" \
                    "${REG_FINAL_URL}")
                REG_FINAL_URL=$(echo "${FOLLOW_REG_OUTPUT}" | tail -n 1)
                REG_POST_CODE=$(echo "${FOLLOW_REG_OUTPUT}" | tail -n 2 | head -n 1)
                echo "URL sau xác minh email: ${REG_FINAL_URL} (code: ${REG_POST_CODE})"
            fi
        fi

        REG_HAS_SESSION_COOKIE="NO"
        if grep -q -E '\b_oauth2_proxy(_[0-9]+)?\b' "${REG_COOKIE_JAR}"; then
            REG_HAS_SESSION_COOKIE="YES"
        fi

        REG_NOT_IN_KEYCLOAK="NO"
        if [ -n "${REG_FINAL_URL:-}" ] && [[ "${REG_FINAL_URL}" != *"/login-actions/"* ]]; then
            REG_NOT_IN_KEYCLOAK="YES"
        fi

        REG_ME_OUTPUT=$(curl -s -w "\n%{http_code}" -c "${REG_COOKIE_JAR}" -b "${REG_COOKIE_JAR}" "${BASE_URL}/api/v1/auth/me")
        REG_ME_STATUS=$(echo "${REG_ME_OUTPUT}" | tail -n 1)
        REG_ME_BODY=$(echo "${REG_ME_OUTPUT}" | sed '$d')

        echo "GET /api/v1/auth/me status: ${REG_ME_STATUS}"
        echo "Body: ${REG_ME_BODY}"

        REG_ME_USERNAME_MATCH="NO"
        if [ "${REG_ME_STATUS}" = "200" ] && echo "${REG_ME_BODY}" | grep -q "\"username\":\"${REG_USERNAME}\""; then
            REG_ME_USERNAME_MATCH="YES"
        fi

        if { [ "${REG_POST_CODE}" = "200" ] || [ "${REG_POST_CODE}" = "302" ]; } && \
           [ "${REG_HAS_SESSION_COOKIE}" = "YES" ] && \
           [ "${REG_NOT_IN_KEYCLOAK}" = "YES" ] && \
           [ "${REG_ME_STATUS}" = "200" ] && \
           [ "${REG_ME_USERNAME_MATCH}" = "YES" ]; then
            STEP6_STATUS="PASS"
        else
            STEP6_STATUS="FAIL"
        fi

        if [ -z "${REG_USER_ID}" ]; then
            REG_USER_ID=$($COMPOSE_CMD exec -T keycloak /opt/keycloak/bin/kcadm.sh get users \
                -r "${KEYCLOAK_REALM}" -q username="${REG_USERNAME}" --fields id --format csv --noquotes || true)
        fi
        if [ -n "${REG_USER_ID}" ]; then
            echo "Dọn dẹp user thử nghiệm '${REG_USERNAME}' (ID: ${REG_USER_ID})..."
            $COMPOSE_CMD exec -T keycloak /opt/keycloak/bin/kcadm.sh delete "users/${REG_USER_ID}" -r "${KEYCLOAK_REALM}" || true
        fi
    fi
fi
rm -f "${REG_COOKIE_JAR}"

echo ""
echo "================================================================="
echo "BẢNG TÓM TẮT SỐ ĐO NGHIỆM THU SỐNG K1"
echo "================================================================="
printf "%-10s | %-35s | %-12s | %-12s | %-8s\n" "Bước" "Mô tả" "Kỳ vọng" "Đo được" "Kết quả"
printf -- "--------------------------------------------------------------------------------------\n"

if [ "${STEP1_STATUS}" = "200" ]; then S1_RES="PASS"; else S1_RES="FAIL"; fi
printf "%-10s | %-35s | %-12s | %-12s | %-8s\n" "Bước 1" "Cấu hình user Keycloak" "200/OK" "${STEP1_STATUS}" "${S1_RES}"

if [ "${STEP2_STATUS}" = "200" ]; then S2_RES="PASS"; else S2_RES="FAIL"; fi
printf "%-10s | %-35s | %-12s | %-12s | %-8s\n" "Bước 2" "GET auth & bóc form action" "200" "${STEP2_STATUS}" "${S2_RES}"

HAS_SESSION_COOKIE="NO"
if grep -q -E '\b_oauth2_proxy(_[0-9]+)?\b' "${COOKIE_JAR}"; then
    HAS_SESSION_COOKIE="YES"
fi

NOT_IN_KEYCLOAK_LOGIN="NO"
if [ -n "${FINAL_CALLBACK_URL:-}" ] && [[ "${FINAL_CALLBACK_URL}" != *"/login-actions/"* ]]; then
    NOT_IN_KEYCLOAK_LOGIN="YES"
fi

if { [ "${STEP3_STATUS}" = "200" ] || [ "${STEP3_STATUS}" = "302" ]; } && \
   [ "${HAS_SESSION_COOKIE}" = "YES" ] && \
   [ "${NOT_IN_KEYCLOAK_LOGIN}" = "YES" ]; then
    S3_RES="PASS"
else
    S3_RES="FAIL"
fi
printf "%-10s | %-35s | %-12s | %-12s | %-8s\n" "Bước 3" "POST login & callback session" "200/302" "${STEP3_STATUS}" "${S3_RES}"

ME_USERNAME_MATCH="NO"
if [ "${STEP4_STATUS}" = "200" ] && echo "${ME_BODY}" | grep -q "\"username\":\"${TEST_USERNAME}\""; then
    S4_RES="PASS"
    ME_USERNAME_MATCH="YES"
else
    S4_RES="FAIL"
fi
printf "%-10s | %-35s | %-12s | %-12s | %-8s\n" "Bước 4" "GET /api/v1/auth/me (200+user)" "200" "${STEP4_STATUS}" "${S4_RES}"

if [ "${STEP5_COUNT}" = "0" ]; then S5_RES="PASS"; else S5_RES="FAIL"; fi
printf "%-10s | %-35s | %-12s | %-12s | %-8s\n" "Bước 5" "count(keycloak_id is null)" "0" "${STEP5_COUNT}" "${S5_RES}"

if [ "${STEP6_STATUS}" = "PASS" ]; then S6_RES="PASS"; else S6_RES="FAIL"; fi
printf "%-10s | %-35s | %-12s | %-12s | %-8s\n" "Bước 6" "Tự đăng ký & phiên /auth/me" "PASS" "${STEP6_STATUS}" "${S6_RES}"

echo "================================================================="

if [ "${STEP4_STATUS}" = "200" ] && [ "${ME_USERNAME_MATCH}" = "YES" ] && [ "${STEP5_COUNT}" = "0" ] && [ "${STEP6_STATUS}" = "PASS" ]; then
    echo "KẾT QUẢ NGHIỆM THU: TẤT CẢ ĐẠT YÊU CẦU (PASS)"
    exit 0
else
    echo "KẾT QUẢ NGHIỆM THU: THẤT BẠI (FAIL) - CÓ BƯỚC KHÔNG ĐẠT TIÊU CHÍ"
    exit 1
fi
