"""UI locale catalogs and request negotiation.

``settings.language`` is the TTS synthesis language and is not a UI locale.
The UI locale is ``settings.ui_locale`` (default ``en``).
"""
from __future__ import annotations

import contextvars
from typing import Any, Dict, Iterable, Mapping, Optional

from . import catalogs as _catalogs

LOCALES = ("en", "ru")
DEFAULT_LOCALE = "en"
HEADER = "X-UI-Locale"

_current: contextvars.ContextVar[str] = contextvars.ContextVar("ui_locale", default=DEFAULT_LOCALE)


class I18nError(KeyError):
    pass


def parse_locale(value: Any) -> str:
    """Unknown or empty values fall back to English."""
    if value is None:
        return DEFAULT_LOCALE
    raw = str(value).strip().lower().replace("_", "-")
    if not raw:
        return DEFAULT_LOCALE
    if raw == "ru" or raw.startswith("ru-"):
        return "ru"
    if raw == "en" or raw.startswith("en-"):
        return "en"
    return DEFAULT_LOCALE


def negotiate(
    header: Optional[str] = None,
    query: Optional[str] = None,
    accept_language: Optional[str] = None,
    settings_locale: Optional[str] = None,
) -> str:
    """Order: X-UI-Locale, ?locale=, Accept-Language, settings.ui_locale, en."""
    for raw in (header, query, _from_accept(accept_language), settings_locale):
        if raw is None or str(raw).strip() == "":
            continue
        return parse_locale(raw)
    return DEFAULT_LOCALE


def _from_accept(header: Optional[str]) -> Optional[str]:
    if not header:
        return None
    # "ru-RU,ru;q=0.9,en;q=0.8" — first tag wins if it maps to a known locale.
    for part in header.split(","):
        tag = part.split(";", 1)[0].strip()
        if not tag:
            continue
        loc = parse_locale(tag)
        low = tag.lower().replace("_", "-")
        if low == "ru" or low.startswith("ru-") or low == "en" or low.startswith("en-"):
            return loc
    return None


def current_locale() -> str:
    return _current.get()


def set_current_locale(locale: str) -> contextvars.Token:
    return _current.set(parse_locale(locale))


def reset_current_locale(token: contextvars.Token) -> None:
    _current.reset(token)


def catalog(locale: Optional[str] = None) -> Mapping[str, str]:
    loc = parse_locale(locale or current_locale())
    return _catalogs.CATALOGS.get(loc) or _catalogs.CATALOGS[DEFAULT_LOCALE]


def t(code: str, locale: Optional[str] = None, **kwargs: Any) -> str:
    loc = parse_locale(locale or current_locale())
    table = _catalogs.CATALOGS.get(loc) or _catalogs.CATALOGS[DEFAULT_LOCALE]
    text = table.get(code)
    if text is None:
        text = _catalogs.CATALOGS[DEFAULT_LOCALE].get(code, code)
    if kwargs:
        try:
            text = text.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            pass
    return text


def error_body(code: str, locale: Optional[str] = None, **kwargs: Any) -> Dict[str, str]:
    return {"code": code, "message": t(code, locale, **kwargs)}


def catalog_keys() -> Dict[str, Iterable[str]]:
    return {loc: frozenset(d) for loc, d in _catalogs.CATALOGS.items()}
