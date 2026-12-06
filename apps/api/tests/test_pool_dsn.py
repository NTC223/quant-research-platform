from app.db.pool import to_asyncpg_dsn


def test_strips_orm_driver_suffix():
    assert to_asyncpg_dsn("postgresql+asyncpg://u:p@h:5432/db") == "postgresql://u:p@h:5432/db"


def test_strips_psycopg2_suffix_and_libpq_options():
    got = to_asyncpg_dsn(
        "postgresql+psycopg2://u:p@h:5432/db?options=-csearch_path%3Dresearch,pool,auth,community,public"
    )
    assert got == "postgresql://u:p@h:5432/db"


def test_leaves_plain_dsn_untouched():
    assert to_asyncpg_dsn("postgresql://u:p@h:5432/db") == "postgresql://u:p@h:5432/db"
