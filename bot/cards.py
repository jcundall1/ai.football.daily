"""Draw the carousel. Every slide shares the green pitch, white boxes, one typeface and club colours."""
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import clubs, config, tv
from .data import Board

SIZE = W, H = (1080, 1350)  # 4:5, the tallest feed shape
MARGIN = 60
WIDTH = W - 2 * MARGIN
FLOOR = H - 80  # content stops here; the account name and date sit below
TABLE_TOP, TABLE_STEP = 200, 52
FOLLOW = "assets/follow.jpg"  # the last slide is the same file in every post
ASSETS = Path(__file__).resolve().parent.parent / "assets"


def font(weight, size):
    return ImageFont.truetype(str(ASSETS / f"Roboto-{weight}.ttf"), size)


def wrap(draw, text, face, width=WIDTH):
    lines = [""]
    for word in text.split():
        trial = f"{lines[-1]} {word}".strip()
        if lines[-1] and draw.textlength(trial, font=face) > width:
            lines.append(word)
        else:
            lines[-1] = trial
    return lines


def fit(draw, text, weight, largest, smallest, max_lines, width=WIDTH):
    """Largest size at which the text fits in max_lines."""
    for size in range(largest, smallest - 1, -2):
        face = font(weight, size)
        lines = wrap(draw, text, face, width)
        if len(lines) <= max_lines and all(draw.textlength(line, font=face) <= width for line in lines):
            return face, lines
    raise ValueError(f"text does not fit on the slide: {text}")


def paragraph(draw, y, face, lines, colour, spacing, x=MARGIN):
    for line in lines:
        draw.text((x, y), line, font=face, fill=colour)
        y += round(face.size * spacing)
    return y


def text_fit(draw, spot, text, weight, size, width, colour, anchor):
    """One line of text, shrunk if needed to stay inside `width`."""
    while draw.textlength(text, font=font(weight, size)) > width:
        size -= 1
    draw.text(spot, text, font=font(weight, size), fill=colour, anchor=anchor)


@lru_cache(maxsize=None)
def picture(name):
    """A ready-made image from assets/. Run `python -m bot artwork` to remake them."""
    with Image.open(ASSETS / name) as file:
        file.load()
        return file.copy()


def footer(draw, note):
    text_fit(draw, (W - MARGIN, FLOOR + 40), note, "Medium", 32, 520, config.WHITE, "rm")


def base(note, background="pitch"):
    image = picture(f"{background}.png").copy()
    draw = ImageDraw.Draw(image)
    footer(draw, note)
    return image, draw


def title(draw, text):
    text_fit(draw, (MARGIN, 105), text, "Black", 104, WIDTH, config.WHITE, "lm")


def box(draw, spot):
    draw.rounded_rectangle(spot, 22, fill=config.WHITE)


def paste_shirt(image, kit, x, y, size):
    ready = picture(f"kits/{clubs.file_name(kit)}.png").resize((size, size), Image.LANCZOS)
    image.paste(ready, (round(x), round(y)), ready)


def ranked_matches(boards):
    """Most interesting first; the first goes on the cover.

    For results, big wins, lots of goals and upsets score highest. For fixtures, it's the highest-placed pair of teams,
    then matches on UK TV, then the latest kick-off. Level results stay in kick-off order.
    """
    board = boards[0]
    positions = {row[1]: int(row[0]) for b in boards if b.category == "Table" for row in b.rows}
    channels = dict(zip(board.rows, board.channels))

    def interest(row):
        home, score, away = row
        if board.category == "Fixtures":
            # An empty channel means live, but the broadcaster isn't certain; only tv.NONE means not shown
            return (-(board.positions.get(home, 10) + board.positions.get(away, 10)),
                    channels.get(row) != tv.NONE, "" if score == "TBC" else score)
        a, b = map(int, score.split("-"))
        winner, loser = (home, away) if a > b else (away, home)
        upset = a != b and positions.get(winner, 0) - positions.get(loser, 0) >= 8
        return abs(a - b) + (a + b) / 2 + 2 * upset
    return sorted(board.rows, key=interest, reverse=True)


