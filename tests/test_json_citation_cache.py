"""Repeated JSON settings keep their existing citations without repeated scans."""
import json
from paperdiff.code import _json_settings, extract_repo

class CountedLines(list):
    visits = 0

    def __iter__(self):
        for line in super().__iter__():
            self.visits += 1
            yield line

class CountedSource(str):
    def splitlines(self):
        self.lines = CountedLines(super().splitlines())
        return self.lines

def test_repeated_json_leaf_citations(tmp_path):
    config = {"padding": [f"irrelevant {i}" for i in range(1000)]}
    config.update({f"trial{i}": {"seed": i} for i in range(512)})
    text = CountedSource(json.dumps(config, indent=2))
    path = tmp_path / "config.json"
    path.write_text(text)
    settings = _json_settings(path.name, text)
    raw_lines = str(text).splitlines()
    line = next(i for i, raw in enumerate(raw_lines, 1) if '"seed"' in raw)
    expected = [(f"trial{i}.seed", float(i), line, raw_lines[line - 1].strip()) for i in range(512)]
    assert [(s.name, s.value, s.line, s.text) for s in settings] == expected
    assert extract_repo(tmp_path) == settings
    print(f"citation line visits={text.lines.visits}")
    assert text.lines.visits <= len(raw_lines)

def test_distinct_leaf_and_missing_literal_fallback(tmp_path):
    # The existing evidence location policy uses first literal substring,
    # including occurrences as values and dotted keys without a quoted leaf.
    data = {"hint": "seed", "trial": {"seed": 7, "lr": 0.001},
            "nested.seed": 9, "nested.batch_size": 32}
    path = tmp_path / "config.json"
    text = json.dumps(data, indent=2)
    path.write_text(text)
    raw_lines = text.splitlines()
    for setting in extract_repo(tmp_path):
        leaf = setting.name.rsplit(".", 1)[-1]
        line = next((i for i, raw in enumerate(raw_lines, 1) if f'"{leaf}"' in raw), 1)
        assert setting.line == line
        assert setting.text == raw_lines[line - 1].strip()[:200]
