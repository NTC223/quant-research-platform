import ast
from pathlib import Path

SRC = Path("infra/airflow/dags/factory.py").read_text()
TREE = ast.parse(SRC)

def test_prefix_constant_reads_env_with_compose_default():
    assigns = [n for n in TREE.body if isinstance(n, ast.Assign)
               and any(getattr(t, "id", None) == "SPARK_EXEC_PREFIX" for t in n.targets)]
    assert len(assigns) == 1
    call = assigns[0].value
    assert ast.unparse(call) == "os.environ.get('SPARK_EXEC_PREFIX', 'docker exec spark-master')"

def test_bash_command_uses_prefix_not_literal_docker_exec():
    assert '"docker exec spark-master spark-submit "' not in SRC
    assert 'f"{SPARK_EXEC_PREFIX} spark-submit "' in SRC
    assert '"--master spark://spark-master:7077 "' in SRC

def test_os_imported():
    assert any(isinstance(n, ast.Import) and any(a.name == "os" for a in n.names) for n in TREE.body)
