from app.schemas.alpha import (
    CorrelationInfo,
    SubmissionResponse,
    ValidationCheck,
    ValidationResult,
    redact_os,
)


def test_validation_result_giu_du_sau_khoa():
    payload = {
        "decision": "rejected",
        "reason": "correlated_with:12",
        "stage": 1,
        "os": {"sharpe": 1.5, "returns": 0.2, "ref_backtest_info": 7},
        "correlation": {"max": 0.9, "against": 12, "correlated": [12], "skipped": False},
        "settings_used": {"universe": "TOP3000"},
        "checks": [
            {
                "stage": 1,
                "name": "POOL_CORRELATION_IS",
                "status": "fail",
                "value": 0.9,
                "threshold": 0.7,
                "detail": {"against": 12},
            }
        ],
    }
    r = SubmissionResponse(status="submitted", validation_result=payload)
    assert r.validation_result.decision == "rejected"
    assert r.validation_result.stage == 1
    assert r.validation_result.os.sharpe == 1.5
    assert r.validation_result.correlation.against == 12
    assert len(r.validation_result.checks) == 1
    assert r.validation_result.checks[0].name == "POOL_CORRELATION_IS"


def test_os_va_correlation_cho_phep_null():
    r = SubmissionResponse(status="simulated", validation_result={
        "decision": "errored", "reason": "gate_stale",
        "os": None, "correlation": None,
        "settings_used": {}, "thresholds_used": {},
    })
    assert r.validation_result.os is None
    assert r.validation_result.correlation is None


def test_correlation_khong_co_truong_passed():
    assert "passed" not in CorrelationInfo.model_fields

    payload = {
        "decision": "rejected",
        "reason": "correlated_with:12",
        "os": {"sharpe": 1.5, "returns": 0.2, "ref_backtest_info": 7},
        "correlation": {
            "max": 0.9,
            "against": 12,
            "correlated": [12],
            "skipped": False,
            "passed": True,
        },
        "settings_used": {"universe": "TOP3000"},
        "thresholds_used": {
            "corr_sharpe_margin": 1.1,
            "corr_window_years": 4,
        },
    }
    r = SubmissionResponse(status="submitted", validation_result=payload)
    assert not hasattr(r.validation_result.correlation, "passed")
    dumped_corr = r.validation_result.correlation.model_dump()
    assert "passed" not in dumped_corr
    dumped_all = r.model_dump()
    assert "passed" not in dumped_all["validation_result"]["correlation"]


def test_checks_default_empty_for_legacy_rows():
    vr = ValidationResult(decision="admitted")
    assert vr.checks == []
    assert vr.stage is None


def test_redact_hides_stage2_checks_below_gold():
    payload = {
        "decision": "admitted",
        "reason": None,
        "stage": 2,
        "os": {"sharpe": 1.5, "returns": 0.2, "ref_backtest_info": 7},
        "correlation": {"max": 0.1, "against": None},
        "settings_used": {},
        "checks": [
            {
                "stage": 1,
                "name": "POOL_CORRELATION_IS",
                "status": "pass",
                "value": 0.35,
                "threshold": 0.70,
                "detail": {},
            },
            {
                "stage": 2,
                "name": "OS_SHARPE",
                "status": "pass",
                "value": 1.5,
                "threshold": 0.5,
                "detail": {"sr": 1.5, "sr0": 0.2},
            },
        ],
    }
    vr = ValidationResult.model_validate(payload)
    redacted = redact_os(vr, visible=False)
    assert redacted.os is None
    assert len(redacted.checks) == 2

    c1 = next(c for c in redacted.checks if c.name == "POOL_CORRELATION_IS")
    assert c1.stage == 1
    assert c1.status == "pass"
    assert c1.value == 0.35
    assert c1.threshold == 0.70

    c2 = next(c for c in redacted.checks if c.name == "OS_SHARPE")
    assert c2.stage == 2
    assert c2.status == "pending"
    assert c2.value is None
    assert c2.threshold is None
    assert c2.detail == {}

    c1_detail_giu_nguyen = next(c for c in redacted.checks if c.name == "POOL_CORRELATION_IS")
    assert c1_detail_giu_nguyen.detail == {}


