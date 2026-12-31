"""Classification should not search for overridden matches it cannot report."""
from unittest.mock import patch

from paperdiff import align
from paperdiff.code import Setting
from paperdiff.paper import Claim


def claim(value, values=None):
    return Claim("seed", value, str(value), "p.tex:1", "p.tex", 1, "Experiments", "", "text",
                 values=values or [value])


def setting(value, source, line):
    return Setting("seed", "seed", value, source, "train.py", line, "")


def test_top_match_does_not_compare_every_lower_priority_setting():
    settings = [setting(7.0, "command", 1)] + [
        setting(7.0, "config", i) for i in range(2, 4098)
    ]
    with patch.object(align, "equal", wraps=align.equal) as equal:
        finding = align.classify(claim(7.0), settings)
    assert finding.category == "match"
    assert finding.candidates == settings
    assert finding.effective == [7.0]
    print("top matched equality comparisons:", equal.call_count)
    assert equal.call_count == 1


def test_first_overridden_match_retains_priority_and_stable_source_order():
    settings = [setting(8.0, "command", 1), setting(7.0, "config", 2)] + [
        setting(7.0, "config", i) for i in range(3, 4099)
    ]
    with patch.object(align, "equal", wraps=align.equal) as equal:
        finding = align.classify(claim(7.0), settings)
    assert finding.category == "ambiguous"
    assert finding.effective == [8.0]
    assert finding.candidates == settings
    assert "train.py:2" in finding.note
    print("first overridden match equality comparisons:", equal.call_count)
    assert equal.call_count == 3


def test_multi_value_and_no_match_branches_keep_their_distinction():
    top = [setting(8.0, "command", 1), setting(7.0, "command", 2)]
    assert align.classify(claim(7.0), top).category == "ambiguous"
    assert "several values" in align.classify(claim(7.0, [7.0, 8.0]), top).note
    assert "none equals" in align.classify(claim(9.0), top).note
    assert "one of the several" in align.classify(claim(9.0, [9.0, 8.0]), top).note
