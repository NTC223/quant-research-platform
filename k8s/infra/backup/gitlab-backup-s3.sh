#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="${GITLAB_BACKUP_ENV:-/etc/gitlab-backup-s3.env}"
BACKUP_DIR="${BACKUP_DIR:-/var/opt/gitlab/backups}"
GITLAB_ETC="${GITLAB_ETC:-/etc/gitlab}"
KEEP_LOCAL=2

set -a
# shellcheck disable=SC1090
. "$ENV_FILE"
set +a

marker="$(mktemp)"
trap 'rm -f "$marker"' EXIT
touch -d '1 second ago' "$marker"

gitlab-backup create CRON=1 STRATEGY=copy

newest="$(ls -1t "$BACKUP_DIR"/*_gitlab_backup.tar | head -n 1)"
if [ ! "$newest" -nt "$marker" ]; then
  echo "gitlab-backup thoát 0 nhưng không có tar mới trong $BACKUP_DIR" >&2
  exit 1
fi

prefix="s3://${S3_BUCKET}/gitlab/$(date -u +%Y%m%dT%H%M%SZ)"
for f in "$newest" "$GITLAB_ETC/gitlab.rb" "$GITLAB_ETC/gitlab-secrets.json"; do
  aws s3 cp "$f" "${prefix}/$(basename "$f")" --checksum-algorithm SHA256 --only-show-errors
done
echo "uploaded ${prefix}/$(basename "$newest")"

ls -1t "$BACKUP_DIR"/*_gitlab_backup.tar | tail -n +$((KEEP_LOCAL + 1)) | xargs -r rm -f --

curl -fsS -m 10 --retry 3 "$PING_URL" > /dev/null
