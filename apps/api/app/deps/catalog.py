import os
from functools import lru_cache
from pathlib import Path

from alpha_dsl import OperatorRegistry
from alpha_dsl.yaml_catalog import YamlFieldCatalog, compute_catalog_version, load_catalog_dir

_FIELDS_CONFIG_DIR_ENV = os.getenv("FIELDS_CONFIG_DIR", "")
if _FIELDS_CONFIG_DIR_ENV:
    _CATALOG_DIR = Path(_FIELDS_CONFIG_DIR_ENV)
else:
    try:
        _default = Path(__file__).resolve().parents[4] / "configs" / "fields"
        _CATALOG_DIR = _default if _default.is_dir() else Path("")
    except IndexError:
        _CATALOG_DIR = Path("")


@lru_cache(maxsize=1)
def get_catalog() -> YamlFieldCatalog:
    return load_catalog_dir(_CATALOG_DIR)


@lru_cache(maxsize=1)
def get_catalog_version() -> str:
    return compute_catalog_version(sorted(_CATALOG_DIR.glob("*.yaml")))


@lru_cache(maxsize=1)
def get_registry() -> OperatorRegistry:
    return OperatorRegistry()
