#!/usr/bin/env bash
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
LT=$(cd "$HERE/.." && pwd)

die() { echo "run.sh: $*" >&2; exit 2; }

SCENARIO=${1:-}
TARGET=${2:-}
CONFIRM=${3:-}

case "$SCENARIO" in smoke|ceiling|coldstart|e2e) ;; *) die "scenario phải là smoke|ceiling|coldstart|e2e" ;; esac
case "$TARGET" in pod|service|ingress) ;; *) die "target phải là pod|service|ingress" ;; esac
[ -n "${LOADTEST_PASSWORD:-}" ] || die "LOADTEST_PASSWORD rỗng (mật khẩu chung của user loadtest-NNN)"
if [ "$SCENARIO" = coldstart ]; then
  [ "$TARGET" = service ] || die "coldstart chỉ chạy với target service"
  [ "$CONFIRM" = --confirm-rollout ] || die "coldstart cần --confirm-rollout (người dùng thật thấy cửa sổ rollout)"
fi
if [ "$SCENARIO" = e2e ]; then
  [ "$TARGET" = service ] || die "e2e chỉ chạy với target service"
fi

export E2E_LEVELS=${E2E_LEVELS:-1,3,6,10}
export E2E_STAGE_SECONDS=${E2E_STAGE_SECONDS:-1800}
[[ "$E2E_LEVELS" =~ ^[0-9]+(,[0-9]+)*$ ]] || die "E2E_LEVELS phải là danh sách số cách bằng dấu phẩy (đang: $E2E_LEVELS)"
[[ "$E2E_STAGE_SECONDS" =~ ^[0-9]+$ ]] && [ "$E2E_STAGE_SECONDS" -ge 60 ] ||
  die "E2E_STAGE_SECONDS phải là số >= 60 (đang: $E2E_STAGE_SECONDS)"
if [ "$SCENARIO" = e2e ] && [ -z "${USERS:-}" ]; then
  USERS=$(tr ',' '\n' <<< "$E2E_LEVELS" | sort -n | tail -1)
fi
export USERS=${USERS:-50}
[[ "$USERS" =~ ^[0-9]+$ ]] && [ "$USERS" -ge 1 ] && [ "$USERS" -le 999 ] || die "USERS phải là số 1..999 (đang: $USERS)"

if [ "$SCENARIO" = e2e ]; then
  _prev=0
  IFS=, read -ra _levels <<< "$E2E_LEVELS"
  for l in "${_levels[@]}"; do
    [ "$l" -gt "$_prev" ] || die "E2E_LEVELS phải tăng ngặt, mỗi mức >= 1 (đang: $E2E_LEVELS)"
    _prev=$l
  done
  [ "$_prev" -le "$USERS" ] || die "mức cao nhất $_prev > USERS=$USERS: hai VU sẽ dùng chung một user"
fi
STEP_SECONDS=${STEP_SECONDS:-120}
MAX_RPS=${MAX_RPS:-400}
export MAX_VUS=${MAX_VUS:-500}
export COLDSTART_RPS=${COLDSTART_RPS:-5}
export K6_IMAGE=${K6_IMAGE:-grafana/k6:0.54.0}
export EXCLUDE_ENDPOINTS=${EXCLUDE_ENDPOINTS:-}
export STEP_SECONDS

RATES_IN=${RATES:-10,20,40,80,160,320}
RATES=""
IFS=, read -ra _rates <<< "$RATES_IN"
for r in "${_rates[@]}"; do
  [[ "$r" =~ ^[0-9]+$ ]] || die "RATES có giá trị không phải số: $r"
  if [ "$r" -le "$MAX_RPS" ]; then RATES="${RATES:+$RATES,}$r"; fi
done
[ -n "$RATES" ] || die "không còn nấc nào sau khi lọc RATES theo MAX_RPS=$MAX_RPS"
export RATES

