"""Everything you are likely to want to change."""

BRAND = "AI FOOTBALL DAILY"  # shown on every slide; avoid names that imply you are the league itself
HANDLE = "@ai.football.daily"  # shown on the last slide
HASHTAGS = ["#PremierLeague"]  # on every post; the clubs featured are added after these
MAX_HASHTAGS = 5  # Instagram reportedly allows no more than this

# First choice: results, table and fixtures. News feeds are used only when this has nothing to show.
DATA_URL = "https://api.football-data.org/v4"
STATS_SOURCE = "highlightly"  # the module in bot/ that looks up goals, assists and clean sheets for the player Reels

FEEDS = {
    "BBC Sport": "https://feeds.bbci.co.uk/sport/football/premier-league/rss.xml",
    "The Guardian": "https://www.theguardian.com/football/premierleague/rss",
    "Sky Sports": "https://www.skysports.com/rss/11661",
    "The Standard": "https://www.standard.co.uk/sport/football/rss",
}
HOURS_BACK = 26  # slightly over a day, so late runs leave no gap
HOURS_WATCHED = 74  # longer for injured players, as publishers may report a return on different days
DAYS_BACK = 2  # the oldest an event can be and still count as news, since new articles often mention old ones
DAYS_BACK_RETURN = 4  # the same for an injured player's return, to match HOURS_WATCHED
MAX_STORIES = 5
MAX_SEARCHES = 3  # most web searches in one go, to find out who people in the news are. Each costs about a cent, plus reading
MAX_DETAILS = 3  # supporting facts for each news story

MIN_PUBLISHERS = 2  # every fact must be reported by at least this many different publishers

# Matches to count without their player figures, for when the stats service never corrects them and everything waits.
# Add the match number that the Player Reel run reports, such as {560542}. Its goals, assists and clean sheets are then
# missing from every total, so only use this as a last resort.
SKIP_PLAYER_FIGURES = set()

REEL_MIN_GAMES = 2  # the table Reel waits until there are this many new games to show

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
