#!/usr/bin/env bash
set -euo pipefail

PART="${1:-all}"
KUBECTL="${KUBECTL:-kubectl}"
NS="backup-drill"
VNS="${NS_VELERO:-velero}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REG="${REGISTRY:-192.168.145.90:5000}"
BUCKET="${S3_BUCKET:-sunstack-k8s-backup-7f3b}"
REGION="${S3_REGION:-ap-southeast-1}"
SCHEDULE="${SCHEDULE_NAME:-velero-daily}"
STAMP="$(date -u +%Y%m%d%H%M%S)"
FAILS=0
LAST_BACKUP=""

report() {
  echo "DRILL $1: $2"
  case "$2" in PASS*) ;; *) FAILS=$((FAILS + 1)) ;; esac
}

cleanup() {
  if [ "${DRILL_KEEP:-0}" = "1" ]; then
    echo "drill: DRILL_KEEP=1 -- giữ namespace $NS" >&2
    return 0
  fi
  $KUBECTL delete namespace "$NS" --ignore-not-found --wait=true --timeout=300s >/dev/null 2>&1 \
    || echo "cảnh báo: namespace $NS chưa xoá xong -- kiểm lại bằng kubectl get ns $NS" >&2
}
trap cleanup EXIT

ensure_ns() {
  $KUBECTL get namespace "$NS" >/dev/null 2>&1 || $KUBECTL create namespace "$NS" >/dev/null
  if ! $KUBECTL -n "$NS" get secret regcred >/dev/null 2>&1; then
    $KUBECTL -n platform get secret regcred -o json | python3 -c '
import json, sys
s = json.load(sys.stdin)
s["metadata"] = {"name": "regcred"}
print(json.dumps(s))' | $KUBECTL -n "$NS" apply -f - >/dev/null
  fi
}

velero() {
  local pod
  pod=$($KUBECTL -n "$VNS" get pod -l name=velero -o jsonpath='{.items[0].metadata.name}')
  $KUBECTL -n "$VNS" exec "$pod" -c velero -- /velero "$@"
}

latest_backup() {
  $KUBECTL -n "$VNS" get backups.velero.io -l "velero.io/schedule-name=${SCHEDULE}" -o json | python3 -c '
import json, sys
items = [b for b in json.load(sys.stdin)["items"] if b.get("status", {}).get("phase") == "Completed"]
items.sort(key=lambda b: b["metadata"]["creationTimestamp"])
print(items[-1]["metadata"]["name"] if items else "")'
}

drill_etcd() {
  if [ -z "${DRILL_AWS_ACCESS_KEY_ID:-}" ] || [ -z "${DRILL_AWS_SECRET_ACCESS_KEY:-}" ]; then
    report etcd "FAIL thiếu DRILL_AWS_ACCESS_KEY_ID/DRILL_AWS_SECRET_ACCESS_KEY (khoá đọc etcd/*)"
    return
  fi
  ensure_ns
  printf 'AWS_ACCESS_KEY_ID=%s\nAWS_SECRET_ACCESS_KEY=%s\n' "$DRILL_AWS_ACCESS_KEY_ID" "$DRILL_AWS_SECRET_ACCESS_KEY" \
    | $KUBECTL -n "$NS" create secret generic drill-aws --from-env-file=/dev/stdin >/dev/null
  $KUBECTL -n "$NS" apply -f - >/dev/null <<YAML
apiVersion: v1
kind: Pod
metadata:
  name: drill-etcd
spec:
  restartPolicy: Never
  activeDeadlineSeconds: 900
  imagePullSecrets: [{name: regcred}]
  nodeSelector: {alpha.sunstack.org/site: lan}
  initContainers:
    - name: fetch
      image: ${REG}/docker.io/amazon/aws-cli:2.37.6
      envFrom: [{secretRef: {name: drill-aws}}]
      env: [{name: AWS_DEFAULT_REGION, value: "${REGION}"}]
      command:
        - /bin/sh
        - -c
        - |
          set -eu
          key=\$(aws s3api list-objects-v2 --bucket "${BUCKET}" --prefix etcd/etcd- --query 'sort_by(Contents,&LastModified)[-1].Key' --output text)
          echo "KEY=\$key"
          aws s3 cp "s3://${BUCKET}/\$key" /snap/etcd.db --only-show-errors
      volumeMounts: [{name: snap, mountPath: /snap}]
  containers:
    - name: restore
      image: ${REG}/registry.k8s.io/etcd:3.5.15-0
      command:
        - /bin/sh
        - -c
        - |
          set -eu
          etcdctl snapshot restore /snap/etcd.db --data-dir /tmp/r > /dev/null 2>&1
          etcd --data-dir /tmp/r --listen-client-urls http://127.0.0.1:23790 --advertise-client-urls http://127.0.0.1:23790 --listen-peer-urls http://127.0.0.1:23800 > /tmp/etcd.log 2>&1 &
          i=0
          until etcdctl --endpoints http://127.0.0.1:23790 --dial-timeout=1s endpoint health > /dev/null 2>&1; do
            i=\$((i + 1)); [ \$i -lt 60 ] || { echo "etcd tạm không lên"; exit 1; }
          done
          etcdctl --endpoints http://127.0.0.1:23790 get /registry/namespaces/ --prefix --count-only -w fields
      volumeMounts: [{name: snap, mountPath: /snap, readOnly: true}]
  volumes: [{name: snap, emptyDir: {sizeLimit: 2Gi}}]
YAML
  local phase="" waited=0
  while [ "$waited" -lt 900 ]; do
    phase=$($KUBECTL -n "$NS" get pod drill-etcd -o jsonpath='{.status.phase}' 2>/dev/null || true)
    case "$phase" in Succeeded|Failed) break ;; esac
    sleep 5; waited=$((waited + 5))
  done
  if [ "$phase" != "Succeeded" ]; then
    report etcd "FAIL pod drill-etcd phase=${phase:-?}: $($KUBECTL -n "$NS" logs drill-etcd -c fetch 2>&1 | tail -1 | cut -c1-200)"
    return
  fi
  local key snap real
  key=$($KUBECTL -n "$NS" logs drill-etcd -c fetch | sed -n 's/^KEY=//p')
  snap=$($KUBECTL -n "$NS" logs drill-etcd -c restore | sed -n 's/^"Count" : //p')
  real=$($KUBECTL get namespaces -o name | grep -vc "^namespace/${NS}$" || true)
  if [ -n "$snap" ] && [ "$snap" = "$real" ]; then
    report etcd "PASS ${key}: ${snap} namespace = ${real} namespace thật"
  else
    report etcd "FAIL ${key}: snapshot ${snap:-?} namespace, thật ${real} (snapshot có thể cũ tới 6 giờ -- xem lại nếu vừa tạo/xoá namespace)"
  fi
}

