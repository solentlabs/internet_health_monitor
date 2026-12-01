#!/usr/bin/env python3
"""Record the English every language now matches, for the outdated-translation test.

tests/components/translations_source.json holds each strings.json string as
it was when the languages were last translated. The test fails when the
English differs from it, listing each added, changed or removed string,
until the languages are updated and this records the new English. Run it
through ``make translations-refresh``, which first checks that every
language is complete, so the record never marks a missing translation
done (CONTRIBUTING.md § Translations).
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STRINGS = ROOT / "custom_components" / "internet_health_monitor" / "strings.json"
SOURCE = ROOT / "tests" / "components" / "translations_source.json"


def flatten(tree: object, prefix: str = "") -> dict[str, str]:
    """Every string in a strings tree, by dotted key path."""
    if not isinstance(tree, dict):
        return {prefix: str(tree)}
    flat: dict[str, str] = {}
    for key, child in tree.items():
        flat.update(flatten(child, f"{prefix}.{key}" if prefix else key))
    return flat


def main() -> None:
    """Write the current English as translated."""
    english = flatten(json.loads(STRINGS.read_text(encoding="utf-8")))
    SOURCE.write_text(json.dumps(english, indent=2, sort_keys=True, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Recorded {len(english)} English strings as translated in {SOURCE.relative_to(ROOT)}.")


if __name__ == "__main__":
    main()
