from __future__ import annotations

import polars as pl

BASIS_PRICE_COL = "__basis_price"
BASIS_SPLIT_COL = "__basis_split"
MART_PRICE_FACTOR = "price_basis_factor"
MART_SPLIT_FACTOR = "split_basis_factor"


def to_hat(column: pl.Expr, p: float, q: float) -> pl.Expr:
    return column * pl.col(BASIS_PRICE_COL) ** p * pl.col(BASIS_SPLIT_COL) ** q


def to_seen(column: pl.Expr, p: float, q: float) -> pl.Expr:
    return column * pl.col(BASIS_PRICE_COL) ** (-p) * pl.col(BASIS_SPLIT_COL) ** (-q)
