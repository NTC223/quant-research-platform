import os
from functools import lru_cache


class Settings:
    kafka_bootstrap_servers: str = os.getenv(
        "KAFKA_BOOTSTRAP_SERVERS",
        "my-cluster-kafka-bootstrap.data.svc.cluster.local:9092",
    )
    kafka_consumer_group: str = os.getenv("KAFKA_CONSUMER_GROUP", "simulation-workers")
    kafka_topic_jobs_created: str = os.getenv("KAFKA_TOPIC_JOBS_CREATED", "simulation.jobs.created")
    kafka_topic_jobs_progress: str = os.getenv("KAFKA_TOPIC_JOBS_PROGRESS", "simulation.jobs.progress")
    kafka_topic_jobs_completed: str = os.getenv("KAFKA_TOPIC_JOBS_COMPLETED", "simulation.jobs.completed")
    kafka_topic_jobs_failed: str = os.getenv("KAFKA_TOPIC_JOBS_FAILED", "simulation.jobs.failed")
    kafka_topic_submission_jobs: str = os.getenv("KAFKA_TOPIC_SUBMISSION_JOBS", "submission.jobs")
    kafka_topic_self_correlation_jobs: str = os.getenv(
        "KAFKA_TOPIC_SELF_CORRELATION_JOBS", "simulation.self_correlation.jobs")
    kafka_topic_submission_done: str = os.getenv("KAFKA_TOPIC_SUBMISSION_DONE", "submission.done")

    kafka_security_protocol: str = os.getenv("KAFKA_SECURITY_PROTOCOL", "SASL_PLAINTEXT")
    kafka_sasl_mechanism: str = os.getenv("KAFKA_SASL_MECHANISM", "SCRAM-SHA-512")
    kafka_sasl_username: str = os.getenv("KAFKA_SASL_USERNAME", "")
    kafka_sasl_password: str = os.getenv("KAFKA_SASL_PASSWORD", "")

    redis_url: str = os.getenv("REDIS_URL", "redis://localhost:6379/0")

    database_url: str = os.getenv(
        "DATABASE_URL",
        "postgresql://alpha:alpha_password@localhost:5432/alpha_app"
    )

    aws_access_key_id: str = os.getenv("AWS_ACCESS_KEY_ID", "")
    aws_secret_access_key: str = os.getenv("AWS_SECRET_ACCESS_KEY", "")
    aws_region: str = os.getenv("AWS_REGION", "us-east-1")
    aws_endpoint_url: str = os.getenv("AWS_ENDPOINT_URL", "http://localhost:9000")

    worker_id: str = os.getenv("HOSTNAME", "worker-1")
    log_level: str = os.getenv("LOG_LEVEL", "INFO")
    simulation_timeout_seconds: int = int(os.getenv("SIMULATION_TIMEOUT_SECONDS", "1800"))
    kafka_max_poll_interval_ms: int = int(os.getenv("KAFKA_MAX_POLL_INTERVAL_MS", "3600000"))
    worker_drain_seconds: int = int(os.getenv("WORKER_DRAIN_SECONDS", "840"))

    fields_config_dir: str = os.getenv("FIELDS_CONFIG_DIR", "")


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
