import ast
from collections import defaultdict
from pathlib import Path

DAGS_DIR = Path("infra/airflow/dags")

EXPECTED_TRINO_SITES: set[tuple[str, str]] = set()


def spark_violations(src: str) -> list[str]:
    tree = ast.parse(src)
    violations = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "bash_command":
                    names = {n.id for n in ast.walk(kw.value) if isinstance(n, ast.Name)}
                    if names & {"SPARK_EXEC_PREFIX", "DBT", "DBT_PLANNED"}:
                        unparsed = ast.unparse(kw.value)
                        if "wake_cmd('spark')" not in unparsed and 'wake_cmd("spark")' not in unparsed:
                            lno = getattr(node, "lineno", "?")
                            violations.append(
                                f"Line {lno}: bash_command missing wake_cmd('spark'): {unparsed}"
                            )
    return violations


def find_spark_bash_commands(src: str) -> list[ast.Call]:
    tree = ast.parse(src)
    matches = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "bash_command":
                    names = {n.id for n in ast.walk(kw.value) if isinstance(n, ast.Name)}
                    if names & {"SPARK_EXEC_PREFIX", "DBT", "DBT_PLANNED"}:
                        matches.append(node)
    return matches


class TrinoScopeVisitor(ast.NodeVisitor):
    def __init__(self):
        self.fn_stack: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
        self.scope_calls: dict[ast.FunctionDef | ast.AsyncFunctionDef, list[ast.Call]] = defaultdict(list)

    def visit_FunctionDef(self, node: ast.FunctionDef):
        self.fn_stack.append(node)
        self.generic_visit(node)
        self.fn_stack.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef):
        self.fn_stack.append(node)
        self.generic_visit(node)
        self.fn_stack.pop()

    def visit_Call(self, node: ast.Call):
        if self.fn_stack:
            self.scope_calls[self.fn_stack[-1]].append(node)
        self.generic_visit(node)


def is_ensure_awake_trino(call: ast.Call) -> bool:
    func_str = ast.unparse(call.func)
    if func_str.endswith("ensure_awake"):
        if call.args and isinstance(call.args[0], ast.Constant) and call.args[0].value == "trino":
            return True
        for kw in call.keywords:
            if kw.arg == "component" and isinstance(kw.value, ast.Constant) and kw.value.value == "trino":
                return True
    return False


def is_trino_target_call(call: ast.Call) -> bool:
    func_str = ast.unparse(call.func)
    return func_str.endswith("trino.dbapi.connect")


def trino_violations(src: str) -> list[str]:
    tree = ast.parse(src)
    visitor = TrinoScopeVisitor()
    visitor.visit(tree)
    violations = []
    for fn_node, calls in visitor.scope_calls.items():
        wake_lines = [c.lineno for c in calls if is_ensure_awake_trino(c)]
        for c in calls:
            if is_trino_target_call(c):
                func_str = ast.unparse(c.func)
                if not any(w_line < c.lineno for w_line in wake_lines):
                    violations.append(
                        f"{fn_node.name}:{c.lineno}: missing ensure_awake('trino') before {func_str}"
                    )
    return violations


def find_trino_call_sites(src: str) -> list[tuple[str, int, str]]:
    tree = ast.parse(src)
    visitor = TrinoScopeVisitor()
    visitor.visit(tree)
    sites = []
    for fn_node, calls in visitor.scope_calls.items():
        for c in calls:
            if is_trino_target_call(c):
                sites.append((fn_node.name, c.lineno, ast.unparse(c.func)))
    return sites


def test_spark_commands_wake():
    all_violations = []
    total_matching = 0
    for path in sorted(DAGS_DIR.glob("*.py")):
        src = path.read_text(encoding="utf-8")
        for v in spark_violations(src):
            all_violations.append(f"{path.name}: {v}")
        total_matching += len(find_spark_bash_commands(src))
    assert all_violations == [], f"Found Spark wake violations: {all_violations}"
    assert total_matching >= 4, f"Expected >= 4 matching bash_commands, found {total_matching}"


def test_trino_call_sites_wake():
    all_violations = []
    found_sites: set[tuple[str, str]] = set()
    for path in sorted(DAGS_DIR.glob("*.py")):
        src = path.read_text(encoding="utf-8")
        for v in trino_violations(src):
            all_violations.append(f"{path.name}: {v}")
        for fn_name, _lineno, _func_str in find_trino_call_sites(src):
            found_sites.add((path.name, fn_name))
    assert all_violations == [], f"Found Trino wake violations: {all_violations}"
    assert found_sites >= EXPECTED_TRINO_SITES, (
        f"Expected call sites ⊇ {EXPECTED_TRINO_SITES}, got {found_sites}"
    )


def test_guard_flags_missing_wake():
    s_spark_missing = 'BashOperator(task_id="x", bash_command=DBT.format(cmd="build"))'
    assert len(spark_violations(s_spark_missing)) == 1

    s_trino_missing = 'def f():\n    import trino\n    trino.dbapi.connect(host="h")'
    assert len(trino_violations(s_trino_missing)) == 1

    s_trino_after = 'def g():\n    trino.dbapi.connect(host="h")\n    ensure_awake("trino")'
    assert len(trino_violations(s_trino_after)) == 1
