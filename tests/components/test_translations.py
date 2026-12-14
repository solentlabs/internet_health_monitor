"""Tests that every translation loads and renders its values.

Home Assistant fails quietly on each case here: it reads
``translations/<language>.json`` by its own language code and logs a
missing file only at DEBUG; it drops a translation whose placeholders
differ from English; and a placeholder the code does not pass shows raw.
Each falls back to English or shows ``{name}``, with no error.
"""

from __future__ import annotations

import ast
import json
import string
from pathlib import Path
from typing import Any

import pytest
from homeassistant.generated.languages import LANGUAGES

from custom_components.internet_health_monitor.config_flow import speed_test_placeholders
from custom_components.internet_health_monitor.const import DOMAIN

COMPONENT = Path(__file__).resolve().parents[2] / "custom_components" / DOMAIN
TRANSLATIONS = COMPONENT / "translations"
LANGUAGE_FILES = sorted(p.stem for p in TRANSLATIONS.glob("*.json"))
STRINGS: dict[str, Any] = json.loads((COMPONENT / "strings.json").read_text(encoding="utf-8"))

# Strings that are genuinely the same in another language: grades, names, addresses, loanwords.
_ALLOW_IDENTICAL = frozenset(
    {
        *("A+", "A", "B", "C", "D", "F"),
        "Cloudflare",
        "Cloudflare (1.1.1.1)",
        "Google (8.8.8.8)",
        "OpenDNS (208.67.222.222)",
        "Quad9 (9.9.9.9)",
        "Internet Health Monitor",
        "Internet",
        "Home Assistant OS",
        "Core",
        "Supervised",
        "Backend",
        "Bufferbloat",
        "DNS",
        "Download",
        "Gateway",
        "Hop {number}",
        "Jitter",
        "Upload",
        "Bridge",
        "Container",
        "Ethernet",
        "Interface",
        "Server",
        "Virtual",
        "Wi-Fi",
        "pings",
        "tests",
        "traceroutes",
    }
)

# Form steps whose placeholders are built at runtime, by the function that builds them.
_RUNTIME_STEPS = {"speed_test": speed_test_placeholders({}, None)}

# A strings tree and code that each break one rule, with the problem it reports.
_FIXTURE_STRINGS = {
    "config": {"step": {"user": {"description": "Pick {choice}"}}},
    "exceptions": {"failed": {"message": "Failed: {error}"}},
    "common": {"done_message": "Done in {seconds} s"},
}
_FIXTURE_CODE = "class ExampleConfigFlow:\n    def step(self):\n        {call}\n"
# fmt: off
VIOLATIONS = [
    pytest.param('raise HomeAssistantError(translation_domain=D, translation_key="failed", '
                 'translation_placeholders={"err": e})', "exceptions.failed uses ['error'], code passes ['err']",
                 id="exception-renamed"),
    pytest.param('raise HomeAssistantError(translation_domain=D, translation_key="failed")',
                 "exceptions.failed uses ['error'], code passes []", id="exception-not-passed"),
    pytest.param('raise HomeAssistantError(translation_domain=D, translation_key="gone")',
                 "exceptions.gone is not in strings.json", id="exception-unknown"),
    pytest.param('raise HomeAssistantError(translation_domain=D, translation_key="failed", '
                 'translation_placeholders=values)', "placeholders built at runtime", id="exception-dynamic"),
    pytest.param('text("done_message", secs=s)', "common.done_message uses ['seconds'], code passes ['secs']",
                 id="common-renamed"),
    pytest.param('self.async_show_form(step_id="user", description_placeholders={"pick": p})',
                 "config.step.user uses ['choice'], code passes ['pick']", id="step-renamed"),
    pytest.param("pass", "config.step.user.description: has placeholders but no call fills them",
                 id="unfilled"),
]
# fmt: on


