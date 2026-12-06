#!/usr/bin/env bash
set -euo pipefail

C="${POSTGRES_CONTAINER:-postgres}"
U="alpha"
SRC_DB="alpha_app"
DST_DB="alpha_app_v2check"
MIG_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../infra/postgres/migrations" && pwd)"

if [[ "${1:-}" == "--write-full-spec" ]]; then
    FULL_SPEC_FILE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../docs/superpowers/specs" && pwd)/2026-11-09-postgres-schema-v2-full.sql"
    echo "== Ghi full spec dump từ ddl_check vào $FULL_SPEC_FILE"
    docker exec "$C" pg_dump -U "$U" -d ddl_check --schema-only --no-owner \
        -n research -n pool -n auth -n community > "$FULL_SPEC_FILE"
    echo "Đã ghi $(wc -l < "$FULL_SPEC_FILE") dòng vào $FULL_SPEC_FILE."
    exit 0
fi

cleanup() {
    echo "Dọn dẹp DB tạm $DST_DB..."
    docker exec "$C" psql -U "$U" -d postgres -qc "DROP DATABASE IF EXISTS $DST_DB;" || true
}
trap cleanup EXIT INT TERM

echo "== [1/5] Khởi tạo DB tạm $DST_DB"
docker exec "$C" psql -U "$U" -d postgres -v ON_ERROR_STOP=1 -qc "DROP DATABASE IF EXISTS $DST_DB;" -c "CREATE DATABASE $DST_DB;"

echo "== [2/5] pg_dump $SRC_DB -> restore $DST_DB"
docker exec "$C" pg_dump -U "$U" --no-owner "$SRC_DB" | docker exec -i "$C" psql -U "$U" -d "$DST_DB" -v ON_ERROR_STOP=1 -q

echo "== [3/5] Thu thập số dòng bảng nguồn trước khi migrate"
declare -A SRC_COUNTS
SRC_TABLES=(
    "research.alphas_version"
    "research.alphas"
    "research.alpha_runs"
    "research.backtest_info"
    "research.pool_alpha_stop_params"
    "research.community_posts"
    "research.community_topics"
    "research.community_comments"
    "research.community_post_votes"
    "research.community_comment_votes"
    "research.challenge_points"
    "research.help_categories"
    "research.help_articles"
    "research.support_requests"
    "research.support_request_comments"
    "research.support_request_attachments"
    "research.users"
    "research.web_staff"
    "research.web_staff_audit"
    "research.alpha_health"
    "research.pool_night"
    "research.pool_night_batch"
    "research.pool_night_node"
    "research.pool_alpha_target"
    "research.alpha_tracking"
    "research.pool_alpha_cusum"
    "research.alpha_ranking"
    "research.mega_alpha_run"
    "research.mega_alpha_target"
    "research.mega_alpha_tracking"
)

for t in "${SRC_TABLES[@]}"; do
    c=$(docker exec "$C" psql -U "$U" -d "$DST_DB" -tAc "SELECT count(*) FROM $t;" 2>/dev/null || echo "N/A")
    SRC_COUNTS["$t"]="$c"
done

echo "== [4/5] Chạy lần lượt các migration 2026-11-1?-v2-*.sql"
for f in "$MIG_DIR"/2026-11-1?-v2-*.sql; do
    echo "Applying $(basename "$f")..."
    docker exec -i "$C" psql -U "$U" -d "$DST_DB" -v ON_ERROR_STOP=1 -q < "$f"
done

echo "== [5/5] In số dòng của mỗi bảng v2 cạnh số dòng nguồn"
printf "%-38s | %-8s | %-38s | %-8s\n" "Bảng v2" "Dòng v2" "Bảng nguồn" "Dòng nguồn"
printf "%-38s-+-%-8s-+-%-38s-+-%-8s\n" "--------------------------------------" "--------" "--------------------------------------" "--------"