API_NS=platform
API_SELECTOR=app.kubernetes.io/name=api
PROM=(kubectl -n monitoring exec prometheus-alpha-monitoring-kube-prom-prometheus-0 -c prometheus --
      promtool query instant -o json http://localhost:9090)

if [ "$SCENARIO" = e2e ]; then
  n_alpha=$(kubectl -n "$API_NS" exec postgres-0 -- sh -c "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -tAc \"select count(*) from research.alpha a join auth.users u on u.id = a.user_id where u.username ~ '^loadtest-[0-9]{3}\\$' and u.email like '%@loadtest.local'\"" 2>/dev/null || true)
  n_alpha=$(tr -d '[:space:]' <<< "$n_alpha")
  if ! [[ "$n_alpha" =~ ^[0-9]+$ ]]; then
    echo "run.sh: không đếm được alpha của user loadtest (psql trả: '${n_alpha}') -- dừng" >&2
    exit 1
  fi
  if [ "$n_alpha" -gt 0 ]; then
    echo "run.sh: user loadtest còn $n_alpha alpha từ lần chạy trước -- dọn bằng cleanup.sh rồi chạy lại" >&2
    exit 1
  fi
fi

TS=$(date -u +%Y%m%d-%H%M%S)
RUN_DIR="${LOADTEST_RESULTS_DIR:-$LT/results}/$TS-$SCENARIO-$TARGET-u$USERS"
mkdir -p "$RUN_DIR"
TMP=$(mktemp -d)
SAMPLER_PID=""
CG_PID=""
E2E_SAMPLER_PID=""
CURRENT_JOB=""
cleanup_tmp() {
  [ -n "$SAMPLER_PID" ] && kill "$SAMPLER_PID" 2>/dev/null || true
  [ -n "$E2E_SAMPLER_PID" ] && kill "$E2E_SAMPLER_PID" 2>/dev/null || true
  [ -n "$CG_PID" ] && kill "$CG_PID" 2>/dev/null || true
  if [ -n "$CURRENT_JOB" ]; then
    echo "run.sh: dừng Job k6 $CURRENT_JOB" >&2
    kubectl -n loadtest delete job "$CURRENT_JOB" --ignore-not-found --wait=false >/dev/null 2>&1 || true
  fi
  rm -rf "$TMP"
}
trap cleanup_tmp EXIT
trap 'exit 130' INT TERM

now() { date -u +%Y-%m-%dT%H:%M:%SZ; }

psql_api() {
  kubectl -n "$API_NS" exec postgres-0 -- sh -c "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -tAc \"$1\""
}

count_rows() {
  local n t=$1
  [[ "$t" == *.* ]] || t="research.$t"
  if n=$(psql_api "select count(*) from $t" 2>/dev/null); then echo "$n"; else echo null; fi
}

api_restarts() {
  local out
  out=$(kubectl -n "$API_NS" get pods -l "$API_SELECTOR" \
    -o jsonpath='{range .items[*]}{.status.containerStatuses[0].restartCount}{"\n"}{end}' 2>/dev/null) ||
    { echo null; return; }
  awk '{s += $1} END {print s + 0}' <<< "$out"
}

setup_cluster() {
  local client_id client_secret
  client_id=$(kubectl -n auth get secret oauth2-proxy-client-secret -o jsonpath='{.data.client-id}' | base64 -d || true)
  client_secret=$(kubectl -n auth get secret oauth2-proxy-client-secret -o jsonpath='{.data.client-secret}' | base64 -d || true)
  if [ -z "$client_id" ] || [ -z "$client_secret" ]; then
    echo "run.sh: không đọc được client id/secret của alpha-web (Secret auth/oauth2-proxy-client-secret)" >&2
    exit 1
  fi
  kubectl apply -f "$LT/k8s/namespace.yaml" -f "$LT/k8s/netpol.yaml" >/dev/null
  local envf="$TMP/creds.env"
  (
    umask 077
    {
      echo "LOADTEST_PASSWORD=$LOADTEST_PASSWORD"
      echo "CLIENT_ID=$client_id"
      echo "CLIENT_SECRET=$client_secret"
    } > "$envf"
  )
  kubectl -n loadtest create secret generic loadtest-creds --from-env-file="$envf" --dry-run=client -o yaml |
    kubectl apply -f - >/dev/null
  kubectl -n loadtest create configmap k6-scripts \
    --from-file="$LT/k6/smoke.js" --from-file="$LT/k6/ceiling.js" --from-file="$LT/k6/coldstart.js" \
    --from-file="$LT/k6/e2e_simulate.js" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  kubectl -n loadtest create configmap k6-lib \
    --from-file="$LT/k6/lib/auth.js" --from-file="$LT/k6/lib/workload.js" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
}

TARGET_POD=""
resolve_target() {
  export TARGET_HOST=""
  case "$TARGET" in
    pod)
      read -r TARGET_POD ip < <(kubectl -n "$API_NS" get pods -l "$API_SELECTOR" \
        --field-selector=status.phase=Running \
        -o jsonpath='{.items[0].metadata.name} {.items[0].status.podIP}{"\n"}')
      [ -n "${ip:-}" ] || { echo "run.sh: không có pod API Running" >&2; exit 1; }
      export TARGET_URL="http://$ip:8000"
      ;;
    service) export TARGET_URL="http://api-service.platform.svc.cluster.local:8000" ;;
    ingress)
      export TARGET_URL="http://ingress-nginx-controller.ingress-nginx.svc.cluster.local"
      export TARGET_HOST="alpha.sunstack.org"
      ;;
  esac
}

