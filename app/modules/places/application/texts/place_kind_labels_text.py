"""Kind and subtype labels of a place in ru, kk and en (draft wording, open question Q-P1).

The label reads "<kind> · <subtype>". It never uses "verified", "safe" or "checked" (BRQ-04 R14).
"""

_FALLBACK_LANGUAGE = "ru"

_KINDS = {
    "nature": {"ru": "Природа", "kk": "Табиғат", "en": "Nature"},
    "venue": {"ru": "Заведение", "kk": "Мекеме", "en": "Venue"},
}
_SUBTYPES = {
    "mountain": {"ru": "горы", "kk": "тау", "en": "mountain"},
    "trail": {"ru": "маршрут", "kk": "маршрут", "en": "trail"},
    "park": {"ru": "парк", "kk": "саябақ", "en": "park"},
    "lake": {"ru": "озеро", "kk": "көл", "en": "lake"},
    "cafe": {"ru": "кафе", "kk": "кафе", "en": "cafe"},
    "anticafe": {"ru": "антикафе", "kk": "антикафе", "en": "anti-cafe"},
    "sports_hall": {"ru": "спортзал", "kk": "спорт залы", "en": "sports hall"},
    "studio": {"ru": "студия", "kk": "студия", "en": "studio"},
    "other": {"ru": "другое", "kk": "басқа", "en": "other"},
}


def _pick(labels: dict[str, str], language: str) -> str:
    return labels.get(language) or labels[_FALLBACK_LANGUAGE]


def place_kind_labels_text(kind: str, subtype: str, language: str) -> str:
    return f"{_pick(_KINDS[kind], language)} · {_pick(_SUBTYPES[subtype], language)}"