V2_PAIRS=(
    "research.alpha:research.alphas_version"
    "research.alpha_tag:research.alphas"
    "research.alpha_runs:research.alpha_runs"
    "research.alpha_health:research.alpha_health"
    "research.run_result:research.backtest_info"
    "research.self_correlation_check:research.self_correlation_check"
    "research.alpha_submission:research.alpha_legacy_state (backfilled)"
    "pool.member:research.pool_alpha_stop_params"
    "pool.night:research.pool_night"
    "pool.night_run:(new table)"
    "pool.night_alpha:(new table)"
    "pool.night_batch:research.pool_night_batch"
    "pool.night_batch_alpha:(new table)"
    "pool.night_batch_node:(new table)"
    "pool.night_node:research.pool_night_node"
    "pool.alpha_target:research.pool_alpha_target"
    "pool.alpha_tracking:research.alpha_tracking"
    "pool.alpha_cusum:research.pool_alpha_cusum"
    "pool.alpha_ranking:research.alpha_ranking"
    "pool.mega_alpha_run:research.mega_alpha_run"
    "pool.mega_alpha_target:research.mega_alpha_target"
    "pool.mega_alpha_tracking:research.mega_alpha_tracking"
    "auth.users:research.users"
    "auth.user_profiles:research.user_profiles"
    "auth.web_staff:research.web_staff"
    "auth.web_staff_audit:research.web_staff_audit"
    "community.topics:research.community_topics"
    "community.posts:research.community_posts"
    "community.comments:research.community_comments"
    "community.post_votes:research.community_post_votes"
    "community.comment_votes:research.community_comment_votes"
    "community.challenge_points:research.challenge_points"
    "community.help_categories:research.help_categories"
    "community.help_articles:research.help_articles"
    "community.support_requests:research.support_requests"
    "community.support_request_comments:research.support_request_comments"
    "community.support_request_attachments:research.support_request_attachments"
)

for pair in "${V2_PAIRS[@]}"; do
    v2_tbl="${pair%%:*}"
    src_tbl="${pair##*:}"
    v2_cnt=$(docker exec "$C" psql -U "$U" -d "$DST_DB" -tAc "SELECT count(*) FROM $v2_tbl;" 2>/dev/null || echo "ERROR")
    src_cnt="${SRC_COUNTS[$src_tbl]:-N/A}"
    printf "%-38s | %-8s | %-38s | %-8s\n" "$v2_tbl" "$v2_cnt" "$src_tbl" "$src_cnt"
done

echo ""
echo "== So sánh schema của $DST_DB với ddl_check"

QUERY_COLS="
SELECT
    c.table_schema,
    c.table_name,
    c.column_name,
    c.data_type,
    c.is_nullable
FROM information_schema.columns c
JOIN pg_class cls ON cls.relname = c.table_name
JOIN pg_namespace ns ON ns.oid = cls.relnamespace AND ns.nspname = c.table_schema
WHERE c.table_schema IN ('research', 'pool', 'auth', 'community')
  AND NOT cls.relispartition
  AND c.table_name <> 'v_partition_sizes'
ORDER BY c.table_schema, c.table_name, c.column_name;
"
COLS_CHECK=$(docker exec "$C" psql -U "$U" -d ddl_check -tAc "$QUERY_COLS")
COLS_MIG=$(docker exec "$C" psql -U "$U" -d "$DST_DB" -tAc "$QUERY_COLS")

if [ "$COLS_CHECK" = "$COLS_MIG" ]; then
    echo "1. information_schema.columns khớp 100%!"
else
    echo "LỆCH CỘT information_schema:"
    diff -u <(echo "$COLS_CHECK") <(echo "$COLS_MIG") || true
    exit 1
fi

QUERY_UNIQUES="
SELECT
    n.nspname,
    c.relname,
    pg_get_constraintdef(con.oid)
FROM pg_constraint con
JOIN pg_class c ON c.oid = con.conrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE con.contype = 'u'
  AND n.nspname IN ('research', 'pool', 'auth', 'community')
  AND NOT c.relispartition
UNION
SELECT
    n.nspname,
    c.relname,
    pg_get_indexdef(i.indexrelid)
FROM pg_index i
JOIN pg_class c ON c.oid = i.indrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_constraint con ON con.conindid = i.indexrelid
WHERE i.indisunique
  AND con.oid IS NULL
  AND NOT i.indisprimary
  AND n.nspname IN ('research', 'pool', 'auth', 'community')
  AND NOT c.relispartition
