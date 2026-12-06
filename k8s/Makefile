SHELL := /bin/bash

KUBECTL      ?= kubectl
HELM         ?= helm
KUBECONFIG   ?= $(HOME)/.kube/config

DOCKER       ?= docker

DOCKER_BIN   := $(firstword $(DOCKER))
DOCKER_OK    := $(shell command -v $(DOCKER_BIN) 2>/dev/null)

REGISTRY     ?= 192.168.145.90:5000
REGISTRY_PUSH ?= 192.168.145.90:5001
export REGISTRY
export REGISTRY_PUSH

AIRFLOW_TAG  ?= 3.3.1-python3.11
SPARK_TAG    ?= 3.5.0
TRINO_TAG    ?= 481

LOCAL_TAG    ?= local

TAG          ?= dev-$(or $(GIT_SHA),$(shell git rev-parse --short HEAD 2>/dev/null),local)

RELEASE_PLATFORM ?= alpha-platform
RELEASE_DATA     ?= alpha-data
RELEASE_AIRFLOW  ?= alpha-airflow
RELEASE_AUTH     ?= alpha-auth
RELEASE_VAULT    ?= vault
RELEASE_ESO      ?= external-secrets
RELEASE_MONITORING ?= alpha-monitoring
RELEASE_LOKI ?= alpha-loki
RELEASE_ALLOY ?= alpha-alloy
RELEASE_PORTAL ?= portal
RELEASE_BACKUP ?= alpha-backup
RELEASE_VELERO ?= velero
RELEASE_DESCHEDULER ?= descheduler
RELEASE_KEDA ?= keda
DESCHEDULER_DRY_RUN ?= false

NS_PLATFORM ?= platform
NS_DATA     ?= data
NS_AIRFLOW  ?= airflow
NS_AUTH     ?= auth
NS_VAULT    ?= vault
NS_ESO      ?= external-secrets
NS_MONITORING ?= monitoring
NS_SUPERSET   ?= superset
NS_PORTAL     ?= portal
NS_BACKUP     ?= backup
NS_VELERO     ?= velero
NS_KEDA       ?= keda
NS_CERT_MANAGER ?= cert-manager
NS_INGRESS      ?= ingress-nginx
RELEASE_INGRESS ?= ingress-nginx
RELEASE_CERT_MANAGER ?= cert-manager
CERT_MANAGER_VERSION ?= v1.21.2
CERT_ISSUER ?= letsencrypt-prod
KEYCLOAK_ADMIN_URL ?= https://keycloak.sunstack.org
NS_CLOUDFLARED ?= cloudflared
CLOUDFLARED_VERSION ?= 2026.10.2
NS_KUBERNETES_MCP ?= mcp-system
KUBERNETES_MCP_VERSION ?= v0.0.69
NS_GITLAB_RUNNER ?= gitlab-runner
NS_CI_JOBS       ?= ci-jobs
NS_CI_DEPLOY     ?= ci-deploy
NS_TELEPORT_AGENT ?= teleport-agent
CA_BUNDLE_NAMESPACES ?= $(NS_CERT_MANAGER) $(NS_VELERO) $(NS_BACKUP) $(NS_AUTH) $(NS_TELEPORT_AGENT)

VAULT_INIT_FILE ?= $(abspath .vault-init.json)

CHARTS_DIR  := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))charts)
INFRA_DIR   := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))infra)
REPO_ROOT   := $(abspath $(dir $(lastword $(MAKEFILE_LIST)))..)

THEME_BRAIN_SHA := $(shell cd $(REPO_ROOT)/infra/keycloak/themes && find brain -type f | LC_ALL=C sort | xargs sha256sum | sha256sum | cut -d' ' -f1)

PROFILE     ?= dev

EXTERNAL_SECRETS ?= false

ENV_FILE    ?= $(abspath ../.env)

.DEFAULT_GOAL := help
.PHONY: help
help:                           ## Hiển thị tất cả targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
	  awk 'BEGIN {FS = ":.*?## "}; {printf "\033[36m%-30s\033[0m %s\n", $$1, $$2}'

.PHONY: setup-infra
setup-infra:                    ## Tạo 9 namespaces + StorageClass + registry secret
	$(KUBECTL) apply -f $(INFRA_DIR)/namespaces.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/nfs-storageclass.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/priority-classes.yaml
	@echo ""
	@echo ">>> Setup regcred cho mỗi namespace:"
	@for ns in $(NS_PLATFORM) $(NS_DATA) $(NS_AIRFLOW) $(NS_AUTH) $(NS_VAULT) $(NS_ESO) $(NS_MONITORING) $(NS_CERT_MANAGER) $(NS_CLOUDFLARED) $(NS_PORTAL) $(NS_BACKUP) $(NS_VELERO); do \
	  $(KUBECTL) apply -f $(INFRA_DIR)/registry-secret.yaml -n $$ns 2>/dev/null || true; \
	done
	@echo ""
	@echo ">>> Cluster-wide infra ready:"
	@$(KUBECTL) get ns -l purpose
	@$(KUBECTL) get sc

.PHONY: setup-registry-secret
setup-registry-secret:          ## Tạo image pull secret (interactive)
	@read -p "Registry username: " user; \
	read -s -p "Registry password: " pass; \
	echo; \
	for ns in $(NS_PLATFORM) $(NS_DATA) $(NS_AIRFLOW) $(NS_AUTH) $(NS_VAULT) $(NS_ESO) $(NS_MONITORING) $(NS_CERT_MANAGER) $(NS_CLOUDFLARED) $(NS_PORTAL) $(NS_BACKUP) $(NS_VELERO); do \
	  echo "==> Creating regcred in namespace $$ns"; \
	  $(KUBECTL) create secret docker-registry regcred \
	    --docker-server=$(REGISTRY) \
	    --docker-username=$$user \
	    --docker-password=$$pass \
	    --namespace=$$ns \
	    --dry-run=client -o yaml | $(KUBECTL) apply -f - --namespace=$$ns; \
	done

.PHONY: teardown-infra
teardown-infra:                 ## Xóa StorageClass + ClusterRoleBinding + namespaces
	@echo "WARNING: xóa toàn bộ cluster-wide resources + 4 namespaces."
	@read -p "Continue? [y/N] " r && [ "$$r" = "y" ]
	$(KUBECTL) delete -f $(INFRA_DIR)/nfs-storageclass.yaml --ignore-not-found
	$(KUBECTL) delete clusterrolebinding alpha-lakehouse-imagepull 2>/dev/null || true
	$(KUBECTL) delete -f $(INFRA_DIR)/namespaces.yaml --ignore-not-found

.PHONY: lint-platform
lint-platform:                  ## helm lint platform chart
	$(HELM) lint $(CHARTS_DIR)/platform

.PHONY: deploy-platform
deploy-platform: lint-platform  ## Cài platform chart → namespace platform (timeout 30m — Postgres cold start + init-job + API rolling restart dễ vượt 10m khi NFS chậm)
	$(HELM) upgrade --install $(RELEASE_PLATFORM) $(CHARTS_DIR)/platform \
	  --namespace $(NS_PLATFORM) --create-namespace \
	  --set api.image.tag=$(TAG) \
	  --set worker.image.tag=$(TAG) \
	  --set frontend.image.tag=$(TAG) \
	  --set database.enabled=true \
	  --set database.init.enabled=true \
	  --set externalSecrets.enabled=$(EXTERNAL_SECRETS) \
	  --wait --timeout 30m
	@echo ""
	@echo ">>> Platform status:"
	$(KUBECTL) get all -n $(NS_PLATFORM)
	@echo ""
	@echo ">>> DB init (resource thường, KHÔNG phải helm hook nên 'get all' không thấy):"
	$(KUBECTL) get cm,job -n $(NS_PLATFORM) -l app.kubernetes.io/component=database-init 2>/dev/null || true
	@echo ""
	@echo ">>> DB schema check:"
	@$(KUBECTL) exec -n $(NS_PLATFORM) postgres-0 -c postgres -- \
	  psql -U alpha -d alpha_app -tAc \
	  "SELECT count(*) FROM information_schema.tables WHERE table_schema='research';" \
	  2>/dev/null | awk '{printf "   research.tables = %s ", $$1; if ($$1+0 >= 24) print "(OK)"; else print "(MIGRATION NEEDED — run: make manual-init-research)"}' || echo "   (postgres pod not ready — retry in a moment)"

.PHONY: upgrade-platform
upgrade-platform:               ## Upgrade platform chart (timeout 30m — xem note ở deploy-platform)
	$(HELM) upgrade $(RELEASE_PLATFORM) $(CHARTS_DIR)/platform \
	  --namespace $(NS_PLATFORM) \
	  --set api.image.tag=$(TAG) \
	  --set worker.image.tag=$(TAG) \
	  --set frontend.image.tag=$(TAG) \
	  --set database.enabled=true \
	  --set database.init.enabled=true \
	  --set externalSecrets.enabled=$(EXTERNAL_SECRETS) \
	  --wait --timeout 30m

.PHONY: uninstall-platform
uninstall-platform:             ## Uninstall platform chart (giữ namespace + PVCs)
	$(HELM) uninstall $(RELEASE_PLATFORM) --namespace $(NS_PLATFORM) || true

.PHONY: teardown-platform
teardown-platform: uninstall-platform  ## Uninstall platform + xóa namespace platform
	$(KUBECTL) delete namespace $(NS_PLATFORM) --ignore-not-found

.PHONY: status-platform
status-platform:                ## Status platform (pods, services)
	$(HELM) status $(RELEASE_PLATFORM) -n $(NS_PLATFORM)
	$(KUBECTL) get all -n $(NS_PLATFORM)

.PHONY: logs-platform
logs-platform:                  ## Tail logs tất cả platform pods
	$(KUBECTL) logs -n $(NS_PLATFORM) -l app.kubernetes.io/instance=$(RELEASE_PLATFORM) -f --tail=50

.PHONY: pf-platform-api
pf-platform-api:                ## Port-forward api → 8080
	$(KUBECTL) port-forward -n $(NS_PLATFORM) svc/$(RELEASE_PLATFORM)-api-service 8080:8000

.PHONY: pf-platform-web
pf-platform-web:                ## Port-forward web → 3000
	$(KUBECTL) port-forward -n $(NS_PLATFORM) svc/$(RELEASE_PLATFORM)-frontend-service 3000:3000

.PHONY: pf-platform-pg
pf-platform-pg:                 ## Port-forward postgres → 5432
	$(KUBECTL) port-forward -n $(NS_PLATFORM) svc/postgres-service 5432:5432

.PHONY: pf-platform-redis
pf-platform-redis:              ## Port-forward redis → 6379
	$(KUBECTL) port-forward -n $(NS_PLATFORM) svc/redis 6379:6379

.PHONY: manual-init-research
manual-init-research:           ## Chạy infra DDL trực tiếp vào postgres-0 (fallback khi init-Job fail)
	@echo ">>> Copying SQL files to postgres-0..."
	@tar -cf - -C $(abspath $(dir $(lastword $(MAKEFILE_LIST))))charts/platform/files/research . | \
	  $(KUBECTL) exec -i -n $(NS_PLATFORM) postgres-0 -c postgres -- \
	    sh -c 'rm -rf /tmp/sql-src && mkdir -p /tmp/sql-src && tar -xf - -C /tmp/sql-src'
	@echo ">>> Running 00_init_all.sql..."
	@$(KUBECTL) exec -i -n $(NS_PLATFORM) postgres-0 -c postgres -- \
	  sh -c 'cd /tmp/sql-src && psql -v ON_ERROR_STOP=1 -v SEARCH_PATH=research -U $$PGUSER -d alpha_app -f 00_init_all.sql 2>&1 | tail -30'
	@echo ""
	@echo ">>> Verifying schema 'research'..."
	@$(KUBECTL) exec -n $(NS_PLATFORM) postgres-0 -c postgres -- \
	  psql -U alpha -d alpha_app -tAc "SELECT count(*) FROM information_schema.tables WHERE table_schema='research';" | \
	  awk '{printf "   tables = %s ", $$1; if ($$1+0 >= 24) print "(OK)"; else print "(FAIL — kiểm tra log SQL phía trên)"}'
	@echo ""
	@echo ">>> Restarting API pods để áp schema mới (skip CrashLoopBackOff):"
	$(KUBECTL) rollout restart deployment/$(RELEASE_PLATFORM)-api-deployment -n $(NS_PLATFORM) 2>/dev/null || \
	  $(KUBECTL) rollout restart deployment/api-deployment -n $(NS_PLATFORM)
	@echo ""
	@echo ">>> Đợi 30s cho API recover..."
	@sleep 30
	$(KUBECTL) get pods -n $(NS_PLATFORM) -l app.kubernetes.io/component=api

.PHONY: db-shell
db-shell:                       ## psql vào postgres-0 (alpha/alpha_password)
	$(KUBECTL) exec -it -n $(NS_PLATFORM) postgres-0 -c postgres -- psql -U alpha -d alpha_app

.PHONY: lint-data
lint-data:                       ## helm lint data chart (không cần .tgz — Helm 3.7+ resolve file:// trực tiếp)
	$(HELM) lint $(CHARTS_DIR)/data

MINIO_VALUES_FILE = \
	MINIO_ACCESS_KEY="$${MINIO_ACCESS_KEY:-$$($(KUBECTL) get secret alpha-data-minio -n $(NS_DATA) -o jsonpath='{.data.rootUser}' 2>/dev/null | base64 -d 2>/dev/null || true)}"; \
	MINIO_SECRET_KEY="$${MINIO_SECRET_KEY:-$$($(KUBECTL) get secret alpha-data-minio -n $(NS_DATA) -o jsonpath='{.data.rootPassword}' 2>/dev/null | base64 -d 2>/dev/null || true)}"; \
	if [ -z "$$MINIO_ACCESS_KEY" ] || [ -z "$$MINIO_SECRET_KEY" ]; then \
	  echo "Error: không đọc được key MinIO từ Secret alpha-data-minio (ns $(NS_DATA)); đặt MINIO_ACCESS_KEY/MINIO_SECRET_KEY rồi chạy lại" >&2; \
	  exit 1; \
	fi; \
	export MINIO_ACCESS_KEY MINIO_SECRET_KEY; \
	minio_tmp=$$(mktemp) || { echo "Error: mktemp thất bại, không tạo được file values tạm cho key MinIO" >&2; exit 1; }; \
	trap 'rm -f "$$minio_tmp"' EXIT; \
	chmod 600 "$$minio_tmp" || { echo "Error: chmod 600 file values tạm thất bại" >&2; exit 1; }; \
	python3 -c 'import json, os; s3 = {"accessKey": os.environ["MINIO_ACCESS_KEY"], "secretKey": os.environ["MINIO_SECRET_KEY"]}; print(json.dumps({"sparkStandalone": {"s3": s3}, "hive-metastore": {"s3": s3}, "minio": {"rootUser": os.environ["MINIO_ACCESS_KEY"], "rootPassword": os.environ["MINIO_SECRET_KEY"]}}))' > "$$minio_tmp" || { echo "Error: sinh file values tạm cho key MinIO thất bại (python3?)" >&2; exit 1; }; \

.PHONY: deploy-data
deploy-data: lint-data          ## Cài data chart → namespace data
	@$(MINIO_VALUES_FILE) \
	$(HELM) upgrade --install $(RELEASE_DATA) $(CHARTS_DIR)/data \
	  --namespace $(NS_DATA) --create-namespace \
	  -f "$$minio_tmp" \
	  --set strimzi.kafka.profile=$(PROFILE) \
	  --set externalSecrets.enabled=$(EXTERNAL_SECRETS) \
	  --wait --timeout 15m
	@echo ""
	$(KUBECTL) apply -f $(INFRA_DIR)/network-policies/data.yaml
	@echo ">>> Data status:"
	$(KUBECTL) get all -n $(NS_DATA)

.PHONY: upgrade-data
upgrade-data:                   ## Upgrade data chart
	@$(MINIO_VALUES_FILE) \
	spark_master_rep=$$($(KUBECTL) -n $(NS_DATA) get statefulset/spark-master -o jsonpath='{.spec.replicas}' 2>/dev/null || true); \
	spark_worker_rep=$$($(KUBECTL) -n $(NS_DATA) get statefulset/spark-worker -o jsonpath='{.spec.replicas}' 2>/dev/null || true); \
	spark_thrift_rep=$$($(KUBECTL) -n $(NS_DATA) get deployment/spark-thriftserver -o jsonpath='{.spec.replicas}' 2>/dev/null || true); \
	[ -n "$$spark_master_rep" ] || spark_master_rep=0; \
	[ -n "$$spark_worker_rep" ] || spark_worker_rep=0; \
	[ -n "$$spark_thrift_rep" ] || spark_thrift_rep=0; \
	$(HELM) upgrade $(RELEASE_DATA) $(CHARTS_DIR)/data \
	  --namespace $(NS_DATA) \
	  -f "$$minio_tmp" \
	  --set strimzi.kafka.profile=$(PROFILE) \
	  --set externalSecrets.enabled=$(EXTERNAL_SECRETS) \
	  --set sparkStandalone.master.replicas=$$spark_master_rep \
	  --set sparkStandalone.worker.replicas=$$spark_worker_rep \
	  --set sparkStandalone.thriftserver.replicas=$$spark_thrift_rep \
	  --wait --timeout 15m

.PHONY: uninstall-data
uninstall-data:                 ## Uninstall data chart (giữ namespace + PVCs)
	$(HELM) uninstall $(RELEASE_DATA) --namespace $(NS_DATA) || true

.PHONY: teardown-data
teardown-data: uninstall-data  ## Uninstall data + xóa namespace + Kafka CRDs (cluster-scoped)
	$(KUBECTL) delete namespace $(NS_DATA) --ignore-not-found
	$(KUBECTL) delete crd kafkas.kafka.strimzi.io kafkatopics.kafka.strimzi.io kafkausers.kafka.strimzi.io \
	  kafkabridges.kafka.strimzi.io kafkaconnectors.kafka.strimzi.io \
	  kafkaconnects.kafka.strimzi.io kafkamirrormaker2s.kafka.strimzi.io \
	  kafkarebalances.kafka.strimzi.io kafkanodepools.kafka.strimzi.io \
	  strimzipodsets.strimzi.io --ignore-not-found 2>/dev/null || true

.PHONY: status-data
status-data:                    ## Status data (minio, kafka, hive-metastore, trino)
	$(HELM) status $(RELEASE_DATA) -n $(NS_DATA)
	$(KUBECTL) get all,kafka,kat,ku -n $(NS_DATA)

