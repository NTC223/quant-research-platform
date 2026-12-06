from wq_e2e import cs_frame, run_expr


def test_add_doc_example():
    f = cs_frame(x=[1.0, None, 3.0], y=[4.0, 5.0, None])
    assert run_expr("add(x, y)", f) == [5.0, None, None]
    assert run_expr("add(x, y, filter=true)", f) == [5.0, 5.0, 3.0]


def test_add_three_inputs():
    assert run_expr("add(x, y, z)", cs_frame(x=[1.0], y=[2.0], z=[3.0])) == [6.0]


def test_multiply_doc_examples():
    assert run_expr("multiply(x, y, z)", cs_frame(x=[2.0], y=[3.0], z=[4.0])) == [24.0]
    f = cs_frame(x=[5.0], y=[None])
    assert run_expr("multiply(x, y)", f) == [None]
    assert run_expr("multiply(x, y, filter=true)", f) == [5.0]


def test_subtract_left_to_right_and_filter():
    assert run_expr("subtract(x, y, z)", cs_frame(x=[10.0], y=[3.0], z=[2.0])) == [5.0]
    f = cs_frame(x=[None], y=[5.0])
    assert run_expr("subtract(x, y)", f) == [None]
    assert run_expr("subtract(x, y, filter=true)", f) == [-5.0]


def test_filter_positional_is_an_input_not_the_flag():
    assert run_expr("add(x, y, z)", cs_frame(x=[1.0], y=[None], z=[1.0])) == [None]


def test_power_matrix_exponent_wq_example():
    f = cs_frame(r=[2.0, 3.0], v=[3.0, 4.0], a=[1.0, 2.0])
    assert run_expr("power(r, v/a)", f) == [8.0, 9.0]


def test_power_precise_accepted_and_inert():
    f = cs_frame(r=[2.0], e=[3.0])
    assert run_expr("power(r, e, precise=true)", f) == run_expr("power(r, e)", f) == [8.0]


def test_sigmoid_wq_example():
    out = run_expr("1/(1+ power(2.7182, -close))", cs_frame(close=[0.0, 2.0]))
    assert out[0] == 0.5 and 0.88 < out[1] < 0.881


def test_caret_equals_power():
    f = cs_frame(r=[2.0], e=[3.0])
    assert run_expr("r ^ e", f) == [8.0]


def test_signed_power_doc_examples_and_matrix_exponent():
    assert run_expr("signed_power(x, 2)", cs_frame(x=[3.0])) == [9.0]
    assert run_expr("signed_power(x, 0.5)", cs_frame(x=[-9.0])) == [-3.0]
    assert run_expr("signed_power(x, y)", cs_frame(x=[-2.0], y=[3.0])) == [-8.0]


def test_power_negative_base_fractional_is_null():
    assert run_expr("power(x, 0.5)", cs_frame(x=[-8.0])) == [None]
