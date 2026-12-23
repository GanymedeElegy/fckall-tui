# -*- coding: utf-8 -*-
"""Человекочитаемое представление сторон карточки Anki.

Поля из ``.apkg``/``.colpkg``/``.anki2`` приходят как текст, где рядом лежат
подписи полей: ``translation: …; context: …``. Здесь они разбираются в
структуру без показа служебных подписей: перевод, транскрипция, артикль,
контекст, заметка и т. д. Неизвестные поля остаются обычным текстом.
"""

import json
import re

_FIELD_RE = re.compile(
    r"(?m)(?:^|(?<=[\n;]))[ \t]*([^\W\d_][\w ./\-]{0,32})[ \t]*:[ \t]*",
    re.UNICODE,
)
_SKIP_LABELS = {"http", "https", "ftp", "mailto"}

_PRIORITY = {
    "translation": 0,
    "transcription": 1,
    "article": 2,
    "context": 3,
    "synonyms": 4,
    "note": 5,
    "other": 6,
    "source": 7,
}


def _canonical(label):
    key = (label or "").lower().replace("ё", "е")
    return re.sub(r"[^a-zа-я0-9]+", "", key)


def _kind(label):
    key = _canonical(label)
    if not key:
        return "other"
    table = (
        ("transcription", ("transcription", "транскрип", "ipa", "pronunc", "произнош", "fonet", "фонет")),
        ("translation", ("translat", "перевод", "meaning", "значен", "definit", "определен", "sense", "смысл", "gloss")),
        ("context", ("context", "контекст", "example", "пример", "sentence", "предложен", "usage", "употреб", "sample", "quote", "цитат")),
        ("article", ("article", "артикл", "gender", "род", "plural", "множ", "partofspeech", "частьреч", "pos", "tense", "form", "форм", "времен")),
        ("synonyms", ("synonym", "синоним", "antonym", "антоним", "related", "связан", "collocation", "сочетан")),
        ("note", ("note", "заметк", "comment", "коммент", "memo", "hint", "подсказ", "tip", "совет")),
        ("source", ("source", "источник", "url", "link", "ссылк", "reference")),
    )
    for kind, needles in table:
        if any(needle in key for needle in needles):
            return kind
    return "other"


def _clean(value):
    return re.sub(r"\s*\n\s*", "\n", (value or "").strip()).strip(" ;\n\t")


def _from_json(raw):
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if isinstance(data, dict):
        fields = []
        for label, value in data.items():
            if isinstance(value, (list, tuple)):
                value = "\n".join(str(item) for item in value if item not in (None, ""))
            elif isinstance(value, dict):
                value = "\n".join(str(item) for item in value.values() if item not in (None, ""))
            text = _clean(str(value))
            if text:
                fields.append(_field(str(label), text))
        return fields
    if isinstance(data, list):
        return [_field("", _clean(str(item))) for item in data if _clean(str(item))]
    return None


def _field(label, value):
    kind = _kind(label)
    return {
        "label": label,
        "kind": kind,
        "value": value,
        "priority": _PRIORITY.get(kind, _PRIORITY["other"]),
    }


def fields(text):
    """Разбирает ответ на поля и сортирует их по смысловой важности."""
    raw = (text or "").strip()
    if not raw:
        return []
    if raw[:1] in "{[":
        parsed = _from_json(raw)
        if parsed:
            return _sorted(parsed)

    matches = [m for m in _FIELD_RE.finditer(raw) if _canonical(m.group(1)) not in _SKIP_LABELS]
    if not matches:
        return [_field("", _clean(raw))]

    result = []
    cursor = 0
    for index, match in enumerate(matches):
        label = match.group(1).strip()
        label_start = match.start(1)
        prefix = _clean(raw[cursor:label_start])
        if prefix:
            result.append(_field("", prefix))
        value_end = matches[index + 1].start(1) if index + 1 < len(matches) else len(raw)
        value = _clean(raw[match.end():value_end])
        if value:
            result.append(_field(label, value))
        cursor = value_end
    tail = _clean(raw[cursor:])
    if tail:
        if result and result[-1]["label"]:
            result[-1]["value"] = _clean(result[-1]["value"] + "\n" + tail)
        else:
            result.append(_field("", tail))
    return _sorted(result) if result else [_field("", _clean(raw))]


def _sorted(items):
    return sorted(items, key=lambda item: item["priority"])


def back(text):
    """Поля ответа для шаблона (без служебных подписей)."""
    items = fields(text)
    return {
        "fields": items,
        "empty": not bool((text or "").strip()),
    }


def front(text):
    """Вопрос: главная строка и дополнительные компактные поля."""
    items = fields(text)
    if not items:
        return {"main": "", "extra": []}
    main = items[0]["value"]
    extra = items[1:]
    return {"main": main, "extra": extra}
