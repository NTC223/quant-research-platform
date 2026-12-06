#!/usr/bin/env bash
set -uo pipefail

OUT=${1:?usage: e2e_sampler.sh <out.csv>}
INTERVAL=${SAMPLER_INTERVAL:-15}
KAFKA_POD=${KAFKA_POD:-my-cluster-my-cluster-dev-0}
KAFKA_CONF=/tmp/e2e-metrics.$$.$(date +%s).properties
KAFKA_TOPIC=simulation.jobs.created
KAFKA_GROUP=simulation-workers

echo "ts,desired_replicas,ready_replicas,queued,running,kafka_lag" > "$OUT"

KAFKA_OK=0
cleanup_kafka_conf() { # best effort: xoá file mật khẩu khỏi pod broker; lỗi thì bỏ qua
  [ "$KAFKA_OK" = 1 ] || [ "${KAFKA_CONF_WRITTEN:-0}" = 1 ] || return 0
  timeout 20 kubectl -n data exec "$KAFKA_POD" -- rm -f "$KAFKA_CONF" >/dev/null 2>&1 || true
}
trap cleanup_kafka_conf EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
setup_kafka() {
  local pw
  pw=$(kubectl -n data get secret alpha-metrics-user -o jsonpath='{.data.password}' 2>/dev/null | base64 -d 2>/dev/null) || return 1
  [ -n "$pw" ] || return 1
  case "$pw" in *\\*|*\"*) echo "e2e_sampler: mật khẩu alpha-metrics-user chứa \\ hoặc \" -- không dựng được JAAS, kafka_lag để trống" >&2; return 1 ;; esac
  KAFKA_CONF_WRITTEN=1
  printf 'security.protocol=SASL_PLAINTEXT\nsasl.mechanism=SCRAM-SHA-512\nsasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required username="alpha-metrics-user" password="%s";\n' "$pw" |
    timeout 30 kubectl -n data exec -i "$KAFKA_POD" -- sh -c "umask 077; cat > $KAFKA_CONF" >/dev/null 2>&1
}
setup_kafka && KAFKA_OK=1 || echo "e2e_sampler: không dựng được cấu hình Kafka -- kafka_lag để trống" >&2

queue_counts() { # -> "<queued> <running>" hoặc rỗng
  local out
  out=$(timeout 30 kubectl -n platform exec -i postgres-0 -c postgres -- sh -c 'psql -U "$POSTGRES_USER" -d alpha_app -tA' 2>/dev/null <<'SQL'
select coalesce(sum((status = 'queued')::int), 0) || ' ' || coalesce(sum((status = 'running')::int), 0)
from research.alpha_runs
where status in ('queued', 'running') and created_at > now() - interval '45 minutes'
SQL
  ) || return 0
  tr -d '\r' <<< "$out" | grep -E '^[0-9]+ [0-9]+$' | head -1
}

kafka_lag() { # tổng LAG của group trên topic; rỗng nếu lỗi
  [ "$KAFKA_OK" = 1 ] || return 0
  timeout 40 kubectl -n data exec "$KAFKA_POD" -- /opt/kafka/bin/kafka-consumer-groups.sh \
    --bootstrap-server localhost:9092 --describe --group "$KAFKA_GROUP" --command-config "$KAFKA_CONF" 2>/dev/null |
    awk -v t="$KAFKA_TOPIC" '$2 == t && $6 ~ /^[0-9]+$/ {s += $6; n++} END {if (n) print s}' || true
}

while true; do
  ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)
  dr=$(timeout 20 kubectl -n platform get deploy alpha-worker -o jsonpath='{.spec.replicas}{" "}{.status.readyReplicas}' 2>/dev/null || true)
  desired=${dr%% *}
  ready=""
  [[ "$dr" == *" "* ]] && ready=${dr#* }
  if [ -n "$dr" ]; then ready=${ready:-0}; else desired=""; ready=""; fi
  q=$(queue_counts || true)
  queued=${q%% *}
  running=""
  [ -n "$q" ] && running=${q#* }
  lag=$(kafka_lag || true)
  echo "$ts,$desired,$ready,$queued,$running,$lag" >> "$OUT"
  sleep "$INTERVAL"
done