def match_cover(boards, date_label):
    home, middle, away = ranked_matches(boards)[0]
    sides = clubs.find(home), clubs.find(away)
    image, draw = base(boards[0].played() or date_label)  # results can be from the day before
    half = FLOOR // 2
    is_result = boards[0].category == "Results"
    scores = middle.split("-") if is_result else ("", "")
    for n, (club, kit, score) in enumerate(zip(sides, clubs.kits(*sides), scores)):
        y = n * half
        draw.rectangle((0, y, W, y + half), fill=kit.main)
        spot = (MARGIN, y + half - 80 if n == 0 else y + 80)
        text_fit(draw, spot, club.name, "Black", 110, 570, kit.ink, "lm")
        if not is_result:
            paste_shirt(image, kit, W - 40 - 420, y + (half - 420) / 2, 420)
            continue
        # Centre the digit on its real shape, not its line height
        face = font("Black", 690)
        left, top, right, bottom = face.getbbox(score)
        draw.text((W - 50 - right, y + (half - bottom - top) / 2), score, font=face, fill=kit.ink)
    channel = dict(zip(boards[0].rows, boards[0].channels)).get((home, middle, away))
    label = "Full time" if is_result else f"{boards[0].headline.split(chr(39))[0]}, {middle}"
    face = font("Black", 44)
    wide = draw.textlength(label, font=face) + 56
    y = 50
    small = font("Medium", 38)
    if channel:
        wide = max(wide, draw.textlength(channel, font=small) + 56)
    box(draw, (MARGIN, y, MARGIN + wide, y + (132 if channel else 80)))
    draw.text((MARGIN + 28, y + 41), label, font=face, fill=config.INK, anchor="lm")
    if channel:
        draw.text((MARGIN + 28, y + 95), channel, font=small, fill=config.INK, anchor="lm")
    return image


def matches_slide(board):
    image, draw = base(board.note)
    title(draw, board.headline)
    rows = len(board.rows)
    roomy = rows <= 5
    room_top, room_bottom = 200, FLOOR - 20
    step = min(208, (room_bottom - room_top) / rows)
    top = room_top + (room_bottom - room_top - step * rows) / 2  # centred when there are only a few
    size = round(min(165, step * 0.9))
    wide = 290 if roomy else 190
    for n, (home, middle, away) in enumerate(board.rows):
        y = top + n * step
        centre = y + size / 2
        sides = clubs.find(home), clubs.find(away)
        shirts = clubs.kits(*sides)
        paste_shirt(image, shirts[0], MARGIN - 5, y, size)
        paste_shirt(image, shirts[1], W - MARGIN + 5 - size, y, size)
        channel = board.channels[n] if board.channels else ""
        tall = (116 if channel else 100) if roomy else round(step * (0.84 if channel else 0.66))
        box_top = (y if channel else y + 10) if roomy else centre - tall / 2
        box(draw, ((W - wide) / 2, box_top, (W + wide) / 2, box_top + tall))
        figure = min(76 if roomy else 52, round(tall * 0.53)) if channel else 76 if roomy else 52
        text_fit(draw, (W / 2, box_top + tall * (0.36 if channel else 0.5)), middle.replace("-", " - "), "Black", figure,
                 wide - 30, config.INK, "mm")
        if channel:
            text_fit(draw, (W / 2, box_top + tall * 0.78), channel, "Medium", 34 if roomy else 27, wide - 20,
                     config.INK, "mm")
        # With few matches the names sit under the score; with many, they sit beside the shirts
        name_y, room = (y + 142, 330) if roomy else (centre, (W - wide) / 2 - MARGIN - size - 22)
        letters = 42 if roomy else 36
        text_fit(draw, (MARGIN + size + 8, name_y), sides[0].name, "Black", letters, room, config.WHITE, "lm")
        text_fit(draw, (W - MARGIN - size - 8, name_y), sides[1].name, "Black", letters, room, config.WHITE, "rm")
    return image


