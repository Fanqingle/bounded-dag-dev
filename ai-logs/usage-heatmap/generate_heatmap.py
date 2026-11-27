"""Render a weekly calendar heatmap of WorkBuddy session counts."""

from __future__ import annotations

import calendar
import sqlite3
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

DB_PATH = Path.home() / ".workbuddy" / "workbuddy.db"
OUTPUT = Path(__file__).resolve().parent / "usage-heatmap.png"
CELL = 24
GAP = 3
LEFT = 76
TOP = 92
BOTTOM = 74
BACKGROUND = (248, 250, 252)
GRID = (203, 213, 225)
TEXT = (31, 41, 55)
MUTED = (100, 116, 139)
LEVELS = [(236, 241, 247), (187, 226, 214), (104, 197, 166), (42, 153, 128), (15, 94, 82)]


def load_counts() -> Counter[date]:
    """Read sessions.created_at through a read-only SQLite connection."""
    connection = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        rows = connection.execute("SELECT created_at FROM sessions WHERE created_at IS NOT NULL").fetchall()
    finally:
        connection.close()
    counts: Counter[date] = Counter()
    for (created_at,) in rows:
        day = datetime.fromtimestamp(created_at / 1000.0).date()
        counts[day] += 1
    return counts


def font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for candidate in candidates:
        path = Path(candidate)
        if path.is_file():
            return ImageFont.truetype(str(path), size=size)
    return ImageFont.load_default()


def level(count: int) -> int:
    if count == 0:
        return 0
    if count == 1:
        return 1
    if count == 2:
        return 2
    if count <= 4:
        return 3
    return 4


def main() -> None:
    counts = load_counts()
    if not counts:
        raise SystemExit("no session dates found")
    first = min(counts)
    last = max(counts)
    start = first - timedelta(days=first.weekday())
    weeks = ((last - start).days // 7) + 1
    width = LEFT + weeks * (CELL + GAP) + 24
    height = TOP + 7 * (CELL + GAP) + BOTTOM
    image = Image.new("RGB", (width, height), BACKGROUND)
    draw = ImageDraw.Draw(image)

    title_font = font(18)
    label_font = font(11)
    number_font = font(10)
    small_font = font(10)
    draw.text((LEFT, 18), "WorkBuddy Sessions by Day", fill=TEXT, font=title_font)
    draw.text(
        (LEFT, 46),
        f"{first.isoformat()} to {last.isoformat()} · {sum(counts.values())} sessions · local dates",
        fill=MUTED,
        font=label_font,
    )

    for weekday_index, label in enumerate(calendar.day_abbr):
        y = TOP + weekday_index * (CELL + GAP) + 5
        draw.text((10, y), label, fill=MUTED, font=small_font)

    month_font = font(12)
    previous_month = None
    for week_index in range(weeks):
        monday = start + timedelta(days=week_index * 7)
        current_month = (monday.year, monday.month)
        if current_month != previous_month:
            x = LEFT + week_index * (CELL + GAP)
            draw.text((x, 70), calendar.month_abbr[monday.month], fill=TEXT, font=month_font)
            previous_month = current_month

    for day_index in range((last - start).days + 1):
        day = start + timedelta(days=day_index)
        x = LEFT + (day_index // 7) * (CELL + GAP)
        y = TOP + (day_index % 7) * (CELL + GAP)
        if day < first or day > last:
            draw.rectangle([x, y, x + CELL, y + CELL], fill=(255, 255, 255), outline=GRID)
            continue
        value = counts.get(day, 0)
        draw.rectangle(
            [x, y, x + CELL, y + CELL],
            fill=LEVELS[level(value)],
            outline=GRID,
        )
        number = str(day.day)
        bbox = draw.textbbox((0, 0), number, font=number_font)
        draw.text(
            (x + (CELL - (bbox[2] - bbox[0])) / 2, y + 4),
            number,
            fill=TEXT,
            font=number_font,
        )

    legend_y = TOP + 7 * (CELL + GAP) + 18
    draw.text((LEFT, legend_y), "Sessions/day:", fill=MUTED, font=small_font)
    labels = ["0", "1", "2", "3-4", "5+"]
    for index, (color, label) in enumerate(zip(LEVELS, labels)):
        x = LEFT + 96 + index * 70
        draw.rectangle([x, legend_y, x + 18, legend_y + 18], fill=color, outline=GRID)
        draw.text((x + 24, legend_y + 2), label, fill=TEXT, font=small_font)
    draw.text(
        (LEFT, legend_y + 32),
        "Source: ~/.workbuddy/workbuddy.db · sessions.created_at · read-only query",
        fill=MUTED,
        font=small_font,
    )

    image.save(OUTPUT)
    print(f"{OUTPUT} {image.width}x{image.height} {OUTPUT.stat().st_size} bytes")


if __name__ == "__main__":
    main()
