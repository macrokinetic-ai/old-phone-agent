"""Guard rails for the phone UI source: old-browser JavaScript and no HTML
injection sinks. A cheap lint, not a parser; see docs/device-test-matrix.md."""

import re
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "old_phone_agent" / "static"
JS_FILES = sorted((STATIC / "js").glob("*.js"))

FORBIDDEN = {
    "arrow function": re.compile(r"=>"),
    "let/const": re.compile(r"\b(let|const)\s"),
    "template literal": re.compile(r"`"),
    "class syntax": re.compile(r"^\s*class\s", re.M),
    "async/await": re.compile(r"\b(async|await)\b"),
    "fetch()": re.compile(r"\bfetch\s*\("),
    "ES module": re.compile(r"^\s*(import|export)\s", re.M),
    "spread/rest": re.compile(r"\.\.\.[A-Za-z_\[]"),
    "innerHTML/outerHTML": re.compile(r"\b(inner|outer)HTML\b"),
    "insertAdjacentHTML": re.compile(r"insertAdjacentHTML"),
    "document.write": re.compile(r"document\.write"),
    "eval/Function": re.compile(r"\beval\s*\(|new\s+Function\s*\("),
    "for...of": re.compile(r"\bfor\s*\([^)]*\bof\b"),
}


def _code_only(src: str) -> str:
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    src = re.sub(r"(^|\s)//.*", "", src)
    return re.sub(r"'(?:\\.|[^'\\])*'", "''", src)


@pytest.mark.parametrize("path", JS_FILES, ids=lambda p: p.name)
def test_js_is_conservative_es5(path):
    code = _code_only(path.read_text(encoding="utf-8"))
    hits = [name for name, rx in FORBIDDEN.items() if rx.search(code)]
    assert not hits, f"{path.name}: {hits}"


def test_no_inline_scripts_or_handlers_in_html():
    for page in STATIC.glob("*.html"):
        html = page.read_text(encoding="utf-8")
        assert not re.search(r"<script>(?!</script>)", html), page.name
        assert not re.search(r"\son[a-z]+\s*=", html), page.name
        assert 'type="module"' not in html


def test_css_avoids_unsupported_features():
    css = (STATIC / "css" / "app.css").read_text(encoding="utf-8")
    assert "var(--" not in css
    assert "display: grid" not in css
    assert re.search(r"\bgap\s*:", css) is None
