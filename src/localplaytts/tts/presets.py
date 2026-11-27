"""Qwen CustomVoice preset speakers used by the voices library.

The official 1.7B CustomVoice catalogue lists these names; gender/style tags
are a UI convenience for filters, not model metadata.
"""

from __future__ import annotations

from typing import Any, Dict, List

CUSTOMVOICE_PRESETS: List[Dict[str, Any]] = [
    {"id": "Ryan", "name": "Ryan", "gender": "male", "style_tags": ["спокойный", "нейтральный"]},
    {"id": "Aiden", "name": "Aiden", "gender": "male", "style_tags": ["тёплый"]},
    {"id": "Vivian", "name": "Vivian", "gender": "female", "style_tags": ["спокойный"]},
    {"id": "Serena", "name": "Serena", "gender": "female", "style_tags": ["тёплый"]},
    {"id": "Dylan", "name": "Dylan", "gender": "male", "style_tags": ["драматичный"]},
    {"id": "Eric", "name": "Eric", "gender": "male", "style_tags": ["спокойный"]},
    {"id": "Uncle_Fu", "name": "Uncle Fu", "gender": "male", "style_tags": ["тёплый"]},
    {"id": "Ono_Anna", "name": "Ono Anna", "gender": "female", "style_tags": ["спокойный"]},
    {"id": "Sohee", "name": "Sohee", "gender": "female", "style_tags": ["спокойный"]},
]

CHERRY_ORCHARD_SCRIPT = (
    "Сцена 1\n"
    "Раневская: Пришёл... Наконец-то ты пришёл.\n"
    "Гаев: Да, сестра. Видишь, жизнь-то как поворачивается.\n"
    "Раневская: Я так устала, Леонид... Так устала.\n"
    "Лопахин: Имение продаётся. Нужно решить.\n"
    "Варя: Как же так... Куда же мы?\n"
)

CHERRY_ORCHARD_NAME = "Вишнёвый сад"
