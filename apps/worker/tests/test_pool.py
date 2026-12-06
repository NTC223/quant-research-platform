from app.db.pool import to_asyncpg_dsn


def test_worker_dsn_strips_psycopg2_and_options():
    got = to_asyncpg_dsn(
        "postgresql+psycopg2://alpha:pw@postgres:5432/alpha_app"
        "?options=-csearch_path%3Dresearch,pool,auth,community,public"
    )
    assert got == "postgresql://alpha:pw@postgres:5432/alpha_app"
