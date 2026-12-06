from wq_e2e import cs_frame, run_expr, ts_frame


def test_run_expr_cross_section():
    assert run_expr("x + y", cs_frame(x=[1.0, 2.0], y=[10.0, 20.0])) == [11.0, 22.0]


def test_run_expr_time_series_orders_old_to_new():
    assert run_expr("ts_delay(x, 1)", ts_frame(x=[1.0, 2.0, 3.0])) == [None, 1.0, 2.0]
