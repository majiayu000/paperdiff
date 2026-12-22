"""A decorated scalar only needs to be normalized once."""

from paperdiff import values


def test_decorated_scalar_normalizes_once(monkeypatch):
    normalize = values.clean_latex
    calls = []

    def count(text):
        calls.append(text)
        return normalize(text)

    monkeypatch.setattr(values, "clean_latex", count)
    raw = [rf"\texttt{{{i:,}.5}}" for i in range(1000, 2024)]
    assert [values.parse_scalar(text) for text in raw] == [i + 0.5 for i in range(1000, 2024)]
    assert calls == raw


def test_scalar_control_rejects_partial_matches():
    assert values.parse_scalar(r"\texttt{1,024}.5 remaining") == r"\texttt{1,024}.5 remaining"
    assert values.parse_scalar("0.125") == 0.125
