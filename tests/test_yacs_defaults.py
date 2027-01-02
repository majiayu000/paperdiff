"""Narrow YACS training defaults, never execute target code."""
import pytest
from paperdiff.code import extract_repo

HEADER = "from yacs.config import CfgNode as CN\n_C = CN()\n_C.TRAIN = CN()\n"
TARGET = "# Clip gradient norm\n_C.TRAIN.CLIP_GRAD = 5.0\n"


def grad(tmp_path, code):
    (tmp_path / "config.py").write_text(code)
    return [s for s in extract_repo(tmp_path) if s.key == "grad_clip"]


def test_proven_training_default_preserves_dotted_name_and_location(tmp_path):
    code = HEADER + "_C.TRAIN.EPOCHS = 300\n" + TARGET + """
def get_config(args):
    config = _C.clone()
    config.merge_from_list(args.opts)
    return config
"""
    rows = grad(tmp_path, code)
    assert [(r.name, r.value, r.source, r.line, r.loc) for r in rows] == [
        ("_C.TRAIN.CLIP_GRAD", 5.0, "yacs_default", 6, "config.py:6")
    ]


def test_cfg_node_import_without_alias(tmp_path):
    rows = grad(tmp_path, (HEADER + TARGET).replace(" as CN", "").replace("CN()", "CfgNode()"))
    assert [(r.name, r.value) for r in rows] == [("_C.TRAIN.CLIP_GRAD", 5.0)]


@pytest.mark.parametrize("code", [
    "_C.TRAIN.CLIP_GRAD = 5.0\n",
    "from other import CfgNode as CN\n_C = CN()\n_C.TRAIN = CN()\n" + TARGET,
    HEADER + "_C.TEST = CN()\n_C.TEST.CLIP_GRAD = 5.0\n",
    HEADER + "_C.TRAIN.CLIP_GRAD = get_value()\n",
    HEADER + "_C.TRAIN.CLIP_GRAD = '5.0'\n",
    HEADER + "_C.TRAIN.CLIP_GRAD = True\n",
    HEADER + "_C.TRAIN.CLIP_GRAD = 1e999\n",
    HEADER + "_C.TRAIN.CLIP_GRAD = -1\n",
    HEADER + TARGET + "_C.TRAIN.CLIP_GRAD = 1.0\n",
    HEADER + TARGET + "_C.TRAIN = CN()\n",
    HEADER + TARGET + "_C = CN()\n",
    HEADER + TARGET + "CN = Other\n",
    HEADER + TARGET + "from other import CN\n",
    HEADER + TARGET + "from other import *\n",
    HEADER + "if enabled:\n    " + TARGET,
    HEADER + TARGET + "if enabled:\n    _C.TRAIN.CLIP_GRAD = 1.0\n",
    HEADER + TARGET + "_C.TRAIN.CLIP_GRAD += 1\n",
    HEADER + TARGET + "del _C.TRAIN.CLIP_GRAD\n",
    HEADER + TARGET + "alias = _C.TRAIN\nalias.CLIP_GRAD = 1.0\n",
    HEADER + TARGET + "_C.merge_from_file(path)\n",
    HEADER + TARGET + "_C.clone = 'not a clone'\n",
    HEADER + TARGET + "_C['TRAIN']['CLIP_GRAD'] = 1.0\n",
    HEADER + TARGET + "def change():\n    _C.TRAIN.CLIP_GRAD = 1.0\n",
    HEADER + TARGET + "def expose():\n    return _C\n",
    HEADER + TARGET + "def f(value=_C):\n    return value\n",
    HEADER + TARGET + "def f():\n    global _C\n    _C = CN()\n",
    HEADER + TARGET + "def f(CN):\n    return CN\n",
    HEADER + TARGET + "def CN():\n    pass\n",
    HEADER + TARGET + "def f():\n    setattr(_C.TRAIN, 'CLIP_GRAD', 1.0)\n",
])
def test_unproven_or_overridden_defaults_are_not_extracted(tmp_path, code):
    assert grad(tmp_path, code) == []


def test_arbitrary_proven_root_alias(tmp_path):
    code = (HEADER + TARGET).replace("_C", "defaults").replace("CN", "Config")
    rows = grad(tmp_path, code)
    assert [(r.name, r.value) for r in rows] == [("defaults.TRAIN.CLIP_GRAD", 5.0)]


def test_multiple_configuration_roots_are_not_proven(tmp_path):
    assert grad(tmp_path, HEADER + TARGET + "other = CN()\n") == []


