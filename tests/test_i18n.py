"""UI locale catalogs, negotiation, defaults, and /health title."""
from __future__ import annotations

import json

from localplaytts.config import DEFAULT_LANGUAGE, Settings
from localplaytts.i18n import DEFAULT_LOCALE, negotiate, parse_locale, t
from localplaytts.i18n.catalogs import CATALOGS


def test_catalogs_complete_and_nonempty():
    keys = {loc: set(table) for loc, table in CATALOGS.items()}
    assert keys["en"] == keys["ru"]
    assert keys["en"], "catalog must not be empty"
    for loc, table in CATALOGS.items():
        empty = [k for k, v in table.items() if not str(v).strip()]
        assert not empty, f"{loc} has empty strings: {empty}"


def test_default_locale_is_english():
    assert DEFAULT_LOCALE == "en"
    assert parse_locale(None) == "en"
    assert parse_locale("") == "en"
    assert parse_locale("fr") == "en"
    assert parse_locale("EN-US") == "en"
    assert parse_locale("ru") == "ru"
    assert parse_locale("ru-RU") == "ru"
    assert t("app.title") == "LocalPlayTTS"
    assert t("app.title", locale="ru") == "ПьесаОзвучка"


def test_negotiate_order():
    assert negotiate(header="ru", query="en", accept_language="en", settings_locale="en") == "ru"
    assert negotiate(query="ru", accept_language="en", settings_locale="en") == "ru"
    assert negotiate(accept_language="ru-RU,ru;q=0.9,en;q=0.8", settings_locale="en") == "ru"
    assert negotiate(settings_locale="ru") == "ru"
    assert negotiate() == "en"
    assert negotiate(header="de") == "en"


def test_settings_default_ui_locale_en_tts_language_unchanged(tmp_path):
    s = Settings(tmp_path)
    assert s.get("ui_locale") == "en"
    assert s.get("language") == DEFAULT_LANGUAGE == "Russian"
    path = s.layout.settings_path
    # Default is not persisted until the user sets it.
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        assert "ui_locale" not in data
    s.update({"ui_locale": "ru"})
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["ui_locale"] == "ru"
    assert s.get("language") == "Russian"


def test_settings_rejects_unknown_ui_locale(tmp_path):
    s = Settings(tmp_path)
    try:
        s.update({"ui_locale": "de"})
    except ValueError as exc:
        assert "ui_locale" in str(exc)
    else:
        raise AssertionError("expected ValueError")
    assert s.get("ui_locale") == "en"


def test_health_title_default_en(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["title"] == "LocalPlayTTS"
    assert body["locale"] == "en"
    assert r.headers.get("X-UI-Locale") == "en"


def test_health_title_ru_header(client):
    r = client.get("/api/v1/health", headers={"X-UI-Locale": "ru"})
    assert r.json()["title"] == "ПьесаОзвучка"
    assert r.json()["locale"] == "ru"
    assert r.headers.get("X-UI-Locale") == "ru"


def test_health_title_ru_query(client):
    r = client.get("/api/v1/health?locale=ru")
    assert r.json()["title"] == "ПьесаОзвучка"


def test_health_title_uses_saved_settings_locale(client):
    bad = client.patch("/api/v1/settings", json={"ui_locale": "de"})
    assert bad.status_code == 400
    ok = client.patch("/api/v1/settings", json={"ui_locale": "ru"})
    assert ok.status_code == 200
    assert ok.json()["ui_locale"] == "ru"
    # TTS language is not inferred or changed.
    assert ok.json()["language"] == "Russian"
    r = client.get("/api/v1/health")
    assert r.json()["title"] == "ПьесаОзвучка"
    # Header still wins over settings.
    r2 = client.get("/api/v1/health", headers={"X-UI-Locale": "en"})
    assert r2.json()["title"] == "LocalPlayTTS"


def test_catalogs_have_identical_keys():
    from localplaytts.i18n.catalogs import EN, RU
    assert set(EN) == set(RU)
    assert "error.empty_file" in EN and "error.ticket_not_found" in EN


def test_http_error_default_en(client):
    r = client.get("/api/v1/runpod/tickets/does-not-exist")
    # endpoint may 404 for missing ticket
    if r.status_code == 404:
        from tests.conftest import api_code, api_detail
        assert api_code(r) == "error.ticket_not_found"
        assert api_detail(r) == "Ticket not found"
        r2 = client.get("/api/v1/runpod/tickets/does-not-exist", headers={"X-UI-Locale": "ru"})
        assert api_detail(r2) == "тикет не найден"
