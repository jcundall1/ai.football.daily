"""Collect recent items from the RSS feeds."""
import hashlib
import html
import math
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests

from . import clubs, config

# Pages that are not a news story in themselves
SKIP = re.compile(
    r"podcast|q&a|quiz|\blive[!:]|^papers:|\blatest:|#askkaveh|get in touch|as it happened"
    r"|team of the week|top scorers",
    re.I,
)


@dataclass
class Item:
    id: int
    source: str
    title: str
    text: str
    link: str
    published: str

    @property
    def key(self):
        """Stands in for the link in the public record of used stories, so that it doesn't list sources."""
        return "news:" + hashlib.sha256(self.link.encode()).hexdigest()[:16]

    @property
    def full_text(self):
        return f"{self.title}. {self.text}"


def clean(raw):
    return " ".join(re.sub(r"<[^>]+>", " ", html.unescape(raw or "")).split())


def plain(text):
    """Without accents, as publishers often leave them out."""
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def about(item, player):
    """True if an item names a player: by surname, along with the first name or the club, as some surnames are common.
    Someone listed by one name needs the club too, if we know it."""
    text, names = plain(item.full_text), plain(player["name"]).split()
    return bool(re.search(rf"\b{re.escape(names[-1])}\b", text)) and (
        (len(names) == 1 and not player["club"]) or (len(names) > 1 and bool(re.search(rf"\b{re.escape(names[0])}\b", text))) or player["club"] in clubs.mentioned(item.full_text))


def watching(item, players):
    return any(about(item, player) for player in players)


def parse_feed(source, xml_bytes, since):
    found = []
    for node in ET.fromstring(xml_bytes).iter("item"):
        title, link = clean(node.findtext("title")), (node.findtext("link") or "").split("?")[0].strip()
        try:
            when = parsedate_to_datetime(node.findtext("pubDate") or "")
        except (TypeError, ValueError):
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if when < since or not title or SKIP.search(title):
            continue
        found.append(Item(0, source, title, clean(node.findtext("description"))[:1200], link, when.isoformat()))
    return found


def collect(already_used=frozenset(), now=None, watched=()):
    """The latest items, and slightly older ones about the `watched` players."""
    now = now or datetime.now(timezone.utc)
    since, earliest = (now - timedelta(hours=hours) for hours in (config.HOURS_BACK, config.HOURS_WATCHED))
    items, seen = [], set(already_used)
    for source, url in config.FEEDS.items():
        try:
            reply = requests.get(url, timeout=20, headers={"User-Agent": "football-digest-bot/1.0"})
            reply.raise_for_status()
            batch = parse_feed(source, reply.content, earliest)
        except (requests.RequestException, ET.ParseError) as err:
            # One broken feed should not stop the day's post
            print(f"warning: skipped {source}: {err}", file=sys.stderr)
            continue
        for item in batch:
            if datetime.fromisoformat(item.published) < since and not watching(item, watched):
                continue
            if item.key not in seen:
                seen.add(item.key)
                items.append(item)
    for number, item in enumerate(items, 1):
        item.id = number
    return items


# Words too common in football news to suggest that two items cover the same story
COMMON = set("""premier league football club clubs team player players manager season game games match says said
after before their with from that this have been will what when where which about over into more than just were they
them could would should first last week year years time latest news live city united england boss coach head side goal
goals against december january february march april june july august september october november saturday sunday monday
tuesday wednesday thursday friday following your being also other there here still make made back only some most despite
read full story""".split())


def shared(items, needed=6, watched=()):
    """Items that seem to cover the same story as an item from another publisher.

    Only those can pass the two-publisher rule, so there is no point paying Claude to read the rest. Rarer words
    count for more. Anything about the `watched` players is kept too. The bar is low on purpose: Claude and the checks sort out false matches, but not missed ones.
    """
    words = {i.id: set(re.findall(r"[a-z][a-z-]{3,}|\d{2,}", re.sub(r"['\u2019]s\b", "", i.full_text.lower()))) - COMMON
             for i in items}
    seen_in = Counter(w for found in words.values() for w in found)
    total = max(len(items), 40)  # so that a quiet day with few items is judged the same way
    keep = {i.id for a in items for b in items if a.source != b.source
            and sum(math.log(total / seen_in[w]) for w in words[a.id] & words[b.id]) >= needed for i in (a, b)}
    return [i for i in items if i.id in keep or watching(i, watched)]


def shorten(text, limit=900):
    """Whole sentences up to about `limit` characters."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
    return cut[:end + 1] if end > limit // 2 else cut.rsplit(" ", 1)[0] + "..."