JOB_POD=""
start_job() { # $1=job name, $2=script, $3=activeDeadlineSeconds
  export JOB_NAME=$1 K6_SCRIPT=$2 ACTIVE_DEADLINE_SECONDS=$3
  CURRENT_JOB=$1
  envsubst '${JOB_NAME} ${K6_IMAGE} ${K6_SCRIPT} ${TARGET_URL} ${TARGET_HOST} ${USERS} ${RATES} ${STEP_SECONDS} ${MAX_VUS} ${COLDSTART_RPS} ${EXCLUDE_ENDPOINTS} ${E2E_LEVELS} ${E2E_STAGE_SECONDS} ${ACTIVE_DEADLINE_SECONDS}' \
    < "$LT/k8s/job.yaml" | kubectl apply -f - >/dev/null
  local i reason phase
  for i in $(seq 1 60); do
    JOB_POD=$(kubectl -n loadtest get pods -l "job-name=$1" -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)
    if [ -n "$JOB_POD" ]; then
      reason=$(kubectl -n loadtest get pod "$JOB_POD" \
        -o jsonpath='{.status.containerStatuses[0].state.waiting.reason}' 2>/dev/null || true)
      case "$reason" in
        ErrImagePull|ImagePullBackOff)
          echo "run.sh: image $K6_IMAGE không kéo được ($reason) -- mirror vào registry, xem README" >&2
          exit 1 ;;
      esac
      phase=$(kubectl -n loadtest get pod "$JOB_POD" -o jsonpath='{.status.phase}' 2>/dev/null || true)
      case "$phase" in Running|Succeeded|Failed) return 0 ;; esac
    fi
    sleep 5
  done
  echo "run.sh: pod của Job $1 không chạy sau 300 s" >&2
  exit 1
}

wait_job() { # $1=job name, $2=timeout s
  local waited=0 st
  while [ "$waited" -lt "$2" ]; do
    st=$(kubectl -n loadtest get job "$1" -o jsonpath='{.status.succeeded}/{.status.failed}')
    case "$st" in 1/*|*/1) return 0 ;; esac
    sleep 10
    waited=$((waited + 10))
  done
  echo "run.sh: Job $1 quá $2 s" >&2
  return 1
}

collect_job() { # $1=job name, $2=out dir
  kubectl -n loadtest logs "job/$1" > "$2/k6.log" 2>&1 || true
  sed -n '/^===K6_SUMMARY_BEGIN===$/,/^===K6_SUMMARY_END===$/p' "$2/k6.log" | sed '1d;$d' > "$2/summary.json"
  if [ ! -s "$2/summary.json" ]; then
    local why
    why=$(kubectl -n loadtest get pods -l "job-name=$1" \
      -o jsonpath='{.items[0].status.containerStatuses[0].state.terminated.reason}' 2>/dev/null || true)
    echo "run.sh: không có summary k6 trong log Job $1 (container kết thúc: ${why:-không rõ}) -- xem $2/k6.log" >&2
    return 1
  fi
}

job_ok() { [ "$(kubectl -n loadtest get job "$1" -o jsonpath='{.status.succeeded}')" = 1 ]; }

prom_max() { # $1=promql -> số hoặc null
  local out
  out=$("${PROM[@]}" --time="$FINISHED_AT" "$1" 2>/dev/null) || { echo null; return; }
  python3 -c 'import json,sys
r = json.loads(sys.stdin.read() or "[]")
print(r[0]["value"][1] if r else "null")' <<< "$out" 2>/dev/null || echo null
}

