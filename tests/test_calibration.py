import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import calibration


def test_calibration_requires_evidence():
    result = calibration.fit([(i, 10, 20) for i in range(119)])
    assert result["factor"] == 1
    assert result["status"] == "insufficient_evidence"


def test_calibration_corrects_persistent_bias_only_when_validated():
    result = calibration.fit([(i, 10, 20) for i in range(140)])
    assert result["status"] == "holdout_improved"
    assert 1 < result["factor"] <= 1.25
    assert result["candidate_mae"] < result["raw_mae"]
    assert result["holdout_hours"] >= 48
    reversed_regime = calibration.fit([(i, 10, 20 if i < 92 else 5) for i in range(140)])
    assert reversed_regime["factor"] == 1
    assert reversed_regime["status"] == "holdout_not_improved"


def test_duplicate_and_invalid_hours_do_not_count():
    pairs = [(1, 10, 20)] * 200 + [(2, float("nan"), 4), (3, 3, -1)]
    assert calibration.fit(pairs)["mature_hours"] == 1
