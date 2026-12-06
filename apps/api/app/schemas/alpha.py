from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from alpha_dsl.simulation_settings import (
    NAN_HANDLING_VALUES,
    NEUTRALIZATION_VALUES,
    PASTEURIZE_VALUES,
)


class AlphaStatus(str, Enum):
    DRAFT = "draft"
    SIMULATED = "simulated"
    SUBMITTED = "submitted"
    OS_TESTING = "os_testing"
    REJECTED = "rejected"
    LIVE = "live"
    DECOMMISSIONED = "decommissioned"
    ACTIVE = "active"
    ARCHIVED = "archived"


class SimulationStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class SimulationSettings(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "description": (
                "Thiết lập của một lần simulate.\n\n"
                "SOI GƯƠNG ResolvedSettings ở apps/worker/app/services/settings_validation.py.\n"
                "Cùng tên trường, cùng kiểu, cùng mặc định -- và test_settings_schema_parity.py\n"
                "giữ cho nó đúng như thế.\n\n"
                "Vì sao phải soi gương: API chuyển settings xuống worker nguyên vẹn\n"
                "(crud/simulation.py: settings=simulation_in.settings.model_dump()), rồi worker\n"
                'đọc raw.get("delay"), raw.get("truncation")... Lược đồ cũ khai delay_model,\n'
                "num_threads, decay_type, rebalance_type -- những tên worker không bao giờ tra --\n"
                "nên 8/9 thiết lập rơi về mặc định mà không ai biết. Engine cài đủ cả 9 (xem\n"
                "apps/worker/tests/test_portfolio.py), chỉ là không có đường đi tới.\n\n"
                "Khoảng giá trị hợp lệ do worker gác (validate_settings). Ở đây chỉ khai hình\n"
                "dạng và mặc định; đặt lại ràng buộc ở hai nơi là mời chúng lệch nhau."
            )
        }
    )

    delay: int = 1
    decay: int = 0
    truncation: float = 0.08
    neutralization: str = "market"
    pasteurize: str = "on"
    nan_handling: str = "off"
    book_size: float = 20_000_000.0
    test_period_years: int = 0
    universe: str = "TOP3000"

    @field_validator("neutralization")
    @classmethod
    def _validate_neutralization(cls, v: str) -> str:
        if v not in NEUTRALIZATION_VALUES:
            raise ValueError(
                f"Invalid neutralization: {v!r}. Must be one of {sorted(NEUTRALIZATION_VALUES)}"
            )
        return v

    @field_validator("pasteurize")
    @classmethod
    def _validate_pasteurize(cls, v: str) -> str:
        if v not in PASTEURIZE_VALUES:
            raise ValueError(f"Invalid pasteurize: {v!r}. Must be 'on' or 'off'.")
        return v

    @field_validator("nan_handling")
    @classmethod
    def _validate_nan_handling(cls, v: str) -> str:
        if v not in NAN_HANDLING_VALUES:
            raise ValueError(f"Invalid nan_handling: {v!r}. Must be 'on' or 'off'.")
        return v

    @field_validator("universe")
    @classmethod
    def _validate_universe(cls, v: str) -> str:
        from app.services.universe_registry import UnknownUniverseError, get_universe

        try:
            get_universe(v)
        except UnknownUniverseError as exc:
            raise ValueError(str(exc)) from exc
        return v


class AlphaCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    description: str | None = None
    code: dict | None = Field(
        default=None,
        description=(
            "Ignored. `code` is always derived server-side from `raw_code` "
            "via compile_and_wrap; any client-sent value is discarded."
        ),
    )
    raw_code: str = Field(description="Original text code")
    tags: list[str] = []
    settings: SimulationSettings | None = None


class AlphaUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    tags: list[str] | None = None

    model_config = ConfigDict(extra="forbid")


class AlphaMetrics(BaseModel):
    sharpe: float | None = None
    returns: float | None = None
    max_drawdown: float | None = None
    fitness: float | None = None
    margin: float | None = None
    fitness_rating: str | None = None
    yearly_metrics: dict | None = None
    turnover: float | None = None
    daily_returns: dict | None = None
    universe: str | None = None
    book_size: float | None = None

    model_config = {"from_attributes": True}


class AlphaResponse(BaseModel):
    id: int
    name: str
    description: str | None = None
    owner_id: int
    code: dict
    raw_code: str
    is_valid: bool = False
    status: AlphaStatus
    tags: list[str]
    metrics: AlphaMetrics | None = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

    @field_validator("metrics", mode="before")
    @classmethod
    def build_metrics(cls, v, info):
        if v is not None:
            return v
        obj = info.data.get("instance")
        if obj:
            return AlphaMetrics(
                sharpe=getattr(obj, "sharpe", None),
                returns=getattr(obj, "returns", None),
                max_drawdown=getattr(obj, "max_drawdown", None),
            )
        return None


