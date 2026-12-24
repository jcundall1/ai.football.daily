"""Every club's 2026/27 home, away and third shirt, and the choice of shirt for each match.

Colours checked in December 2026 against Wikipedia's kit drawings and published kit guides. They are simplified:
no badges, sponsors or logos, which need the clubs' permission. Update this file every summer, then run
`python -m bot artwork` to remake the shirt images.
"""
import re
from dataclasses import dataclass, replace

WHITE, BLACK, INK = "#FFFFFF", "#111111", "#0F2E1A"


@dataclass(frozen=True)
class Kit:
    main: str
    trim: str  # collar and cuffs
    pattern: str = "plain"  # plain, sleeves, stripes, pinstripes, hoops, sash, check, yoke or centre
    mark: str = ""  # colour of the pattern
    text: str = ""  # for words on top of `main`; black or white if left out

    @property
    def ink(self):
        return self.text or max((WHITE, INK), key=lambda colour: contrast(colour, self.main))

    @property
    def seen(self):
        """The colours that make up most of the shirt, for spotting clashes."""
        return (self.main, self.mark) if self.pattern in ("stripes", "check") else (self.main,)


@dataclass(frozen=True)
class Club:
    name: str
    home: Kit
    away: Kit
    third: Kit


# Matched in order against the name the data service uses, in lower case
CLUBS = [
    (("arsenal",), Club("Arsenal", Kit("#E80000", WHITE, "sleeves", WHITE), Kit("#0D1B5C", "#F2C230", text="#F2C230"),
                        Kit("#FAF7B4", "#13223F", text="#13223F"))),
    (("villa",), Club("Aston Villa", Kit("#69091C", "#BBD5F2", text="#BBD5F2"), Kit(BLACK, "#EFC42E", text="#EFC42E"),
                      Kit("#BBD5F2", "#69091C", text="#69091C"))),
    (("bournemouth",), Club("Bournemouth", Kit("#DC1414", "#C9AD7B", "stripes", BLACK), Kit("#6152BC", WHITE),
                            Kit("#EAE6DE", BLACK))),
    (("brentford",), Club("Brentford", Kit("#E3000B", "#FF9A1F", "stripes", WHITE),
                          Kit("#000040", "#EAE1DC", "pinstripes", "#625E6C"), Kit("#FFED29", BLACK))),
    (("brighton",), Club("Brighton", Kit("#1144DD", WHITE, "pinstripes", "#8AA3EE"),
                         Kit(WHITE, "#1144DD", "pinstripes", "#A4B6F2", "#1144DD"),
                         Kit("#00587E", "#54D9F7", text="#8BE6FB"))),
    (("chelsea",), Club("Chelsea", Kit("#1144CC", "#FADB04"), Kit(BLACK, "#EFD104", text="#EFD104"),
                        Kit(WHITE, "#1144CC", "pinstripes", "#FFA5A5", "#1144CC"))),
    (("coventry",), Club("Coventry", Kit("#3C9FDC", "#181E36", "stripes", WHITE, "#0B1533"),
                         Kit("#F5F3F1", "#FF6F3C", text="#181E36"), Kit("#E795DF", WHITE))),
    (("palace",), Club("Crystal Palace", Kit(WHITE, "#1B3FC4", "sash", "#D8202A", "#1B3FC4"),
                       Kit("#191919", "#E0252B"), Kit("#1F35D0", "#E0252B", "stripes", "#E0252B"))),
    (("everton",), Club("Everton", Kit("#0030B0", "#FFD21F"), Kit(WHITE, "#090040", "pinstripes", "#C9C9D6", "#090040"),
                        Kit("#466466", "#FAB355"))),
    (("fulham",), Club("Fulham", Kit(WHITE, BLACK, text=BLACK), Kit(BLACK, WHITE, "check", "#E00000"),
                       Kit("#88CEEB", "#F0148C"))),
    (("hull",), Club("Hull City", Kit("#FF9000", WHITE, "stripes", BLACK, BLACK), Kit(WHITE, "#FF9000", text=BLACK),
                     Kit("#305CDE", WHITE))),
    (("ipswich",), Club("Ipswich", Kit("#0333A0", WHITE), Kit("#F7EBC8", "#C8201E", "hoops", "#312F28", "#312F28"),
                        Kit("#1C1C1C", "#C9AD7B", text="#E0C693"))),
    (("leeds",), Club("Leeds", Kit(WHITE, "#1D42C8", "hoops", "#F5DF5A", "#1D42C8"),
                      Kit("#FFE800", "#0B1B4A", text="#0B1B4A"), Kit("#1E1E1E", "#B5B5B5"))),
    (("liverpool",), Club("Liverpool", Kit("#B0122A", WHITE), Kit(WHITE, "#C8102E", text="#C8102E"),
                          Kit(BLACK, WHITE, "check", "#6C0012"))),
    (("man city", "manchester city"), Club("Man City", Kit("#9FCEF2", WHITE, text="#1C214F"),
                                           Kit(BLACK, "#F1D363", text="#F1D363"),
                                           Kit(WHITE, "#002C79", "centre", "#002C79", "#002C79"))),
    (("man united", "man utd", "manchester united"), Club("Man United", Kit("#DA1A1A", WHITE), Kit("#1A2FD6", "#E3262B"),
                                                          Kit("#E8E7E3", "#7A2536", text="#24443A"))),
    (("newcastle",), Club("Newcastle", Kit(BLACK, "#5CC8E8", "stripes", WHITE), Kit("#152640", "#6CCBE6"),
                          Kit("#D8C6E0", "#3A2458", text="#3A2458"))),
    (("nott",), Club("Nott'm Forest", Kit("#D70926", WHITE), Kit("#0A3023", "#E3262B"),
                     Kit("#87D9FF", "#000055", text="#000055"))),
    (("sunderland",), Club("Sunderland", Kit("#EB172B", WHITE, "stripes", WHITE), Kit("#FF9FBF", BLACK, "yoke", BLACK, BLACK),
                           Kit("#172295", "#D6A46A"))),
    (("tottenham", "spurs"), Club("Spurs", Kit(WHITE, "#0B1648", text="#0B1648"),
                                  Kit("#000E4C", "#FF7A3C", "hoops", "#C85FC0"), Kit("#A791EA", "#4C3A80", text="#2C1D5C"))),
]

