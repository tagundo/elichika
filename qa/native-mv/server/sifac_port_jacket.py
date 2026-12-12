"""Pick an exact GL title or produce a distinct text-only jacket for a SIFAC port."""

from contextlib import closing
from html import unescape
from io import BytesIO
from pathlib import Path
import sqlite3
import unicodedata


def normalized(title):
    # GL English stores HTML entities and an outlined heart for Blueberry Train.
    return " ".join(unicodedata.normalize("NFKC", unescape(title)).replace("♡", "♥").casefold().split())


def verify_match(gl, live, title):
    """Refuse a stale or unrelated stock ID even if its texture resolves."""
    def one(filename, query, key):
        uri = (Path(gl) / filename).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True)) as db:
            row = db.execute(query, (key,)).fetchone()
            if not row or not row[0]:
                raise ValueError(f"Missing GL jacket metadata for {key!r}.")
            return row[0]

    name = one("masterdata.db", "SELECT name FROM m_live WHERE live_id=?", live)
    label = one("dictionary_en_k.db", "SELECT message FROM m_dictionary WHERE id=?", name.removeprefix("k."))
    if normalized(label) != normalized(title):
        raise ValueError(f"Refusing a jacket for {label!r} on {title!r} (GL live {live}).")


def title_card(song, title):
    """Render the P0 romaji title with Pillow's bundled font, independent of host fonts."""
    from PIL import Image, ImageDraw, ImageFont

    words = unicodedata.normalize("NFKC", title).replace("μ", "mu").replace("←", " <- ").replace("→", " -> ").split()
    if not words or not all(w.isascii() and w.isprintable() for w in words):
        raise ValueError(f"Choose a printable romanized jacket title for {song}.")
    palette = ("#66e4cf", "#ffad85", "#ff97bb", "#ffcf68", "#b7b4ff", "#7cd9ff", "#cff083")
    accent = palette[(int(song) // 10) % len(palette)]
    image = Image.new("RGB", (400, 400), "#142037")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 399, 11), fill=accent)
    draw.text((28, 36), "SIFAC", font=ImageFont.load_default(26), anchor="lt", fill=accent, stroke_width=1)
    draw.text((372, 36), song, font=ImageFont.load_default(26), anchor="rt", fill=accent)
    draw.line((28, 85, 372, 85), fill="#48566e", width=2)
    for size in range(52, 15, -2):
        font = ImageFont.load_default(size)
        lines = []
        for word in words:
            if lines and font.getlength(lines[-1] + " " + word) <= 336:
                lines[-1] += " " + word
            else:
                lines.append(word)
        if len(lines) * (size + 10) <= 212 and all(font.getlength(line) <= 336 for line in lines):
            break
    else:
        raise ValueError(f"Jacket title for {song} does not fit.")
    y = 210 - (len(lines) - 1) * (size + 10) / 2
    for line in lines:
        draw.text((28, y), line, font=font, anchor="lm", fill="white", stroke_width=1)
        y += size + 10
    draw.text((28, 365), "MUSIC VIDEO", font=ImageFont.load_default(17), anchor="lb", fill="#becbe1")
    for i, height in enumerate((11, 23, 17, 33, 20, 26, 14)):
        x = 306 + 10 * i
        draw.rectangle((x, 365 - height, x + 5, 365), fill=accent)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()