velero_restore() {
  local part="$1" src="$2" sel="$3" backup phase
  backup="${DRILL_BACKUP:-$(latest_backup)}"
  if [ -z "$backup" ]; then
    report "$part" "FAIL chưa có bản ${SCHEDULE} nào Completed"
    return 1
  fi
  ensure_ns
  $KUBECTL apply -f "$SCRIPT_DIR/drill-modifiers.yaml" >/dev/null
  velero restore create "drill-${part}-${STAMP}" --from-backup "$backup" --include-namespaces "$src" --include-resources pods,persistentvolumeclaims,persistentvolumes --include-cluster-resources=false --selector "$sel" --namespace-mappings "${src}:${NS}" --resource-modifier-configmap backup-drill-modifiers --wait >/dev/null
  local rname="drill-${part}-${STAMP}" pvr bad
  phase=$($KUBECTL -n "$VNS" get restores.velero.io "$rname" -o jsonpath='{.status.phase}')
  pvr=$($KUBECTL -n "$VNS" get podvolumerestores.velero.io -l "velero.io/restore-name=${rname}" \
          -o jsonpath='{range .items[*]}{.spec.volume}={.status.phase}{" "}{end}')
  case " $pvr" in
    *"=Completed "*) ;;
    *) report "$part" "FAIL ${rname} phase=${phase}, PodVolumeRestore: ${pvr:-không có}"; return 1 ;;
  esac
  case "$pvr" in
    *=Failed*|*=InProgress*|*=New*|*=Accepted*|*=Prepar*)
      report "$part" "FAIL ${rname} PodVolumeRestore chưa xong/lỗi: ${pvr}"; return 1 ;;
  esac
  if [ "$phase" = "PartiallyFailed" ]; then
    bad=$(velero restore describe "$rname" --details | sed -n '/^Errors:/,/^Backup:/p' | sed -n '/Namespaces:/,/^Backup:/p' \
            | grep -vE '^[[:space:]]*$|Namespaces:|^Backup:' | grep -v 'backup-drill-none' || true)
    if [ -n "$bad" ]; then
      report "$part" "FAIL ${rname} PartiallyFailed: $(printf '%s' "$bad" | head -2 | tr '\n' ' ')"
      return 1
    fi
    echo "drill: ${rname} PartiallyFailed chỉ do 'fail to patch dynamic PV' (PVC tách cố ý) -- dữ liệu: ${pvr}" >&2
  elif [ "$phase" != "Completed" ]; then
    report "$part" "FAIL restore ${rname} phase=${phase} (velero restore describe --details)"
    return 1
  fi
  if ! $KUBECTL -n "$NS" wait --for=condition=Ready pod -l "$sel" --timeout=600s >/dev/null; then
    report "$part" "FAIL pod (${sel}) trong ${NS} không Ready"
    return 1
  fi
  LAST_BACKUP="$backup"
  echo "drill: ${part} khôi phục từ ${backup}" >&2
}