TAGS = {
    "Arsenal": "#Arsenal", "Aston Villa": "#AVFC", "Bournemouth": "#AFCB", "Brentford": "#BrentfordFC",
    "Brighton": "#BHAFC", "Chelsea": "#ChelseaFC", "Coventry": "#PUSB", "Crystal Palace": "#CPFC",
    "Everton": "#EvertonFC", "Fulham": "#FulhamFC", "Hull City": "#HCAFC", "Ipswich": "#ITFC", "Leeds": "#LUFC",
    "Liverpool": "#LFC", "Man City": "#MCFC", "Man United": "#MUFC", "Newcastle": "#NUFC", "Nott'm Forest": "#NFFC",
    "Sunderland": "#SAFC", "Spurs": "#THFC",
}

# The shirts actually worn, where someone has checked. Each fixture happens once a season, so home and away
# club names identify it, e.g. ("Arsenal", "Man United"): ("home", "third"). These override the estimate below.
WORN = {
}


def rgb(colour):
    return [int(colour[i:i + 2], 16) for i in (1, 3, 5)]


def contrast(a, b):
    """WCAG contrast ratio, from 1 (identical) to 21 (black on white)."""
    def light(colour):
        parts = [v / 255 / 12.92 if v <= 10 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in rgb(colour)]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]
    low, high = sorted((light(a), light(b)))
    return (high + 0.05) / (low + 0.05)


def difference(a, b):
    """How far apart two shirts look, judged on their closest pair of colours."""
    return min(sum((x - y) ** 2 for x, y in zip(rgb(p), rgb(q))) ** 0.5 for p in a.seen for q in b.seen)


CLASH = 140  # shirts closer than this are too alike


# A club not listed yet still gets a readable slide
UNKNOWN = Club("Unknown", Kit("#5B5552", WHITE), Kit(WHITE, "#5B5552"), Kit(BLACK, WHITE))


def find(name):
    for keys, club in CLUBS:
        if any(key in name.lower() for key in keys):
            return club
    return replace(UNKNOWN, name=name)


def mentioned(text):
    """Clubs named in some text, in the order they appear."""
    found = {}
    for keys, club in CLUBS:
        places = [m.start() for key in keys for m in [re.search(rf"\b{key}", text.lower())] if m]
        if places:
            found[club.name] = min(places)
    return sorted(found, key=found.get)


def all_kits():
    """{kit: name of its ready-made image}"""
    return {getattr(club, which): f"{club.name.lower().replace(' ', '-').replace(chr(39), '')}-{which}"
            for club in [c for _, c in CLUBS] + [UNKNOWN] for which in ("home", "away", "third")}


FILE_NAMES = all_kits()


def file_name(kit):
    return FILE_NAMES[kit]


def kits(home, away):
    """The (home, away) shirts for a match.

    No free service reports what was worn, so unless WORN says otherwise this is an estimate: the home side in its
    home shirt, and the visitors in the first of home, away and third that doesn't clash with it.
    """
    known = WORN.get((home.name, away.name))
    if known:
        return getattr(home, known[0]), getattr(away, known[1])
    options = (away.home, away.away, away.third)
    clear = [kit for kit in options if difference(home.home, kit) >= CLASH]
    return home.home, clear[0] if clear else max(options, key=lambda kit: difference(home.home, kit))