.PHONY: topics
topics:                         ## Liệt kê KafkaTopic CRs trong namespace data
	$(KUBECTL) get kafka -n $(NS_DATA)

.PHONY: pf-data-minio
pf-data-minio:                  ## Port-forward minio console → 9001
	$(KUBECTL) port-forward -n $(NS_DATA) svc/alpha-data-minio 9001:9001

.PHONY: pf-data-trino
pf-data-trino:                  ## Port-forward trino UI → 8080
	$(KUBECTL) port-forward -n $(NS_DATA) svc/$(RELEASE_DATA)-trino-coordinator 8080:8080

.PHONY: status-spark
status-spark:                   ## Status spark standalone (master, worker, thriftserver)
	$(KUBECTL) get all -n $(NS_DATA) -l 'app.kubernetes.io/name in (spark-master,spark-worker,spark-thriftserver)'

.PHONY: pf-spark-master
pf-spark-master:                ## Port-forward spark-master UI → 8082
	$(KUBECTL) port-forward -n $(NS_DATA) svc/spark-master 8082:8080

.PHONY: lint-airflow
lint-airflow:                   ## helm lint airflow chart với override
	$(HELM) lint $(CHARTS_DIR)/airflow -f $(CHARTS_DIR)/airflow/values-override.yaml

.PHONY: airflow-db-init
airflow-db-init:                ## Tạo database alpha_airflow trong postgres-0 (idempotent qua \gexec)
	printf "SELECT 'CREATE DATABASE alpha_airflow' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'alpha_airflow')\\gexec\n" | \
	  $(KUBECTL) exec -i -n $(NS_PLATFORM) postgres-0 -c postgres -- \
	    psql -U alpha -d postgres -f -

.PHONY: airflow-secret
airflow-secret:                 ## Ghi secret Airflow từ ENV_FILE vào Vault — XOAY VÒNG secret, ESO đẩy xuống ≤ 1h
	@if [ ! -f "$(ENV_FILE)" ]; then \
	  echo "Error: ENV_FILE '$(ENV_FILE)' not found" >&2; \
	  exit 1; \
	fi; \
	set -a; . $(ENV_FILE); set +a; \
	if [ -z "$$SHARADAR_API_KEY" ]; then \
	  echo "Error: SHARADAR_API_KEY is required in $(ENV_FILE)" >&2; \
	  exit 1; \
	fi; \
	if [ -z "$$AIRFLOW_ADMIN_PASSWORD" ]; then \
	  echo "Error: AIRFLOW_ADMIN_PASSWORD is required in $(ENV_FILE)" >&2; \
	  exit 1; \
	fi; \
	if [ -n "$$SMTP_HOST" ]; then \
	  AIRFLOW_CONN_SMTP_DEFAULT=$$(python3 -c 'import json, os; print(json.dumps({"conn_type": "smtp", "host": os.environ.get("SMTP_HOST", ""), "login": os.environ.get("SMTP_USER", ""), "password": os.environ.get("SMTP_PASSWORD", ""), "port": int(os.environ.get("SMTP_PORT") or 587), "extra": {"from_email": os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER", ""), "disable_ssl": True}}))'); \
	fi; \
	MINIO_USER=$$($(KUBECTL) get secret alpha-data-minio -n $(NS_DATA) -o jsonpath='{.data.rootUser}' 2>/dev/null | base64 -d 2>/dev/null || true); \
	MINIO_PASS=$$($(KUBECTL) get secret alpha-data-minio -n $(NS_DATA) -o jsonpath='{.data.rootPassword}' 2>/dev/null | base64 -d 2>/dev/null || true); \
	DATABASE_URL="postgresql+psycopg2://$${POSTGRES_USER:-alpha}:$${POSTGRES_PASSWORD:-alpha_password}@postgres:5432/$${POSTGRES_DB:-alpha_app}?options=-csearch_path%3Dresearch,public"; \
	SMTP_MAIL_FROM="$${SMTP_FROM:-$$SMTP_USER}"; \
	export MINIO_USER MINIO_PASS SHARADAR_API_KEY FRED_API_KEY APCA_API_KEY_ID APCA_API_SECRET_KEY AIRFLOW_ADMIN_PASSWORD \
	  DATABASE_URL SMTP_HOST SMTP_PORT SMTP_USER SMTP_PASSWORD SMTP_MAIL_FROM \
	  AIRFLOW_CONN_SMTP_DEFAULT ALERT_EMAIL_TO AIRFLOW_FERNET_KEY AIRFLOW_SECRET_KEY; \
	python3 -c 'import os, json; print(json.dumps({ \
	  "AWS_ACCESS_KEY_ID": os.environ.get("MINIO_USER", ""), \
	  "AWS_SECRET_ACCESS_KEY": os.environ.get("MINIO_PASS", ""), \
	  "PYICEBERG_CATALOG__DEFAULT__S3__ACCESS_KEY_ID": os.environ.get("MINIO_USER", ""), \
	  "PYICEBERG_CATALOG__DEFAULT__S3__SECRET_ACCESS_KEY": os.environ.get("MINIO_PASS", ""), \
	  "SHARADAR_API_KEY": os.environ.get("SHARADAR_API_KEY", ""), \
	  "FRED_API_KEY": os.environ.get("FRED_API_KEY", ""), \
	  "APCA_API_KEY_ID": os.environ.get("APCA_API_KEY_ID", ""), \
	  "APCA_API_SECRET_KEY": os.environ.get("APCA_API_SECRET_KEY", ""), \
	  "AIRFLOW_API_ADMIN_PASSWORD": os.environ.get("AIRFLOW_ADMIN_PASSWORD", ""), \
	  "DATABASE_URL": os.environ.get("DATABASE_URL", ""), \
	  "AIRFLOW__SMTP__SMTP_HOST": os.environ.get("SMTP_HOST", ""), \
	  "AIRFLOW__SMTP__SMTP_PORT": os.environ.get("SMTP_PORT", ""), \
	  "AIRFLOW__SMTP__SMTP_USER": os.environ.get("SMTP_USER", ""), \
	  "AIRFLOW__SMTP__SMTP_PASSWORD": os.environ.get("SMTP_PASSWORD", ""), \
	  "AIRFLOW__SMTP__SMTP_MAIL_FROM": os.environ.get("SMTP_MAIL_FROM", ""), \
	  "AIRFLOW_CONN_SMTP_DEFAULT": os.environ.get("AIRFLOW_CONN_SMTP_DEFAULT", ""), \
	  "ALERT_EMAIL_TO": os.environ.get("ALERT_EMAIL_TO", "") \
	}))' | VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh airflow/airflow-runtime-env; \
	python3 -c 'import os, json; print(json.dumps({"fernet-key": os.environ.get("AIRFLOW_FERNET_KEY", "")}))' | \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh airflow/airflow-fernet-key; \
	python3 -c 'import os, json; print(json.dumps({"api-secret-key": os.environ.get("AIRFLOW_SECRET_KEY", "")}))' | \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh airflow/airflow-api-secret; \
	python3 -c 'import os, json; print(json.dumps({"jwt-secret": os.environ.get("AIRFLOW_SECRET_KEY", "")}))' | \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh airflow/airflow-jwt-secret

.PHONY: backup-secrets
backup-secrets:                 ## Ghi khoá AWS + URL ping sao lưu từ ENV_FILE vào Vault backup/*
	@if [ ! -f "$(ENV_FILE)" ]; then \
	  echo "Error: ENV_FILE '$(ENV_FILE)' not found" >&2; \
	  exit 1; \
	fi; \
	set -a; . $(ENV_FILE); set +a; \
	for v in AWS_ACCESS_KEY_ETCD AWS_SECRET_KEY_ETCD AWS_ACCESS_KEY_VELERO AWS_SECRET_KEY_VELERO \
	         BACKUP_ETCD_PING_URL BACKUP_VELERO_PING_URL; do \
	  eval "val=\$${$$v:-}"; \
	  if [ -z "$$val" ]; then echo "Error: $$v is required in $(ENV_FILE)" >&2; exit 1; fi; \
	done; \
	export AWS_ACCESS_KEY_ETCD AWS_SECRET_KEY_ETCD AWS_ACCESS_KEY_VELERO AWS_SECRET_KEY_VELERO \
	  BACKUP_ETCD_PING_URL BACKUP_VELERO_PING_URL; \
	python3 -c 'import os, json; print(json.dumps({"AWS_ACCESS_KEY_ID": os.environ["AWS_ACCESS_KEY_ETCD"], "AWS_SECRET_ACCESS_KEY": os.environ["AWS_SECRET_KEY_ETCD"]}))' | \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh backup/aws-etcd; \
	python3 -c 'import os, json; print(json.dumps({"AWS_ACCESS_KEY_ID": os.environ["AWS_ACCESS_KEY_VELERO"], "AWS_SECRET_ACCESS_KEY": os.environ["AWS_SECRET_KEY_VELERO"]}))' | \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh backup/aws-velero; \
	python3 -c 'import os, json; print(json.dumps({"ETCD_PING_URL": os.environ["BACKUP_ETCD_PING_URL"], "VELERO_PING_URL": os.environ["BACKUP_VELERO_PING_URL"]}))' | \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh backup/heartbeat

.PHONY: apply-external-secrets-backup
apply-external-secrets-backup:  ## Apply ExternalSecret sao lưu (backup, velero, vault), chờ Ready
	$(KUBECTL) apply -f $(INFRA_DIR)/external-secrets/backup.yaml
	$(KUBECTL) wait --for=condition=Ready externalsecret backup-aws-etcd -n $(NS_BACKUP) --timeout=120s
	$(KUBECTL) wait --for=condition=Ready externalsecret backup-heartbeat -n $(NS_BACKUP) --timeout=120s
	$(KUBECTL) wait --for=condition=Ready externalsecret velero-aws -n $(NS_VELERO) --timeout=120s
	$(KUBECTL) wait --for=condition=Ready externalsecret backup-heartbeat -n $(NS_VELERO) --timeout=120s

.PHONY: grafana-smtp-secret
grafana-smtp-secret:            ## Ghi SMTP + ALERT_EMAIL_TO từ ENV_FILE vào Vault monitoring/grafana-smtp
	@if [ ! -f "$(ENV_FILE)" ]; then \
	  echo "Error: ENV_FILE '$(ENV_FILE)' not found" >&2; \
	  exit 1; \
	fi; \
	set -a; . $(ENV_FILE); set +a; \
	for v in SMTP_HOST SMTP_USER SMTP_PASSWORD ALERT_EMAIL_TO; do \
	  eval "val=\$${$$v:-}"; \
	  if [ -z "$$val" ]; then echo "Error: $$v is required in $(ENV_FILE)" >&2; exit 1; fi; \
	done; \
	python3 -c 'import os, json; print(json.dumps({"GF_SMTP_HOST": os.environ["SMTP_HOST"] + ":" + (os.environ.get("SMTP_PORT") or "587"), "GF_SMTP_USER": os.environ["SMTP_USER"], "GF_SMTP_PASSWORD": os.environ["SMTP_PASSWORD"], "GF_SMTP_FROM_ADDRESS": os.environ.get("SMTP_FROM") or os.environ["SMTP_USER"], "ALERT_EMAIL_TO": os.environ["ALERT_EMAIL_TO"]}))' | \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh monitoring/grafana-smtp

.PHONY: vault-backup-token
vault-backup-token:             ## Tạo policy + token chỉ đọc raft snapshot, ghi vào Vault backup/vault-snapshot-token
	VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) \
	  $(INFRA_DIR)/vault/vault-exec.sh 'vault policy write backup-snapshot -' < $(INFRA_DIR)/vault/policy-backup-snapshot.hcl
	@state=$$(VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'err=$$(vault kv get secret/backup/vault-snapshot-token 2>&1 >/dev/null); rc=$$?; if [ $$rc -eq 0 ]; then echo EXISTS; elif printf "%s" "$$err" | grep -q "No value found"; then echo MISSING; else printf "%s\n" "$$err" >&2; exit 1; fi' </dev/null) || { echo "Error: không kiểm tra được backup/vault-snapshot-token trong Vault (lỗi khác 'chưa có')" >&2; exit 1; }; \
	if [ "$$state" = "EXISTS" ]; then \
	  echo "backup/vault-snapshot-token đã có — giữ token cũ"; \
	else \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'set -e; t=$$(vault token create -orphan -period=768h -policy=backup-snapshot -field=token); [ -n "$$t" ]; printf %s "$$t" | vault kv put secret/backup/vault-snapshot-token token=- >/dev/null' </dev/null \
	    || { echo "Error: không tạo được token backup-snapshot" >&2; exit 1; }; \
	  echo "Đã tạo token backup-snapshot và ghi vào backup/vault-snapshot-token (giá trị không in ra)"; \
	fi

.PHONY: backup-regcred
backup-regcred:                 ## Chép Secret regcred từ ns platform sang ns backup + velero
	@for ns in $(NS_BACKUP) $(NS_VELERO); do \
	  $(KUBECTL) get namespace $$ns >/dev/null 2>&1 || { echo "Error: namespace $$ns chưa có -- kubectl apply -f $(INFRA_DIR)/namespaces.yaml" >&2; exit 1; }; \
	  $(KUBECTL) -n $(NS_PLATFORM) get secret regcred -o json \
	    | python3 -c 'import json, sys; s = json.load(sys.stdin); s["metadata"] = {"name": "regcred"}; print(json.dumps(s))' \
	    | $(KUBECTL) -n $$ns apply -f - ; \
	done

.PHONY: mirror-backup-images
mirror-backup-images:           ## Mirror image sao lưu (etcd, aws-cli, velero, plugin aws, kubectl, alpine/k8s) vào local registry
ifndef DOCKER_OK
	$(error ❌ Container CLI '$(DOCKER_BIN)' không có trên PATH.)
endif
	$(call pull-tag-push,registry.k8s.io/etcd:3.5.15-0,registry.k8s.io/etcd:3.5.15-0)
	$(call pull-tag-push,amazon/aws-cli:2.37.6,docker.io/amazon/aws-cli:2.37.6)
	$(call pull-tag-push,velero/velero:v1.18.2,docker.io/velero/velero:v1.18.2)
	$(call pull-tag-push,velero/velero-plugin-for-aws:v1.14.4,docker.io/velero/velero-plugin-for-aws:v1.14.4)
	$(call pull-tag-push,registry.k8s.io/kubectl:v1.30.14,registry.k8s.io/kubectl:v1.30.14)
	$(call pull-tag-push,alpine/k8s:1.30.14,docker.io/alpine/k8s:1.30.14)
	$(call pull-tag-push,postgres:16,docker.io/library/postgres:16)

.PHONY: lint-backup
lint-backup:                    ## helm lint chart backup
	$(HELM) lint $(CHARTS_DIR)/backup

.PHONY: lint-velero
lint-velero:                    ## helm lint chart velero với override
	$(HELM) lint $(CHARTS_DIR)/velero -f $(CHARTS_DIR)/velero/values-override.yaml

.PHONY: deploy-velero
deploy-velero: lint-velero ca-bundle      ## Cài Velero + node-agent (kopia) -> ns velero
	$(HELM) upgrade --install $(RELEASE_VELERO) $(CHARTS_DIR)/velero \
	  --namespace $(NS_VELERO) --create-namespace \
	  -f $(CHARTS_DIR)/velero/values-override.yaml \
	  --wait --timeout 10m

PART ?= all
.PHONY: backup-drill
backup-drill:                   ## Diễn tập khôi phục etcd/postgres/vault/minio vào ns backup-drill (PART=...)
	KUBECTL=$(KUBECTL) NS_VELERO=$(NS_VELERO) $(INFRA_DIR)/backup/drill.sh $(PART)

.PHONY: deploy-backup
deploy-backup: lint-backup ca-bundle      ## Cài chart backup (CronJob etcd-snapshot + PrometheusRule) -> ns backup
	$(HELM) upgrade --install $(RELEASE_BACKUP) $(CHARTS_DIR)/backup \
	  --namespace $(NS_BACKUP) --create-namespace

.PHONY: deploy-airflow
deploy-airflow: lint-airflow airflow-db-init apply-external-secrets    ## Cài airflow chart → namespace airflow
	@$(KUBECTL) get secret airflow-keycloak -n $(NS_AIRFLOW) >/dev/null 2>&1 || { echo "Error: thiếu Secret airflow-keycloak trong ns $(NS_AIRFLOW) -- chạy 'make keycloak-airflow-secrets' rồi 'make apply-external-secrets-airflow-keycloak' trước" >&2; exit 1; }
	$(KUBECTL) apply -f $(INFRA_DIR)/airflow/service-aliases.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/airflow/pv.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/airflow/logs-backup-anchor.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/airflow/rbac-spark-exec.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/airflow/rbac-power-scale.yaml
	$(HELM) upgrade --install $(RELEASE_AIRFLOW) $(CHARTS_DIR)/airflow \
	  --namespace $(NS_AIRFLOW) --create-namespace \
	  -f $(CHARTS_DIR)/airflow/values-override.yaml \
	  --wait --timeout 20m
	$(KUBECTL) apply -f $(INFRA_DIR)/network-policies/airflow.yaml
	$(KUBECTL) delete job airflow-bootstrap --ignore-not-found -n $(NS_AIRFLOW)
	$(KUBECTL) apply -f $(INFRA_DIR)/airflow/bootstrap-job.yaml
	$(KUBECTL) wait --for=condition=complete job/airflow-bootstrap -n $(NS_AIRFLOW) --timeout 15m
	@echo ""
	@echo ">>> Airflow status:"
	$(KUBECTL) get all -n $(NS_AIRFLOW)

.PHONY: upgrade-airflow
upgrade-airflow:                ## Upgrade airflow chart
	@$(KUBECTL) get secret airflow-keycloak -n $(NS_AIRFLOW) >/dev/null 2>&1 || { echo "Error: thiếu Secret airflow-keycloak trong ns $(NS_AIRFLOW) -- chạy 'make keycloak-airflow-secrets' rồi 'make apply-external-secrets-airflow-keycloak' trước" >&2; exit 1; }
	$(KUBECTL) apply -f $(INFRA_DIR)/airflow/rbac-power-scale.yaml
	$(HELM) upgrade $(RELEASE_AIRFLOW) $(CHARTS_DIR)/airflow \
	  --namespace $(NS_AIRFLOW) \
	  -f $(CHARTS_DIR)/airflow/values-override.yaml \
	  --wait --timeout 20m

