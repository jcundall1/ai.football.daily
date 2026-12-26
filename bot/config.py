"""Everything you are likely to want to change."""

BRAND = "AI FOOTBALL DAILY"  # shown on every slide; avoid names that imply you are the league itself
HANDLE = "@ai.football.daily"  # shown on the last slide
HASHTAGS = ["#PremierLeague"]  # on every post; the clubs featured are added after these
MAX_HASHTAGS = 5  # Instagram reportedly allows no more than this

# First choice: results, table and fixtures. News feeds are used only when this has nothing to show.
DATA_URL = "https://api.football-data.org/v4"
STATS_URL = "https://soccer.highlightly.net"  # goals, assists and clean sheets by player, for the player Reel

FEEDS = {
    "BBC Sport": "https://feeds.bbci.co.uk/sport/football/premier-league/rss.xml",
    "The Guardian": "https://www.theguardian.com/football/premierleague/rss",
    "Sky Sports": "https://www.skysports.com/rss/11661",
    "The Standard": "https://www.standard.co.uk/sport/football/rss",
}
HOURS_BACK = 26  # slightly over a day, so late runs leave no gap
MAX_STORIES = 5
MIN_STORIES = 1  # fewer verified stories than this: skip the day

MIN_PUBLISHERS = 2  # every fact must be reported by at least this many different publishers

REEL_MIN_GAMES = 2  # the table Reel waits until there are this many new games to show
PLAYERS_MIN_GAMES = 8  # the player Reel waits for most of a round since the last one

CLAUDE_ATTEMPTS = 2  # most times a day that news may be written with Claude, manual tests included
MODEL = "claude-opus-5-6"
TIMEZONE = "Europe/London"
LAST_CALL = 23  # from this hour, scheduled runs stop waiting for late matches and post what they have
GRAPH_URL = "https://graph.facebook.com/v27.0"  # for tokens from "API setup with Unified login"
UPLOAD_URL = "https://rupload.facebook.com/ig-api-upload/v27.0"  # where Reels are sent; same version as above
INSTAGRAM_USERNAME = ""  # only needed if your token can reach more than one account

# Slide colours; club colours are in clubs.py
PITCH = ("#1F7A3A", "#23853F")  # mown stripes
LINES = "#4B9C62"  # pitch markings
WHITE = "#FFFFFF"
INK = "#0F2E1A"