def test_old_validation_result_without_new_os_fields_still_parses():
    payload = {
        "decision": "admitted",
        "stage": 2,
        "os": {"sharpe": 1.2, "returns": 0.1, "ref_backtest_info": 5},
        "checks": [],
    }
    vr = ValidationResult.model_validate(payload)
    assert vr.os is not None
    assert vr.os.sharpe == 1.2
    assert vr.os.returns == 0.1
    assert vr.os.ref_backtest_info == 5
    assert vr.os.sharpe_60 is None
    assert vr.os.sharpe_125 is None
    assert vr.os.sharpe_250 is None
    assert vr.os.sharpe_500 is None
    assert vr.os.os_is_ratio is None
    assert vr.os.pre_close_sharpe is None
    assert vr.os.pre_close_ratio is None


def test_new_os_fields_roundtrip():
    payload = {
        "decision": "admitted",
        "stage": 2,
        "os": {
            "sharpe": 1.2,
            "returns": 0.1,
            "ref_backtest_info": 5,
            "sharpe_60": 1.5,
            "sharpe_125": 1.3,
            "sharpe_250": 1.1,
            "sharpe_500": 0.9,
            "os_is_ratio": 0.8,
            "pre_close_sharpe": None,
            "pre_close_ratio": None,
        },
        "checks": [],
    }
    vr = ValidationResult.model_validate(payload)
    assert vr.os is not None
    assert vr.os.sharpe_60 == 1.5
    assert vr.os.sharpe_125 == 1.3
    assert vr.os.sharpe_250 == 1.1
    assert vr.os.sharpe_500 == 0.9
    assert vr.os.os_is_ratio == 0.8
    assert vr.os.pre_close_sharpe is None
    assert vr.os.pre_close_ratio is None

    dumped = vr.model_dump()
    assert dumped["os"]["sharpe_60"] == 1.5
    assert dumped["os"]["sharpe_125"] == 1.3
    assert dumped["os"]["sharpe_250"] == 1.1
    assert dumped["os"]["sharpe_500"] == 0.9
    assert dumped["os"]["os_is_ratio"] == 0.8
    assert dumped["os"]["pre_close_sharpe"] is None
    assert dumped["os"]["pre_close_ratio"] is None


def test_redact_hides_new_os_fields():
    payload = {
        "decision": "admitted",
        "stage": 2,
        "os": {
            "sharpe": 1.2,
            "returns": 0.1,
            "ref_backtest_info": 5,
            "sharpe_60": 1.5,
            "sharpe_125": 1.3,
            "sharpe_250": 1.1,
            "sharpe_500": 0.9,
            "os_is_ratio": 0.8,
            "pre_close_sharpe": None,
            "pre_close_ratio": None,
        },
        "checks": [
            {
                "stage": 2,
                "name": "OS_SHARPE_POSITIVE",
                "status": "pass",
                "value": 0.95,
                "threshold": 0.5,
                "detail": {"sharpe_os": 1.2, "t_os": 250},
            }
        ],
    }
    vr = ValidationResult.model_validate(payload)
    redacted = redact_os(vr, visible=False)
    assert redacted.os is None
    assert len(redacted.checks) == 1
    c2 = redacted.checks[0]
    assert c2.stage == 2
    assert c2.status == "pending"
    assert c2.value is None
    assert c2.threshold is None
    assert c2.detail == {}

    unredacted = redact_os(vr, visible=True)
    assert unredacted.os is not None
    assert unredacted.os.sharpe_60 == 1.5
    assert unredacted.checks[0].detail == {"sharpe_os": 1.2, "t_os": 250}
