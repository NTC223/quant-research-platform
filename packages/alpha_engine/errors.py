from __future__ import annotations


class AlphaEngineError(Exception):
    code = "ALPHA_ENGINE_ERROR"


class FieldDataError(AlphaEngineError):
    code = "FIELD_DATA_ERROR"


class EvaluationError(AlphaEngineError):
    code = "EVALUATION_ERROR"


class UnsupportedOperatorError(EvaluationError):
    code = "UNSUPPORTED_OPERATOR"


class ResourceBudgetError(EvaluationError):
    code = "RESOURCE_BUDGET_EXCEEDED"


class NodeEvaluationError(EvaluationError):
    def __init__(self, node_id: str | None, op: str | None, cause: BaseException) -> None:
        self.node_id = node_id
        self.op = op
        self.cause = cause
        self.code = getattr(cause, "code", EvaluationError.code)
        super().__init__(f"node {node_id} ({op}): {cause}")