def table_slide(board):
    image, draw = base(board.note, "table")
    top, step = TABLE_TOP, TABLE_STEP
    text_fit(draw, (MARGIN, 105), board.headline, "Black", 90, 520, config.WHITE, "lm")
    columns = (720, 860, W - MARGIN)
    for x, label in zip(columns, ("Played", "GD", "Pts")):
        draw.text((x, 172), label, font=font("Medium", 30), fill=config.WHITE, anchor="rm")
    for n, (position, team, *figures) in enumerate(board.rows):
        y = top + step * (n + 0.5)
        club = clubs.find(team)
        draw.text((MARGIN + 46, y), position, font=font("Medium", 36), fill=config.WHITE, anchor="rm")
        paste_shirt(image, club.home, MARGIN + 62, y - 23, 46)
        text_fit(draw, (MARGIN + 122, y), club.name, "Black", 40, 420, config.WHITE, "lm")
        for x, figure, weight in zip(columns, figures, ("Medium", "Medium", "Black")):
            draw.text((x, y), figure, font=font(weight, 40), fill=config.WHITE, anchor="rm")
    return image


def news_cover(stories, date_label):
    image, draw = base(date_label)
    rest = stories[1:]
    top = FLOOR - 50 - 74 * len(rest)
    # Shrink a long headline until it clears the list of other stories
    for largest in range(150, 58, -4):
        face, lines = fit(draw, stories[0].headline, "Black", largest, 60, 8)
        if 60 + len(lines) * round(face.size * 1.04) <= top - 40:
            break
    else:
        raise ValueError("news cover is too full")
    paragraph(draw, 60, face, lines, config.WHITE, 1.04)
    if rest:
        box(draw, (MARGIN - 30, top - 20, W - MARGIN + 30, FLOOR - 10))
        for n, story in enumerate(rest):
            text_fit(draw, (MARGIN, top + 74 * n + 40), story.headline, "Medium", 40, WIDTH, config.INK, "lm")
    return image


def detail_slide(story):
    """The headline with its supporting facts underneath, straight onto the pitch."""
    image, draw = base(story.category)
    for size in range(110, 58, -4):
        face, lines = fit(draw, story.headline, "Black", size, 40, 6)
        small = font("Medium", round(size * 0.52))
        facts = [wrap(draw, text, small) for text in story.details]
        gap, step = round(small.size * 0.75), round(small.size * 1.25)
        top = 60 + len(lines) * round(face.size * 1.04) + 45
        if top + 45 + sum(len(f) * step + gap for f in facts) - gap <= FLOOR - 20:
            break
    else:
        raise ValueError(f"too much detail for the slide: {story.headline}")
    paragraph(draw, 60, face, lines, config.WHITE, 1.04)
    draw.rectangle((MARGIN, top, MARGIN + 120, top + 8), fill=config.WHITE)
    y = top + 45
    for fact in facts:
        y = paragraph(draw, y, small, fact, config.WHITE, 1.25) + gap
    return image


def story_slide(story):
    if story.details:
        return detail_slide(story)
    image, draw = base(story.category)
    face, lines = fit(draw, story.headline, "Black", 150, 60, 8)
    paragraph(draw, 60, face, lines, config.WHITE, 1.04)
    return image


def talking_slide(story, date_label):
    image, draw = base(date_label)
    draw.text((MARGIN, 96), story.category, font=font("Black", 44), fill=config.WHITE, anchor="lm")
    face, lines = fit(draw, story.headline, "Black", 150, 60, 8)
    paragraph(draw, 150, face, lines, config.WHITE, 1.04)
    return image


def render(stories, date_label, folder):
    """Draws the slides that change and returns every image in order, ending with the fixed follow slide."""
    folder.mkdir(parents=True, exist_ok=True)
    if isinstance(stories[0], Board):
        slides = [match_cover(stories, date_label)]
        # With a single match, the cover already says it all
        boards = stories[1:] if len(stories[0].rows) == 1 else stories
        slides += [table_slide(b) if b.category == "Table" else matches_slide(b) for b in boards]
    elif stories[0].category == "Talking point":
        slides = [talking_slide(stories[0], date_label)]
    else:
        # Without any details, the cover already gives the first story in full
        slides = [news_cover(stories, date_label)] + [story_slide(s) for n, s in enumerate(stories) if n or s.details]
    names = []
    for number, slide in enumerate(slides):
        names.append(f"{number:02}.jpg")
        slide.save(folder / names[-1], "JPEG", quality=92)  # Instagram accepts JPEG only
    return names + [FOLLOW]