@pytest.mark.parametrize(("yaml", "command", "second", "category", "value", "source"), [
    (None, None, None, "conflict", 5.0, "yacs_default"),
    ("TRAIN:\n  CLIP_GRAD: 1.0\n", None, None, "match", 1.0, "config"),
    ("TRAIN:\n  CLIP_GRAD: 1.0\n", "python train.py --clip_grad 2.0\n", None,
     "ambiguous", 2.0, "command"),
    (None, None, (HEADER + TARGET).replace("5.0", "1.0"), "ambiguous", None, "yacs_default"),
])
def test_cli_declared_default_and_existing_precedence(tmp_path, yaml, command, second, category, value, source):
    import json
    from paperdiff.cli import main

    paper = tmp_path / "paper"
    paper.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n\\section{Training}\n"
        "Gradient clipping with a max norm of 1 is used.\n\\end{document}\n"
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "config.py").write_text(HEADER + TARGET)
    if yaml:
        (repo / "config.yaml").write_text(yaml)
    if command:
        (repo / "run.sh").write_text(command)
        (repo / "train.py").write_text("pass\n")
    if second:
        (repo / "other.py").write_text(second)
    out = tmp_path / "out"
    rc = main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"])
    assert rc == (1 if category == "conflict" else 0)
    finding, = [f for f in json.loads((out / "report.json").read_text())["findings"] if f["key"] == "grad_clip"]
    assert finding["category"] == category
    assert finding["code"][0]["source"] == source
    if value is not None:
        assert finding["effective"] == [value]
    if category == "conflict":
        assert "declared YACS default" in finding["note"] and "runtime" in finding["note"]


def test_generic_predeclaration_version_probe_and_dormant_attribute_lookup(tmp_path):
    code = ("import library as lib\nfrom yacs.config import CfgNode as Config\n"
            "MAJOR = int(lib.__version__.split('.')[0])\n"
            "defaults = Config()\ndefaults.TRAIN = Config()\n"
            "# Clip gradient norm\ndefaults.TRAIN.CLIP_GRAD = 5.0\n"
            "def update(config, options):\n"
            "    def check(name):\n"
            "        return eval(f'options.{name}')\n"
            "    return check('flag')\n"
            "def get_config(options):\n"
            "    return defaults.clone()\n")
    rows = grad(tmp_path, code)
    assert [(r.name, r.value, r.source) for r in rows] == [("defaults.TRAIN.CLIP_GRAD", 5.0, "yacs_default")]


@pytest.mark.parametrize("prefix", [
    "VERSION = get_value()\n",
    "VERSION = int(CN.__version__.split('.')[0])\n",
    "VERSION = int(unknown.__version__.split('.')[0])\n",
    "import lib\nint = other\nVERSION = int(lib.__version__.split('.')[0])\n",
    "import lib\nlib = 'shadow'\nVERSION = int(lib.__version__.split('.')[0])\n",
    "import lib\nVERSION = int(lib.__version__.split(get_sep())[0])\n",
])
def test_unknown_or_shadowed_version_probe_not_proven(tmp_path, prefix):
    assert grad(tmp_path, HEADER.split("_C =")[0] + prefix + "_C = CN()\n_C.TRAIN = CN()\n" + TARGET) == []


@pytest.mark.parametrize("helper", [
    "def f(args):\n    eval('_C.TRAIN.CLIP_GRAD = 1')\n",
    "def f(args):\n    exec('globals()[\"_C\"] = other')\n",
    "def f(args, name):\n    return eval(f'_C.{name}')\n",
    "def f(args, name):\n    return eval(f'args.{name}()')\n",
    "def f(args, name):\n    eval = other\n    return eval(f'args.{name}')\n",
    "def f(args, name):\n    return eval(f'args.{name!r}')\n",
])
def test_unknown_dynamic_helper_and_overrides_not_proven(tmp_path, helper):
    assert grad(tmp_path, HEADER + TARGET + helper) == []

@pytest.mark.parametrize("comment", [
    "", "# Clip gradient", "# Clip gradient value", "# Do NOT clip gradient norm",
    "# no clip gradient norm", "# Clip gradient norm? unknown",
    "# Clip gradient norm\nflag = True; ",
    "def helper():\n    pass\n    # Clip gradient norm",
    "note = \"\"\"text\n# Clip gradient norm\n\"\"\"; ",
])
def test_threshold_without_real_explicit_norm_declaration_is_not_compared(tmp_path, comment):
    text = HEADER + (comment + "\n" if comment and not comment.endswith("; ") else comment)
    text += "_C.TRAIN.CLIP_GRAD = 5.0\n"
    assert grad(tmp_path, text) == []


@pytest.mark.parametrize("mode", ["value", "unknown", True, 1, None])
def test_mode_conflicting_with_norm_comment_is_not_compared(tmp_path, mode):
    assert grad(tmp_path, HEADER + TARGET + f"_C.TRAIN.CLIP_GRAD_MODE = {mode!r}\n") == []


def test_explicit_norm_mode_keeps_declared_norm(tmp_path):
    assert len(grad(tmp_path, HEADER + TARGET + "_C.TRAIN.CLIP_GRAD_MODE = 'norm'\n")) == 1


@pytest.mark.parametrize("call", [
    "torch.nn.utils.clip_grad_value_(model.parameters(), config.TRAIN.CLIP_GRAD)",
    "clip_grad_value_(model.parameters(), clip_value=config.TRAIN.CLIP_GRAD)",
])
def test_sibling_value_clipping_contradicts_norm_declaration(tmp_path, call):
    (tmp_path / "train.py").write_text(call)
    assert grad(tmp_path, HEADER + TARGET) == []


