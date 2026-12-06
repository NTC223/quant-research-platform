from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SourceSpan:
    line: int
    column: int
    end_line: int | None = None
    end_column: int | None = None

    def to_dict(self) -> dict[str, int | None]:
        return {
            "line": self.line,
            "column": self.column,
            "end_line": self.end_line,
            "end_column": self.end_column,
        }


class AlphaDSLError(Exception):
    code = "ALPHA_DSL_ERROR"

    def __init__(self, message: str, span: SourceSpan | None = None):
        self.message = message
        self.span = span
        location = f" at {span.line}:{span.column}" if span else ""
        super().__init__(f"{self.code}{location}: {message}")

    def to_diagnostic(self) -> dict[str, object]:
        return {
            "code": self.code,
            "message": self.message,
            "span": self.span.to_dict() if self.span else None,
        }


class TokenizeError(AlphaDSLError):
    code = "TOKENIZE_ERROR"


class ParseError(AlphaDSLError):
    code = "PARSE_ERROR"


class SemanticError(AlphaDSLError):
    code = "SEMANTIC_ERROR"


class DAGMergeConflict(AlphaDSLError):
    code = "DAG_MERGE_CONFLICT"