class AlphaListResponse(BaseModel):
    items: list[AlphaResponse]
    total: int
    page: int
    size: int
    pages: int


class ValidateRequest(BaseModel):
    raw_code: str


class ValidateResponse(BaseModel):
    is_valid: bool
    diagnostics: list[dict]
    warnings: list[dict] = []
    dependencies: dict | None = None


class CatalogResponse(BaseModel):
    catalog_version: str
    fields: list[dict]
    operators: list[dict]


class SubmitResponse(BaseModel):
    job_id: str
    alpha_id: int
    is_run_id: int
    status: str


class OsMetrics(BaseModel):
    sharpe: float
    returns: float
    ref_backtest_info: int | None = None
    sharpe_60: float | None = None
    sharpe_125: float | None = None
    sharpe_250: float | None = None
    sharpe_500: float | None = None
    os_is_ratio: float | None = None
    pre_close_sharpe: float | None = None
    pre_close_ratio: float | None = None


class CorrelationInfo(BaseModel):
    max: float | None = None
    against: int | None = None
    correlated: list[int] = []
    skipped: bool = False


class ValidationCheck(BaseModel):
    stage: int
    name: str
    status: Literal["pass", "fail", "pending"]
    value: float | None = None
    threshold: float | None = None
    detail: dict = {}


class ValidationResult(BaseModel):
    decision: str
    reason: str | None = None
    stage: int | None = None
    os: OsMetrics | None = None
    correlation: CorrelationInfo | None = None
    settings_used: dict = {}
    checks: list[ValidationCheck] = []


class SubmissionResponse(BaseModel):
    status: str
    validation_result: ValidationResult | None = None
    os_visible: bool = False


def redact_os(validation_result: ValidationResult | None, visible: bool) -> ValidationResult | None:
    if validation_result is None or visible:
        return validation_result
    if isinstance(validation_result, dict):
        validation_result = ValidationResult.model_validate(validation_result)
    if isinstance(validation_result, ValidationResult):
        redacted_checks = [
            c.model_copy(update={"value": None, "threshold": None, "detail": {}, "status": "pending"})
            if c.stage == 2
            else c
            for c in validation_result.checks
        ]
        return validation_result.model_copy(update={"os": None, "checks": redacted_checks})
    return validation_result


class SimulationCreate(BaseModel):
    alpha_id: int
    universe: str | None = None
    start_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    end_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    settings: SimulationSettings = Field(default_factory=SimulationSettings)

    @model_validator(mode="after")
    def _sync_universe_from_settings(self) -> "SimulationCreate":
        self.universe = self.settings.universe
        return self


class SimulationUpdate(BaseModel):
    status: SimulationStatus | None = None
    progress: int | None = None
    error_message: str | None = None


class SimulationResponse(BaseModel):
    id: int
    alpha_id: int
    user_id: int
    universe: str
    start_date: str
    end_date: str
    settings: dict
    status: SimulationStatus
    progress: int
    error_message: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    completed_at: datetime | None = None

    model_config = {"from_attributes": True}


class SimulationResultResponse(BaseModel):
    id: int
    simulation_id: int
    sharpe: float
    returns: float
    volatility: float
    max_drawdown: float
    turnover: float | None = None
    win_rate: float | None = None
    total_trades: int
    avg_trade_duration: float | None = None
    equity_curve: dict
    daily_returns: dict
    positions: dict | None = None
    execution_time_seconds: float | None = None
    fitness: float | None = None
    margin: float | None = None
    fitness_rating: str | None = None
    yearly_metrics: dict | None = None
    is_gate: list[dict] | None = None
    is_gate_pass: bool | None = None
    train_test_metrics: dict | None = None
    self_correlation_max: float | None = None
    self_correlation_min: float | None = None
    self_correlation_against_alpha_id: int | None = None
    self_correlation_correlated_alphas: list[dict] | None = None
    self_correlation_passed: bool | None = None
    self_correlation_checked_at: datetime | None = None
    self_correlation_request_id: str | None = None
    self_correlation_error: str | None = None
    unit_warnings: list[dict] = []
    created_at: datetime

    model_config = {"from_attributes": True}


class SelfCorrelationRequest(BaseModel):
    commit: bool = False


class SelfCorrelationDispatchResponse(BaseModel):
    request_id: str


class SimulationListResponse(BaseModel):
    items: list[SimulationResponse]
    total: int
    page: int
    size: int
    pages: int
