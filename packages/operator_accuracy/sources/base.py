from __future__ import annotations

from abc import ABC, abstractmethod

from operator_accuracy.cases import OperatorCase
from operator_accuracy.core import Level, NotApplicable, SourceOutput
from operator_accuracy.panel import Panel


class Source(ABC):
    id: str

    def available(self) -> bool:
        return True

    def version(self) -> str:
        return ""

    def supports(self, case: OperatorCase) -> bool:
        return False

    def level(self, operator: str) -> Level:
        return Level.EXTERNAL

    def core(self, operator: str) -> str:
        return ""

    @abstractmethod
    def compute(self, case: OperatorCase, panel: Panel) -> SourceOutput:
        ...
