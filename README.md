# techrul.github.io

My personal site and a home for my projects. Live at **[techrul.github.io](https://techrul.github.io/)**.

> **Made with AI.** The code here is written with [Claude](https://www.anthropic.com/claude), Anthropic's AI, and
> checked by me. [How this site is made](#how-this-site-is-made-ai-disclosure) says exactly what that means and where
> it stops.

## Projects

### Different sports, different rankings

**[techrul.github.io/rankings](https://techrul.github.io/rankings/)**

I wanted to see what would happen if I ranked the same matches with different ranking systems. Same results, very different number ones. It covers tennis and CS2.

> This is in fact vibe-coded, but that doesn't affect the accuracy of the rating systems: the maths is standard and the
> results come from real match data (see [Data and methods](#data-and-methods)).

| System | What it is |
|---|---|
| [Elo](https://en.wikipedia.org/wiki/Elo_rating_system) | The classic chess rating. One number per player, which moves after every match. Can be inaccurate since it doesn't lower inactive players|
| [Glicko-2](https://www.glicko.net/glicko.html) | Elo with a confidence range, by Mark Glickman ([paper](https://www.glicko.net/glicko/glicko2.pdf)). |
| [OpenSkill](https://openskill.me/en/stable/) | A Bayesian rating built for teams, used here one-on-one ([library](https://github.com/vivekjoshy/openskill.py)). |
| [VRS](https://github.com/ValveSoftware/counter-strike_regional_standings) | Valve's CS2 Regional Standings, adjusted to work for tennis. It runs Valve's own code unchanged. A little goofy, probably don't use this as an actual representation of skill.|
| Points | How the [ATP](https://www.atptour.com/en/rankings/singles) ranks players: bigger events pay more (250, 500, 1000 or 2000 for the winner), and going further earns more. Points last 52 weeks, only your best results count, and it doesn't matter who you beat. The CS2 version here is my own, based on the same idea. |

All of them sit next to the [official ATP rankings](https://www.atptour.com/en/rankings/singles) for tennis and [Valve's own standings](https://github.com/ValveSoftware/counter-strike_regional_standings) for CS2, where a team is a roster under Valve's three-of-five rule. Glicko-2 and OpenSkill also have a toggle for players who aren't playing: the textbook versions barely move someone who's out injured, so by default they slowly sink instead.

On the site:
- **Rankings:** each system's top players and teams, with a strip showing where every system puts them, plus a head-to-head widget for the next big match.
- **Predict:** pick two players or teams and see who each system thinks wins, plus their head-to-head.
- **Tournaments and events:** the season calendar, plus stats for every event under every system.
- **Records:** weeks at #1, most dominant #1s, highest peaks, biggest upsets and more, for any time period.
- **Player and team pages:** rank history charts, titles, season stats and results.

It updates itself several times a day. Technical details are in [HOW_IT_WORKS.md](HOW_IT_WORKS.md).

### Flagship

**[techrul.github.io/flagship](https://techrul.github.io/flagship/)**

A desktop game launcher for Scratch games, in early beta. Paste a Scratch link and it downloads the game, keeps a local copy and plays it with TurboWarp's fast player. The code is in [its own repo](https://github.com/Techrul/flagship); this one only has its page and builds its docs.

### Minecraft PvP stats

**[techrul.github.io/pvp](https://techrul.github.io/pvp/)**

My own Minecraft PvP tiers, ratings and recent matches from [PVPHQ](https://pvphq.com) and [mcpvp](https://www.mcpvp.com), one widget per platform. Neither site has a public API, so the update job reads the same data their own pages show (about ten requests per update) and keeps the last good copy if either site is down.

### OnePaste

**[techrul.github.io/onepaste](https://techrul.github.io/onepaste/)**

Like Ninite, but for any OS: tick the apps you want, pick your OS (or Linux distro) and package manager, copy the command. If an app isn't in your package manager it uses another one, and if it isn't on your OS it's greyed out. The page only writes the command; it installs nothing and sends nothing anywhere.

The list is `site/onepaste/apps.json`. `scripts/check_packages.py` checks every name in it against the real package managers, whenever the list changes and once a week.

### Weather

**[techrul.github.io/weather](https://techrul.github.io/weather/)**

Just the forecast, no app: a one-line answer to "will it rain", hour by hour, 7 days, saved places. Data from [Open-Meteo](https://open-meteo.com), asked for directly by the visitor's browser (no key, no server).

### Links

**[techrul.github.io/links](https://techrul.github.io/links/)**: all my accounts in one place, with search.

### Elsewhere

- **[snackutils](https://github.com/Techrul/snackutils)**: a tiny Python utilities library on PyPI. Written by hand, not with AI.
- **[slopware](https://github.com/Techrul/slopware)**: everyday apps vibe-coded with Claude, on purpose. Their pages live at [techrul.github.io/slopware](https://techrul.github.io/slopware/).

## Data and methods

The short version of where the numbers come from and the choices behind them. The details are in [HOW_IT_WORKS.md](HOW_IT_WORKS.md).

**Sources**

| Data | Where it comes from | Updated |
|---|---|---|
| Tennis match results | [TennisMyLife](https://stats.tennismylife.org/), built on [Jeff Sackmann's tennis data](https://github.com/JeffSackmann/tennis_atp) | several times a day |
| Official ATP ranking, upcoming tennis matches | ESPN's public feeds | several times a day |
| Tennis prize money | Wikipedia | new events only |
| Trophy photos | Wikimedia Commons, credited on each tournament page | when chosen |
| CS2 matches, events, placings, team logos | [Liquipedia](https://liquipedia.net/counterstrike/) API (back to 2016) | several times a day, within Liquipedia's request limit |
| VRS code and Valve's CS2 standings | [Valve's public repository](https://github.com/ValveSoftware/counter-strike_regional_standings) | by hand, after checking what Valve changed |
| Minecraft PvP stats (my own) | PVPHQ and mcpvp | several times a day |
| Weather forecast | [Open-Meteo](https://open-meteo.com/) | As requested |

**How the rankings are made**

- Every system is fed the same matches in date order. Elo, Glicko-2 and OpenSkill use their standard formulas; VRS runs Valve's own code unchanged (for tennis, tennis results are passed in the shape Valve's code expects).
- No rating or result is adjusted by hand. When a result looks odd, the fix goes into the code as a rule that applies to everyone, and the rule is written on the page that uses it. The only hand-kept lists match names between sources (for example prize money tables) and pick trophy photos.
- **Inactive players:** by default Glicko-2 and OpenSkill let players who stop playing slowly sink; a toggle shows the textbook version.
- **Official ATP ranking:** ESPN sometimes skips a week, so the last official ranking is kept for up to 21 days before a gap is estimated from match results. Estimated weeks are marked.
- **CS2 teams** are rosters under Valve's three-of-five rule, named as they were at the time.
- **CS2 points** follow an ATP-style table (Majors and S-tier events count most, online events 75%, best 10 results in a year), with a live version that counts results from events still running.

**Records, and their limits**

- **Weeks at #1, most dominant #1s and highest peaks** only count teams with 15+ matches at S- or A-tier events in the year before. Without this, teams that beat up their own region's small events could top Elo without meeting the best.
- **Highest peaks** are ranked by how far a team stood above that week's #5 to #20, because ratings drift upward as the scene gets deeper; the raw rating is shown too.
- Elo can still overrate a team on a hot streak against weaker opponents, and older CS2 data (2016 to 2017) is thinner than recent years. Ratings only compare within one system.

## Privacy

- No analytics, ads, cookies, accounts or tracking. The site doesn't collect anything about you.
- A few settings (theme, chosen systems, the inactivity toggle, your system on OnePaste) are saved in your own browser's local storage and never leave it. Saved weather places are kept there too, and are only sent to Open-Meteo to get their forecast.
- Three pages load something from another site: the weather page asks Open-Meteo for the forecast and place names, the homepage asks PyPI for the latest snackutils version, and the PvP page loads my skin picture from mc-heads.net. Those sites see your IP address like any website would. Everything else (fonts, logos, photos, data) is served from this site.
- The site is hosted on GitHub Pages, which keeps its own server logs ([GitHub's privacy statement](https://docs.github.com/en/site-policy/privacy-policies/github-general-privacy-statement)).

## How this site is made (AI disclosure)

- **Who writes the code:** Claude, Anthropic's AI, writes the code from my requests. I decide what gets built, test it, report the bugs and decide what goes live. Most fixes so far came from bugs I found using the site myself.
- **How changes go live:** code changes go to the `dev` branch first, get built as a preview at [techrul.github.io/preview](https://techrul.github.io/preview/), and only reach the live site after I've looked at the preview and said "merge".
- **The exceptions:** the automatic data updates (new match results several times a day) publish straight to the live site, since they're new data rather than new code. A few changes to the preview setup itself also had to go straight to `main`, because the preview is deployed from there.
- **What AI doesn't do:** it doesn't make up the rankings. They're computed by code from real match data, and VRS runs Valve's own code unchanged.
- **Commits:** I'm listed as the author and Claude as the committer, with a "Co-Authored-By: Claude" line, so every AI-written change is labelled in the history.
- **Mistakes:** every page says this in its footer too. If you spot one, [open an issue](https://github.com/Techrul/techrul.github.io/issues).

## What's in this repo

| Path | What it is |
|---|---|
| `site/index.html` | The homepage |
| `site/rankings/` | The rankings site's pages |
| `site/pvp/`, `site/links/`, `site/slopware/` | The PvP stats page, the links page and the slopware pages |
| `site/flagship/`, `site/onepaste/`, `site/weather/` | The Flagship, OnePaste and Weather pages |
| `scripts/` | The data pipeline that fetches results and builds the rankings and stats |
| `data/` | Saved data: CS2 matches from Liquipedia, ATP rankings from ESPN, my PvP stats |
| `tests/` | Tests for the pipeline and a check that every page's script runs |
| `.github/workflows/update.yml` | Rebuilds and deploys the whole site several times a day with GitHub Actions |
| `.github/workflows/preview.yml` | Publishes the `dev` build at /preview/ |

## License

| What | License |
|---|---|
| Code | [MIT](LICENSE) |
| Tennis rankings, records and stats | [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/), like the TennisMyLife and Jeff Sackmann data they're built from |
| CS2 rankings, records and stats | [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/), like the Liquipedia data they're built from (credited on every CS2 page) |
| Prize money (Wikipedia) | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/), credited on the pages that show it |
| Weather forecasts (Open-Meteo) | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), credited on the weather page |
| Trophy photos (Wikimedia Commons) | Each photo's own license, credited on its tournament page |
| Team logos, PVPHQ and mcpvp logos, app icons on OnePaste (sources in `scripts/onepaste_icons.json`) | Their owners' trademarks, shown small to identify them. Not licensed by me |
| Official ATP ranking (ESPN), my PvP stats (PVPHQ, mcpvp) | Shown for reference with credit. Not licensed by me |

Not affiliated with the ATP, TennisMyLife, ESPN, Valve, Liquipedia, HLTV, PVPHQ or mcpvp.

# FAQ

## Q: Why is there a Mocha theme?

A: Cause [Catppuccin Mocha](https://catppuccin.com/) is my favorite theme!
