from app.pool.partition import PRE_DAG_SETTINGS, partition_key, partition_pool


def test_alphas_with_different_pasteurize_go_to_different_groups():
    alphas = {
        "a": {"pasteurize": "on", "universe": "TOP3000", "nan_handling": "off", "decay": 4},
        "b": {"pasteurize": "off", "universe": "TOP3000", "nan_handling": "off", "decay": 4},
    }
    groups = partition_pool(alphas)
    assert len(groups) == 2


def test_settings_applied_after_dag_do_not_split_the_pool():
    alphas = {
        "a": {"pasteurize": "on", "universe": "TOP3000", "nan_handling": "off", "decay": 4},
        "b": {"pasteurize": "on", "universe": "TOP3000", "nan_handling": "off", "decay": 8},
    }
    assert len(partition_pool(alphas)) == 1


def test_partition_key_reads_the_open_list_constant_not_a_hardcoded_name():
    settings = {name: f"v_{name}" for name in PRE_DAG_SETTINGS}
    settings["irrelevant"] = "x"
    assert partition_key(settings) == tuple(f"v_{name}" for name in PRE_DAG_SETTINGS)


def test_empty_pool_gives_no_groups():
    assert partition_pool({}) == {}


def test_different_universe_or_nan_handling_never_share_a_group():
    groups = partition_pool({
        "a": {"pasteurize": "on", "universe": "TOP3000", "nan_handling": "off"},
        "b": {"pasteurize": "on", "universe": "TOP200", "nan_handling": "off"},
        "c": {"pasteurize": "on", "universe": "TOP3000", "nan_handling": "on"},
        "d": {"pasteurize": "on", "universe": "TOP3000", "nan_handling": "off"},
    })
    assert sorted(sorted(g) for g in groups.values()) == [["a", "d"], ["b"], ["c"]]

