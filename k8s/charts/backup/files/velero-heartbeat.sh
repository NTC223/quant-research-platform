#!/bin/sh
set -eu

now="${NOW:-$(date +%s)}"
max_age="${MAX_AGE_SECONDS:-93600}"
schedule="${SCHEDULE_NAME:-velero-daily}"
expected="${EXPECTED_VOLUMES:-3}"

latest=$(kubectl get backups.velero.io -n "${NAMESPACE}" -l "velero.io/schedule-name=${schedule}" -o json \
  | jq -r '[.items[] | select(.status.completionTimestamp != null)]
           | sort_by(.metadata.creationTimestamp) | last
           | if . == null then "" else "\(.status.phase) \(.status.completionTimestamp | fromdateiso8601) \(.metadata.name)" end')

if [ -z "$latest" ]; then
  echo "velero-heartbeat: chưa có bản ${schedule} nào xong"
  exit 1
fi

phase="${latest%% *}"
rest="${latest#* }"
done_at="${rest%% *}"
name="${rest#* }"
age=$((now - done_at))

if [ "$phase" != "Completed" ]; then
  echo "velero-heartbeat: bản mới nhất phase=${phase} -- không ping"
  exit 1
fi
if [ "$age" -gt "$max_age" ]; then
  echo "velero-heartbeat: bản Completed mới nhất đã ${age}s (> ${max_age}s) -- không ping"
  exit 1
fi

volumes=$(kubectl get podvolumebackups.velero.io -n "${NAMESPACE}" -l "velero.io/backup-name=${name}" -o json \
  | jq '[.items[] | select(.status.phase == "Completed")] | length')
if [ "$volumes" -lt "$expected" ]; then
  echo "velero-heartbeat: ${name} chỉ có ${volumes}/${expected} volume Completed (vault-0 chưa restart sau helm upgrade? hook/annotation?) -- không ping"
  exit 1
fi

curl -fsS -m 10 --retry 3 "${VELERO_PING_URL}" > /dev/null
echo "velero-heartbeat: ping ok (${name}: Completed ${age}s trước, ${volumes} volume)"
