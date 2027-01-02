"""Narrow YACS training defaults, never execute target code."""
import pytest
from paperdiff.code import extract_repo

HEADER = "from yacs.config import CfgNode as CN\n_C = CN()\n_C.TRAIN = CN()\n"
TARGET = "_C.TRAIN.CLIP_GRAD = 5.0\n"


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
        ("_C.TRAIN.CLIP_GRAD", 5.0, "yacs_default", 5, "config.py:5")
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
            "defaults.TRAIN.CLIP_GRAD = 5.0\n"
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
