import pytest
from pydantic import ValidationError

from app.schemas.profile import BasicUpdate


def test_ten_co_dau_va_dau_cach_hop_le():
    b = BasicUpdate(first_name="Thành Công", last_name="Nguyễn", legal_name="Nguyễn Thành Công")
    assert b.first_name == "Thành Công"


@pytest.mark.parametrize("bad", ["An1", "An_Binh", "O'Neil", "An  Binh", "An-Binh", "@@"])
def test_ten_co_so_hoac_ky_tu_dac_biet_bi_tu_choi(bad):
    for field in ("first_name", "last_name", "legal_name"):
        with pytest.raises(ValidationError):
            BasicUpdate(**{field: bad})


def test_ten_de_trong_van_la_none():
    assert BasicUpdate(first_name="   ").first_name is None
