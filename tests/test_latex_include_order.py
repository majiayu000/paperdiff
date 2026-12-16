"""LaTeX includes are expanded in order, retaining their evidence locations."""

import json

from paperdiff.cli import main
from paperdiff.llm import _paper_index, validate
from paperdiff.paper import load_latex


def test_cli_reads_includes_before_document_end(tmp_path):
    paper = tmp_path / "paper"
    paper.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n"
        r"\section{Before Training}" "\n"
        r"We use a batch size of 32.\input{setup}We use a batch size of 128."
        r"\end{document}\input{unused}" "\nAnother batch size of 512.\n"
    )
    (paper / "setup.tex").write_text(r"\section{After Training}" "\nWe use a batch size of 64.\n")
    (paper / "unused.tex").write_text("We use a batch size of 256.")
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "train.yaml").write_text("batch_size: 64\n")
    out = tmp_path / "out"

    assert main(["check", str(paper), str(repo), "-o", str(out)]) == 0
    report = json.loads((out / "report.json").read_text())
    claims = {
        (entry["paper"]["value"], entry["paper"]["loc"], entry["paper"]["section"])
        for entry in report["findings"]
        if entry["key"] == "batch_size" and entry["paper"]
    }
    assert claims == {
        (32.0, "main.tex:4", "Before Training"),
        (64.0, "setup.tex:2", "After Training"),
        (128.0, "main.tex:4", "After Training"),
    }

    # Two processed fragments still point to the same original line. The
    # citation checker must retain both rather than overwriting the first.
    lines, _ = load_latex(paper)
    index = _paper_index(lines)
    for quote in ("batch size of 32", "batch size of 128"):
        assert validate(
            {"paper_loc": "main.tex:4", "paper_quote": quote,
             "code_loc": "train.yaml:1", "code_quote": "batch_size: 64"},
            index, {"train.yaml": ["batch_size: 64"]},
        ) is None


def test_citation_does_not_stitch_across_inline_or_nested_inputs(tmp_path):
    (tmp_path / "main.tex").write_text(
        r"\documentclass{article}" "\n" r"\begin{document}" "\n"
        "one preceding line\n"
        r"alpha value \input{marker} gamma marker" "\n"
        "continues on a normal next line\n"
        r"\input{marker} following a repeated input" "\n"
        r"trailing include prefix \input{marker}" "\n"
        r"after trailing input\end{document}" "\n"
    )
    (tmp_path / "marker.tex").write_text(
        r"first child clause \input{nested} second child clause" "\n"
    )
    (tmp_path / "nested.tex").write_text("nested evidence\n")
    lines, _ = load_latex(tmp_path)
    assert [line.file for line in lines if line.line == 1 and line.text.strip()] == [
        "main.tex", "marker.tex", "nested.tex", "marker.tex",
    ]
    index = _paper_index(lines)

    def cite(loc, quote):
        return validate(
            {"paper_loc": loc, "paper_quote": quote,
             "code_loc": "settings.yaml:1", "code_quote": "batch_size: 32"},
            index, {"settings.yaml": ["batch_size: 32"]},
        )

    accepted = [
        ("main.tex:4", "alpha value"),
        ("main.tex:4", "gamma marker"),
        ("main.tex:4", "preceding line alpha value"),
        ("main.tex:4", "gamma marker continues on"),
        ("main.tex:6", "following a repeated input"),
        ("main.tex:7", "trailing include prefix"),
        ("main.tex:8", "after trailing input"),
        ("marker.tex:1", "first child clause"),
        ("marker.tex:1", "second child clause"),
        ("nested.tex:1", "nested evidence"),
    ]
    for loc, quote in accepted:
        assert cite(loc, quote) is None
    rejected = [
        ("main.tex:4", "alpha value gamma marker"),
        ("main.tex:6", "next line following a repeated input"),
        ("main.tex:7", "trailing include prefix after trailing input"),
        ("marker.tex:1", "first child clause second child clause"),
    ]
    for loc, quote in rejected:
        assert cite(loc, quote) == f"paper quote not found at {loc}"


def test_standalone_input_is_also_a_citation_boundary(tmp_path):
    (tmp_path / "main.tex").write_text(
        r"\documentclass{article}" "\n" r"\begin{document}" "\n"
        "before the include\n" r"\input{sections}" "\n"
        "after the include\n" r"\end{document}" "\n"
    )
    (tmp_path / "sections.tex").write_text("included content\n")
    lines, _ = load_latex(tmp_path)
    index = _paper_index(lines)
    assert validate(
        {"paper_loc": "main.tex:3", "paper_quote": "before the include after the include",
         "code_loc": "settings.yaml:1", "code_quote": "batch_size: 32"},
        index, {"settings.yaml": ["batch_size: 32"]},
    ) == "paper quote not found at main.tex:3"


def test_nested_document_end_leaves_unvisited_parent_text_uncitable(tmp_path):
    (tmp_path / "main.tex").write_text(
        r"\documentclass{article}" "\n" r"\begin{document}" "\n"
        r"prepared paragraph alpha \input{closing} never published beta" "\n"
    )
    (tmp_path / "closing.tex").write_text(
        r"included passage gamma\end{document}also unpublished delta" "\n"
    )
    lines, _ = load_latex(tmp_path)
    assert [line.text.strip() for line in lines[2:]] == [
        "prepared paragraph alpha", "included passage gamma",
    ]
    index = _paper_index(lines)

    def cite(loc, quote):
        return validate(
            {"paper_loc": loc, "paper_quote": quote,
             "code_loc": "settings.yaml:1", "code_quote": "batch_size: 32"},
            index, {"settings.yaml": ["batch_size: 32"]},
        )

    assert cite("main.tex:3", "prepared paragraph alpha") is None
    assert cite("closing.tex:1", "included passage gamma") is None
    assert cite("main.tex:3", "never published beta") == "paper quote not found at main.tex:3"
    assert cite("closing.tex:1", "unpublished delta") == "paper quote not found at closing.tex:1"
