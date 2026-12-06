from __future__ import annotations

import datetime as dt
from hashlib import sha256
import json
import os
from typing import Any, Iterable
from urllib.parse import urlparse

import polars as pl
import pyarrow.fs as pafs
import pyarrow.parquet as pq
import structlog

logger = structlog.get_logger()

POOL_PIPELINE_VERSION: str = "2"


_GRID_FP_META = b"pool_grid_fp"


def grid_fingerprint(grid: pl.DataFrame, entity_key: str = "security_id") -> str:
    h = sha256(str(grid.height).encode("utf-8"))
    if grid.height:
        h.update(grid.select(["date", entity_key]).hash_rows(seed=0).to_numpy().tobytes())
    return h.hexdigest()


def cache_key(
    night_d: dt.date | str,
    partition_key: Any,
    delay: int,
    registry_version: str,
    node_id: str,
    window: Any,
    fam_snapshots: dict[str, int],
    dim_date_snapshot: int,
    pipeline_version: str | None = None,
    tail_rows: int | None = None,
) -> str:
    d_str = night_d.isoformat() if hasattr(night_d, "isoformat") else str(night_d)
    fam_sorted = {k: int(v) for k, v in sorted(fam_snapshots.items())}
    p_ver = pipeline_version if pipeline_version is not None else POOL_PIPELINE_VERSION
    payload = {
        "night_d": d_str,
        "partition_key": partition_key,
        "delay": int(delay),
        "registry_version": str(registry_version),
        "pipeline_version": str(p_ver),
        "node_id": str(node_id),
        "window": window,
        "fam_snapshots": fam_sorted,
        "dim_date_snapshot": int(dim_date_snapshot),
    }
    if tail_rows is not None:
        payload["tail_rows"] = int(tail_rows)
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return sha256(encoded.encode("utf-8")).hexdigest()


class _DropNightDispatcher:
    def __get__(self, instance: NightCache | None, owner: type[NightCache]):
        if instance is not None:
            def _instance_drop(session_d: dt.date | str | None = None) -> None:
                try:
                    if session_d is not None and str(session_d) != str(instance.night_d):
                        owner.from_env(session_d).drop_night()
                    else:
                        instance.fs.delete_dir(instance.prefix)
                except (FileNotFoundError, OSError):
                    pass
                except Exception as exc:
                    logger.warning("night_cache.drop_night_error", prefix=instance.prefix, error=str(exc))

            return _instance_drop

        def _class_drop(session_d: dt.date | str) -> None:
            try:
                inst = owner.from_env(session_d)
                inst.drop_night()
            except Exception as exc:
                logger.warning("night_cache.drop_night_error", session_d=str(session_d), error=str(exc))

        return _class_drop


class NightCache:
    drop_night = _DropNightDispatcher()

    def __init__(self, fs: pafs.FileSystem, prefix: str, night_d: dt.date) -> None:
        self.fs = fs
        self.prefix = prefix.rstrip("/")
        self.night_d = night_d

    def _path(self, key: str) -> str:
        cleaned = key.lstrip("/")
        if not cleaned.endswith(".parquet"):
            cleaned = f"{cleaned}.parquet"
        if self.prefix:
            return f"{self.prefix}/{cleaned}"
        return cleaned

    def get(self, key: str, grid_fp: str | None = None) -> pl.Series | None:
        path = self._path(key)
        try:
            info = self.fs.get_file_info(path)
            if info.type != pafs.FileType.File:
                return None
            with self.fs.open_input_file(path) as f:
                table = pq.read_table(f)
            if grid_fp is not None:
                stored = (table.schema.metadata or {}).get(_GRID_FP_META)
                if stored is None or stored.decode("utf-8") != grid_fp:
                    logger.debug("night_cache.grid_mismatch", key=key)
                    return None
            df = pl.from_arrow(table)
            if df.width == 0:
                return None
            return df.to_series(0)
        except Exception as exc:
            logger.debug("night_cache.get_miss", key=key, error=str(exc))
            return None

    def get_frame(self, key: str) -> pl.DataFrame | None:
        path = self._path(key)
        try:
            info = self.fs.get_file_info(path)
            if info.type != pafs.FileType.File:
                return None
            with self.fs.open_input_file(path) as f:
                table = pq.read_table(f)
            return pl.from_arrow(table)
        except Exception as exc:
            logger.debug("night_cache.get_frame_miss", key=key, error=str(exc))
            return None

    def put(self, key: str, series: pl.Series | pl.DataFrame, grid_fp: str | None = None) -> None:
        path = self._path(key)
        parent = path.rsplit("/", 1)[0]
        if parent:
            try:
                self.fs.create_dir(parent, recursive=True)
            except Exception:
                pass

        if isinstance(series, pl.Series):
            df = series.to_frame()
        elif isinstance(series, pl.DataFrame):
            df = series
        else:
            raise TypeError(f"Expected pl.Series or pl.DataFrame, got {type(series)}")

        table = df.to_arrow()
        if grid_fp is not None:
            table = table.replace_schema_metadata({**(table.schema.metadata or {}), _GRID_FP_META: grid_fp})
        pq.write_table(table, path, filesystem=self.fs)

    def exists(self, key: str) -> bool:
        path = self._path(key)
        try:
            info = self.fs.get_file_info(path)
            return info.type == pafs.FileType.File
        except Exception:
            return False

    def evict(self, keys: str | Iterable[str]) -> None:
        if isinstance(keys, str):
            key_list = [keys]
        else:
            key_list = list(keys)

        for k in key_list:
            path = self._path(k)
            try:
                self.fs.delete_file(path)
            except (FileNotFoundError, OSError):
                pass
            except Exception as exc:
                logger.debug("night_cache.evict_error", key=k, error=str(exc))


    @classmethod
    def from_env(cls, night_d: dt.date) -> "NightCache":
        endpoint = (
            os.environ.get("PYICEBERG_CATALOG__DEFAULT__S3__ENDPOINT")
            or os.environ.get("AWS_ENDPOINT_URL")
            or ""
        )
        access_key = (
            os.environ.get("PYICEBERG_CATALOG__DEFAULT__S3__ACCESS_KEY_ID")
            or os.environ.get("AWS_ACCESS_KEY_ID")
            or ""
        )
        secret_key = (
            os.environ.get("PYICEBERG_CATALOG__DEFAULT__S3__SECRET_ACCESS_KEY")
            or os.environ.get("AWS_SECRET_ACCESS_KEY")
            or ""
        )

        parsed = urlparse(endpoint) if endpoint else None
        if parsed and parsed.netloc:
            endpoint_override = parsed.netloc
            scheme = parsed.scheme or "http"
        elif endpoint:
            endpoint_override = endpoint
            scheme = "http"
        else:
            endpoint_override = None
            scheme = "http"

        fs = pafs.S3FileSystem(
            access_key=access_key or None,
            secret_key=secret_key or None,
            endpoint_override=endpoint_override,
            scheme=scheme,
        )
        d_str = night_d.isoformat() if hasattr(night_d, "isoformat") else str(night_d)
        prefix = f"lakehouse/pool-night-cache/{d_str}"
        return cls(fs=fs, prefix=prefix, night_d=night_d)