# The record of the English the languages were translated from, and how to update it.
SOURCE = Path(__file__).with_name("translations_source.json")
REFRESH = "make translations-refresh"
# English now, the record, and the lines reported.
# fmt: off
OUTDATED_CASES = [
    pytest.param({"a": "One"},             {"a": "One"}, [],                                        id="same"),
    pytest.param({"a": "One", "b": "Two"}, {"a": "One"}, ["added    b: 'Two'"],                     id="added"),
    pytest.param({},                       {"a": "One"}, ["removed  a: 'One'"],                     id="removed"),
    pytest.param({"a": "Won"},             {"a": "One"}, ["changed  a\n  was: 'One'\n  now: 'Won'"], id="changed"),
]
# fmt: on


def _leaves(tree: object, prefix: str = "") -> dict[str, object]:
    """Every leaf key path in a strings tree, with its value."""
    if not isinstance(tree, dict):
        return {prefix: tree}
    return {
        path: value
        for key, child in tree.items()
        for path, value in _leaves(child, f"{prefix}.{key}" if prefix else key).items()
    }


def _placeholders(text: object) -> set[str]:
    """Placeholder names as Home Assistant parses them (string.Formatter)."""
    return {field for _, field, _, _ in string.Formatter().parse(str(text)) if field is not None}


def _literal(node: ast.expr | None) -> str | None:
    """A string constant's value, else None."""
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _target(cls: str, call: ast.Call, keywords: dict[str, ast.expr]) -> tuple[str, ast.expr | None, bool] | None:
    """The strings.json path a call renders, what it passes, and whether that is keyword names; None if untranslated."""
    name = getattr(call.func, "attr", None) or getattr(call.func, "id", None)
    if "translation_domain" in keywords:
        key = _literal(keywords.get("translation_key"))
        return (f"exceptions.{key}", keywords.get("translation_placeholders"), False) if key else None
    if name == "text" and call.args and (key := _literal(call.args[0])):
        return f"common.{key}", None, True
    if name == "async_show_form" and (step := _literal(keywords.get("step_id"))):
        section = "options" if "Options" in cls else "config"
        return f"{section}.step.{step}", keywords.get("description_placeholders"), False
    return None


def _given(path: str, passed: ast.expr | None, runtime: dict[str, dict[str, str]]) -> set[str] | None:
    """The placeholder names a call passes: none, a literal dict's keys, or a runtime step's; None if unknown."""
    step = path.split(".")[-1]
    if passed is None:
        return set()
    if isinstance(passed, ast.Dict) and all(_literal(k) for k in passed.keys):
        return {k for k in (_literal(k) for k in passed.keys) if k}
    return set(runtime[step]) if ".step." in path and step in runtime else None


def _problems(sources: dict[str, str], strings: dict[str, Any], runtime: dict[str, dict[str, str]]) -> list[str]:
    """Every call whose placeholders differ from its strings', and every placeholder string nothing fills."""
    problems: list[str] = []
    filled: set[str] = set()
    leaves = _leaves(strings)
    for file, source in sources.items():
        tree = ast.parse(source)
        owner = {node: c.name for c in ast.walk(tree) if isinstance(c, ast.ClassDef) for node in ast.walk(c)}
        for call in (node for node in ast.walk(tree) if isinstance(node, ast.Call)):
            keywords = {kw.arg: kw.value for kw in call.keywords if kw.arg}
            found = _target(owner.get(call, ""), call, keywords)
            if found is None:
                continue
            path, passed, by_keyword = found
            texts = {p: v for p, v in leaves.items() if p == path or p.startswith(path + ".")}
            where = f"{file}:{call.lineno}"
            if not texts:
                problems.append(f"{where}: {path} is not in strings.json")
                continue
            filled.update(texts)
            used = set().union(*(_placeholders(v) for v in texts.values()))
            given = set(keywords) if by_keyword else _given(path, passed, runtime)
            if given is None:
                problems.append(f"{where}: {path} placeholders built at runtime; add the step to _RUNTIME_STEPS")
            elif given != used:
                problems.append(f"{where}: {path} uses {sorted(used)}, code passes {sorted(given)}")
    for path, value in leaves.items():
        if path.startswith("services.") or path in filled or not _placeholders(value):
            continue
        problems.append(f"{path}: has placeholders but no call fills them")
    return problems


