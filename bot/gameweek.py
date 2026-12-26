"""The gameweek slides: everyone who scored, set up a goal or kept a clean sheet since the last totals.

Built and posted with the player Reel, from the same figures; see players.py.
"""
from collections import Counter

from . import cards, clubs, config, ready
from .cards import FLOOR, MARGIN, W, font, text_fit
from .standings import NotReady

ONE_COLUMN, PER_COLUMN = 7, 13  # up to 7 names get large rows; more go in two columns of up to 13
TOP, GAP = 190, 24
TITLES = {"Most goals": "New goals", "Most assists": "New assists", "Clean sheets": "New clean sheets"}


def period(matches):
    """What the slides cover, such as "Gameweek 16, 19 to 21 Dec"."""
    days = sorted(ready.local(m).date() for m in matches)
    first, last = days[0], days[-1]
    dates = f"{last.day} {last:%b}"
    if first != last:
        dates = f"{first.day}{'' if first.month == last.month else f' {first:%b}'} to {dates}"
    numbers = sorted({m.get("matchday") or 0 for m in matches})
    # A rearranged game can make it more than one gameweek, and then only the dates are clear
    return f"Gameweek {numbers[0]}, {dates}" if len(numbers) == 1 and numbers[0] else dates


def added(lists, scored):
    """{title: entries that gained, most first}. Everyone must be right here, not only the leaders."""
    found = {}
    for title, entries in lists.items():
        gained = sorted((e for e in entries if e.added), key=lambda e: (-e.added, e.name))
        if title != "Clean sheets":
            if any(e.guessed for e in gained):
                raise NotReady("the data plan returns too few players to list everyone")
            by_club = Counter()
            for entry in gained:
                by_club[entry.club] += entry.added
            wrong = [club for club, count in by_club.items() if count > scored[club]]
            if wrong:
                raise NotReady(f"more {title[5:]} were added than {', '.join(wrong)} scored")
        if gained:
            found[title] = gained
    return found


def slide(title, entries, note):
    image, draw = cards.base(note)
    cards.title(draw, title)
    columns = 1 if len(entries) <= ONE_COLUMN else 2
    rows = -(-len(entries) // columns)
    room = FLOOR - 20 - TOP
    step = min(150 if columns == 1 else 100, room / rows)
    wide, tall = (W - 2 * MARGIN - GAP * (columns - 1)) / columns, step - 10
    large = columns == 1
    for n, entry in enumerate(entries):
        x = MARGIN + (n // rows) * (wide + GAP)
        y = TOP + (n % rows) * step
        mid, several = y + tall / 2, entry.added > 1
        colour = config.INK if several else config.WHITE
        draw.rounded_rectangle((x, y, x + wide, y + tall), 16, fill=config.WHITE if several else config.INK)
        size = round(tall - (24 if large else 14))
        cards.paste_shirt(image, clubs.find(entry.club).home, x + 10, mid - size / 2, size)
        left, right = x + size + (34 if large else 20), x + wide - (30 if large else 18)
        number = font("Black", 76 if large else 50)
        draw.text((right, mid), str(entry.added), font=number, fill=colour, anchor="rm")
        space = right - draw.textlength(str(entry.added), font=number) - 14 - left
        text_fit(draw, (left, mid - tall * 0.17), entry.name, "Black", 54 if large else 34, space, colour, "lm")
        text_fit(draw, (left, mid + tall * 0.24), entry.game if large else entry.club, "Medium", 36 if large else 26, space, colour, "lm")
    return image


def render(found, note, folder):
    """Saves the slides and returns their file names in order."""
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for title, entries in found.items():
        pages = -(-len(entries) // (2 * PER_COLUMN))
        each = -(-len(entries) // pages)
        for page in range(pages):
            heading = TITLES[title] + (f" ({page + 1}/{pages})" if pages > 1 else "")
            names.append(f"{len(names):02}.jpg")
            slide(heading, entries[page * each:(page + 1) * each], note).save(folder / names[-1], "JPEG", quality=92)
    return names


def make_caption(found, note):
    """The first line must differ every week: it's how a re-run recognises a post that already went out."""
    kinds = {"Most goals": "Goals", "Most assists": "Assists", "Clean sheets": "Clean sheets"}
    lines, featured = [f"Premier League gameweek round-up: {note}"], []
    for title, entries in found.items():
        several = [e for e in entries if e.added > 1]
        shown = entries if title == "Clean sheets" else several
        if shown:
            names = ", ".join(e.name + (f" {e.added}" if e.added > 1 else "") for e in shown)
            lines += ["", f"{kinds[title]}{'' if title == 'Clean sheets' else ', two or more'}: {names}"]
        featured += [e.club for e in shown]
    lines += ["", "Own goals aren't included.", "", "Who was your player of the week?"]
    tags = config.HASHTAGS + [clubs.TAGS[c] for c in dict.fromkeys(featured) if c in clubs.TAGS]
    return "\n".join(lines + ["", " ".join(tags[:config.MAX_HASHTAGS])])
