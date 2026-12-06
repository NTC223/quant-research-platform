def test_engine_dependencies_importable() -> None:
    import polars  # noqa: F401
    import pyiceberg  # noqa: F401
    import pyarrow  # noqa: F401
