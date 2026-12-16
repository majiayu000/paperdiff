"""Literal named flag defaults should have the same precedence as positional defaults."""
from paperdiff.align import classify
from paperdiff.code import extract_repo
from paperdiff.paper import Line, extract


def test_all_keyword_flags_keep_precedence_and_location(tmp_path):
    (tmp_path / "train.py").write_text(
        'flags.DEFINE_float(\n'
        '    help="step size",\n'
        '    default=3e-4,\n'
        '    name="learning_rate",\n'
        ')\n'
        'flags.DEFINE_integer(name="batch_size", default=8 * 4, help="size")\n'
        'flags.DEFINE_integer("seed", default=0, help="seed")\n'
        'flags.DEFINE_string("optimizer", "AdamW", "opt")\n'
        'flags.DEFINE_float(name=dynamic, default=.4, help="unknown")\n'
        'flags.DEFINE_float(name="lr", default=get_default(), help="computed")\n'
        'flags.DEFINE_float(name="no_such_setting", default=.9, help="ignored")\n'
    )
    (tmp_path / "config.yml").write_text("lr: 0.01\n")
    settings = extract_repo(tmp_path)
    got = [(s.key, s.value, s.line) for s in settings if s.source == "flag_default"]
    print("static literal flag defaults", got)
    assert got == [("learning_rate", .0003, 3), ("batch_size", 32, 6), ("seed", 0, 7), ("optimizer", "AdamW", 8)]
    claim, = extract([Line("p.tex", 1, "We use a learning rate of 0.0003.")])
    finding = classify(claim, settings)
    assert finding.category == "ambiguous" and finding.effective == [.01]
    assert [(s.source, s.loc) for s in finding.candidates] == [("config", "config.yml:1"), ("flag_default", "train.py:3")]