CG_READ='if [ -f /sys/fs/cgroup/cpu.stat ]; then
  u=$(awk "/^usage_usec/{print \$2*1000}" /sys/fs/cgroup/cpu.stat); f=/sys/fs/cgroup/cpu.stat
else u=$(cat /sys/fs/cgroup/cpuacct/cpuacct.usage); f=/sys/fs/cgroup/cpu/cpu.stat; fi
echo "$(date +%s.%N) $u $(awk "/^nr_periods/{p=\$2} /^nr_throttled/{t=\$2} END{print p, t}" $f)"'
cg_sampler() {
  local p line
  while true; do
    for p in $(kubectl -n "$API_NS" get pods -l "$API_SELECTOR" --field-selector=status.phase=Running \
               -o jsonpath='{.items[*].metadata.name}' 2>/dev/null); do
      line=$(kubectl -n "$API_NS" exec "$p" -c api -- sh -c "$CG_READ" 2>/dev/null) &&
        read -r t rest <<< "$line" && echo "$t $p $rest" >> "$TMP/cgroup"
    done
    sleep 5
  done
}

pg_sampler() { # mẫu số kết nối Postgres mỗi 15 s (không có postgres-exporter)
  local ips in_list
  while true; do
    ips=$(kubectl -n "$API_NS" get pods -l "$API_SELECTOR" -o jsonpath='{.items[*].status.podIP}' 2>/dev/null || true)
    in_list=$(for ip in $ips; do printf "'%s'," "$ip"; done)
    in_list=${in_list%,}
    psql_api "select (select count(*) from pg_stat_activity where host(client_addr) in (${in_list:-''})),
                     (select count(*) from pg_stat_activity)" 2>/dev/null | tr '|' ' ' >> "$TMP/pg_conn" || true
    sleep 15
  done
}

write_meta() { # $1=dir $2=scenario $3=smoke_passed $4=job pod
  local node
  node=$(kubectl -n loadtest get pod "$4" -o jsonpath='{.spec.nodeName}' 2>/dev/null || echo "")
  python3 - "$1/meta.json" <<EOF
import json, sys
json.dump({
    "scenario": "$2", "target": "$TARGET", "target_url": "$TARGET_URL", "target_pod": "$TARGET_POD",
    "users": $USERS, "step_seconds": $STEP_SECONDS, "rates": "$RATES", "k6_node": "$node", "max_vus": $MAX_VUS,
    "started_at": "${STARTED_AT:-}", "finished_at": "${FINISHED_AT:-}",
    "scenario_started_at": "${SCENARIO_T0:-}" or None, "rollout_at": "${ROLLOUT_AT:-}" or None,
    "excluded_endpoints": "$EXCLUDE_ENDPOINTS",
    "smoke_passed": $3,
}, open(sys.argv[1], "w"), indent=2)
EOF
}

setup_cluster
resolve_target

SMOKE_DIR="$RUN_DIR"
[ "$SCENARIO" = smoke ] || SMOKE_DIR="$RUN_DIR/smoke"
mkdir -p "$SMOKE_DIR"
SMOKE_JOB="k6-smoke-$TARGET-$(date +%s)"
STARTED_AT=$(now)
start_job "$SMOKE_JOB" smoke.js $((300 + 900))
wait_job "$SMOKE_JOB" 300
FINISHED_AT=$(now)
collect_job "$SMOKE_JOB" "$SMOKE_DIR" || exit 1
SMOKE_OK=False
job_ok "$SMOKE_JOB" && SMOKE_OK=True
write_meta "$SMOKE_DIR" smoke "$SMOKE_OK" "$JOB_POD"
echo '{}' > "$SMOKE_DIR/server.json"
python3 "$HERE/loadtest_report.py" "$SMOKE_DIR" >/dev/null
kubectl -n loadtest delete job "$SMOKE_JOB" --ignore-not-found >/dev/null
CURRENT_JOB=""
grep -E '^(time=.*)?.*(SMOKE_|TOKEN_FAIL)' "$SMOKE_DIR/k6.log" | sed 's/^/  /' || true
if [ "$SMOKE_OK" != True ]; then
  echo "run.sh: smoke ĐỎ trên target $TARGET -- dừng. Báo cáo: $SMOKE_DIR/report.md" >&2
  exit 1
fi
if [ "$SCENARIO" = smoke ]; then
  echo "$SMOKE_DIR/report.md"
  exit 0