@pytest.mark.parametrize("language", LANGUAGE_FILES)
def test_translation_file_is_named_for_a_home_assistant_language(language: str) -> None:
    """The file name is a code Home Assistant requests (zh-Hans, not zh-CN), or it never loads."""
    assert language in LANGUAGES


@pytest.mark.parametrize("language", LANGUAGE_FILES)
def test_translation_has_every_string(language: str) -> None:
    """Each translation has exactly strings.json's keys: none missing, none left over."""
    source = set(_leaves(STRINGS))
    translated = set(_leaves(json.loads((TRANSLATIONS / f"{language}.json").read_text(encoding="utf-8"))))
    assert (sorted(source - translated), sorted(translated - source)) == ([], [])


@pytest.mark.parametrize("language", [code for code in LANGUAGE_FILES if code != "en"])
def test_translation_is_translated(language: str) -> None:
    """No translated value equals the English unless it is genuinely the same in every language."""
    source = _leaves(STRINGS)
    translated = _leaves(json.loads((TRANSLATIONS / f"{language}.json").read_text(encoding="utf-8")))
    untranslated = {
        path: value for path, value in translated.items() if value == source.get(path) and value not in _ALLOW_IDENTICAL
    }
    assert untranslated == {}


@pytest.mark.parametrize("language", LANGUAGE_FILES)
def test_translation_placeholders_match_english(language: str) -> None:
    """Each translated string has the English string's placeholders, or Home Assistant drops it for English."""
    source = _leaves(STRINGS)
    translated = _leaves(json.loads((TRANSLATIONS / f"{language}.json").read_text(encoding="utf-8")))
    mismatched = {
        path: (sorted(_placeholders(english)), sorted(_placeholders(translated[path])))
        for path, english in source.items()
        if path in translated and _placeholders(english) != _placeholders(translated[path])
    }
    assert mismatched == {}


def test_code_passes_the_placeholders_its_strings_use() -> None:
    """Every translated exception, form step and common string gets exactly the placeholders it uses."""
    sources = {path.name: path.read_text(encoding="utf-8") for path in sorted(COMPONENT.glob("*.py"))}
    assert _problems(sources, STRINGS, _RUNTIME_STEPS) == []


@pytest.mark.parametrize(("call", "expected"), VIOLATIONS)
def test_each_mismatch_is_reported(call: str, expected: str) -> None:
    """Each rule fires on the mismatch it guards against."""
    problems = _problems({"example.py": _FIXTURE_CODE.format(call=call)}, _FIXTURE_STRINGS, {})
    assert any(expected in problem for problem in problems), problems


def _outdated(english: dict[str, str], source: dict[str, str]) -> list[str]:
    """Each English string added, changed or removed since the languages were translated."""
    lines: list[str] = []
    for path in sorted(english.keys() | source.keys()):
        old, new = source.get(path), english.get(path)
        if old == new:
            continue
        if old is None:
            lines.append(f"added    {path}: {new!r}")
        elif new is None:
            lines.append(f"removed  {path}: {old!r}")
        else:
            lines.append(f"changed  {path}\n  was: {old!r}\n  now: {new!r}")
    return lines


def test_english_is_what_the_languages_were_translated_from() -> None:
    """An English edit fails until every language follows it, so no translation keeps the old meaning."""
    english = {path: str(value) for path, value in _leaves(STRINGS).items()}
    outdated = _outdated(english, json.loads(SOURCE.read_text(encoding="utf-8")))
    assert not outdated, (
        "English changed since the languages were translated. Edit each language's string only as far as\n"
        f"the English changed, keeping its wording, then run {REFRESH}:\n" + "\n".join(outdated)
    )


@pytest.mark.parametrize(("english", "source", "expected"), OUTDATED_CASES)
def test_each_english_change_is_reported(english: dict[str, str], source: dict[str, str], expected: list[str]) -> None:
    """Additions, edits and removals each show with their text."""
    assert _outdated(english, source) == expected
