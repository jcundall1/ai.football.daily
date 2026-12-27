# AI Football Daily

An automated Instagram account for Premier League results, tables and fixtures:
[@ai.football.daily](https://www.instagram.com/ai.football.daily/).

After the day's last match, the bot collects the latest data, draws a set of slides and publishes them as a carousel.
News and talking points go out in posts of their own.

## What it posts

- **Results:** the day's scores, with the standout match on the cover
- **League table:** the latest standings
- **Fixtures:** the next day's matches, with UK kick-off times and TV channels
- **News:** a daily carousel of confirmed headlines, each with a few supporting facts
- **Talking point:** a separate daily post with one question that fans are discussing
- **Table Reel:** the morning after, a short video that adds each result to the league table and shows who moved
- **Player Reels:** after each gameweek, short videos of the leaders for goals, assists and goalkeepers' clean sheets, and who
  moved, one a day where the fixtures allow
- **Gameweek slides:** posted with the first player Reel, listing everyone who scored, assisted or kept a clean sheet

## How it works

1. **Schedule:** GitHub Actions checks through the evening and goes ahead once the day's matches have finished.
2. **Data:** scores, standings and fixtures come from [football-data.org](https://www.football-data.org). TV channels are
   worked out from the league's published broadcast agreements. Player figures come from
   [Highlightly](https://highlightly.net), and each match is checked against its final score before it is counted.
3. **Design:** Python and Pillow draw the slides, using ready-made artwork for each club's 2026/27 kits. The kit shown
   for a match is an estimate based on avoiding colour clashes.
4. **Cover match:** results take priority, ranked by winning margin, total goals and upsets. When there are only
   fixtures, the cover shows the highest-placed pair of teams in the table. Ties go to a match on UK TV, then to the
   latest kick-off.
5. **Publishing:** the carousel is posted through Instagram's official API and recorded so that it isn't posted twice.

## Use of AI

Match posts don't use generative AI: the figures go straight from the data to the slides.

News headlines and talking points are written with Claude and say so in the caption. If the news doesn't explain who
someone is, Claude may look them up on the web, and needs two websites that agree. Each fact must be reported by at least two
publishers. Automated checks and a second AI review then remove stories that are unconfirmed, unsupported or too close
to a source's wording. If nothing passes, nothing is posted. These checks reduce mistakes but can't rule them out.

## Project structure

| Path | Purpose |
|---|---|
| `bot/` | Data collection, slide design, news checks and publishing |
| `assets/` | Fonts and ready-made artwork |
| `posts/` | Published slides and their records |
| `tests/` | Automated tests |
| `.github/workflows/` | The daily schedule |

## Credits

Football data provided by the Football-Data.org API. Slides are set in Roboto ([licence](assets/Roboto-LICENSE.txt)).

This is an independent project, not affiliated with or endorsed by the Premier League, its clubs or any broadcaster.