fi

N_RATES=$(tr ',' '\n' <<< "$RATES" | wc -l)
N_LEVELS=$(tr ',' '\n' <<< "$E2E_LEVELS" | wc -l)
if [ "$SCENARIO" = ceiling ]; then
  TIMEOUT=$((60 + N_RATES * STEP_SECONDS + 300))
elif [ "$SCENARIO" = e2e ]; then
  TIMEOUT=$((N_LEVELS * E2E_STAGE_SECONDS + 960 + 300))
else
  TIMEOUT=$((360 + 300))
fi

ROW_JSON=$(printf '{"users": %s, "alphas": %s, "alpha_runs": %s, "community_posts": %s}' \
  "$(count_rows auth.users)" "$(count_rows alpha)" "$(count_rows alpha_runs)" "$(count_rows community_posts)")
RESTARTS_BEFORE=$(api_restarts)
OLD_PODS=$(kubectl -n "$API_NS" get pods -l "$API_SELECTOR" -o jsonpath='{.items[*].metadata.name}' || true)

pg_sampler &
SAMPLER_PID=$!
cg_sampler &
CG_PID=$!
if [ "$SCENARIO" = e2e ]; then
  bash "$HERE/e2e_sampler.sh" "$RUN_DIR/samples.csv" &
  E2E_SAMPLER_PID=$!
fi

MAIN_JOB="k6-$SCENARIO-$TARGET-$(date +%s)"
STARTED_AT=$(now)
MAIN_SCRIPT="$SCENARIO.js"
[ "$SCENARIO" = e2e ] && MAIN_SCRIPT=e2e_simulate.js
start_job "$MAIN_JOB" "$MAIN_SCRIPT" $((TIMEOUT + 900))

SCENARIO_T0=""
ROLLOUT_AT=""
if [ "$SCENARIO" = coldstart ]; then
  for _ in $(seq 1 60); do
    SCENARIO_T0=$(kubectl -n loadtest logs "$JOB_POD" 2>/dev/null | grep -oE 'COLDSTART_T0 [0-9T:.Z-]+' |
      head -1 | cut -d' ' -f2 || true)
    [ -n "$SCENARIO_T0" ] && break
    sleep 2
  done
  [ -n "$SCENARIO_T0" ] || { echo "run.sh: không thấy COLDSTART_T0 trong log k6" >&2; exit 1; }
  sleep 120
  ROLLOUT_AT=$(now)
  echo "run.sh: rollout restart deploy/api-deployment lúc $ROLLOUT_AT"
  kubectl -n "$API_NS" rollout restart deploy/api-deployment >/dev/null
fi

wait_job "$MAIN_JOB" "$TIMEOUT" || true
FINISHED_AT=$(now)
kill "$SAMPLER_PID" "$CG_PID" ${E2E_SAMPLER_PID:+"$E2E_SAMPLER_PID"} 2>/dev/null || true
SAMPLER_PID=""
CG_PID=""
E2E_SAMPLER_PID=""
collect_job "$MAIN_JOB" "$RUN_DIR" || exit 1
if [ "$SCENARIO" = ceiling ]; then
  SCENARIO_T0=$(grep -oE 'CEILING_T0 [0-9T:.Z-]+' "$RUN_DIR/k6.log" | head -1 | cut -d' ' -f2 || true)
fi
write_meta "$RUN_DIR" "$SCENARIO" True "$JOB_POD"

DUR=$(( $(date -d "$FINISHED_AT" +%s) - $(date -d "$STARTED_AT" +%s) ))
SEL='namespace="platform",pod=~"api-deployment-.*"'
CG_JSON=$( [ -s "$TMP/cgroup" ] && python3 "$HERE/cgroup_stats.py" "$TMP/cgroup" ||
  echo '{"api_cpu_cores_max": null, "api_throttled_ratio_max": null}')