.PHONY: uninstall-airflow
uninstall-airflow:              ## Uninstall airflow chart
	$(HELM) uninstall $(RELEASE_AIRFLOW) --namespace $(NS_AIRFLOW) || true

.PHONY: teardown-airflow
teardown-airflow: uninstall-airflow  ## Uninstall airflow + xóa namespace airflow
	$(KUBECTL) delete namespace $(NS_AIRFLOW) --ignore-not-found

.PHONY: status-airflow
status-airflow:                 ## Status airflow (pods, jobs, services)
	$(HELM) status $(RELEASE_AIRFLOW) -n $(NS_AIRFLOW)
	$(KUBECTL) get all -n $(NS_AIRFLOW)

.PHONY: pf-airflow-web
pf-airflow-web:                 ## Port-forward api-server → 8080
	$(KUBECTL) port-forward -n $(NS_AIRFLOW) svc/$(RELEASE_AIRFLOW)-api-server 8080:8080

.PHONY: pf-airflow-flower
pf-airflow-flower:              ## Port-forward flower → 5555
	$(KUBECTL) port-forward -n $(NS_AIRFLOW) svc/$(RELEASE_AIRFLOW)-flower 5555:5555

.PHONY: dbt dbt-clean

dbt: export DBT_CMD = $(CMD)
dbt:                            ## Chạy dbt ad-hoc dạng K8s Job (vd make dbt CMD="build -s tag:layer::curated")
	@if [ -z "$$DBT_CMD" ]; then \
	  echo 'Error: CMD is required, ví dụ make dbt CMD="build -s tag:layer::curated"' >&2; \
	  exit 2; \
	fi; \
	$(KUBECTL) -n $(NS_AIRFLOW) exec deploy/alpha-airflow-worker -- python -m lakehouse_power wake spark; \
	name=dbt-$$(date +%Y%m%d%H%M%S); \
	b64=$$(printf '%s' "$$DBT_CMD" | base64 -w0); \
	sed -e "s|__NAME__|$$name|g" -e "s|__CMD_B64__|$$b64|g" $(INFRA_DIR)/dbt/dbt-job.yaml | $(KUBECTL) apply -f -; \
	for i in $$(seq 1 120); do \
	  phase=$$($(KUBECTL) get pod -n $(NS_AIRFLOW) -l job-name=$$name -o jsonpath='{.items[0].status.phase}' 2>/dev/null || true); \
	  if [ -n "$$phase" ] && [ "$$phase" != "Pending" ]; then \
	    break; \
	  fi; \
	  sleep 5; \
	done; \
	$(KUBECTL) logs -f -n $(NS_AIRFLOW) job/$$name || true; \
	for i in $$(seq 1 30); do \
	  ok=$$($(KUBECTL) get job $$name -n $(NS_AIRFLOW) -o jsonpath='{.status.succeeded}' 2>/dev/null || true); \
	  bad=$$($(KUBECTL) get job $$name -n $(NS_AIRFLOW) -o jsonpath='{.status.failed}' 2>/dev/null || true); \
	  if [ -n "$$ok" ] && [ "$$ok" -ge 1 ]; then \
	    echo "Job $$name succeeded"; \
	    exit 0; \
	  fi; \
	  if [ -n "$$bad" ] && [ "$$bad" -ge 1 ]; then \
	    echo "Job $$name failed" >&2; \
	    exit 1; \
	  fi; \
	  sleep 2; \
	done; \
	echo "Timeout waiting for job $$name completion" >&2; \
	exit 1

.PHONY: lakehouse-ops
lakehouse-ops: export OPS_CMD = $(value CMD)
lakehouse-ops:                  ## Chạy bash vận hành lakehouse dạng K8s Job, có $$VARS + dbt() (IMAGE=... CMD="...")
	@if [ -z "$$OPS_CMD" ] || [ -z "$(IMAGE)" ]; then \
	  echo 'Error: cần IMAGE và CMD, xem k8s/infra/dbt/SCHEMA-REBUILD.md' >&2; exit 2; \
	fi; \
	name=ops-$$(date +%Y%m%d%H%M%S); \
	b64=$$(printf '%s' "$$OPS_CMD" | base64 -w0); \
	sed -e "s|__NAME__|$$name|g" -e "s|__CMD_B64__|$$b64|g" -e "s|__IMAGE__|$(IMAGE)|g" \
	  $(INFRA_DIR)/dbt/ops-job.yaml | $(KUBECTL) apply -f -; \
	for i in $$(seq 1 120); do \
	  phase=$$($(KUBECTL) get pod -n $(NS_AIRFLOW) -l job-name=$$name -o jsonpath='{.items[0].status.phase}' 2>/dev/null || true); \
	  if [ -n "$$phase" ] && [ "$$phase" != "Pending" ]; then break; fi; \
	  sleep 5; \
	done; \
	$(KUBECTL) logs -f -n $(NS_AIRFLOW) job/$$name || true; \
	$(KUBECTL) wait -n $(NS_AIRFLOW) --for=condition=complete job/$$name --timeout=60s >/dev/null 2>&1 \
	  && echo "Job $$name succeeded" \
	  || { echo "Job $$name failed: $(KUBECTL) -n $(NS_AIRFLOW) logs job/$$name" >&2; exit 1; }

dbt-clean:                      ## Xoá các Job dbt runner đã hoàn thành (app.kubernetes.io/name=dbt-runner)
	$(KUBECTL) delete job -n $(NS_AIRFLOW) -l app.kubernetes.io/name=dbt-runner --ignore-not-found

.PHONY: wake-spark wake-trino sleep-spark sleep-trino power-status

wake-spark:                     ## Đánh thức cụm Spark standalone (master, worker, thriftserver)
	$(KUBECTL) -n $(NS_AIRFLOW) exec deploy/alpha-airflow-worker -- python -m lakehouse_power wake spark

wake-trino:                     ## Đánh thức Trino coordinator
	$(KUBECTL) -n $(NS_AIRFLOW) exec deploy/alpha-airflow-worker -- python -m lakehouse_power wake trino

sleep-spark:                    ## Ru ngủ cụm Spark standalone ngay lập tức (--force)
	$(KUBECTL) -n $(NS_AIRFLOW) exec deploy/alpha-airflow-worker -- python -m lakehouse_power reap --force spark

sleep-trino:                    ## Ru ngủ Trino coordinator ngay lập tức (--force)
	$(KUBECTL) -n $(NS_AIRFLOW) exec deploy/alpha-airflow-worker -- python -m lakehouse_power reap --force trino

power-status:                   ## Xem trạng thái thức/ngủ/bận của toàn bộ thành phần (Spark + Trino)
	$(KUBECTL) -n $(NS_AIRFLOW) exec deploy/alpha-airflow-worker -- python -m lakehouse_power status all

.PHONY: keycloak-smtp-secret
keycloak-smtp-secret:           ## Ghi SMTP Keycloak từ ENV_FILE vào Vault (auth/keycloak-smtp) — XOAY VÒNG secret, ESO đẩy xuống ≤ 1h
	@if [ ! -f "$(ENV_FILE)" ]; then \
	  echo "Error: ENV_FILE '$(ENV_FILE)' not found" >&2; \
	  exit 1; \
	fi; \
	set -a; . $(ENV_FILE); set +a; \
	python3 -c 'import json, os; user = os.environ.get("SMTP_USER", ""); print(json.dumps({ \
	  "SMTP_HOST": os.environ.get("SMTP_HOST") or "smtp.gmail.com", \
	  "SMTP_PORT": os.environ.get("SMTP_PORT") or "587", \
	  "SMTP_FROM": os.environ.get("SMTP_FROM") or user, \
	  "SMTP_USER": user, \
	  "SMTP_PASSWORD": os.environ.get("SMTP_PASSWORD", "") \
	}))' | VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh auth/keycloak-smtp

.PHONY: keycloak-internal-secrets
keycloak-internal-secrets:      ## Sinh secret client portal/iam-admin (realm internal) vào Vault auth/keycloak-internal-clients nếu chưa có
	@state=$$(VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'err=$$(vault kv get secret/auth/keycloak-internal-clients 2>&1 >/dev/null); rc=$$?; if [ $$rc -eq 0 ]; then echo EXISTS; elif printf "%s" "$$err" | grep -q "No value found"; then echo MISSING; else printf "%s\n" "$$err" >&2; exit 1; fi' </dev/null) || { echo "Error: không kiểm tra được auth/keycloak-internal-clients trong Vault (lỗi khác 'chưa có')" >&2; exit 1; }; \
	if [ "$$state" = "EXISTS" ]; then \
	  echo "auth/keycloak-internal-clients đã có trong Vault -- giữ nguyên (không xoay vòng)"; \
	elif [ "$$state" = "MISSING" ]; then \
	  portal_secret=$$(openssl rand -hex 24) || { echo "Error: openssl rand thất bại" >&2; exit 1; }; \
	  iam_secret=$$(openssl rand -hex 24) || { echo "Error: openssl rand thất bại" >&2; exit 1; }; \
	  PORTAL_CLIENT_SECRET="$$portal_secret" IAM_ADMIN_CLIENT_SECRET="$$iam_secret" python3 -c 'import json, os; print(json.dumps({"PORTAL_CLIENT_SECRET": os.environ["PORTAL_CLIENT_SECRET"], "IAM_ADMIN_CLIENT_SECRET": os.environ["IAM_ADMIN_CLIENT_SECRET"]}))' | \
	    VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh auth/keycloak-internal-clients && \
	  echo "Đã ghi auth/keycloak-internal-clients (2 khoá, giá trị không in ra)"; \
	else \
	  echo "Error: trạng thái Vault không hiểu được: '$$state'" >&2; exit 1; \
	fi

.PHONY: keycloak-airflow-secrets
keycloak-airflow-secrets:       ## Sinh secret client airflow/airflow-pipeline (realm internal) vào Vault auth/keycloak-airflow-clients nếu chưa có
	@state=$$(VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'err=$$(vault kv get secret/auth/keycloak-airflow-clients 2>&1 >/dev/null); rc=$$?; if [ $$rc -eq 0 ]; then echo EXISTS; elif printf "%s" "$$err" | grep -q "No value found"; then echo MISSING; else printf "%s\n" "$$err" >&2; exit 1; fi' </dev/null) || { echo "Error: không kiểm tra được auth/keycloak-airflow-clients trong Vault (lỗi khác 'chưa có')" >&2; exit 1; }; \
	if [ "$$state" = "EXISTS" ]; then \
	  echo "auth/keycloak-airflow-clients đã có trong Vault -- giữ nguyên (không xoay vòng)"; \
	elif [ "$$state" = "MISSING" ]; then \
	  airflow_secret=$$(openssl rand -hex 24) || { echo "Error: openssl rand thất bại" >&2; exit 1; }; \
	  pipeline_secret=$$(openssl rand -hex 24) || { echo "Error: openssl rand thất bại" >&2; exit 1; }; \
	  AIRFLOW_CLIENT_SECRET="$$airflow_secret" AIRFLOW_PIPELINE_CLIENT_SECRET="$$pipeline_secret" python3 -c 'import json, os; print(json.dumps({"AIRFLOW_CLIENT_SECRET": os.environ["AIRFLOW_CLIENT_SECRET"], "AIRFLOW_PIPELINE_CLIENT_SECRET": os.environ["AIRFLOW_PIPELINE_CLIENT_SECRET"]}))' | \
	    VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh auth/keycloak-airflow-clients && \
	  echo "Đã ghi auth/keycloak-airflow-clients (2 khoá, giá trị không in ra)"; \
	else \
	  echo "Error: trạng thái Vault không hiểu được: '$$state'" >&2; exit 1; \
	fi

.PHONY: keycloak-service-secrets
keycloak-service-secrets:       ## Sinh secret client grafana/minio/vault (realm internal) vào Vault auth/keycloak-service-clients nếu chưa có
	@state=$$(VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'err=$$(vault kv get secret/auth/keycloak-service-clients 2>&1 >/dev/null); rc=$$?; if [ $$rc -eq 0 ]; then echo EXISTS; elif printf "%s" "$$err" | grep -q "No value found"; then echo MISSING; else printf "%s\n" "$$err" >&2; exit 1; fi' </dev/null) || { echo "Error: không kiểm tra được auth/keycloak-service-clients trong Vault (lỗi khác 'chưa có')" >&2; exit 1; }; \
	if [ "$$state" = "EXISTS" ]; then \
	  echo "auth/keycloak-service-clients đã có trong Vault -- giữ nguyên (không xoay vòng)"; \
	elif [ "$$state" = "MISSING" ]; then \
	  grafana_secret=$$(openssl rand -hex 24) || { echo "Error: openssl rand thất bại" >&2; exit 1; }; \
	  minio_secret=$$(openssl rand -hex 24) || { echo "Error: openssl rand thất bại" >&2; exit 1; }; \
	  vault_secret=$$(openssl rand -hex 24) || { echo "Error: openssl rand thất bại" >&2; exit 1; }; \
	  GRAFANA_CLIENT_SECRET="$$grafana_secret" MINIO_CLIENT_SECRET="$$minio_secret" VAULT_CLIENT_SECRET="$$vault_secret" python3 -c 'import json, os; print(json.dumps({k: os.environ[k] for k in ("GRAFANA_CLIENT_SECRET", "MINIO_CLIENT_SECRET", "VAULT_CLIENT_SECRET")}))' | \
	    VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh auth/keycloak-service-clients && \
	  echo "Đã ghi auth/keycloak-service-clients (3 khoá, giá trị không in ra)"; \
	else \
	  echo "Error: trạng thái Vault không hiểu được: '$$state'" >&2; exit 1; \
	fi

