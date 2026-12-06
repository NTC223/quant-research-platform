# Quant Research Platform

> Nền tảng nghiên cứu định lượng: nạp dữ liệu thị trường vào lakehouse Iceberg, chuẩn hoá theo mốc thời điểm (point-in-time), cho phép viết biểu thức alpha và chạy mô phỏng danh mục qua giao diện web.

## ✨ Tính năng

- 📥 **Nạp dữ liệu** — kéo dữ liệu từ Sharadar (giá, báo cáo tài chính, sự kiện doanh nghiệp), FRED/ALFRED (chuỗi vĩ mô kèm lịch sử sửa đổi) và Alpaca (VWAP theo phiên), lưu bản gốc bất biến.
- 🧊 **Lakehouse Iceberg** — các tầng landing → raw → standardize → curated trên MinIO, dựng bằng dbt chạy trên Spark.
- 🕰️ **Point-in-time** — mọi bảng có phiên bản mang `known_from` + `pit_basis`, truy vấn as-of không nhìn trước tương lai.
- 🧮 **Biểu thức alpha** — `alpha_dsl` biên dịch biểu thức thành DAG, `alpha_engine` (Polars) tính tỷ trọng, lãi lỗ và chỉ số.
- ⚙️ **Mô phỏng bất đồng bộ** — FastAPI nhận việc, Kafka xếp hàng, worker chạy cô lập, Redis báo tiến độ, PostgreSQL lưu kết quả.
- 🔐 **Danh tính tập trung** — Keycloak (OIDC, SSO) + oauth2-proxy trước mọi dịch vụ, cổng IAM nội bộ cấp quyền.
- 📊 **Phân tích** — Trino cho truy vấn chỉ đọc, Superset cho dashboard và SQL Lab.
- ☸️ **Vận hành trên Kubernetes** — Helm chart cho từng nhóm dịch vụ, Prometheus/Grafana/Loki, Vault + External Secrets, sao lưu Velero.

## 🏗️ Kiến trúc

### Kiến trúc logic

![Kiến trúc logic](assets/architecture.jpg)

### Triển khai trên Kubernetes

![Triển khai trên Kubernetes](assets/k8s-deployment.png)

## 🧰 Công nghệ

| Nhóm | Thành phần |
| --- | --- |
| Lưu trữ | MinIO (S3), Apache Iceberg, Hive Metastore, PostgreSQL, Redis |
| Xử lý | Apache Spark, dbt (`method=thrift`), Polars, Trino |
| Điều phối | Apache Airflow, Kafka |
| Ứng dụng | FastAPI, Next.js |
| Danh tính | Keycloak, oauth2-proxy, nginx / ingress-nginx |
| Vận hành | Kubernetes, Helm, Prometheus, Grafana, Loki, Alloy, Vault, External Secrets, Velero |

## 🚀 Bắt đầu nhanh

### Yêu cầu

- Docker + Docker Compose v2
- Python 3.11+ (chạy test trên máy)
- Node.js 20+ (phát triển giao diện web)

### 1. Cấu hình

```bash
cp infra/.env.example .env
```

Điền khoá API nguồn dữ liệu và mọi mật khẩu, secret đang để trống trong `.env`; compose dừng với lỗi nếu thiếu biến bắt buộc. `AWS_ACCESS_KEY_ID` và `AWS_SECRET_ACCESS_KEY` phải trùng `MINIO_ROOT_USER` và `MINIO_ROOT_PASSWORD`.

### 2. Khởi động

Mọi lệnh compose chạy từ thư mục gốc repo và cần `--env-file .env`:

```bash
docker compose --env-file .env -f infra/docker-compose.yml up -d
```

### 3. Dựng các tầng dữ liệu

```bash
docker compose --env-file .env -f infra/docker-compose.yml run --rm dbt build
```

## 📖 Sử dụng

### dbt

```bash
docker compose --env-file .env -f infra/docker-compose.yml run --rm dbt <lệnh>
```

### Truy vấn trực tiếp

```bash
# Spark
docker exec spark-thriftserver beeline -u jdbc:hive2://localhost:10000 -e "<sql>"

# Trino
docker compose --env-file .env -f infra/docker-compose.yml exec -T trino trino --execute "<sql>"
```

### Giao diện web

```bash
cd apps/web
npm install
npm run dev
```

### Kubernetes

```bash
make -C k8s help          # liệt kê các target
make -C k8s deploy-all    # triển khai toàn bộ chart
make -C k8s wake-spark    # Spark/Trino mặc định scale về 0
```

### Biến môi trường đáng chú ý

```env
API_SUPPORT_EMAIL=support@example.com          # hộp thư nhận yêu cầu hỗ trợ (API)
NEXT_PUBLIC_SUPPORT_EMAIL=support@example.com  # email hiển thị trên web, đặt lúc build
```

## 🧪 Kiểm thử

Bộ test chia hai nhóm chạy riêng vì `apps/api/app` và `apps/worker/app` trùng tên gói và khác môi trường phụ thuộc.

```bash
# Suite chính
PYTHONPATH=packages:apps/worker python -m pytest tests -q \
  --ignore=tests/unit/airflow --ignore=tests/oltp \
  --ignore=tests/curated/test_alpha_field_expansion.py

# Nhóm OLTP (cần PostgreSQL đang chạy)
PYTHONPATH=packages:apps/api python -m pytest tests/oltp -q

# Giao diện web
cd apps/web && npm test
```

Một phần `tests/curated` và `tests/integration` truy vấn thật qua Trino/Spark nên cần stack đang chạy.

## 📁 Cấu trúc dự án

```
.
├── analytics/dbt/      # model dbt: sources, standardize, curated
├── apps/
│   ├── api/            # FastAPI: API nghiệp vụ, tạo lượt mô phỏng
│   ├── worker/         # dịch vụ mô phỏng, đọc việc từ Kafka
│   ├── web/            # Next.js: giao diện nghiên cứu
│   ├── portal/         # cổng dịch vụ nội bộ
│   └── iam/            # cấp quyền cho ingress
├── packages/
│   ├── alpha_dsl/      # biên dịch biểu thức alpha thành DAG
│   ├── alpha_engine/   # lõi tính toán (Polars)
│   └── ...
├── pipelines/          # luồng nạp landing → raw, tác vụ vận hành
├── contracts/          # hợp đồng dữ liệu
├── infra/              # docker-compose, Dockerfile, DDL PostgreSQL
├── k8s/                # Helm chart, Makefile triển khai, hạ tầng cụm
├── loadtest/           # kịch bản kiểm thử tải
├── scripts/            # script tiện ích, smoke test
└── tests/              # test Python
```
