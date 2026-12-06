from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[3]
FIELDS = ROOT / "configs" / "fields"

PRICE_FIELDS = ["close", "open", "high", "low", "volume", "vwap"]
RAW_PRICE_FIELDS = ["raw_close", "raw_open", "raw_high", "raw_low", "raw_volume", "raw_vwap"]


def _catalog() -> dict:
    out = {}
    for path in FIELDS.glob("*.yaml"):
        for f in yaml.safe_load(path.read_text(encoding="utf-8")).get("fields", []):
            out[f["name"]] = f
    return out


def test_price_fields_read_the_raw_mart_columns() -> None:
    cat = _catalog()
    for name in PRICE_FIELDS:
        assert cat[name]["mart_column"] == f"raw_{name}", (
            f"{name} phải trỏ vào raw_{name}, đang trỏ {cat[name]['mart_column']}")


def test_raw_price_fields_are_exposed_separately() -> None:
    cat = _catalog()
    for name in RAW_PRICE_FIELDS:
        assert name in cat, f"thiếu {name} -- giá thô phải còn đường truy cập"
        assert cat[name]["mart_column"] == name


def test_price_fields_are_labelled_observation() -> None:
    cat = _catalog()
    for name in PRICE_FIELDS:
        assert cat[name]["pit_semantics"] == "observation", name
    for name in RAW_PRICE_FIELDS:
        assert cat[name]["pit_semantics"] == "observation", name


def test_returns_is_labelled_retroactive() -> None:
    assert _catalog()["returns"]["pit_semantics"] == "retroactive"