.PHONY: superset-client-secret
superset-client-secret:         ## Thêm SUPERSET_CLIENT_SECRET vào Vault auth/keycloak-service-clients nếu thiếu (kv patch, giữ 3 khoá cũ)
	@state=$$(VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'cur=$$(vault kv get -format=json secret/auth/keycloak-service-clients 2>&1); rc=$$?; if [ $$rc -eq 0 ]; then if printf "%s" "$$cur" | grep -q "\"SUPERSET_CLIENT_SECRET\""; then echo HAS; else echo MISSING; fi; elif printf "%s" "$$cur" | grep -q "No value found"; then echo NOPATH; else printf "%s\n" "$$cur" >&2; exit 1; fi' </dev/null) || { echo "Error: không kiểm tra được auth/keycloak-service-clients trong Vault (lỗi khác 'chưa có')" >&2; exit 1; }; \
	if [ "$$state" = "NOPATH" ]; then \
	  echo "Error: auth/keycloak-service-clients chưa có trong Vault -- chạy 'make keycloak-service-secrets' trước" >&2; exit 1; \
	elif [ "$$state" = "HAS" ]; then \
	  echo "SUPERSET_CLIENT_SECRET đã có trong auth/keycloak-service-clients -- giữ nguyên (không xoay vòng)"; \
	elif [ "$$state" = "MISSING" ]; then \
	  superset_secret=$$(openssl rand -hex 24) || { echo "Error: openssl rand thất bại" >&2; exit 1; }; \
	  case "$$superset_secret" in ""|*[!0-9a-f]*) echo "Error: secret sinh ra rỗng hoặc không phải hex -- không ghi Vault" >&2; exit 1;; esac; \
	  [ $${#superset_secret} -eq 48 ] || { echo "Error: secret sinh ra không đủ 48 ký tự -- không ghi Vault" >&2; exit 1; }; \
	  printf '%s' "$$superset_secret" | VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'vault kv patch secret/auth/keycloak-service-clients SUPERSET_CLIENT_SECRET=- >/dev/null' && \
	  echo "Đã thêm SUPERSET_CLIENT_SECRET vào auth/keycloak-service-clients (3 khoá cũ giữ nguyên, giá trị không in ra)"; \
	else \
	  echo "Error: trạng thái Vault không hiểu được: '$$state'" >&2; exit 1; \
	fi

.PHONY: superset-secrets
superset-secrets:               ## Sinh Vault superset/app (SECRET_KEY, DB_PASSWORD) nếu chưa có -- không xoay vòng
	@state=$$(VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'err=$$(vault kv get secret/superset/app 2>&1 >/dev/null); rc=$$?; if [ $$rc -eq 0 ]; then echo EXISTS; elif printf "%s" "$$err" | grep -q "No value found"; then echo MISSING; else printf "%s\n" "$$err" >&2; exit 1; fi' </dev/null) || { echo "Error: không kiểm tra được superset/app trong Vault (lỗi khác 'chưa có')" >&2; exit 1; }; \
	if [ "$$state" = "EXISTS" ]; then \
	  echo "superset/app đã có trong Vault -- giữ nguyên (không xoay vòng)"; \
	elif [ "$$state" = "MISSING" ]; then \
	  app_key=$$(openssl rand -base64 42) || { echo "Error: openssl rand thất bại" >&2; exit 1; }; \
	  db_pass=$$(openssl rand -hex 24) || { echo "Error: openssl rand thất bại" >&2; exit 1; }; \
	  [ -n "$$app_key" ] && [ -n "$$db_pass" ] || { echo "Error: secret sinh ra rỗng -- không ghi Vault" >&2; exit 1; }; \
	  APP_KEY="$$app_key" DB_PASS="$$db_pass" python3 -c 'import json, os; print(json.dumps({"SECRET_KEY": os.environ["APP_KEY"], "DB_PASSWORD": os.environ["DB_PASS"]}))' | \
	    VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh superset/app && \
	  echo "Đã ghi superset/app (2 khoá, giá trị không in ra)"; \
	else \
	  echo "Error: trạng thái Vault không hiểu được: '$$state'" >&2; exit 1; \
	fi

.PHONY: superset-db
superset-db:                    ## Tạo role + database superset trong postgres-0 (idempotent; không đổi mật khẩu role có sẵn) -- cần superset-secrets trước
	@pw=$$(VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'vault kv get -field=DB_PASSWORD secret/superset/app' </dev/null) || { echo "Error: không đọc được DB_PASSWORD từ superset/app -- chạy 'make superset-secrets' trước" >&2; exit 1; }; \
	case "$$pw" in ""|*[!0-9a-f]*) echo "Error: DB_PASSWORD rỗng hoặc không phải hex -- không tạo role" >&2; exit 1;; esac; \
	{ printf "DO \$$\$$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'superset') THEN CREATE ROLE superset LOGIN PASSWORD '%s'; END IF; END \$$\$$;\n" "$$pw"; \
	  printf "SELECT 'CREATE DATABASE superset OWNER superset' WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'superset')\\gexec\n"; } | \
	  $(KUBECTL) exec -i -n $(NS_PLATFORM) postgres-0 -c postgres -- \
	    psql -U alpha -d postgres -v ON_ERROR_STOP=1 -q -f - >/dev/null && \
	echo "Đã đảm bảo role + database superset trong postgres-0 (role có sẵn thì giữ nguyên mật khẩu)"

.PHONY: mirror-keda-images
mirror-keda-images:             ## Mirror image KEDA 2.17.3 (operator, metrics-apiserver, admission-webhooks) vào local registry
ifndef DOCKER_OK
	$(error ❌ Container CLI '$(DOCKER_BIN)' không có trên PATH.)
endif
	$(call pull-tag-push,ghcr.io/kedacore/keda:2.17.3,ghcr.io/kedacore/keda:2.17.3)
	$(call pull-tag-push,ghcr.io/kedacore/keda-metrics-apiserver:2.17.3,ghcr.io/kedacore/keda-metrics-apiserver:2.17.3)
	$(call pull-tag-push,ghcr.io/kedacore/keda-admission-webhooks:2.17.3,ghcr.io/kedacore/keda-admission-webhooks:2.17.3)

.PHONY: keda-install
keda-install:                   ## Cài/nâng KEDA -> ns keda (cần mirror-keda-images trước)
	$(HELM) upgrade --install $(RELEASE_KEDA) $(CHARTS_DIR)/keda -n $(NS_KEDA) --create-namespace \
	  -f $(CHARTS_DIR)/keda/values-override.yaml --wait --timeout 10m

.PHONY: keda-pg-secret
keda-pg-secret:                 ## Sinh Vault platform/worker-keda-pg (password hex 48) nếu chưa có -- không xoay vòng
	@state=$$(VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'err=$$(vault kv get secret/platform/worker-keda-pg 2>&1 >/dev/null); rc=$$?; if [ $$rc -eq 0 ]; then echo EXISTS; elif printf "%s" "$$err" | grep -q "No value found"; then echo MISSING; else printf "%s\n" "$$err" >&2; exit 1; fi' </dev/null) || { echo "Error: không kiểm tra được platform/worker-keda-pg trong Vault (lỗi khác 'chưa có')" >&2; exit 1; }; \
	if [ "$$state" = "EXISTS" ]; then \
	  echo "platform/worker-keda-pg đã có trong Vault -- giữ nguyên (không xoay vòng)"; \
	elif [ "$$state" = "MISSING" ]; then \
	  keda_pw=$$(openssl rand -hex 24) || { echo "Error: openssl rand thất bại" >&2; exit 1; }; \
	  case "$$keda_pw" in ""|*[!0-9a-f]*) echo "Error: mật khẩu sinh ra rỗng hoặc không phải hex -- không ghi Vault" >&2; exit 1;; esac; \
	  [ $${#keda_pw} -eq 48 ] || { echo "Error: mật khẩu sinh ra không đủ 48 ký tự -- không ghi Vault" >&2; exit 1; }; \
	  KEDA_PW="$$keda_pw" python3 -c 'import json, os; print(json.dumps({"password": os.environ["KEDA_PW"]}))' | \
	    VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh platform/worker-keda-pg && \
	  echo "Đã ghi platform/worker-keda-pg (1 khoá, giá trị không in ra)"; \
	else \
	  echo "Error: trạng thái Vault không hiểu được: '$$state'" >&2; exit 1; \
	fi

.PHONY: keda-pg-role
keda-pg-role:                   ## Tạo role keda_reader chỉ đọc research.alpha_runs trong postgres-0 (idempotent; không đổi mật khẩu role có sẵn) -- cần keda-pg-secret trước
	@pw=$$(VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'vault kv get -field=password secret/platform/worker-keda-pg' </dev/null) || { echo "Error: không đọc được password từ platform/worker-keda-pg -- chạy 'make keda-pg-secret' trước" >&2; exit 1; }; \
	case "$$pw" in ""|*[!0-9a-f]*) echo "Error: password rỗng hoặc không phải hex -- không tạo role" >&2; exit 1;; esac; \
	{ printf "DO \$$\$$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'keda_reader') THEN CREATE ROLE keda_reader LOGIN PASSWORD '%s'; END IF; END \$$\$$;\n" "$$pw"; \
	  printf "GRANT CONNECT ON DATABASE alpha_app TO keda_reader;\n"; \
	  printf "GRANT USAGE ON SCHEMA research TO keda_reader;\n"; \
	  printf "GRANT SELECT ON research.alpha_runs TO keda_reader;\n"; } | \
	  $(KUBECTL) exec -i -n $(NS_PLATFORM) postgres-0 -c postgres -- \
	    psql -U alpha -d alpha_app -v ON_ERROR_STOP=1 -q -f - >/dev/null && \
	echo "Đã đảm bảo role keda_reader (CONNECT alpha_app, USAGE research, SELECT research.alpha_runs) trong postgres-0 (role có sẵn thì giữ nguyên mật khẩu)"

.PHONY: oauth2-proxy-internal-secret
oauth2-proxy-internal-secret:   ## Sinh secret oauth2-proxy-internal (client-id/client-secret/cookie-secret) vào Vault auth/oauth2-proxy-internal nếu chưa có
	@state=$$(VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'err=$$(vault kv get secret/auth/oauth2-proxy-internal 2>&1 >/dev/null); rc=$$?; if [ $$rc -eq 0 ]; then echo EXISTS; elif printf "%s" "$$err" | grep -q "No value found"; then echo MISSING; else printf "%s\n" "$$err" >&2; exit 1; fi' </dev/null) || { echo "Error: không kiểm tra được auth/oauth2-proxy-internal trong Vault (lỗi khác 'chưa có')" >&2; exit 1; }; \
	if [ "$$state" = "EXISTS" ]; then \
	  echo "auth/oauth2-proxy-internal đã có trong Vault -- giữ nguyên (không xoay vòng)"; \
	elif [ "$$state" = "MISSING" ]; then \
	  client_secret=$$(VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'vault kv get -field=PORTAL_CLIENT_SECRET secret/auth/keycloak-internal-clients' </dev/null) || { echo "Error: không đọc được PORTAL_CLIENT_SECRET từ auth/keycloak-internal-clients -- chạy 'make keycloak-internal-secrets' trước" >&2; exit 1; }; \
	  [ -n "$$client_secret" ] || { echo "Error: PORTAL_CLIENT_SECRET rỗng trong auth/keycloak-internal-clients" >&2; exit 1; }; \
	  cookie_secret=$$(openssl rand -base64 32 | head -c 32); \
	  [ $${#cookie_secret} -eq 32 ] || { echo "Error: sinh cookie-secret thất bại (cần đúng 32 ký tự)" >&2; exit 1; }; \
	  CLIENT_SECRET="$$client_secret" COOKIE_SECRET="$$cookie_secret" python3 -c 'import json, os; print(json.dumps({"client-id": "portal", "client-secret": os.environ["CLIENT_SECRET"], "cookie-secret": os.environ["COOKIE_SECRET"]}))' | \
	    VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh auth/oauth2-proxy-internal && \
	  echo "Đã ghi auth/oauth2-proxy-internal (3 khoá, giá trị không in ra)"; \
	else \
	  echo "Error: trạng thái Vault không hiểu được: '$$state'" >&2; exit 1; \
	fi

.PHONY: keycloak-config
keycloak-config: apply-external-secrets-auth  ## Dựng ConfigMap realm + theme brain (+ overlay SMTP nếu Secret có đủ) cho Keycloak
	@smtp_user_b64=$$($(KUBECTL) get secret keycloak-smtp -n $(NS_AUTH) -o jsonpath='{.data.SMTP_USER}') || { echo "Error: không đọc được SMTP_USER từ Secret keycloak-smtp (ns $(NS_AUTH))" >&2; exit 1; }; \
	smtp_pass_b64=$$($(KUBECTL) get secret keycloak-smtp -n $(NS_AUTH) -o jsonpath='{.data.SMTP_PASSWORD}') || { echo "Error: không đọc được SMTP_PASSWORD từ Secret keycloak-smtp (ns $(NS_AUTH))" >&2; exit 1; }; \
	smtp_user=$$(printf '%s' "$$smtp_user_b64" | base64 -d) || { echo "Error: giải mã base64 SMTP_USER của Secret keycloak-smtp thất bại" >&2; exit 1; }; \
	smtp_pass=$$(printf '%s' "$$smtp_pass_b64" | base64 -d) || { echo "Error: giải mã base64 SMTP_PASSWORD của Secret keycloak-smtp thất bại" >&2; exit 1; }; \
	smtp_overlay=""; \
	if [ -n "$$smtp_user" ] && [ -n "$$smtp_pass" ]; then \
	  smtp_overlay="--from-file=zz-smtp.json=$(INFRA_DIR)/keycloak/smtp-overlay.json"; \
	else \
	  echo "SMTP_USER/SMTP_PASSWORD trống -- bỏ qua SMTP (realm vẫn dựng, Keycloak chưa gửi được email)"; \
	fi; \
	theme_tmp=$$(mktemp) || { echo "Error: mktemp thất bại, không tạo được file tar tạm cho theme brain" >&2; exit 1; }; \
	trap 'rm -f "$$theme_tmp"' EXIT; \
	tar cf "$$theme_tmp" -C $(REPO_ROOT)/infra/keycloak/themes brain || { echo "Error: tar theme brain thất bại" >&2; exit 1; }; \
	realm_cm=$$($(KUBECTL) create configmap keycloak-realm-config \
	  --from-file=data-platform.json=$(REPO_ROOT)/infra/keycloak/realm-data-platform.json \
	  --from-file=internal.json=$(REPO_ROOT)/infra/keycloak/realm-internal.json \
	  --from-file=zz-user-profile.json=$(INFRA_DIR)/keycloak/user-profile-overlay.json $$smtp_overlay \
	  -n $(NS_AUTH) --dry-run=client -o yaml) || { echo "Error: dựng ConfigMap keycloak-realm-config thất bại" >&2; exit 1; }; \
	printf '%s\n' "$$realm_cm" | $(KUBECTL) apply --server-side --force-conflicts --field-manager=keycloak-config -f - || { echo "Error: apply ConfigMap keycloak-realm-config thất bại" >&2; exit 1; }; \
	theme_cm=$$($(KUBECTL) create configmap keycloak-theme-brain \
	  --from-file=brain.tar="$$theme_tmp" \
	  -n $(NS_AUTH) --dry-run=client -o yaml) || { echo "Error: dựng ConfigMap keycloak-theme-brain thất bại" >&2; exit 1; }; \
	printf '%s\n' "$$theme_cm" | $(KUBECTL) apply --server-side --force-conflicts --field-manager=keycloak-config -f - || { echo "Error: apply ConfigMap keycloak-theme-brain thất bại" >&2; exit 1; }

.PHONY: lint-auth
lint-auth:                       ## helm lint auth chart (không cần .tgz)
	$(HELM) lint $(CHARTS_DIR)/auth

.PHONY: deploy-auth
deploy-auth: lint-auth keycloak-config ca-bundle ## Cài auth chart → namespace auth
	$(HELM) upgrade --install $(RELEASE_AUTH) $(CHARTS_DIR)/auth \
	  --namespace $(NS_AUTH) --create-namespace \
	  --set externalSecrets.enabled=$(EXTERNAL_SECRETS) \
	  --set-string keycloak.podAnnotations.checksum/theme-brain=$(THEME_BRAIN_SHA) \
	  --wait --timeout 10m
	$(MAKE) --no-print-directory keycloak-admin-frontend
	@echo ""
	$(KUBECTL) apply -f $(INFRA_DIR)/network-policies/auth.yaml
	@echo ">>> Auth status:"
	$(KUBECTL) get all -n $(NS_AUTH)

.PHONY: upgrade-auth
upgrade-auth: lint-auth keycloak-config ca-bundle ## Upgrade auth chart
	$(HELM) upgrade $(RELEASE_AUTH) $(CHARTS_DIR)/auth \
	  --namespace $(NS_AUTH) \
	  --set externalSecrets.enabled=$(EXTERNAL_SECRETS) \
	  --set-string keycloak.podAnnotations.checksum/theme-brain=$(THEME_BRAIN_SHA) \
	  --wait --timeout 10m
	$(MAKE) --no-print-directory keycloak-admin-frontend

.PHONY: keycloak-admin-frontend
keycloak-admin-frontend:        ## Đặt Frontend URL realm master = KEYCLOAK_ADMIN_URL (trang quản trị Keycloak chạy trọn trên tên admin)
	$(KUBECTL) -n $(NS_AUTH) exec $(RELEASE_AUTH)-keycloak-0 -c keycloak -- sh -c '\
	  [ -n "$$KC_BOOTSTRAP_ADMIN_USERNAME" ] && [ -r "$$KC_BOOTSTRAP_ADMIN_PASSWORD_FILE" ] || { \
	    echo "Error: pod Keycloak khong con tai khoan admin bootstrap (KC_BOOTSTRAP_ADMIN_USERNAME / _PASSWORD_FILE)." >&2; \
	    echo "  Dat tay bang mot admin realm master khac: kcadm.sh update realms/master -s attributes.frontendUrl=$(KEYCLOAK_ADMIN_URL)" >&2; \
	    exit 2; }; \
	  K=/opt/bitnami/keycloak/bin/kcadm.sh; C=/tmp/kcadm-$$$$.config; \
	  $$K config credentials --config $$C --server http://localhost:8080 --realm master \
	    --user "$$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$$(cat "$$KC_BOOTSTRAP_ADMIN_PASSWORD_FILE")" >/dev/null \
	  && $$K update realms/master --config $$C -s "attributes.frontendUrl=$(KEYCLOAK_ADMIN_URL)"; \
	  rc=$$?; rm -f $$C; exit $$rc'

.PHONY: uninstall-auth
uninstall-auth:                 ## Uninstall auth chart
	$(HELM) uninstall $(RELEASE_AUTH) --namespace $(NS_AUTH) || true

.PHONY: teardown-auth
teardown-auth: uninstall-auth  ## Uninstall auth + xóa namespace auth
	$(KUBECTL) delete namespace $(NS_AUTH) --ignore-not-found

.PHONY: pf-auth-keycloak
pf-auth-keycloak:               ## Port-forward keycloak admin → 8080
	$(KUBECTL) port-forward -n $(NS_AUTH) svc/$(RELEASE_AUTH)-keycloak-http 8080:8080

.PHONY: lint-portal
lint-portal:                    ## helm lint portal chart
	$(HELM) lint $(CHARTS_DIR)/portal

.PHONY: docker-build-portal
docker-build-portal:            ## Build iam + portal images (TAG mặc định dev-<short-sha>)
	@echo ">>> Building iam:$(REGISTRY)/alpha-platform/iam:$(TAG)"
	$(DOCKER) build -t $(REGISTRY)/alpha-platform/iam:$(TAG) \
	  -f ../apps/iam/Dockerfile ../apps/iam
	$(call ca-patch-image,$(REGISTRY)/alpha-platform/iam:$(TAG))
	@echo ">>> Building portal:$(REGISTRY)/alpha-platform/portal:$(TAG)"
	$(DOCKER) build -t $(REGISTRY)/alpha-platform/portal:$(TAG) \
	  -f ../apps/portal/Dockerfile ../apps/portal
	$(call ca-patch-image,$(REGISTRY)/alpha-platform/portal:$(TAG))

.PHONY: docker-push-portal
docker-push-portal:             ## Push iam + portal images
	$(call push-image,alpha-platform/iam:$(TAG))
	$(call push-image,alpha-platform/portal:$(TAG))

.PHONY: deploy-portal
deploy-portal: lint-portal      ## Cài portal chart → namespace portal
	$(HELM) upgrade --install $(RELEASE_PORTAL) $(CHARTS_DIR)/portal \
	  --namespace $(NS_PORTAL) --create-namespace \
	  --set iam.image.tag=$(TAG) \
	  --set portal.image.tag=$(TAG) \
	  --wait --timeout 10m

.PHONY: upgrade-portal
upgrade-portal: lint-portal     ## Upgrade portal chart (đặt tag cả hai image)
	$(HELM) upgrade $(RELEASE_PORTAL) $(CHARTS_DIR)/portal \
	  --namespace $(NS_PORTAL) \
	  --set iam.image.tag=$(TAG) \
	  --set portal.image.tag=$(TAG) \
	  --wait --timeout 10m

.PHONY: uninstall-portal
uninstall-portal:               ## Uninstall portal chart (giữ namespace)
	$(HELM) uninstall $(RELEASE_PORTAL) --namespace $(NS_PORTAL) || true

.PHONY: iam-secret
iam-secret:                     ## Ghi Vault portal/iam-secret (IAM_DATABASE_URL từ postgres-secret + IAM_KEYCLOAK_CLIENT_SECRET) nếu chưa có
	@state=$$(VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'err=$$(vault kv get secret/portal/iam-secret 2>&1 >/dev/null); rc=$$?; if [ $$rc -eq 0 ]; then echo EXISTS; elif printf "%s" "$$err" | grep -q "No value found"; then echo MISSING; else printf "%s\n" "$$err" >&2; exit 1; fi' </dev/null) || { echo "Error: không kiểm tra được portal/iam-secret trong Vault (lỗi khác 'chưa có')" >&2; exit 1; }; \
	if [ "$$state" = "EXISTS" ]; then \
	  echo "portal/iam-secret đã có trong Vault -- giữ nguyên (không xoay vòng)"; \
	elif [ "$$state" = "MISSING" ]; then \
	  pg_user=$$($(KUBECTL) -n $(NS_PLATFORM) get secret postgres-secret -o jsonpath='{.data.POSTGRES_USER}' | base64 -d) || { echo "Error: không đọc được POSTGRES_USER từ Secret postgres-secret (ns $(NS_PLATFORM))" >&2; exit 1; }; \
	  pg_pass=$$($(KUBECTL) -n $(NS_PLATFORM) get secret postgres-secret -o jsonpath='{.data.POSTGRES_PASSWORD}' | base64 -d) || { echo "Error: không đọc được POSTGRES_PASSWORD từ Secret postgres-secret (ns $(NS_PLATFORM))" >&2; exit 1; }; \
	  [ -n "$$pg_user" ] && [ -n "$$pg_pass" ] || { echo "Error: POSTGRES_USER/POSTGRES_PASSWORD rỗng trong Secret postgres-secret" >&2; exit 1; }; \
	  client_secret=$$(VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'vault kv get -field=IAM_ADMIN_CLIENT_SECRET secret/auth/keycloak-internal-clients' </dev/null) || { echo "Error: không đọc được IAM_ADMIN_CLIENT_SECRET từ auth/keycloak-internal-clients -- chạy 'make keycloak-internal-secrets' trước" >&2; exit 1; }; \
	  [ -n "$$client_secret" ] || { echo "Error: IAM_ADMIN_CLIENT_SECRET rỗng trong auth/keycloak-internal-clients" >&2; exit 1; }; \
	  PG_USER="$$pg_user" PG_PASS="$$pg_pass" CLIENT_SECRET="$$client_secret" python3 -c 'import json, os; from urllib.parse import quote; q = lambda v: quote(v, safe=""); print(json.dumps({"IAM_DATABASE_URL": "postgresql://%s:%s@postgres-service.platform.svc.cluster.local:5432/alpha_app" % (q(os.environ["PG_USER"]), q(os.environ["PG_PASS"])), "IAM_KEYCLOAK_CLIENT_SECRET": os.environ["CLIENT_SECRET"]}))' | \
	    VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh portal/iam-secret && \
	  echo "Đã ghi portal/iam-secret (2 khoá, giá trị không in ra)"; \
	else \
	  echo "Error: trạng thái Vault không hiểu được: '$$state'" >&2; exit 1; \
	fi

.PHONY: iam-bootstrap
iam-bootstrap:                  ## Tạo admin đầu tiên của portal (ADMIN_USERNAME=... ADMIN_EMAIL=...) qua kubectl exec vào pod iam
	@if [ -z "$(ADMIN_USERNAME)" ] || [ -z "$(ADMIN_EMAIL)" ]; then \
	  echo "Lỗi: cần ADMIN_USERNAME và ADMIN_EMAIL (vd: make iam-bootstrap ADMIN_USERNAME=sy ADMIN_EMAIL=sy@example.com)" >&2; \
	  exit 2; \
	fi
	$(KUBECTL) -n $(NS_PORTAL) exec deploy/iam -- python -m iam.bootstrap --username '$(ADMIN_USERNAME)' --email '$(ADMIN_EMAIL)'

.PHONY: deploy-all
.PHONY: apply-netpol
apply-netpol:                   ## Apply NetworkPolicy cho data/vault/auth/airflow/monitoring
	$(KUBECTL) apply -f $(INFRA_DIR)/network-policies/

deploy-all: setup-infra deploy-data deploy-platform deploy-airflow deploy-auth   ## Deploy toàn bộ stack (data → platform → airflow → auth)
	@echo ""
	@echo "================================================"
	@echo "✅ Toàn bộ stack deployed"
	@echo "================================================"
	@echo "Namespaces:"
	@$(KUBECTL) get ns -l purpose
	@echo ""
	@echo "Helm releases:"
	@$(HELM) list -A

.PHONY: clean-all
clean-all:                      ## Uninstall tất cả charts + xóa namespaces + cluster-wide infra
	@echo "WARNING: xóa toàn bộ deployed resources."
	@read -p "Continue? [y/N] " r && [ "$$r" = "y" ]
	$(MAKE) teardown-airflow
	$(MAKE) teardown-auth
	$(MAKE) teardown-data
	$(MAKE) teardown-platform
	$(MAKE) teardown-infra
	@echo ""
	@echo "================================================"
	@echo "✅ Cluster đã sạch"
	@echo "================================================"

define ca-patch-image
	@echo ">>> ca-patch $1"
	u=$$($(DOCKER) image inspect -f '{{.Config.User}}' $1) && \
	$(DOCKER) build --build-arg BASE=$1 --build-arg RUN_USER=$${u:-root} -t $1 $(INFRA_DIR)/ca-patch
endef

.PHONY: docker-build-airflow
docker-build-airflow:           ## Build airflow image từ repo root
	$(DOCKER) build -t $(REGISTRY)/alpha-lakehouse/airflow:$(AIRFLOW_TAG) \
	  -f ../infra/airflow/Dockerfile ..
	$(call ca-patch-image,$(REGISTRY)/alpha-lakehouse/airflow:$(AIRFLOW_TAG))

.PHONY: docker-push-airflow
docker-push-airflow:            ## Push airflow image
	$(call push-image,alpha-lakehouse/airflow:$(AIRFLOW_TAG))

.PHONY: docker-build-airflow-k8s
docker-build-airflow-k8s:       ## Build airflow-k8s image (context = repo root)
	$(DOCKER) build \
	  --build-arg BASE_IMAGE=$(REGISTRY)/alpha-lakehouse/airflow:$(AIRFLOW_TAG) \
	  -t $(REGISTRY)/alpha-lakehouse/airflow-k8s:$(AIRFLOW_TAG) \
	  -f ../infra/airflow/Dockerfile.k8s ..
	$(call ca-patch-image,$(REGISTRY)/alpha-lakehouse/airflow-k8s:$(AIRFLOW_TAG))

.PHONY: docker-push-airflow-k8s
docker-push-airflow-k8s:        ## Push airflow-k8s image
	$(call push-image,alpha-lakehouse/airflow-k8s:$(AIRFLOW_TAG))

.PHONY: docker-build-spark
docker-build-spark:             ## Build spark image (context = infra/spark)
	$(DOCKER) build -t $(REGISTRY)/alpha-lakehouse/spark:$(LOCAL_TAG) \
	  -f ../infra/spark/Dockerfile ../infra/spark
	$(call ca-patch-image,$(REGISTRY)/alpha-lakehouse/spark:$(LOCAL_TAG))

.PHONY: docker-push-spark
docker-push-spark:              ## Push spark image
	$(call push-image,alpha-lakehouse/spark:$(LOCAL_TAG))

.PHONY: docker-build-spark-k8s
docker-build-spark-k8s:         ## Build spark-k8s image (context = repo root)
	$(DOCKER) build \
	  --build-arg BASE_IMAGE=$(REGISTRY)/alpha-lakehouse/spark:$(LOCAL_TAG) \
	  -t $(REGISTRY)/alpha-lakehouse/spark-k8s:$(LOCAL_TAG) \
	  -f ../infra/spark/Dockerfile.k8s ..
	$(call ca-patch-image,$(REGISTRY)/alpha-lakehouse/spark-k8s:$(LOCAL_TAG))

.PHONY: docker-push-spark-k8s
docker-push-spark-k8s:          ## Push spark-k8s image
	$(call push-image,alpha-lakehouse/spark-k8s:$(LOCAL_TAG))

.PHONY: docker-build-hive-metastore
docker-build-hive-metastore:    ## Build hive-metastore image (context = infra/hive-metastore)
	$(DOCKER) build -t $(REGISTRY)/alpha-lakehouse/hive-metastore:$(LOCAL_TAG) \
	  -f ../infra/hive-metastore/Dockerfile ../infra/hive-metastore
	$(call ca-patch-image,$(REGISTRY)/alpha-lakehouse/hive-metastore:$(LOCAL_TAG))

.PHONY: docker-push-hive-metastore
docker-push-hive-metastore:     ## Push hive-metastore image
	$(call push-image,alpha-lakehouse/hive-metastore:$(LOCAL_TAG))

.PHONY: docker-build-dbt
docker-build-dbt:               ## Build dbt image (FROM spark:local, nên build spark trước)
	$(DOCKER) build \
	  --build-arg SPARK_BASE=$(REGISTRY)/alpha-lakehouse/spark \
	  -t $(REGISTRY)/alpha-lakehouse/dbt:$(LOCAL_TAG) \
	  -f ../infra/dbt/Dockerfile ../infra/dbt
	$(call ca-patch-image,$(REGISTRY)/alpha-lakehouse/dbt:$(LOCAL_TAG))

.PHONY: docker-push-dbt
docker-push-dbt:                ## Push dbt image
	$(call push-image,alpha-lakehouse/dbt:$(LOCAL_TAG))

SUPERSET_TAG ?= 6.1.0-1

.PHONY: superset-image
superset-image:                 ## Build + push image Superset (upstream 6.1.0 + trino + authlib) qua REGISTRY_PUSH :5001
	$(DOCKER) build -t $(REGISTRY)/alpha-lakehouse/superset:$(SUPERSET_TAG) \
	  -f ../infra/superset/Dockerfile ../infra/superset
	$(call ca-patch-image,$(REGISTRY)/alpha-lakehouse/superset:$(SUPERSET_TAG))
	$(call push-image,alpha-lakehouse/superset:$(SUPERSET_TAG))

.PHONY: docker-build-platform
docker-build-platform:          ## Build api+web+worker images (TAG mặc định dev-<short-sha>)
	@echo ">>> Building api:$(REGISTRY)/alpha-platform/api:$(TAG)"
	$(DOCKER) build -t $(REGISTRY)/alpha-platform/api:$(TAG) \
	  -f ../apps/api/Dockerfile.k8s ..
	$(call ca-patch-image,$(REGISTRY)/alpha-platform/api:$(TAG))
	@echo ">>> Building web:$(REGISTRY)/alpha-platform/web:$(TAG)"
	$(DOCKER) build -t $(REGISTRY)/alpha-platform/web:$(TAG) \
	  -f ../apps/web/Dockerfile ../apps/web
	$(call ca-patch-image,$(REGISTRY)/alpha-platform/web:$(TAG))
	@echo ">>> Building worker:$(REGISTRY)/alpha-platform/worker:$(TAG)"
	$(DOCKER) build -t $(REGISTRY)/alpha-platform/worker:$(TAG) \
	  -f ../apps/worker/Dockerfile.k8s ..
	$(call ca-patch-image,$(REGISTRY)/alpha-platform/worker:$(TAG))

.PHONY: docker-push-platform
docker-push-platform:           ## Push api+web+worker images
	$(call push-image,alpha-platform/api:$(TAG))
	$(call push-image,alpha-platform/web:$(TAG))
	$(call push-image,alpha-platform/worker:$(TAG))

.PHONY: push-images
push-images: docker-build-platform docker-push-platform  ## Build & push api+web+worker images
	@echo ""
	@echo "✅ Platform images pushed:"
	@echo "   $(REGISTRY)/alpha-platform/api:$(TAG)"
	@echo "   $(REGISTRY)/alpha-platform/web:$(TAG)"
	@echo "   $(REGISTRY)/alpha-platform/worker:$(TAG)"

.PHONY: docker-build-all
docker-build-all:               ## Build tất cả 6 images (không push) — push spark trước khi build dbt
ifndef DOCKER_OK
	$(error ❌ Container CLI '$(DOCKER_BIN)' không có trên PATH. Chạy make từ node có Docker/podman/nerdctl, hoặc override: DOCKER=nerdctl make docker-build-all. Ví dụ: ssh devops@192.168.145.95 'cd alpha-lakehouse-platform/k8s && make docker-build-all')
endif
	@echo "================================================"
	@echo "Building 6 images to registry: $(REGISTRY)"
	@echo "================================================"
	$(MAKE) docker-build-airflow
	$(MAKE) docker-build-spark
	$(MAKE) docker-push-spark
	$(MAKE) docker-build-hive-metastore
	$(MAKE) docker-build-dbt
	$(MAKE) docker-build-platform
	@echo ""
	@echo "✅ All 6 images built:"
	@echo "   $(REGISTRY)/alpha-lakehouse/airflow:$(AIRFLOW_TAG)"
	@echo "   $(REGISTRY)/alpha-lakehouse/spark:$(LOCAL_TAG)"
	@echo "   $(REGISTRY)/alpha-lakehouse/hive-metastore:$(LOCAL_TAG)"
	@echo "   $(REGISTRY)/alpha-lakehouse/dbt:$(LOCAL_TAG)"
	@echo "   $(REGISTRY)/alpha-platform/api:$(TAG)"
	@echo "   $(REGISTRY)/alpha-platform/web:$(TAG)"
	@echo "   $(REGISTRY)/alpha-platform/worker:$(TAG)"

.PHONY: docker-push-all
docker-push-all:                ## Build + push tất cả 6 images
ifndef DOCKER_OK
	$(error ❌ Container CLI '$(DOCKER_BIN)' không có trên PATH. Chạy make từ node có Docker/podman/nerdctl, hoặc override: DOCKER=nerdctl make docker-push-all)
endif
	$(MAKE) docker-build-all
	@echo ""
	@echo "================================================"
	@echo "Pushing 6 images to registry: $(REGISTRY)"
	@echo "================================================"
	$(MAKE) docker-push-airflow
	$(MAKE) docker-push-hive-metastore
	$(MAKE) docker-push-dbt
	$(MAKE) docker-push-platform
	@echo ""
	@echo "================================================"
	@echo "✅ All 6 images pushed"
	@echo "================================================"

define push-image
	$(DOCKER) tag $(REGISTRY)/$1 $(REGISTRY_PUSH)/$1
	$(DOCKER) push $(REGISTRY_PUSH)/$1
endef

define pull-tag-push
	@echo ">>> Pulling $1"
	$(DOCKER) pull $1 || { echo "❌ Pull failed: $1"; exit 1; }
	@echo ">>> Tagging as $${REGISTRY}/$2"
	$(DOCKER) tag $1 $${REGISTRY}/$2
	$(DOCKER) tag $1 $${REGISTRY_PUSH}/$2
	@echo ">>> Pushing $${REGISTRY_PUSH}/$2 (tên image local giữ $${REGISTRY}/$2)"
	$(DOCKER) push $${REGISTRY_PUSH}/$2
endef

.PHONY: pull-and-push-upstream
pull-and-push-upstream:         ## Pull + retag + push tất cả upstream images (keycloak/oauth2-proxy/minio/trino/strimzi)
ifndef DOCKER_OK
	$(error ❌ Container CLI '$(DOCKER_BIN)' không có trên PATH. Chạy make từ node có Docker/podman/nerdctl, hoặc override: DOCKER=nerdctl make pull-and-push-upstream)
endif
	@echo "================================================"
	@echo "Pulling upstream images → $(REGISTRY)"
	@echo "================================================"
	$(call pull-tag-push,docker.io/bitnamilegacy/keycloak:26.3.3-debian-12-r0,docker.io/bitnamilegacy/keycloak:26.3.3-debian-12-r0)
	$(call pull-tag-push,quay.io/adorsys/keycloak-config-cli:6.5.1-26,quay.io/adorsys/keycloak-config-cli:6.5.1-26)
	$(call pull-tag-push,quay.io/oauth2-proxy/oauth2-proxy:v7.6.0,quay.io/oauth2-proxy/oauth2-proxy:v7.6.0)
	$(call pull-tag-push,docker.io/bitis2004/minio:RELEASE.2025-04-22T22-12-26Z,docker.io/bitis2004/minio:RELEASE.2025-04-22T22-12-26Z)
	$(call pull-tag-push,docker.io/bitis2004/mc:RELEASE.2025-04-16T18-13-26Z,docker.io/bitis2004/mc:RELEASE.2025-04-16T18-13-26Z)
	$(call pull-tag-push,trinodb/trino:481,trinodb/trino:481)
	$(call pull-tag-push,quay.io/strimzi/operator:1.2.0,quay.io/strimzi/operator:1.2.0)
	@echo ""
	@echo "================================================"
	@echo "✅ Upstream images pushed to $(REGISTRY)"
	@echo "================================================"
	@echo "Verify:"
	@curl -sk "http://$(REGISTRY)/v2/_catalog" 2>/dev/null || true
	@echo ""

.PHONY: template-platform
template-platform:               ## Render platform chart to stdout (for inspection)
	$(HELM) template $(RELEASE_PLATFORM) $(CHARTS_DIR)/platform \
	  --namespace $(NS_PLATFORM)

.PHONY: template-platform-prod
template-platform-prod:          ## Render with prod registry + prod ingress hosts
	$(HELM) template $(RELEASE_PLATFORM) $(CHARTS_DIR)/platform \
	  --namespace $(NS_PLATFORM) \
	  --set frontend.ingress.host=alpha.sunstack.org \
	  --set ingress.frontendHost=alpha.sunstack.org

.PHONY: ingress-auth-secret
ingress-auth-secret:            ## Ghi Secret basic auth alpha-ui-basic-auth vào Vault (shared) — XOAY VÒNG secret, ESO đẩy xuống ≤ 1h (cần UI_BASIC_AUTH_PASSWORD)
	@if [ -z "$$UI_BASIC_AUTH_PASSWORD" ]; then \
	  echo "Error: UI_BASIC_AUTH_PASSWORD is required" >&2; \
	  exit 1; \
	fi; \
	user="$${UI_BASIC_AUTH_USER:-admin}"; \
	hash=$$(printf "%s" "$$UI_BASIC_AUTH_PASSWORD" | openssl passwd -apr1 -stdin); \
	export UI_BASIC_AUTH_USER="$$user" UI_BASIC_AUTH_HASH="$$hash"; \
	python3 -c 'import os, json; print(json.dumps({"auth": f"{os.environ.get(\"UI_BASIC_AUTH_USER\", \"admin\")}:{os.environ.get(\"UI_BASIC_AUTH_HASH\", \"\")}"}))' | \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh shared/alpha-ui-basic-auth

.PHONY: deploy-ingress
deploy-ingress: iam-preflight apply-external-secrets  ## Deploy 13 Ingress rules (airflow, flower, minio, spark, trino, keycloak, auth, grafana, superset, vault, rancher, gitlab x2)
	$(KUBECTL) apply -f $(INFRA_DIR)/ingress/airflow.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/ingress/data.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/ingress/auth.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/ingress/monitoring.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/ingress/vault.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/ingress/rancher.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/ingress/gitlab.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/ingress/superset.yaml
	$(KUBECTL) get ingress -A

.PHONY: iam-preflight
iam-preflight:                  ## Kiểm iam sẵn sàng (rollout + /authz và /authn không cookie = 401) trước khi áp Ingress có auth-url
	@if ! grep -Eqs '^[[:space:]]*nginx\.ingress\.kubernetes\.io/auth-url:' $(INFRA_DIR)/ingress/*.yaml; then \
	  echo "iam-preflight: không Ingress nào dùng auth-url -- bỏ qua"; exit 0; \
	fi; \
	$(KUBECTL) -n $(NS_PORTAL) rollout status deploy/iam --timeout=120s || { echo "Error (iam-preflight): Deployment iam (ns $(NS_PORTAL)) chưa sẵn sàng -- không áp Ingress có auth-url" >&2; exit 1; }; \
	code=$$($(KUBECTL) -n $(NS_PORTAL) exec deploy/iam -- python -c 'import httpx; print(httpx.get("http://localhost:8000/authz?action=portal:Access", timeout=10).status_code)') || { echo "Error (iam-preflight): không gọi được /authz trong pod iam" >&2; exit 1; }; \
	if [ "$$code" != "401" ]; then \
	  echo "Error (iam-preflight): /authz không cookie trả '$$code' (cần 401) -- kiểm oauth2-proxy-internal/DB trước khi áp Ingress" >&2; exit 1; \
	fi; \
	code=$$($(KUBECTL) -n $(NS_PORTAL) exec deploy/iam -- python -c 'import httpx; print(httpx.get("http://localhost:8000/authn", timeout=10).status_code)') || { echo "Error (iam-preflight): không gọi được /authn trong pod iam" >&2; exit 1; }; \
	if [ "$$code" != "401" ]; then \
	  echo "Error (iam-preflight): /authn không cookie trả '$$code' (cần 401) -- image iam chưa có /authn? upgrade-portal trước deploy-ingress" >&2; exit 1; \
	fi; \
	actions=$$(grep -hoEs 'authz\?action=[A-Za-z]+:[A-Za-z]+' $(INFRA_DIR)/ingress/*.yaml | sed 's/.*=//' | sort -u | tr '\n' ' '); \
	if [ -n "$$actions" ]; then \
	  codes=$$($(KUBECTL) -n $(NS_PORTAL) exec deploy/iam -- python -c 'import sys, httpx; print(" ".join(str(httpx.get("http://localhost:8000/authz", params={"action": a}, timeout=10).status_code) for a in sys.argv[1:]))' $$actions) || { echo "Error (iam-preflight): không gọi được /authz theo action trong pod iam" >&2; exit 1; }; \
	  for c in $$codes; do \
	    if [ "$$c" != "401" ]; then \
	      echo "Error (iam-preflight): /authz không cookie trả '$$codes' cho action '$$actions' (cần toàn 401) -- 500 = action chưa có trong catalog của image iam đang chạy: upgrade-portal trước deploy-ingress" >&2; exit 1; \
	    fi; \
	  done; \
	fi; \
	echo "iam-preflight: OK (/authz và /authn không cookie = 401)"

.PHONY: mirror-secrets-images
mirror-secrets-images:          ## Mirror Vault + ESO images vào local registry
ifndef DOCKER_OK
	$(error ❌ Container CLI '$(DOCKER_BIN)' không có trên PATH.)
endif
	@echo "================================================"
	@echo "Mirroring Vault + ESO images → $(REGISTRY)"
	@echo "================================================"
	$(call pull-tag-push,hashicorp/vault:2.0.4,hashicorp/vault:2.0.4)
	$(call pull-tag-push,ghcr.io/external-secrets/external-secrets:v2.12.0,ghcr.io/external-secrets/external-secrets:v2.12.0)

.PHONY: lint-vault
lint-vault:                     ## helm lint vault chart với override
	$(HELM) lint $(CHARTS_DIR)/vault -f $(CHARTS_DIR)/vault/values-override.yaml

.PHONY: deploy-vault
deploy-vault: lint-vault        ## Cài đặt Vault (PV tĩnh + chart + ingress; không --wait vì pod chưa Ready trước khi init)
	$(KUBECTL) apply -f $(INFRA_DIR)/vault/pv.yaml
	$(HELM) upgrade --install $(RELEASE_VAULT) $(CHARTS_DIR)/vault \
	  --namespace $(NS_VAULT) \
	  -f $(CHARTS_DIR)/vault/values-override.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/ingress/vault.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/ingress/rancher.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/network-policies/vault.yaml

.PHONY: status-vault
status-vault:                   ## Trạng thái Vault pods + vault status
	$(KUBECTL) get pods -n $(NS_VAULT)
	@echo ""
	@echo ">>> Vault status:"
	@$(KUBECTL) exec -n $(NS_VAULT) vault-0 -c vault -- vault status 2>/dev/null || true

.PHONY: uninstall-vault
uninstall-vault:                ## Gỡ bỏ Vault helm release (giữ PVC + data)
	$(HELM) uninstall $(RELEASE_VAULT) --namespace $(NS_VAULT) || true
	$(KUBECTL) delete -f $(INFRA_DIR)/ingress/vault.yaml --ignore-not-found

.PHONY: vault-oidc-setup
vault-oidc-setup:               ## Bật auth OIDC + policy reader/admin + nhóm vault-reader/vault-admin trong Vault (idempotent)
	VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) \
	  $(INFRA_DIR)/vault/vault-exec.sh 'vault policy write reader -' < $(INFRA_DIR)/vault/policy-reader.hcl
	VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) \
	  $(INFRA_DIR)/vault/vault-exec.sh 'vault policy write admin -' < $(INFRA_DIR)/vault/policy-admin.hcl
	VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) \
	  $(INFRA_DIR)/vault/vault-exec.sh 'sh -s' < $(INFRA_DIR)/vault/oidc-setup.sh

.PHONY: vault-init
vault-init:                     ## Khởi tạo Vault lần đầu (ghi file init, tạo unseal secret, chờ unseal)
	@if [ -f "$(VAULT_INIT_FILE)" ]; then \
	  echo "Lỗi: File $(VAULT_INIT_FILE) đã tồn tại. Không ghi đè để tránh mất root token." >&2; \
	  exit 1; \
	fi; \
	status_json=$$($(KUBECTL) exec -n $(NS_VAULT) vault-0 -c vault -- vault status -format=json 2>/dev/null || true); \
	init_status=$$(printf '%s' "$$status_json" | python3 -c 'import sys, json; print(str(json.load(sys.stdin).get("initialized", False)).lower())' 2>/dev/null || echo "false"); \
	if [ "$$init_status" = "true" ]; then \
	  echo "Vault đã được khởi tạo (initialized=true). Bỏ qua bước init."; \
	  exit 0; \
	fi; \
	umask 077; \
	$(KUBECTL) exec -n $(NS_VAULT) vault-0 -c vault -- vault operator init -key-shares=1 -key-threshold=1 -format=json > "$(VAULT_INIT_FILE)" || { rm -f "$(VAULT_INIT_FILE)"; exit 1; }; \
	chmod 600 "$(VAULT_INIT_FILE)"; \
	python3 -c 'import json; print(json.load(open("$(VAULT_INIT_FILE)"))["unseal_keys_b64"][0], end="")' | \
	  $(KUBECTL) create secret generic vault-unseal-key -n $(NS_VAULT) --from-file=key=/dev/stdin --dry-run=client -o yaml | \
	  $(KUBECTL) apply -f -; \
	$(KUBECTL) delete pod vault-0 -n $(NS_VAULT); \
	echo "Chờ Vault tự unseal (tối đa 120s)..."; \
	deadline=$$(( $$(date +%s) + 120 )); \
	unsealed=false; \
	while [ $$(date +%s) -lt $$deadline ]; do \
	  status_out=$$($(KUBECTL) exec -n $(NS_VAULT) vault-0 -c vault -- vault status -format=json 2>/dev/null || true); \
	  is_sealed=$$(printf '%s' "$$status_out" | python3 -c 'import sys, json; print(str(json.load(sys.stdin).get("sealed", True)).lower())' 2>/dev/null || echo "true"); \
	  if [ "$$is_sealed" = "false" ]; then \
	    unsealed=true; \
	    break; \
	  fi; \
	  sleep 3; \
	done; \
	if [ "$$unsealed" != "true" ]; then \
	  echo "Lỗi: Timeout chờ Vault unseal (120s)" >&2; \
	  exit 1; \
	fi; \
	echo "Root token ở $(VAULT_INIT_FILE) — sao lưu file này ra ngoài repo."

.PHONY: mirror-monitoring-images
mirror-monitoring-images:       ## Mirror image kube-prometheus-stack vào local registry (spec 2026-10-08-monitoring §5)
ifndef DOCKER_OK
	$(error ❌ Container CLI '$(DOCKER_BIN)' không có trên PATH.)
endif
	@echo "================================================"
	@echo "Mirroring monitoring images → $(REGISTRY)"
	@echo "================================================"
	$(call pull-tag-push,quay.io/prometheus/prometheus:v3.14.0-distroless,quay.io/prometheus/prometheus:v3.14.0-distroless)
	$(call pull-tag-push,quay.io/prometheus-operator/prometheus-operator:v0.94.0,quay.io/prometheus-operator/prometheus-operator:v0.94.0)
	$(call pull-tag-push,quay.io/prometheus-operator/prometheus-config-reloader:v0.94.0,quay.io/prometheus-operator/prometheus-config-reloader:v0.94.0)
	$(call pull-tag-push,registry.k8s.io/kube-state-metrics/kube-state-metrics:v2.20.0,registry.k8s.io/kube-state-metrics/kube-state-metrics:v2.20.0)
	$(call pull-tag-push,quay.io/prometheus/node-exporter:v1.12.1-distroless,quay.io/prometheus/node-exporter:v1.12.1-distroless)
	$(call pull-tag-push,docker.io/grafana/grafana:13.2.2-distroless,docker.io/grafana/grafana:13.2.2-distroless)
	$(call pull-tag-push,quay.io/kiwigrid/k8s-sidecar:2.11.2,quay.io/kiwigrid/k8s-sidecar:2.11.2)

.PHONY: lint-monitoring
lint-monitoring:                ## helm lint chart kube-prometheus-stack với override
	$(HELM) lint $(CHARTS_DIR)/kube-prometheus-stack -f $(CHARTS_DIR)/kube-prometheus-stack/values-override.yaml

.PHONY: apply-external-secrets-monitoring
apply-external-secrets-monitoring: ## Apply ExternalSecret grafana-admin + grafana-smtp (ns monitoring), chờ Ready
	$(KUBECTL) apply -f $(INFRA_DIR)/external-secrets/monitoring.yaml
	$(KUBECTL) wait --for=condition=Ready externalsecret grafana-admin -n $(NS_MONITORING) --timeout=120s
	$(KUBECTL) wait --for=condition=Ready externalsecret grafana-smtp -n $(NS_MONITORING) --timeout=120s

.PHONY: deploy-monitoring
deploy-monitoring: lint-monitoring apply-external-secrets-monitoring ## Cài kube-prometheus-stack (PV tĩnh + ExternalSecret + chart, --wait)
	$(KUBECTL) apply -f $(INFRA_DIR)/monitoring/pv.yaml
	$(HELM) upgrade --install $(RELEASE_MONITORING) $(CHARTS_DIR)/kube-prometheus-stack \
	  --namespace $(NS_MONITORING) --create-namespace \
	  -f $(CHARTS_DIR)/kube-prometheus-stack/values-override.yaml \
	  --wait --timeout 10m
	$(KUBECTL) apply -f $(INFRA_DIR)/network-policies/monitoring.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/monitoring/nfs-server.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/monitoring/pve-host.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/monitoring/control-plane.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/monitoring/pve-vm-dashboard.yaml
	$(KUBECTL) -n $(NS_MONITORING) rollout status statefulset/prometheus-$(RELEASE_MONITORING)-kube-prom-prometheus --timeout=5m

.PHONY: upgrade-monitoring
upgrade-monitoring: lint-monitoring ## Nâng cấp kube-prometheus-stack (không apply lại PV)
	$(HELM) upgrade --install $(RELEASE_MONITORING) $(CHARTS_DIR)/kube-prometheus-stack \
	  --namespace $(NS_MONITORING) \
	  -f $(CHARTS_DIR)/kube-prometheus-stack/values-override.yaml \
	  --wait --timeout 10m
	$(KUBECTL) apply -f $(INFRA_DIR)/monitoring/nfs-server.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/monitoring/pve-host.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/monitoring/control-plane.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/monitoring/pve-vm-dashboard.yaml
	$(KUBECTL) -n $(NS_MONITORING) rollout status statefulset/prometheus-$(RELEASE_MONITORING)-kube-prom-prometheus --timeout=5m

.PHONY: upgrade-metrics-server
upgrade-metrics-server:         ## Sửa lỗi x509 metrics-server (--kubelet-insecure-tls) qua helm upgrade (spec 2026-10-08-monitoring §6)
	$(HELM) upgrade metric-server metric-server/metrics-server --version 3.14.0 \
	  --namespace kube-system --force-conflicts \
	  -f $(INFRA_DIR)/metrics-server/values.yaml

.PHONY: coredns-spread
coredns-spread:                 ## Patch CoreDNS: hai replica ở hai node LAN, master-5 dự phòng (chạy lại sau kubeadm upgrade)
	$(KUBECTL) -n kube-system patch deployment coredns --type merge --patch-file $(INFRA_DIR)/coredns/scheduling-patch.yaml
	$(KUBECTL) -n kube-system rollout status deployment/coredns --timeout=3m
	$(KUBECTL) -n kube-system get pods -l k8s-app=kube-dns -o wide

.PHONY: mirror-logging-images
mirror-logging-images:          ## Mirror image Loki + Alloy vào local registry (spec 2026-10-30-central-logging-loki)
ifndef DOCKER_OK
	$(error ❌ Container CLI '$(DOCKER_BIN)' không có trên PATH.)
endif
	$(call pull-tag-push,docker.io/grafana/loki:3.6.16,docker.io/grafana/loki:3.6.16)
	$(call pull-tag-push,docker.io/grafana/alloy:v1.21.3,docker.io/grafana/alloy:v1.21.3)
	$(call pull-tag-push,quay.io/prometheus-operator/prometheus-config-reloader:v0.94.2,quay.io/prometheus-operator/prometheus-config-reloader:v0.94.2)

.PHONY: lint-logging
lint-logging:                   ## helm lint chart Loki + Alloy với override
	$(HELM) lint $(CHARTS_DIR)/loki -f $(CHARTS_DIR)/loki/values-override.yaml
	$(HELM) lint $(CHARTS_DIR)/alloy -f $(CHARTS_DIR)/alloy/values-override.yaml

.PHONY: deploy-logging
deploy-logging: lint-logging    ## Cài Loki + Alloy -> ns monitoring (apply PV trước)
	$(KUBECTL) apply -f $(INFRA_DIR)/monitoring/loki-pv.yaml
	$(HELM) upgrade --install $(RELEASE_LOKI) $(CHARTS_DIR)/loki --namespace $(NS_MONITORING) \
	  -f $(CHARTS_DIR)/loki/values-override.yaml --wait --timeout 10m
	$(HELM) upgrade --install $(RELEASE_ALLOY) $(CHARTS_DIR)/alloy --namespace $(NS_MONITORING) \
	  -f $(CHARTS_DIR)/alloy/values-override.yaml --wait --timeout 5m

.PHONY: upgrade-logging
upgrade-logging: lint-logging   ## Nâng cấp Loki + Alloy (không apply lại PV)
	$(HELM) upgrade --install $(RELEASE_LOKI) $(CHARTS_DIR)/loki --namespace $(NS_MONITORING) \
	  -f $(CHARTS_DIR)/loki/values-override.yaml --wait --timeout 10m
	$(HELM) upgrade --install $(RELEASE_ALLOY) $(CHARTS_DIR)/alloy --namespace $(NS_MONITORING) \
	  -f $(CHARTS_DIR)/alloy/values-override.yaml --wait --timeout 5m

.PHONY: mirror-descheduler-image
mirror-descheduler-image:       ## Mirror image descheduler 0.30.2 vào local registry (spec 2026-10-19 §3 D4)
ifndef DOCKER_OK
	$(error ❌ Container CLI '$(DOCKER_BIN)' không có trên PATH. Chạy make từ node có Docker/podman/nerdctl, hoặc override: DOCKER=nerdctl make mirror-descheduler-image)
endif
	@echo "================================================"
	@echo "Mirroring descheduler image → $(REGISTRY)"
	@echo "================================================"
	$(call pull-tag-push,registry.k8s.io/descheduler/descheduler:v0.30.2,registry.k8s.io/descheduler/descheduler:v0.30.2)

.PHONY: deploy-descheduler
deploy-descheduler:             ## Cài đặt CronJob descheduler 0.30.2 (ns kube-system, chu kỳ 30m, kéo pod lạc về master-5) — ĐÃ GỠ 2026-10-28
	$(call copy-regcred,kube-system)
	$(HELM) upgrade --install $(RELEASE_DESCHEDULER) $(CHARTS_DIR)/descheduler \
	  --namespace kube-system \
	  -f $(CHARTS_DIR)/descheduler/values-override.yaml \
	  --set cmdOptions.dry-run=$(DESCHEDULER_DRY_RUN)
	$(KUBECTL) -n kube-system get cronjob $(RELEASE_DESCHEDULER)

.PHONY: lint-eso
lint-eso:                       ## helm lint external-secrets chart với override
	$(HELM) lint $(CHARTS_DIR)/external-secrets -f $(CHARTS_DIR)/external-secrets/values-override.yaml

.PHONY: deploy-eso
deploy-eso: lint-eso            ## Cài đặt External Secrets Operator (chờ deployment Ready)
	$(HELM) upgrade --install $(RELEASE_ESO) $(CHARTS_DIR)/external-secrets \
	  --namespace $(NS_ESO) \
	  -f $(CHARTS_DIR)/external-secrets/values-override.yaml \
	  --wait --timeout 10m

.PHONY: status-eso
status-eso:                     ## Trạng thái External Secrets Operator pods
	$(KUBECTL) get pods -n $(NS_ESO)

.PHONY: uninstall-eso
uninstall-eso:                  ## Gỡ bỏ External Secrets Operator helm release
	$(HELM) uninstall $(RELEASE_ESO) --namespace $(NS_ESO) || true

.PHONY: vault-configure
vault-configure:                ## Cấu hình KV-v2, auth kubernetes, policy eso-read, role eso và ClusterSecretStore
	@echo ">>> 1. Bật engine KV-v2 tại path secret (nếu chưa có)..."
	VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) NS_VAULT=$(NS_VAULT) \
	  $(INFRA_DIR)/vault/vault-exec.sh 'vault secrets list -format=json | grep -q "\"secret/\"" || vault secrets enable -path=secret kv-v2' </dev/null
	@echo ">>> 2. Bật Kubernetes auth method (nếu chưa có)..."
	VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) NS_VAULT=$(NS_VAULT) \
	  $(INFRA_DIR)/vault/vault-exec.sh 'vault auth list -format=json | grep -q "\"kubernetes/\"" || vault auth enable kubernetes' </dev/null
	@echo ">>> 3. Cấu hình Kubernetes auth..."
	VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) NS_VAULT=$(NS_VAULT) \
	  $(INFRA_DIR)/vault/vault-exec.sh 'vault write auth/kubernetes/config kubernetes_host=https://kubernetes.default.svc' </dev/null
	@echo ">>> 4. Tạo policy eso-read..."
	VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) NS_VAULT=$(NS_VAULT) \
	  $(INFRA_DIR)/vault/vault-exec.sh 'vault policy write eso-read -' < $(INFRA_DIR)/vault/policy-eso-read.hcl
	@echo ">>> 5. Tạo role eso liên kết ServiceAccount external-secrets..."
	VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) NS_VAULT=$(NS_VAULT) \
	  $(INFRA_DIR)/vault/vault-exec.sh 'vault write auth/kubernetes/role/eso bound_service_account_names=external-secrets bound_service_account_namespaces=external-secrets policies=eso-read ttl=1h' </dev/null
	@echo ">>> 6. Apply ClusterSecretStore..."
	$(KUBECTL) apply -f $(INFRA_DIR)/external-secrets/cluster-secret-store.yaml
	@echo ">>> 7. Chờ ClusterSecretStore Ready..."
	$(KUBECTL) wait --for=condition=Ready clustersecretstore/vault --timeout=120s

.PHONY: vault-seed-from-cluster
vault-seed-from-cluster:        ## Seed secret từ K8s cluster vào Vault (NS= NAME= [VAULT_PATH=])
	@if [ -z "$(NS)" ] || [ -z "$(NAME)" ]; then \
	  echo "Error: NS và NAME là bắt buộc (vd: make vault-seed-from-cluster NS=data NAME=alpha-ui-basic-auth)" >&2; \
	  exit 2; \
	fi; \
	VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) \
	  $(INFRA_DIR)/vault/seed-from-cluster.sh $(NS) $(NAME) $(VAULT_PATH)

.PHONY: apply-external-secrets
apply-external-secrets:         ## Apply ExternalSecrets cho airflow và data, chờ Ready
	$(KUBECTL) apply -f $(INFRA_DIR)/external-secrets/airflow.yaml -f $(INFRA_DIR)/external-secrets/data.yaml
	$(KUBECTL) wait --for=condition=Ready externalsecret --all -n $(NS_AIRFLOW) --timeout=120s
	$(KUBECTL) wait --for=condition=Ready externalsecret --all -n $(NS_DATA) --timeout=120s

.PHONY: apply-external-secrets-auth
apply-external-secrets-auth:    ## Apply ExternalSecret keycloak-smtp (ns auth), chờ Ready
	$(KUBECTL) apply -f $(INFRA_DIR)/external-secrets/auth.yaml
	$(KUBECTL) wait --for=condition=Ready externalsecret keycloak-smtp -n $(NS_AUTH) --timeout=120s
	$(KUBECTL) wait --for=condition=Ready externalsecret keycloak-internal-clients -n $(NS_AUTH) --timeout=120s
	$(KUBECTL) wait --for=condition=Ready externalsecret oauth2-proxy-internal -n $(NS_AUTH) --timeout=120s
	$(KUBECTL) wait --for=condition=Ready externalsecret keycloak-airflow-clients -n $(NS_AUTH) --timeout=120s
	$(KUBECTL) wait --for=condition=Ready externalsecret keycloak-service-clients -n $(NS_AUTH) --timeout=120s

.PHONY: apply-external-secrets-superset
apply-external-secrets-superset: ## Apply ExternalSecret superset-env (ns superset), chờ Ready -- cần superset-secrets + superset-client-secret trước
	$(KUBECTL) create namespace $(NS_SUPERSET) --dry-run=client -o yaml | $(KUBECTL) apply -f -
	$(KUBECTL) apply -f $(INFRA_DIR)/external-secrets/superset.yaml
	$(KUBECTL) wait --for=condition=Ready externalsecret superset-env -n $(NS_SUPERSET) --timeout=120s

.PHONY: lint-superset
lint-superset:                  ## helm lint chart superset
	$(HELM) lint $(CHARTS_DIR)/superset

.PHONY: deploy-superset
deploy-superset: lint-superset wake-trino apply-external-secrets-superset ## Cài Superset (ns + regcred + ExternalSecret + NetworkPolicy + chart, --wait 25m); cần superset-secrets, superset-client-secret, superset-db, superset-image trước
	$(call copy-regcred,$(NS_SUPERSET))
	$(KUBECTL) apply -f $(INFRA_DIR)/network-policies/superset.yaml
	$(HELM) upgrade --install alpha-superset $(CHARTS_DIR)/superset \
	  --namespace $(NS_SUPERSET) \
	  --wait --timeout 25m

.PHONY: apply-external-secrets-airflow-keycloak
apply-external-secrets-airflow-keycloak: ## Apply ExternalSecret airflow-keycloak (ns airflow), chờ Ready -- cần keycloak-airflow-secrets trước
	$(KUBECTL) apply -f $(INFRA_DIR)/external-secrets/airflow-keycloak.yaml
	$(KUBECTL) wait --for=condition=Ready externalsecret airflow-keycloak -n $(NS_AIRFLOW) --timeout=120s

.PHONY: apply-external-secrets-service-oidc
apply-external-secrets-service-oidc: ## Apply ExternalSecret grafana-oidc (ns monitoring) + minio-oidc (ns data), chờ Ready -- cần keycloak-service-secrets trước
	$(KUBECTL) apply -f $(INFRA_DIR)/external-secrets/service-oidc.yaml
	$(KUBECTL) wait --for=condition=Ready externalsecret grafana-oidc -n $(NS_MONITORING) --timeout=120s
	$(KUBECTL) wait --for=condition=Ready externalsecret minio-oidc -n $(NS_DATA) --timeout=120s

.PHONY: vault-cutover-batch1
vault-cutover-batch1:           ## Chạy cut-over đợt 1 (6 Secret Makefile) qua cutover.sh
	VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) \
	  $(INFRA_DIR)/vault/cutover.sh $(INFRA_DIR)/vault/batch1.list -- \
	  $(KUBECTL) apply -f $(INFRA_DIR)/external-secrets/airflow.yaml -f $(INFRA_DIR)/external-secrets/data.yaml

.PHONY: vault-cutover-batch2
vault-cutover-batch2:           ## Chạy cut-over đợt 2 cho chart (CHART=platform|auth|data) qua cutover.sh --keep
	@if [ "$(CHART)" != "platform" ] && [ "$(CHART)" != "auth" ] && [ "$(CHART)" != "data" ]; then \
	  echo "Lỗi: CHART bắt buộc và phải là một trong: platform, auth, data (vd: make vault-cutover-batch2 CHART=auth)" >&2; \
	  exit 2; \
	fi; \
	VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) \
	  $(INFRA_DIR)/vault/cutover.sh --keep $(INFRA_DIR)/vault/batch2-$(CHART).list -- \
	  $(HELM) upgrade $(if $(filter platform,$(CHART)),$(RELEASE_PLATFORM),$(if $(filter auth,$(CHART)),$(RELEASE_AUTH),$(RELEASE_DATA))) $(CHARTS_DIR)/$(CHART) \
	    --namespace $(if $(filter platform,$(CHART)),$(NS_PLATFORM),$(if $(filter auth,$(CHART)),$(NS_AUTH),$(NS_DATA))) \
	    --reuse-values \
	    --set externalSecrets.enabled=true \
	    --wait \
	    --timeout $(if $(filter platform,$(CHART)),30m,$(if $(filter auth,$(CHART)),10m,15m))

define copy-regcred
	$(KUBECTL) get secret regcred -n $(NS_PLATFORM) -o json \
	  | python3 -c 'import json, sys; s = json.load(sys.stdin); s["metadata"] = {"name": s["metadata"]["name"]}; print(json.dumps(s))' \
	  | $(KUBECTL) apply -n $1 -f -
endef

.PHONY: mirror-tunnel-images
mirror-tunnel-images:           ## Mirror image cert-manager (+ cloudflared) vào local registry (spec cloudflare-tunnel §3)
ifndef DOCKER_OK
	$(error ❌ Container CLI '$(DOCKER_BIN)' không có trên PATH.)
endif
	@echo "================================================"
	@echo "Mirroring tunnel/cert images → $(REGISTRY)"
	@echo "================================================"
	$(call pull-tag-push,quay.io/jetstack/cert-manager-controller:$(CERT_MANAGER_VERSION),quay.io/jetstack/cert-manager-controller:$(CERT_MANAGER_VERSION))
	$(call pull-tag-push,quay.io/jetstack/cert-manager-webhook:$(CERT_MANAGER_VERSION),quay.io/jetstack/cert-manager-webhook:$(CERT_MANAGER_VERSION))
	$(call pull-tag-push,quay.io/jetstack/cert-manager-cainjector:$(CERT_MANAGER_VERSION),quay.io/jetstack/cert-manager-cainjector:$(CERT_MANAGER_VERSION))
	$(call pull-tag-push,quay.io/jetstack/cert-manager-startupapicheck:$(CERT_MANAGER_VERSION),quay.io/jetstack/cert-manager-startupapicheck:$(CERT_MANAGER_VERSION))
	$(call pull-tag-push,docker.io/cloudflare/cloudflared:$(CLOUDFLARED_VERSION),docker.io/cloudflare/cloudflared:$(CLOUDFLARED_VERSION))

.PHONY: cloudflare-token-secret
cloudflare-token-secret:        ## Ghi API token Cloudflare vào Vault cert-manager/cloudflare-api-token — XOAY VÒNG secret, ESO đẩy xuống ≤ 1h (cần CLOUDFLARE_API_TOKEN)
	@if [ -z "$$CLOUDFLARE_API_TOKEN" ]; then \
	  echo "Error: CLOUDFLARE_API_TOKEN is required" >&2; \
	  exit 1; \
	fi; \
	python3 -c 'import os, json; print(json.dumps({"api-token": os.environ["CLOUDFLARE_API_TOKEN"]}))' | \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh cert-manager/cloudflare-api-token

.PHONY: lint-cert-manager
lint-cert-manager:              ## helm lint chart cert-manager với override
	$(HELM) lint $(CHARTS_DIR)/cert-manager -f $(CHARTS_DIR)/cert-manager/values-override.yaml

.PHONY: ca-bundle
ca-bundle:                      ## Đẩy ConfigMap ca-bundle-patched (k8s/infra/ca-patch/ca-bundle.crt) vào CA_BUNDLE_NAMESPACES
	@for ns in $(CA_BUNDLE_NAMESPACES); do \
	  { $(KUBECTL) get namespace $$ns >/dev/null 2>&1 || $(KUBECTL) create namespace $$ns >/dev/null; } && \
	  $(KUBECTL) create configmap ca-bundle-patched -n $$ns \
	    --from-file=ca-certificates.crt=$(INFRA_DIR)/ca-patch/ca-bundle.crt --dry-run=client -o yaml | $(KUBECTL) apply -f - ; \
	done

CA_SCAN_IMAGES ?= alpha-lakehouse/airflow-k8s:$(AIRFLOW_TAG) alpha-lakehouse/spark-k8s:$(LOCAL_TAG) \
  alpha-lakehouse/hive-metastore:$(LOCAL_TAG) alpha-lakehouse/dbt:$(LOCAL_TAG) \
  alpha-platform/api:$(TAG) alpha-platform/web:$(TAG) alpha-platform/worker:$(TAG) \
  alpha-platform/iam:$(TAG) alpha-platform/portal:$(TAG)
.PHONY: ca-scan
ca-scan:                        ## Quét kho CA trong image registry (CA_SCAN_IMAGES); đỏ nếu còn root eMudhra/AAA
	@f=$$(mktemp) && for i in $(CA_SCAN_IMAGES); do echo "$(REGISTRY)/$$i"; done > $$f && \
	python3 -I $(INFRA_DIR)/ca-patch/scan.py $$f | tee $$f.out; rm -f $$f; \
	! grep -q '^DÍNH\|^ERR' $$f.out; r=$$?; rm -f $$f.out; exit $$r

.PHONY: deploy-cert-manager
deploy-cert-manager: lint-cert-manager ca-bundle ## Cài cert-manager + token + ClusterIssuer + Certificate *.sunstack.org, chờ Ready
	$(KUBECTL) apply -f $(INFRA_DIR)/namespaces.yaml
	$(call copy-regcred,$(NS_CERT_MANAGER))
	$(HELM) upgrade --install $(RELEASE_CERT_MANAGER) $(CHARTS_DIR)/cert-manager \
	  --namespace $(NS_CERT_MANAGER) \
	  -f $(CHARTS_DIR)/cert-manager/values-override.yaml \
	  --wait --timeout 10m
	$(KUBECTL) apply -f $(INFRA_DIR)/external-secrets/cert-manager.yaml
	$(KUBECTL) wait --for=condition=Ready externalsecret cloudflare-api-token -n $(NS_CERT_MANAGER) --timeout=120s
	$(KUBECTL) apply -f $(INFRA_DIR)/cert-manager/cluster-issuers.yaml
	sed 's/letsencrypt-prod/$(CERT_ISSUER)/' $(INFRA_DIR)/cert-manager/certificate.yaml | $(KUBECTL) apply -f -
	$(KUBECTL) wait --for=condition=Ready certificate/sunstack-wildcard -n $(NS_INGRESS) --timeout=5m
	$(KUBECTL) wait --for=jsonpath='{.metadata.annotations.cert-manager\.io/issuer-name}'=$(CERT_ISSUER) secret/sunstack-wildcard-tls -n $(NS_INGRESS) --timeout=5m

.PHONY: tunnel-credentials-secret
tunnel-credentials-secret:      ## Ghi credentials tunnel vào Vault cloudflared/tunnel-credentials — XOAY VÒNG secret (cần TUNNEL_CREDENTIALS_FILE)
	@if [ -z "$(TUNNEL_CREDENTIALS_FILE)" ] || [ ! -f "$(TUNNEL_CREDENTIALS_FILE)" ]; then \
	  echo "Error: TUNNEL_CREDENTIALS_FILE is required and must exist (file ~/.cloudflared/<TunnelID>.json)" >&2; \
	  exit 1; \
	fi; \
	python3 -I $(INFRA_DIR)/cloudflared/creds-to-kv.py "$(TUNNEL_CREDENTIALS_FILE)" | \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/kv-put.sh cloudflared/tunnel-credentials

.PHONY: deploy-tunnel
deploy-tunnel:                  ## Deploy cloudflared (ns + regcred + ExternalSecret + NetworkPolicy + ConfigMap + Deployment), chờ rollout
	$(KUBECTL) apply -f $(INFRA_DIR)/namespaces.yaml
	$(call copy-regcred,$(NS_CLOUDFLARED))
	$(KUBECTL) apply -f $(INFRA_DIR)/external-secrets/cloudflared.yaml
	$(KUBECTL) wait --for=condition=Ready externalsecret tunnel-credentials -n $(NS_CLOUDFLARED) --timeout=120s
	$(KUBECTL) apply -f $(INFRA_DIR)/network-policies/cloudflared.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/cloudflared/configmap.yaml -f $(INFRA_DIR)/cloudflared/deployment.yaml
	@sum=$$(sha256sum $(INFRA_DIR)/cloudflared/configmap.yaml | cut -c1-16); \
	$(KUBECTL) -n $(NS_CLOUDFLARED) patch deployment cloudflared --type merge \
	  -p "{\"spec\":{\"template\":{\"metadata\":{\"annotations\":{\"checksum/config\":\"$$sum\"}}}}}"
	$(KUBECTL) -n $(NS_CLOUDFLARED) rollout status deployment/cloudflared --timeout=3m

.PHONY: status-tunnel
status-tunnel:                  ## Trạng thái tunnel (pod Ready, kết nối Cloudflare) + chứng chỉ *.sunstack.org (issuer, hạn, gia hạn); exit 1 nếu còn < 21 ngày
	-$(KUBECTL) get pods -n $(NS_CLOUDFLARED) -o wide
	-$(KUBECTL) logs -n $(NS_CLOUDFLARED) -l app.kubernetes.io/name=cloudflared --prefix --tail=-1 | grep 'Registered tunnel connection' | tail -8
	-$(KUBECTL) get certificate -A
	-$(KUBECTL) get certificate sunstack-wildcard -n $(NS_INGRESS) -o jsonpath='notAfter={.status.notAfter} renewalTime={.status.renewalTime} Issuing={.status.conditions[?(@.type=="Issuing")].message}{"\n"}'
	@crt=$$($(KUBECTL) get secret sunstack-wildcard-tls -n $(NS_INGRESS) -o jsonpath='{.data.tls\.crt}' | base64 -d); \
	echo "$$crt" | openssl x509 -noout -subject -issuer -enddate; \
	if ! echo "$$crt" | openssl x509 -noout -checkend 1814400 >/dev/null; then \
	  echo "!!! CẢNH BÁO: chứng chỉ *.sunstack.org hết hạn trong < 21 ngày — gia hạn đang hỏng?" >&2; \
	  echo "!!! Xem: kubectl describe certificate sunstack-wildcard -n $(NS_INGRESS); kiểm token Cloudflare (Vault cert-manager/cloudflare-api-token)" >&2; \
	  exit 1; \
	fi

.PHONY: verify-access
verify-access:                  ## Đo lại chặn/mở của mọi tên *.sunstack.org qua Cloudflare (M1–M3 + biến thể né danh sách trắng)
	bash $(INFRA_DIR)/cloudflared/verify-access.sh

.PHONY: upgrade-ingress-nginx
upgrade-ingress-nginx:          ## Cài/upgrade ingress-nginx (values.yaml + values-override.yaml: chứng chỉ mặc định, IP thật, buffer 16k)
	$(HELM) upgrade --install $(RELEASE_INGRESS) $(CHARTS_DIR)/ingress-nginx \
	  --namespace $(NS_INGRESS) --create-namespace \
	  -f $(CHARTS_DIR)/ingress-nginx/values.yaml \
	  -f $(CHARTS_DIR)/ingress-nginx/values-override.yaml \
	  --wait --timeout 5m

.PHONY: mirror-kubernetes-mcp-image
mirror-kubernetes-mcp-image:    ## Mirror image kubernetes-mcp-server vào local registry
ifndef DOCKER_OK
	$(error ❌ Container CLI '$(DOCKER_BIN)' không có trên PATH.)
endif
	$(call pull-tag-push,quay.io/containers/kubernetes_mcp_server:$(KUBERNETES_MCP_VERSION),quay.io/containers/kubernetes_mcp_server:$(KUBERNETES_MCP_VERSION))

.PHONY: deploy-kubernetes-mcp
deploy-kubernetes-mcp:          ## Deploy kubernetes-mcp-server (ns + regcred + RBAC + NetworkPolicy + ConfigMap + Deployment + Ingress mcp.sunstack.org), chờ rollout
	$(KUBECTL) apply -f $(INFRA_DIR)/namespaces.yaml
	$(call copy-regcred,$(NS_KUBERNETES_MCP))
	$(KUBECTL) apply -f $(INFRA_DIR)/kubernetes-mcp/rbac.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/network-policies/mcp-system.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/kubernetes-mcp/config.yaml -f $(INFRA_DIR)/kubernetes-mcp/deployment.yaml
	@sum=$$(sha256sum $(INFRA_DIR)/kubernetes-mcp/config.yaml | cut -c1-16); \
	$(KUBECTL) -n $(NS_KUBERNETES_MCP) patch deployment kubernetes-mcp-server --type merge \
	  -p "{\"spec\":{\"template\":{\"metadata\":{\"annotations\":{\"checksum/config\":\"$$sum\"}}}}}"
	$(KUBECTL) -n $(NS_KUBERNETES_MCP) rollout status deployment/kubernetes-mcp-server --timeout=3m
	$(KUBECTL) apply -f $(INFRA_DIR)/ingress/kubernetes-mcp.yaml

REGISTRY_CA_FILE ?= /usr/local/share/ca-certificates/registry-ca.crt
KV_PUT ?= $(INFRA_DIR)/vault/kv-put.sh

.PHONY: coredns-gitlab-rewrite
coredns-gitlab-rewrite:         ## Chèn rewrite gitlab.sunstack.org -> ingress-nginx nội bộ vào Corefile (chạy lại sau kubeadm upgrade)
	$(KUBECTL) -n kube-system get configmap coredns -o json | python3 -I $(INFRA_DIR)/coredns/gitlab_rewrite.py | $(KUBECTL) apply -f -
	$(KUBECTL) -n kube-system rollout restart deployment/coredns
	$(KUBECTL) -n kube-system rollout status deployment/coredns --timeout=120s

.PHONY: runner-tokens
runner-tokens:                  ## Nạp token runner từ ENV_FILE vào Vault gitlab-runner/*-token, force-sync ESO, restart runner — XOAY VÒNG
	@if [ ! -f "$(ENV_FILE)" ]; then \
	  echo "Error: ENV_FILE '$(ENV_FILE)' not found" >&2; \
	  exit 1; \
	fi; \
	set -eo pipefail; \
	set -a; . $(ENV_FILE); set +a; \
	for v in GITLAB_RUNNER_BUILD_TOKEN GITLAB_RUNNER_DEPLOY_TOKEN; do \
	  eval "val=\$${$$v:-}"; \
	  case "$$val" in glrt-*) ;; *) echo "Error: $$v is required in $(ENV_FILE) and must start with glrt-" >&2; exit 1;; esac; \
	done; \
	printf '{"runner-token": "%s"}' "$$GITLAB_RUNNER_BUILD_TOKEN" | \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(KV_PUT) gitlab-runner/build-token; \
	printf '{"runner-token": "%s"}' "$$GITLAB_RUNNER_DEPLOY_TOKEN" | \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(KV_PUT) gitlab-runner/deploy-token; \
	for es in runner-build-token runner-deploy-token; do \
	  if $(KUBECTL) -n $(NS_GITLAB_RUNNER) get externalsecret $$es >/dev/null 2>&1; then \
	    $(KUBECTL) -n $(NS_GITLAB_RUNNER) annotate externalsecret $$es force-sync=$$(date +%s) --overwrite; \
	    $(KUBECTL) -n $(NS_GITLAB_RUNNER) wait --for=condition=Ready externalsecret $$es --timeout=120s; \
	  fi; \
	done; \
	for d in gitlab-runner-build gitlab-runner-deploy; do \
	  if $(KUBECTL) -n $(NS_GITLAB_RUNNER) get deployment $$d >/dev/null 2>&1; then \
	    $(KUBECTL) -n $(NS_GITLAB_RUNNER) rollout restart deployment/$$d; \
	  else echo "skip rollout restart: deployment/$$d chưa có"; fi; \
	done

.PHONY: registry-push-secret
registry-push-secret:           ## Nạp user/mật khẩu push registry từ ENV_FILE vào Vault gitlab-runner/registry-push, force-sync ESO
	@if [ ! -f "$(ENV_FILE)" ]; then \
	  echo "Error: ENV_FILE '$(ENV_FILE)' not found" >&2; \
	  exit 1; \
	fi; \
	set -eo pipefail; \
	set -a; . $(ENV_FILE); set +a; \
	for v in CI_REGISTRY_USER CI_REGISTRY_PASSWORD; do \
	  eval "val=\$${$$v:-}"; \
	  if [ -z "$$val" ]; then echo "Error: $$v is required in $(ENV_FILE)" >&2; exit 1; fi; \
	done; \
	python3 -I -c 'import json,os; print(json.dumps({"username": os.environ["CI_REGISTRY_USER"], "password": os.environ["CI_REGISTRY_PASSWORD"]}))' | \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(KV_PUT) gitlab-runner/registry-push; \
	if $(KUBECTL) -n $(NS_CI_JOBS) get externalsecret registry-push >/dev/null 2>&1; then \
	  $(KUBECTL) -n $(NS_CI_JOBS) annotate externalsecret registry-push force-sync=$$(date +%s) --overwrite; \
	  $(KUBECTL) -n $(NS_CI_JOBS) wait --for=condition=Ready externalsecret registry-push --timeout=120s; \
	fi

.PHONY: runner-cache-secret
runner-cache-secret:            ## Sinh khoá MinIO cache runner vào Vault gitlab-runner/runner-cache nếu chưa có, apply ExternalSecret, chờ Ready
	@state=$$(VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(INFRA_DIR)/vault/vault-exec.sh 'err=$$(vault kv get secret/gitlab-runner/runner-cache 2>&1 >/dev/null); rc=$$?; if [ $$rc -eq 0 ]; then echo EXISTS; elif printf "%s" "$$err" | grep -q "No value found"; then echo MISSING; else printf "%s\n" "$$err" >&2; exit 1; fi' </dev/null) || { echo "Error: không kiểm tra được gitlab-runner/runner-cache trong Vault (lỗi khác 'chưa có')" >&2; exit 1; }; \
	if [ "$$state" = "EXISTS" ]; then \
	  echo "gitlab-runner/runner-cache đã có trong Vault -- giữ nguyên (không xoay vòng)"; \
	elif [ "$$state" = "MISSING" ]; then \
	  secret=$$(openssl rand -hex 24) || { echo "Error: openssl rand thất bại" >&2; exit 1; }; \
	  CACHE_SECRET="$$secret" python3 -I -c 'import json, os; print(json.dumps({"accesskey": "gitlab-runner-cache", "secretkey": os.environ["CACHE_SECRET"]}))' | \
	    VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(KV_PUT) gitlab-runner/runner-cache || { echo "Error: ghi gitlab-runner/runner-cache vào Vault thất bại" >&2; exit 1; }; \
	  echo "Đã ghi gitlab-runner/runner-cache (2 khoá, giá trị không in ra)"; \
	else \
	  echo "Error: trạng thái Vault không hiểu được: '$$state'" >&2; exit 1; \
	fi; \
	$(KUBECTL) apply -f $(INFRA_DIR)/external-secrets/runner-cache.yaml || exit 1; \
	$(KUBECTL) -n $(NS_GITLAB_RUNNER) wait --for=condition=Ready externalsecret runner-cache-s3 --timeout=120s || exit 1; \
	$(KUBECTL) -n $(NS_DATA) wait --for=condition=Ready externalsecret minio-runner-cache --timeout=120s

.PHONY: registry-ca-configmap
registry-ca-configmap:          ## Tạo ConfigMap registry-ca (ca.crt từ REGISTRY_CA_FILE) trong ns ci-jobs
	$(KUBECTL) create configmap registry-ca -n $(NS_CI_JOBS) --from-file=ca.crt=$(REGISTRY_CA_FILE) --dry-run=client -o yaml | $(KUBECTL) apply -f -

PREPROD_HOST     ?= 192.168.145.105
PREPROD_SSH_USER ?= devops
PREPROD_KUBECONFIG ?= $(HOME)/.kube/preprod.yaml
PREPROD_SSH := ssh -o StrictHostKeyChecking=accept-new $(PREPROD_SSH_USER)@$(PREPROD_HOST)

.PHONY: preprod-k3s
preprod-k3s:                    ## Cài k3s v1.30.14+k3s1 trên VM pre-prod (scp CA + script, ssh chạy install-k3s.sh)
	scp -o StrictHostKeyChecking=accept-new $(REGISTRY_CA_FILE) $(INFRA_DIR)/preprod/install-k3s.sh $(INFRA_DIR)/preprod/registries.yaml.tpl $(PREPROD_SSH_USER)@$(PREPROD_HOST):/tmp/
	$(PREPROD_SSH) 'sudo install -d -m 755 /etc/rancher/k3s && sudo install -m 644 /tmp/$(notdir $(REGISTRY_CA_FILE)) /etc/rancher/k3s/registry-ca.crt && sudo REGISTRIES_TPL=/tmp/registries.yaml.tpl bash /tmp/install-k3s.sh'

.PHONY: preprod-bootstrap
preprod-bootstrap:              ## Pre-prod: apply rbac.yaml + cài ingress-nginx (vendor 4.15.1, ingress-values.yaml)
	KUBECONFIG=$(PREPROD_KUBECONFIG) $(KUBECTL) apply -f $(INFRA_DIR)/preprod/rbac.yaml
	KUBECONFIG=$(PREPROD_KUBECONFIG) $(HELM) upgrade --install ingress-nginx $(CHARTS_DIR)/ingress-nginx \
	  --namespace ingress-nginx --create-namespace \
	  -f $(CHARTS_DIR)/ingress-nginx/values.yaml \
	  -f $(INFRA_DIR)/preprod/ingress-values.yaml \
	  --wait --timeout 5m

.PHONY: preprod-kubeconfig-secret
preprod-kubeconfig-secret:      ## Nạp kubeconfig SA ci-deployer (pre-prod) vào Vault gitlab-runner/preprod-kubeconfig, force-sync ESO
	@set -eo pipefail; \
	KUBECONFIG=$(PREPROD_KUBECONFIG) KUBECTL=$(KUBECTL) $(INFRA_DIR)/preprod/mk-kubeconfig.sh | \
	  python3 -I -c 'import json,sys; print(json.dumps({"kubeconfig": sys.stdin.read()}))' | \
	  VAULT_INIT_FILE=$(VAULT_INIT_FILE) KUBECTL=$(KUBECTL) $(KV_PUT) gitlab-runner/preprod-kubeconfig; \
	if $(KUBECTL) -n $(NS_CI_DEPLOY) get externalsecret preprod-kubeconfig >/dev/null 2>&1; then \
	  $(KUBECTL) -n $(NS_CI_DEPLOY) annotate externalsecret preprod-kubeconfig force-sync=$$(date +%s) --overwrite; \
	  $(KUBECTL) -n $(NS_CI_DEPLOY) wait --for=condition=Ready externalsecret preprod-kubeconfig --timeout=120s; \
	fi

RELEASE_RUNNER_BUILD  ?= gitlab-runner-build
RELEASE_RUNNER_DEPLOY ?= gitlab-runner-deploy

KANIKO_UPSTREAM_DIGEST ?= sha256:9e22d0ba2c78cffbd47e2269aa6d3dc43fc3e3ecc6b61262399279dec5e67d45
KANIKO_LOCAL_DIGEST    ?= sha256:0acd73a81eb8a1a2f69cd431d0834bb53dce221f8b996f2d28a62a5e84abfdc9
CRANE_UPSTREAM_DIGEST ?= sha256:dfb14543fc9d2b6231e50af38bb6631f60b21e5f93489c18b1f92f1f23e712b1
CRANE_LOCAL_DIGEST    ?= sha256:b56c2508bd4851b78acf25a9a619136f1f9d69ea456eb593406bbd36f39ceae4

.PHONY: mirror-ci-images
mirror-ci-images:               ## Mirror image GitLab Runner 19.5.2, helper, kaniko v1.24.0-debug (ghim digest) vào local registry
ifndef DOCKER_OK
	$(error ❌ Container CLI '$(DOCKER_BIN)' không có trên PATH.)
endif
	$(call pull-tag-push,registry.gitlab.com/gitlab-org/gitlab-runner:alpine-v19.5.2,registry.gitlab.com/gitlab-org/gitlab-runner:alpine-v19.5.2)
	$(call pull-tag-push,registry.gitlab.com/gitlab-org/gitlab-runner/gitlab-runner-helper:x86_64-v19.5.2,registry.gitlab.com/gitlab-org/gitlab-runner/gitlab-runner-helper:x86_64-v19.5.2)
	$(call pull-tag-push,gcr.io/kaniko-project/executor@$(KANIKO_UPSTREAM_DIGEST),gcr.io/kaniko-project/executor:v1.24.0-debug)
	@got=$$($(DOCKER) inspect --format '{{json .RepoDigests}}' $${REGISTRY_PUSH}/gcr.io/kaniko-project/executor:v1.24.0-debug); \
	case "$$got" in *"$${REGISTRY_PUSH}/gcr.io/kaniko-project/executor@$(KANIKO_LOCAL_DIGEST)"*) echo "kaniko digest OK: $(KANIKO_LOCAL_DIGEST)";; \
	  *) echo "Error: digest kaniko trên registry là $$got, khác KANIKO_LOCAL_DIGEST=$(KANIKO_LOCAL_DIGEST) — phải cập nhật values-build.yaml + KANIKO_LOCAL_DIGEST" >&2; exit 1;; esac
	$(call pull-tag-push,python:3.11-slim,docker.io/library/python:3.11-slim)
	$(call pull-tag-push,gcr.io/go-containerregistry/crane@$(CRANE_UPSTREAM_DIGEST),gcr.io/go-containerregistry/crane:debug)
	$(call pull-tag-push,semgrep/semgrep:1.182.1,docker.io/semgrep/semgrep:1.182.1)
	$(call pull-tag-push,zricethezav/gitleaks:v8.30.1,docker.io/zricethezav/gitleaks:v8.30.1)
	$(call pull-tag-push,aquasec/trivy:0.76.1,docker.io/aquasec/trivy:0.76.1)
	$(call pull-tag-push,node:20-alpine,docker.io/library/node:20-alpine)
	$(call pull-tag-push,zaproxy/zap-stable:2.16.1,docker.io/zaproxy/zap-stable:2.16.1)
	$(call pull-tag-push,grafana/k6:0.54.0,docker.io/grafana/k6:0.54.0)
	@got=$$($(DOCKER) inspect --format '{{json .RepoDigests}}' $${REGISTRY_PUSH}/gcr.io/go-containerregistry/crane:debug); \
	if [ -z "$(CRANE_LOCAL_DIGEST)" ]; then \
	  echo "crane: CRANE_LOCAL_DIGEST trống; digest local vừa push: $$got — điền CRANE_LOCAL_DIGEST + lakehouse.yml"; \
	else \
	  case "$$got" in *"$${REGISTRY_PUSH}/gcr.io/go-containerregistry/crane@$(CRANE_LOCAL_DIGEST)"*) echo "crane digest OK: $(CRANE_LOCAL_DIGEST)";; \
	    *) echo "Error: digest crane trên registry là $$got, khác CRANE_LOCAL_DIGEST=$(CRANE_LOCAL_DIGEST) — phải cập nhật lakehouse.yml + CRANE_LOCAL_DIGEST" >&2; exit 1;; esac; \
	fi

.PHONY: lint-gitlab-runner
lint-gitlab-runner:             ## helm lint chart gitlab-runner với values build và deploy
	$(HELM) lint $(CHARTS_DIR)/gitlab-runner -f $(CHARTS_DIR)/gitlab-runner/values-build.yaml
	$(HELM) lint $(CHARTS_DIR)/gitlab-runner -f $(CHARTS_DIR)/gitlab-runner/values-deploy.yaml

.PHONY: deploy-gitlab-runner
deploy-gitlab-runner: lint-gitlab-runner ## Cài GitLab Runner build + deploy (ns, RBAC, quota, netpol, ESO, regcred, CA, 2 release), chờ Ready
	$(KUBECTL) apply -f $(INFRA_DIR)/namespaces.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/gitlab-runner/
	$(KUBECTL) apply -f $(INFRA_DIR)/network-policies/gitlab-runner.yaml
	$(KUBECTL) apply -f $(INFRA_DIR)/external-secrets/gitlab-runner.yaml
	$(KUBECTL) wait --for=condition=Ready externalsecret runner-build-token runner-deploy-token -n $(NS_GITLAB_RUNNER) --timeout=120s
	$(KUBECTL) wait --for=condition=Ready externalsecret registry-push -n $(NS_CI_JOBS) --timeout=120s
	$(KUBECTL) wait --for=condition=Ready externalsecret runner-cache-s3 -n $(NS_GITLAB_RUNNER) --timeout=120s
	$(KUBECTL) wait --for=condition=Ready externalsecret preprod-test-creds preprod-kubeconfig -n $(NS_CI_DEPLOY) --timeout=120s
	$(call copy-regcred,$(NS_GITLAB_RUNNER))
	$(call copy-regcred,$(NS_CI_JOBS))
	$(call copy-regcred,$(NS_CI_DEPLOY))
	$(MAKE) registry-ca-configmap
	$(HELM) upgrade --install $(RELEASE_RUNNER_BUILD) $(CHARTS_DIR)/gitlab-runner \
	  --namespace $(NS_GITLAB_RUNNER) \
	  -f $(CHARTS_DIR)/gitlab-runner/values-build.yaml \
	  --wait --timeout 5m
	$(HELM) upgrade --install $(RELEASE_RUNNER_DEPLOY) $(CHARTS_DIR)/gitlab-runner \
	  --namespace $(NS_GITLAB_RUNNER) \
	  -f $(CHARTS_DIR)/gitlab-runner/values-deploy.yaml \
	  --wait --timeout 5m

.PHONY: status-gitlab-runner
status-gitlab-runner:           ## Trạng thái runner (pod manager, ExternalSecret) và pod job
	$(KUBECTL) get pods,externalsecret -n $(NS_GITLAB_RUNNER)
	$(KUBECTL) get pods -n $(NS_CI_JOBS)
	$(KUBECTL) get pods -n $(NS_CI_DEPLOY)

.PHONY: uninstall-gitlab-runner
uninstall-gitlab-runner:        ## Gỡ hai helm release GitLab Runner (giữ namespace + token)
	$(HELM) uninstall $(RELEASE_RUNNER_BUILD) --namespace $(NS_GITLAB_RUNNER) || true
	$(HELM) uninstall $(RELEASE_RUNNER_DEPLOY) --namespace $(NS_GITLAB_RUNNER) || true
