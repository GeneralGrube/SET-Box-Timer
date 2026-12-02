from __future__ import annotations

import json
import string
from pathlib import Path
from typing import Any


TRANSLATIONS_DIR = Path(__file__).resolve().parent.parent / "translations"
SUPPORTED_LANGUAGES = ("en", "de")


def load_translations(directory: Path = TRANSLATIONS_DIR) -> dict[str, dict[str, Any]]:
    translations: dict[str, dict[str, Any]] = {}
    for language in SUPPORTED_LANGUAGES:
        path = directory / f"{language}.json"
        with path.open(encoding="utf-8") as source:
            data = json.load(source)
        if not isinstance(data, dict):
            raise ValueError(f"Translation file must contain an object: {path}")
        translations[language] = data
    return translations


def translation_issues(translations: dict[str, dict[str, Any]]) -> list[str]:
    def flatten(source: dict[str, Any], prefix: str = "") -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in source.items():
            full_key = f"{prefix}.{key}" if prefix else key
            if isinstance(value, dict):
                result.update(flatten(value, full_key))
            else:
                result[full_key] = value
        return result

    english = flatten(translations.get("en", {}))
    german = flatten(translations.get("de", {}))
    issues: list[str] = []
    for language, source, other in (
        ("en", english, german),
        ("de", german, english),
    ):
        for key in sorted(set(source) | set(other)):
            if key not in source:
                issues.append(f"{language}: missing key {key!r}")
                continue
            if key not in other:
                continue
            text = source[key]
            other_text = other[key]
            if isinstance(text, str) and isinstance(other_text, str):
                try:
                    placeholders = {
                        field for _, field, _, _ in string.Formatter().parse(text) if field
                    }
                    other_placeholders = {
                        field
                        for _, field, _, _ in string.Formatter().parse(other_text)
                        if field
                    }
                except ValueError as error:
                    issues.append(f"{language}: invalid format string for {key!r}: {error}")
                    continue
                if placeholders != other_placeholders:
                    issues.append(f"{language}: placeholder mismatch for {key!r}")
    return issues


def translate(
    translations: dict[str, dict[str, Any]],
    language: str,
    key: str,
    **values: object,
) -> str:
    selected = translations.get(language, translations["en"]).get(key)
    if selected is None:
        selected = translations["en"].get(key, key)
    if not isinstance(selected, str):
        return str(selected)
    return selected.format(**values)