drill_postgres() {
  velero_restore postgres platform app.kubernetes.io/name=postgres || return 0
  local db real_dbs real_tables drill_dbs drill_tables i=0
  db=$($KUBECTL -n platform exec postgres-0 -- printenv POSTGRES_DB)
  real_dbs=$($KUBECTL -n platform exec postgres-0 -- sh -c 'psql -U "$POSTGRES_USER" -d postgres -Atc "select datname from pg_database where not datistemplate order by 1"' | tr '\n' ' ')
  real_tables=$($KUBECTL -n platform exec postgres-0 -- sh -c "psql -U \"\$POSTGRES_USER\" -d ${db} -Atc \"select count(*) from information_schema.tables where table_schema not in ('pg_catalog','information_schema')\"")
  until $KUBECTL -n "$NS" exec postgres-0 -- pg_isready -U postgres >/dev/null 2>&1; do
    i=$((i + 1)); [ $i -lt 60 ] || { report postgres "FAIL Postgres tạm không sẵn sàng"; return 0; }; sleep 2
  done
  $KUBECTL -n "$NS" exec postgres-0 -- sh -c 'psql -U postgres -d postgres -q -f /backup/pgdump/all.sql > /tmp/load.log 2>&1 || true'
  drill_dbs=$($KUBECTL -n "$NS" exec postgres-0 -- psql -U postgres -d postgres -Atc "select datname from pg_database where not datistemplate order by 1" | tr '\n' ' ')
  drill_tables=$($KUBECTL -n "$NS" exec postgres-0 -- psql -U postgres -d "$db" -Atc "select count(*) from information_schema.tables where table_schema not in ('pg_catalog','information_schema')")
  if [ "$drill_dbs" = "$real_dbs" ] && [ "$drill_tables" = "$real_tables" ]; then
    report postgres "PASS DB [${drill_dbs% }], ${db}: ${drill_tables} bảng = thật"
  else
    report postgres "FAIL DB khôi phục [${drill_dbs% }] / thật [${real_dbs% }]; ${db}: ${drill_tables:-?} / ${real_tables} bảng"
  fi
}

drill_vault() {
  velero_restore vault vault app.kubernetes.io/name=vault || return 0
  local out
  if out=$($KUBECTL -n "$NS" exec vault-0 -- vault operator raft snapshot inspect /backup/raftsnap/vault.snap 2>&1); then
    report vault "PASS snapshot raft đọc được ($(printf '%s\n' "$out" | sed -n 's/^ *Index *//p' | head -1 | sed 's/^/Index /'))"
  else
    report vault "FAIL raft snapshot inspect: $(printf '%s' "$out" | tail -1)"
  fi
}

drill_minio() {
  local live restored start tmp out
  velero_restore minio data app=minio || return 0
  live=$($KUBECTL -n data get pod -l app=minio -o jsonpath='{.items[0].metadata.name}')
  restored=$($KUBECTL -n "$NS" get pod -l app=minio -o jsonpath='{.items[0].metadata.name}')
  start=$($KUBECTL -n "$VNS" get backups.velero.io "$LAST_BACKUP" -o jsonpath='{.status.startTimestamp}' \
            | python3 -c 'import sys, datetime; print(int(datetime.datetime.strptime(sys.stdin.read().strip(), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()))')
  tmp=$(mktemp -d)
  $KUBECTL -n "$NS" exec "$restored" -c drill -- sh -c "find /export \( -type f -o -type d -empty \) -exec stat -c '%s %F %n' {} +" > "$tmp/restored.txt"
  $KUBECTL -n data exec "$live" -- du -ab --time --time-style=+%s /export > "$tmp/live.txt"
  out=$(python3 "$SCRIPT_DIR/minio_compare.py" "$tmp/restored.txt" "$tmp/live.txt" "$start")
  rm -f "$tmp/restored.txt" "$tmp/live.txt"; rmdir "$tmp"
  report minio "${out} (mốc ${LAST_BACKUP})"
}

case "$PART" in
  etcd) drill_etcd ;;
  postgres) drill_postgres ;;
  vault) drill_vault ;;
  minio) drill_minio ;;
  all) drill_etcd; drill_postgres; drill_vault; drill_minio ;;
  *) echo "Cách dùng: $0 etcd|postgres|vault|minio|all" >&2; exit 2 ;;
esac

[ "$FAILS" -eq 0 ]