cp "$TMP/cgroup" "$RUN_DIR/cgroup_samples.txt" 2>/dev/null || true
CPU=$(python3 -c 'import json,sys; v=json.loads(sys.argv[1])["api_cpu_cores_max"]; print("null" if v is None else v)' "$CG_JSON")
THR=$(python3 -c 'import json,sys; v=json.loads(sys.argv[1])["api_throttled_ratio_max"]; print("null" if v is None else v)' "$CG_JSON")
MEM=$(prom_max "max_over_time(max(sum by (pod) (container_memory_working_set_bytes{$SEL,container=\"\"}))[${DUR}s:30s])")
PG_MAX=$( [ -s "$TMP/pg_conn" ] && awk 'NF==2 && $1>m {m=$1} END {print (m=="" ? "null" : m)}' "$TMP/pg_conn" || echo null)
PG_TOTAL_MAX=$( [ -s "$TMP/pg_conn" ] && awk 'NF==2 && $2>m {m=$2} END {print (m=="" ? "null" : m)}' "$TMP/pg_conn" || echo null)
RESTARTS_AFTER=$(api_restarts)
NOW_PODS=$(kubectl -n "$API_NS" get pods -l "$API_SELECTOR" -o jsonpath='{.items[*].metadata.name}' || true)
PODS_REPLACED=false
if [ "$(tr ' ' '\n' <<< "$OLD_PODS" | sort)" != "$(tr ' ' '\n' <<< "$NOW_PODS" | sort)" ]; then
  PODS_REPLACED=true
fi
if [ -n "$TARGET_POD" ]; then
  case " $NOW_PODS " in *" $TARGET_POD "*) ;; *) PODS_REPLACED=true ;; esac
fi

NEW_STARTED="[]"
if [ "$SCENARIO" = coldstart ]; then
  starts=()
  for p in $(kubectl -n "$API_NS" get pods -l "$API_SELECTOR" -o jsonpath='{.items[*].metadata.name}'); do
    case " $OLD_PODS " in *" $p "*) continue ;; esac
    t=$(kubectl -n "$API_NS" logs "$p" 2>/dev/null | grep -m1 '"application.started"' |
      python3 -c 'import json,sys; print(json.loads(sys.stdin.read())["timestamp"])' 2>/dev/null || true)
    [ -n "$t" ] && starts+=("\"$p: $t\"")
  done
  NEW_STARTED="[$(IFS=,; echo "${starts[*]:-}")]"
fi

cat > "$RUN_DIR/server.json" <<EOF
{
  "api_restarts_before": $RESTARTS_BEFORE,
  "api_restarts_after": $RESTARTS_AFTER,
  "api_pods_replaced": $PODS_REPLACED,
  "row_counts": $ROW_JSON,
  "pg_connections_max": ${PG_MAX:-null},
  "pg_connections_total_max": ${PG_TOTAL_MAX:-null},
  "api_cpu_cores_max": $CPU,
  "api_throttled_ratio_max": $THR,
  "api_mem_bytes_max": $MEM,
  "new_pod_started_at": $NEW_STARTED
}
EOF

if [ "$SCENARIO" = e2e ]; then
  kubectl -n "$API_NS" exec -i postgres-0 -c postgres -- sh -c 'psql -q -U "$POSTGRES_USER" -d alpha_app' > "$RUN_DIR/runs.csv" 2>/dev/null <<SQL || echo "run.sh: không xuất được runs.csv" >&2
copy (
  select r.id, r.status,
         to_char(r.created_at at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') as created_at,
         to_char(r.started_at at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') as started_at,
         to_char(r.ended_at at time zone 'utc', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') as ended_at
  from research.alpha_runs r
  join research.alpha a on a.id = r.alpha_id
  join auth.users u on u.id = a.user_id
  where u.username ~ '^loadtest-[0-9]{3}\$' and u.email like '%@loadtest.local'
    and r.created_at >= '$STARTED_AT'::timestamptz and r.created_at <= '$FINISHED_AT'::timestamptz
  order by r.created_at
) to stdout with csv header
SQL
  python3 "$HERE/e2e_report.py" --runs "$RUN_DIR/runs.csv" --samples "$RUN_DIR/samples.csv" \
    --k6-log "$RUN_DIR/k6.log" --summary "$RUN_DIR/summary.json" --out "$RUN_DIR/report.md" \
    --stage-seconds "$E2E_STAGE_SECONDS" --run-end "$FINISHED_AT" || echo "run.sh: e2e_report.py lỗi" >&2
else
  python3 "$HERE/loadtest_report.py" "$RUN_DIR" >/dev/null
fi
kubectl -n loadtest delete job "$MAIN_JOB" --ignore-not-found >/dev/null
CURRENT_JOB=""
echo "$RUN_DIR/report.md"
