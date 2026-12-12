from sql_agent_evals.gate import check

BASE = {
    "golden_fingerprint": "abc",
    "pass_rate": 0.8,
    "execution_accuracy": 0.75,
    "status_accuracy": 0.9,
    "decline_accuracy": 1.0,
    "agent_errors": 0,
    "case_passed": {"q001": True, "q002": True, "q003": False, "q004": True},
}


def summary(**changes):
    return BASE | changes


def test_same_numbers_pass():
    result = check(summary(), config={}, baseline=BASE, golden_fingerprint="abc")
    assert result.ok


def test_a_drop_below_the_baseline_fails_and_names_the_cases():
    worse = summary(pass_rate=0.6, case_passed=BASE["case_passed"] | {"q001": False})
    result = check(worse, config={"regression": {"max_drop": 0.0}}, baseline=BASE)
    assert not result.ok
    assert "pass_rate fell from 80% to 60%" in result.failures
    assert "now failing: q001" in result.notes


def test_max_drop_allows_a_small_dip():
    dip = summary(pass_rate=0.75)
    assert check(dip, config={"regression": {"max_drop": 0.05}}, baseline=BASE).ok
    assert not check(dip, config={"regression": {"max_drop": 0.0}}, baseline=BASE).ok


def test_floors():
    config = {"floors": {"pass_rate": 0.85, "max_agent_errors": 0}}
    result = check(summary(agent_errors=2), config=config)
    assert "pass_rate 80% is below the floor of 85%" in result.failures
    assert "2 agent errors, at most 0" in result.failures


def test_a_run_on_another_golden_set_fails():
    result = check(summary(), config={}, golden_fingerprint="changed")
    assert not result.ok and "re-run the eval" in result.failures[0]


def test_baseline_from_another_golden_set_or_subset_fails():
    other = BASE | {"golden_fingerprint": "old"}
    assert not check(summary(), config={}, baseline=other).ok
    full = BASE | {"case_passed": {f"q{i:03d}": True for i in range(1, 101)}}
    assert not check(summary(), config={}, baseline=full).ok
