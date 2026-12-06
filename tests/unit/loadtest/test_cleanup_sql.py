import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SQL = REPO_ROOT / "loadtest/scripts/cleanup_alphas.sql"
CLEANUP_SH = REPO_ROOT / "loadtest/scripts/cleanup.sh"

SCOPE_TABLES = ("lt_users", "lt_alphas", "lt_runs")


def _sql_code() -> str:
    return "\n".join(line.split("--", 1)[0] for line in SQL.read_text().splitlines())


def _statements(code: str) -> list[str]:
    return [s.strip() for s in code.split(";") if s.strip()]


def test_sql_user_scope_has_both_conditions_from_auth_users():
    code = _sql_code()
    m = re.search(r"create temp table lt_users\b(.*?);", code, re.S | re.I)
    assert m, "thiếu temp table lt_users"
    body = m.group(1)
    assert "from auth.users" in body
    assert "username ~ '^loadtest-[0-9]{3}$'" in body
    assert "email like '%@loadtest.local'" in body
    assert re.search(r"\band\b", body), "hai điều kiện phải đi cùng nhau (and)"
    assert "research.users" not in SQL.read_text()


def test_sql_scope_chain_derives_from_test_users():
    code = _sql_code()
    alphas = re.search(r"create temp table lt_alphas\b(.*?);", code, re.S | re.I)
    runs = re.search(r"create temp table lt_runs\b(.*?);", code, re.S | re.I)
    assert alphas and "from research.alpha " in alphas.group(1) and "lt_users" in alphas.group(1)
    assert runs and "from research.alpha_runs " in runs.group(1) and "lt_alphas" in runs.group(1)


def test_every_delete_is_scoped_through_test_user_set():
    deletes = [s for s in _statements(_sql_code()) if re.match(r"delete\s+from\b", s, re.I)]
    assert deletes, "không có lệnh delete nào"
    for stmt in deletes:
        assert re.search(r"\bwhere\b", stmt, re.I), f"delete không có where: {stmt}"
        where = re.split(r"\bwhere\b", stmt, maxsplit=1, flags=re.I)[1]
        assert any(t in where for t in SCOPE_TABLES), f"delete không lọc qua tập user test: {stmt}"


def test_delete_order_follows_fk_graph():
    deleted = [
        re.match(r"delete\s+from\s+([\w.]+)", s, re.I).group(1)
        for s in _statements(_sql_code())
        if re.match(r"delete\s+from\b", s, re.I)
    ]
    expected = {
        "research.alpha_submission", "research.self_correlation_check", "research.run_result",
        "research.alpha_health", "research.alpha_runs", "research.alpha_tag", "research.alpha",
    }
    assert set(deleted) == expected
    pos = {t: i for i, t in enumerate(deleted)}
    for child in ("research.alpha_submission", "research.self_correlation_check",
                  "research.run_result", "research.alpha_health"):
        assert pos[child] < pos["research.alpha_runs"]
    assert deleted[-1] == "research.alpha"
    assert "auth.users" not in deleted


def test_sql_rolls_back_unless_confirm():
    text = SQL.read_text()
    assert "ON_ERROR_STOP" in text
    assert re.search(r"^\\if :\{\?confirm\}", text, re.M)
    assert re.search(r"^\\set confirm 0", text, re.M), "mặc định phải là chạy khô"
    assert re.search(r"^begin;", text, re.M | re.I)
    m = re.search(r"^\\if :confirm\s*\n(.*?)^\\else\s*\n(.*?)^\\endif", text, re.M | re.S)
    assert m, "thiếu khối \\if :confirm ... \\else ... \\endif"
    assert "commit;" in m.group(1).lower() and "rollback" not in m.group(1).lower()
    assert "rollback;" in m.group(2).lower() and "commit" not in m.group(2).lower()
    assert text.lower().count("commit;") == 1


def test_sql_guards_refuse_to_touch_pool_or_other_users_rows():
    code = _sql_code()
    assert "raise exception" in code.lower()
    assert "pool.member" in code
    assert "pool.mega_alpha_input" in code
    assert "against_alpha_id" in code


STUB = r"""#!/bin/bash
echo "$*" >> "$KLOG"
case "$*" in *" -f -"*) cat >/dev/null ;; esac
case "$*" in
  *"get secret"*) echo eA== ;;
esac
exit 0
"""


def _run_cleanup(tmp_path, *args):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "kubectl").write_text(STUB)
    (bindir / "kubectl").chmod(0o755)
    klog = tmp_path / "klog"
    klog.write_text("")
    env = {"PATH": f"{bindir}:/usr/bin:/bin", "KLOG": str(klog)}
    p = subprocess.run(["bash", str(CLEANUP_SH), *args], env=env, capture_output=True, text=True, timeout=30)
    return p, klog.read_text().splitlines()


def test_cleanup_default_is_dry_run(tmp_path):
    p, calls = _run_cleanup(tmp_path)
    assert p.returncode == 0, p.stderr
    joined = "\n".join(calls)
    assert "delete ns" not in joined
    assert "delete networkpolicy" not in joined
    assert "alpha-auth-keycloak" not in joined, "chạy khô không được chạm Keycloak (kcadm delete)"
    assert "get secret" not in joined
    assert "auth.users" not in joined
    sql_calls = [c for c in calls if "exec" in c and "postgres-0" in c and "-f -" in c]
    assert len(sql_calls) == 1 and "confirm=0" in sql_calls[0]


def test_cleanup_confirm_runs_everything_sql_before_user_delete(tmp_path):
    p, calls = _run_cleanup(tmp_path, "--confirm")
    assert p.returncode == 0, p.stderr
    idx_sql = next(i for i, c in enumerate(calls) if "-f -" in c and "confirm=1" in c)
    idx_users = next(i for i, c in enumerate(calls) if "delete from auth.users" in c)
    assert idx_sql < idx_users
    joined = "\n".join(calls)
    assert "delete ns loadtest" in joined
    assert "alpha-auth-keycloak-0" in joined
    users_call = calls[idx_users]
    assert "loadtest-[0-9]{3}" in users_call and "@loadtest.local" in users_call


def test_cleanup_rejects_unknown_args(tmp_path):
    p, calls = _run_cleanup(tmp_path, "--yes")
    assert p.returncode == 2
    assert calls == []


def test_cleanup_sh_has_no_research_users():
    code = [ln for ln in CLEANUP_SH.read_text().splitlines() if not ln.lstrip().startswith("#")]
    assert not any("research.users" in ln for ln in code)