def test_value_clipping_does_not_filter_unrelated_configuration(tmp_path):
    (tmp_path / "train.py").write_text("clip_grad_value_(params, other.TRAIN.CLIP_GRAD)")
    elsewhere = tmp_path / "other_experiment"
    elsewhere.mkdir()
    (elsewhere / "train.py").write_text("clip_grad_value_(params, config.TRAIN.CLIP_GRAD)")
    assert len(grad(tmp_path, HEADER + TARGET + "def other_helper():\n    clip_grad_value_(params, other.TRAIN.CLIP_GRAD)\n")) == 1


@pytest.mark.parametrize("paper_value, expected", [(1, "ambiguous"), (5, "match")])
@pytest.mark.parametrize("function_first", [True, False])
def test_mixed_default_sources_keep_order_independent_status_and_note(tmp_path, paper_value, expected, function_first):
    import json
    from paperdiff.cli import main

    paper = tmp_path / "paper"
    paper.mkdir()
    (paper / "main.tex").write_text(
        "\\documentclass{article}\n\\begin{document}\n\\section{Training}\n"
        f"Gradient clipping with a max norm of {paper_value} is used.\n" "\\end{document}\n"
    )
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / ("z.py" if function_first else "a.py")).write_text(HEADER + TARGET)
    (repo / ("a.py" if function_first else "z.py")).write_text("def train(grad_clip=5):\n    pass\n")
    out = tmp_path / "out"
    rc = main(["check", str(paper), str(repo), "-o", str(out), "--fail-on", "conflict"])
    assert rc == 0
    result, = [f for f in json.loads((out / "report.json").read_text())["findings"] if f["key"] == "grad_clip"]
    assert result["category"] == expected
    assert result["effective"] == [5.0]
    assert "declared YACS default" in result["note"] and "runtime" in result["note"]
    if expected == "ambiguous":
        assert "function-signature" in result["note"]

@pytest.mark.parametrize("call", [
    "clip_grad_value_(params, cfg.TRAIN.CLIP_GRAD)",
    "torch.nn.utils.clip_grad_value_(params, clip_value=cfg.TRAIN.CLIP_GRAD)",
])
def test_imported_config_alias_contradicts_exact_declared_root(tmp_path, call):
    (tmp_path / "train.py").write_text("from config import _C as cfg\n" + call)
    assert grad(tmp_path, HEADER + TARGET) == []


@pytest.mark.parametrize("alias", ["config", "other"])
def test_unrelated_explicit_import_is_not_a_basename_match(tmp_path, alias):
    (tmp_path / "train.py").write_text(
        "from config import _C as cfg\nclip_grad_norm_(params, cfg.TRAIN.CLIP_GRAD)")
    (tmp_path / "aux.py").write_text(
        f"from other_config import config as {alias}\nclip_grad_value_(params, {alias}.TRAIN.CLIP_GRAD)")
    (tmp_path / "other_config.py").write_text((HEADER + TARGET).replace("_C", "config"))
    rows = grad(tmp_path, HEADER + TARGET)
    assert [(r.file, r.name, r.value) for r in rows] == [("config.py", "_C.TRAIN.CLIP_GRAD", 5.0)]


@pytest.mark.parametrize("binding", [
    "from config import wrong as config\n",
    "from unrelated.config import _C as config\n",
    "import other_config as config\n",
    "from config import _C as config\nconfig = other\n",
    "from config import _C as config\nfrom other_config import _C as config\n",
    "if enabled:\n    from config import _C as config\n",
])
def test_explicit_unproven_binding_never_guesses_basename(tmp_path, binding):
    (tmp_path / "train.py").write_text(binding + "clip_grad_value_(params, config.TRAIN.CLIP_GRAD)")
    assert len(grad(tmp_path, HEADER + TARGET)) == 1


def test_shadowed_import_in_function_is_not_attributed_to_module(tmp_path):
    (tmp_path / "train.py").write_text(
        "from config import _C as config\ndef f(config):\n    clip_grad_value_(params, config.TRAIN.CLIP_GRAD)\n")
    assert len(grad(tmp_path, HEADER + TARGET)) == 1


def test_imported_alias_norm_control_retains_declaration(tmp_path):
    (tmp_path / "train.py").write_text(
        "from config import _C as cfg\nclip_grad_norm_(params, cfg.TRAIN.CLIP_GRAD)")
    assert len(grad(tmp_path, HEADER + TARGET)) == 1

@pytest.mark.parametrize("statement, root", [
    ("from config import _C", "_C"),
    ("from .config import _C as cfg", "cfg"),
])
def test_unaliased_and_relative_local_imports(statement, root, tmp_path):
    (tmp_path / "train.py").write_text(statement + f"\nclip_grad_value_(params, {root}.TRAIN.CLIP_GRAD)")
    assert grad(tmp_path, HEADER + TARGET) == []
