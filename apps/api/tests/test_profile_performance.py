from datetime import date

from app.services.profile_performance import SUMMARY_KEYS, summarize

D = date


def _by_key(rows):
    return {k: (s, e, n) for k, s, e, n in rows}


def test_keys_and_order_are_fixed():
    rows = summarize({}, today=D(2026, 10, 5), frm=D(2026, 1, 1), to=D(2026, 10, 5), since=D(2025, 12, 15))
    assert tuple(r[0] for r in rows) == SUMMARY_KEYS == (
        "displayed_period", "yesterday", "current_period", "previous_period", "year_to_date", "total",
    )
    assert all(r[3] == 0 for r in rows)


def test_ranges_for_a_normal_day():
    rows = _by_key(summarize({}, today=D(2026, 10, 5), frm=D(2026, 8, 1), to=D(2026, 9, 30), since=D(2025, 12, 15)))
    assert rows["displayed_period"][:2] == (D(2026, 8, 1), D(2026, 9, 30))
    assert rows["yesterday"][:2] == (D(2026, 10, 4), D(2026, 10, 4))
    assert rows["current_period"][:2] == (D(2026, 10, 1), D(2026, 10, 5))
    assert rows["previous_period"][:2] == (D(2026, 9, 1), D(2026, 9, 30))
    assert rows["year_to_date"][:2] == (D(2026, 1, 1), D(2026, 10, 5))
    assert rows["total"][:2] == (D(2025, 12, 15), D(2026, 10, 5))


def test_counts_land_in_the_right_buckets():
    by_day = {
        D(2025, 12, 20): 4,
        D(2026, 9, 30): 3,
        D(2026, 10, 1): 5,
        D(2026, 10, 4): 2,
        D(2026, 10, 5): 1,
    }
    rows = _by_key(summarize(by_day, today=D(2026, 10, 5), frm=D(2026, 10, 1), to=D(2026, 10, 5), since=D(2025, 12, 15)))
    assert rows["yesterday"][2] == 2
    assert rows["current_period"][2] == 5 + 2 + 1
    assert rows["previous_period"][2] == 3
    assert rows["year_to_date"][2] == 3 + 5 + 2 + 1
    assert rows["total"][2] == 4 + 3 + 5 + 2 + 1
    assert rows["displayed_period"][2] == 5 + 2 + 1


def test_first_of_month_has_one_day_current_period_and_yesterday_in_previous():
    rows = _by_key(summarize({D(2026, 9, 30): 7, D(2026, 10, 1): 1}, today=D(2026, 10, 1),
                             frm=D(2026, 10, 1), to=D(2026, 10, 1), since=D(2026, 1, 1)))
    assert rows["current_period"][:2] == (D(2026, 10, 1), D(2026, 10, 1)) and rows["current_period"][2] == 1
    assert rows["yesterday"][:2] == (D(2026, 9, 30), D(2026, 9, 30)) and rows["yesterday"][2] == 7
    assert rows["previous_period"][:2] == (D(2026, 9, 1), D(2026, 9, 30)) and rows["previous_period"][2] == 7


def test_january_first_previous_period_is_december_and_ytd_is_one_day():
    rows = _by_key(summarize({D(2025, 12, 31): 9, D(2026, 1, 1): 2}, today=D(2026, 1, 1),
                             frm=D(2025, 1, 1), to=D(2026, 1, 1), since=D(2025, 1, 1)))
    assert rows["previous_period"][:2] == (D(2025, 12, 1), D(2025, 12, 31)) and rows["previous_period"][2] == 9
    assert rows["year_to_date"][:2] == (D(2026, 1, 1), D(2026, 1, 1)) and rows["year_to_date"][2] == 2


def test_march_first_previous_period_is_whole_february():
    rows = _by_key(summarize({D(2026, 2, 28): 6}, today=D(2026, 3, 1),
                             frm=D(2026, 3, 1), to=D(2026, 3, 1), since=D(2026, 1, 1)))
    assert rows["previous_period"][:2] == (D(2026, 2, 1), D(2026, 2, 28)) and rows["previous_period"][2] == 6