ORDER BY 1, 2, 3;
"
UNIQ_CHECK=$(docker exec "$C" psql -U "$U" -d ddl_check -tAc "$QUERY_UNIQUES")
UNIQ_MIG=$(docker exec "$C" psql -U "$U" -d "$DST_DB" -tAc "$QUERY_UNIQUES")

if [ "$UNIQ_CHECK" = "$UNIQ_MIG" ]; then
    echo "2. UNIQUE constraints và unique indexes khớp 100% (không có index thừa)!"
else
    echo "LỆCH UNIQUE CONSTRAINTS / INDEXES:"
    diff -u <(echo "$UNIQ_CHECK") <(echo "$UNIQ_MIG") || true
    exit 1
fi

QUERY_FKS="
SELECT
    src_ns.nspname,
    src_cls.relname,
    array_to_string(ARRAY(
        SELECT att.attname
        FROM unnest(con.conkey) WITH ORDINALITY AS u(attnum, ord)
        JOIN pg_attribute att ON att.attrelid = con.conrelid AND att.attnum = u.attnum
        ORDER BY u.ord
    ), ','),
    tgt_ns.nspname,
    tgt_cls.relname,
    array_to_string(ARRAY(
        SELECT att.attname
        FROM unnest(con.confkey) WITH ORDINALITY AS u(attnum, ord)
        JOIN pg_attribute att ON att.attrelid = con.confrelid AND att.attnum = u.attnum
        ORDER BY u.ord
    ), ',')
FROM pg_constraint con
JOIN pg_class src_cls ON src_cls.oid = con.conrelid
JOIN pg_namespace src_ns ON src_ns.oid = src_cls.relnamespace
JOIN pg_class tgt_cls ON tgt_cls.oid = con.confrelid
JOIN pg_namespace tgt_ns ON tgt_ns.oid = tgt_cls.relnamespace
WHERE con.contype = 'f'
  AND src_ns.nspname IN ('research', 'pool', 'auth', 'community')
  AND NOT src_cls.relispartition
  AND NOT tgt_cls.relispartition
  AND con.conparentid = 0
ORDER BY 1, 2, 3, 4, 5, 6;
"
FKS_CHECK=$(docker exec "$C" psql -U "$U" -d ddl_check -tAc "$QUERY_FKS")
FKS_MIG=$(docker exec "$C" psql -U "$U" -d "$DST_DB" -tAc "$QUERY_FKS")

if [ "$FKS_CHECK" = "$FKS_MIG" ]; then
    echo "3. Foreign Keys khớp 100%!"
else
    echo "LỆCH FOREIGN KEYS:"
    diff -u <(echo "$FKS_CHECK") <(echo "$FKS_MIG") || true
    exit 1
fi

QUERY_INDEXES="
SELECT
    pi.schemaname || '.' || pi.tablename || ' ' || substring(pi.indexdef from 'USING .*')
FROM pg_indexes pi
JOIN pg_class c ON c.relname = pi.tablename
JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = pi.schemaname
WHERE pi.schemaname IN ('research', 'pool', 'auth', 'community')
  AND c.oid NOT IN (SELECT inhrelid FROM pg_inherits)
ORDER BY 1;
"
INDEX_CHECK=$(docker exec "$C" psql -U "$U" -d ddl_check -tAc "$QUERY_INDEXES")
INDEX_MIG=$(docker exec "$C" psql -U "$U" -d "$DST_DB" -tAc "$QUERY_INDEXES")

if [ "$INDEX_CHECK" = "$INDEX_MIG" ]; then
    echo "4. TẤT CẢ indexes khớp 100%!"
else
    echo "LỆCH INDEXES:"
    diff -u <(echo "$INDEX_CHECK") <(echo "$INDEX_MIG") || true
    exit 1
fi

echo ""
echo "TẤT CẢ SCHEMA ĐỐI CHIẾU GIỮA BẢN SAO VÀ DDL_CHECK KHỚP 100%!"
