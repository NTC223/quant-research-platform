import hashlib

import pytest

from pipelines.landing.csv_summary import summarize_csv


def write(tmp_path, text: str) -> str:
    path = tmp_path / "part.csv"
    path.write_bytes(text.encode("utf-8"))
    return str(path)


def test_counts_records_not_lines_when_a_quoted_field_contains_a_newline(tmp_path) -> None:
    path = write(tmp_path, 'ticker,name,date\nZZA,"ACME, INC\nHOLDINGS",2026-01-05\nZZB,BETA,2026-01-03\n')

    summary = summarize_csv(path)

    assert summary.row_count == 2
    assert summary.header == ["ticker", "name", "date"]
    assert summary.last_row == {"ticker": "ZZB", "name": "BETA", "date": "2026-01-03"}


def test_header_only_file_has_zero_rows(tmp_path) -> None:
    summary = summarize_csv(write(tmp_path, "ticker,date\n"))

    assert summary.row_count == 0
    assert summary.last_row == {}


def test_sha_and_size_describe_the_exact_bytes(tmp_path) -> None:
    text = "ticker,date\nZZA,2026-01-05\n"
    summary = summarize_csv(write(tmp_path, text))

    assert summary.content_bytes == len(text.encode("utf-8"))
    assert summary.content_sha256 == hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_grouped_is_none_when_no_group_column_is_requested(tmp_path) -> None:
    assert summarize_csv(write(tmp_path, "ticker\nZZA\nZZB\nZZA\n")).grouped is None


def test_grouped_is_true_when_each_key_is_one_contiguous_run(tmp_path) -> None:
    summary = summarize_csv(write(tmp_path, "ticker,date\nZZA,1\nZZA,2\nZZB,1\nZZC,1\n"), group_column="ticker")

    assert summary.grouped is True


def test_grouped_is_false_when_a_key_comes_back_after_another(tmp_path) -> None:
    summary = summarize_csv(write(tmp_path, "ticker,date\nZZA,2\nZZB,2\nZZA,1\n"), group_column="ticker")

    assert summary.grouped is False


def test_missing_group_column_is_an_error(tmp_path) -> None:
    with pytest.raises(ValueError, match="group column 'ticker' is not in the CSV header"):
        summarize_csv(write(tmp_path, "symbol\nZZA\n"), group_column="ticker")
