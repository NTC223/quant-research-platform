from __future__ import annotations

import pytest

from operator_accuracy.cases import in_scope_operators
from operator_accuracy.gate import check_engine
from operator_accuracy.gate_examples import GATE_EXAMPLES


def test_every_operator_has_gate_example():
    covered = {ex.case.operator for ex in GATE_EXAMPLES}
    missing = set(in_scope_operators()) - covered
    assert set(in_scope_operators()) <= covered, f"Các toán tử thiếu ví dụ cổng: {missing}"


def test_engine_passes_gate():
    failures = check_engine()
    assert failures == [], f"Engine trượt cổng kiểm định tại các ví dụ:\n" + "\n".join(failures)
