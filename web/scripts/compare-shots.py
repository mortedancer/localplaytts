#!/usr/bin/env python3
"""Build side-by-side mockup / screenshot comparison images."""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
MOCK = ROOT / "screenmok"
SHOTS = ROOT / "shots"

MAP = {
    "dashboard": "image (29).jpg",
    "editor": "image (30).jpg",
    "timeline": "image (31).jpg",
    "confirm": "image (32).jpg",
    "voices": "image (33).jpg",
    "settings": "image (34).jpg",
    "queue": "image (35).jpg",
    "import": "image (36).jpg",
    "diff": "image (37).jpg",
    "character": "image (38).jpg",
    "flow": "image (39).jpg",
    "dashboard-empty": "image (40).jpg",
    "editor-preview": "image (41).jpg",
}

LABEL_H = 36
GAP = 16
TARGET_H = 900


def font(size: int) -> ImageFont.ImageFont:
    candidates = [
        "/usr/share/fonts/truetype/sand-box/google/Inter/Inter-VariableFont_opsz,wght.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for p in candidates:
        if Path(p).is_file():
            return ImageFont.truetype(p, size=size)
    return ImageFont.load_default()


def fit_height(im: Image.Image, height: int) -> Image.Image:
    w, h = im.size
    if h == 0:
        return im
    nw = int(round(w * (height / h)))
    return im.resize((nw, height), Image.Resampling.LANCZOS)


def compose(name: str, mock_name: str) -> Path | None:
    shot_path = SHOTS / f"{name}.png"
    mock_path = MOCK / mock_name
    if not shot_path.is_file():
        print(f"skip {name}: no screenshot")
        return None
    if not mock_path.is_file():
        print(f"skip {name}: no mockup {mock_name}")
        return None
    mock = Image.open(mock_path).convert("RGB")
    shot = Image.open(shot_path).convert("RGB")
    mock = fit_height(mock, TARGET_H)
    shot = fit_height(shot, TARGET_H)
    width = mock.width + shot.width + GAP * 3
    height = TARGET_H + LABEL_H + GAP
    canvas = Image.new("RGB", (width, height), (13, 18, 24))
    draw = ImageDraw.Draw(canvas)
    f = font(18)
    draw.text((GAP, 8), "Макет", fill=(200, 200, 210), font=f)
    draw.text((GAP * 2 + mock.width, 8), "Сборка", fill=(200, 200, 210), font=f)
    canvas.paste(mock, (GAP, LABEL_H))
    canvas.paste(shot, (GAP * 2 + mock.width, LABEL_H))
    out = SHOTS / f"compare_{name}.png"
    canvas.save(out, "PNG", optimize=True)
    print(f"wrote {out}")
    return out


def main() -> None:
    SHOTS.mkdir(parents=True, exist_ok=True)
    for name, mock in MAP.items():
        compose(name, mock)


if __name__ == "__main__":
    main()
