import pytest

from paperdiff.paper import Line, extract
from paperdiff.values import find_numbers, parse_scalar


@pytest.mark.parametrize("raw, expected", [
    ("10⁻⁵", 1e-5),
    ("3 × 10⁻⁴", 3e-4),
    ("2·10⁺³", 2000),
    ("10²", 100),
    ("1.25 × 10⁻¹²", 1.25e-12),
    ("3 × 10^{-4}", 3e-4),
    ("10−5", 1e-5),
])
def test_superscript_scientific_number_preserves_offsets(raw, expected):
    [n] = find_numbers(f"({raw})")
    assert (n.start, n.end, n.raw) == (1, len(raw) + 1, raw)
    assert n.value == pytest.approx(expected)
    assert parse_scalar(raw) == pytest.approx(expected)


def test_pdf_style_setting_extraction_keeps_citation():
    claims = extract([Line("x.pdf", 7, "We use a learning rate of 3 × 10⁻⁴ and weight decay = 10⁻⁵.", page=1)])
    got = {c.key: c.value for c in claims}
    assert got == {"learning_rate": 3e-4, "weight_decay": 1e-5}
    assert all(c.file == "x.pdf" and c.line == 7 for c in claims)


def test_plain_dimensions_remain_two_numbers():
    assert [n.value for n in find_numbers("3 × 10 images")] == [3, 10]
