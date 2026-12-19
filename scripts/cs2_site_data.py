#!/usr/bin/env python3
"""Build the data behind the CS2 team, predict, records and events pages (the CS2 version of site_data.py).

    python3 scripts/cs2_site_data.py --data data/cs2 --valve vendor/vrs \\
        --current docs/rankings/cs2/data/rankings.json --out docs/rankings/cs2/data

Writes into --out:
    teams/<id>.json     one profile per team: ranks over time, Elo over time, titles, record, recent matches
    teams_index.json    id, name, region, current Valve and Elo rank (for search and links)
    records.json        per system and time window: weeks at #1, peaks, upsets, weekly rises, gaps from Valve's list
    events.json         Liquipedia tier 1 and 2 main events, grouped into series: champion, field, favourite,
                        champion's seed and upsets under each system, VRS stakes, prize money
    backtest.json       how well each system predicted the last 12 months
    h2h.json            meetings between listed teams
    history_meta.json   the weekly dates the history arrays refer to

As for tennis: history starts a year after the first match (2016 only warms the models up), records only cover
the data on the site, and "official" is Valve's published standings, each in force until the next one.
Match data: Liquipedia, CC BY-SA 3.0; the output is shared under the same licence.
"""
import argparse
import bisect
import glob
import json
import math
import os
import re
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

UPSET = 0.35  # a win the system gave the winner under 35% counts as an upset

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cs2_adapter as ad  # noqa: E402
import cs2_points as cpts  # noqa: E402
import cs2_ratings as cr  # noqa: E402
import engines  # noqa: E402
from engines import G2_SCALE, INACTIVE_RESET_YEARS  # noqa: E402

HISTORY_TOP = 200
EVENT_TIERS = {"1": "S", "2": "A", "3": "B", "4": "C"}  # Liquipedia's tier letters
TRACKED_TIERS = ("1", "2")                              # events page: S- and A-tier main events
TITLE_TIERS = ("1", "2", "3")                           # titles on team pages
G_VRS = 1 / math.sqrt(1 + 3 * (math.log(10) / 400) ** 2 * 75 ** 2 / math.pi ** 2)  # Valve's Glicko, RD fixed at 75
RUNNER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vrs_runner.js")


def rank_of(pool, score):
    order = sorted(pool, key=lambda p: (-score[p], p))
    return {p: i + 1 for i, p in enumerate(order)}


def weeks_at_one(series):
    """[(week index, team)] for #1 each week -> {team: (weeks, longest streak, first week, last week)}."""
    out, prev_p, prev_w, run = {}, None, None, 0
    for w, p in series:
        run = run + 1 if (p == prev_p and prev_w is not None and w == prev_w + 1) else 1
        tot, best, first, _ = out.get(p, (0, 0, w, w))
        out[p] = (tot + 1, max(best, run), first, w)
        prev_p, prev_w = p, w
    return out


series_key = cpts.series_key  # editions of the same event across years share a key


def series_name(name):
    return re.sub(r"\s+", " ", re.sub(r"\b(19|20)\d\d\b|\bSeason \d+\b", "", name)).strip(" :-") or name


def common_name(editions):
    """The name most editions share ('Intel Extreme Masters Cologne', not the one year it was '... Cologne Major');
    on a tie, the most recent. `editions` are oldest first."""
    names = [series_name(e["name"]) for e in editions]
    counts = Counter(names)
    return max(counts, key=lambda n: (counts[n], max(i for i, x in enumerate(names) if x == n)))


def vrs_stakes(pool):
    pool = min(max(float(pool or 0), 1.0), 1_000_000.0)
    return round(1 / (1 + abs(math.log10(pool / 1_000_000))), 3)  # Valve's curveFunction on the event's prize pool


class Lineups:
    """Which of our rosters a five-player lineup belongs to, around a given time: the roster whose matches in the
    preceding window share the most matches with 3+ of these players (names compared case-insensitively)."""

    def __init__(self, matches):
        self.by_player = defaultdict(list)  # player (lower) -> [(time, match no, roster id)]
        self.exact = {}                      # frozenset(lineup) -> [(time, roster id)]
        for i, m in enumerate(matches):
            for side in (0, 1):
                rid = m["rid"][side]
                lineup = frozenset(p.lower() for p in m["teams"][side]["players"])
                for p in lineup:
                    self.by_player[p].append((m["time"], i * 2 + side, rid))
                self.exact.setdefault(lineup, []).append((m["time"], rid))
        self.times = {p: [x[0] for x in v] for p, v in self.by_player.items()}

    def find(self, players, before, window_days=200):
        key = frozenset(p.lower() for p in players)
        hits = [r for t, r in self.exact.get(key, []) if before - window_days * 86400 <= t <= before]
        if hits:
            return hits[-1]
        per_match, rid_of = Counter(), {}
        for p in key:
            lst, ts = self.by_player.get(p, []), self.times.get(p, [])
            for t, mid, rid in lst[bisect.bisect_left(ts, before - window_days * 86400):bisect.bisect_right(ts, before)]:
                per_match[mid] += 1
                rid_of[mid] = (rid, t)
        votes = Counter()
        latest = {}
        for mid, n in per_match.items():
            if n >= ad.OVERLAP:
                rid, t = rid_of[mid]
                votes[rid] += 1
                latest[rid] = max(latest.get(rid, 0), t)
        if not votes:
            return None
        return max(votes, key=lambda r: (votes[r], latest[r]))


def run_valve(valve, vi, tmp):
    import subprocess
    infile, outfile = os.path.join(tmp, "in.json"), os.path.join(tmp, "out.json")
    with open(infile, "w", encoding="utf-8") as fh:
        json.dump(vi, fh)
    subprocess.run(["node", RUNNER, os.path.abspath(valve), infile, outfile, "--players"], check=True,
                   cwd=os.path.join(os.path.abspath(valve), "model"), stdout=subprocess.DEVNULL)
    with open(outfile, encoding="utf-8") as fh:
        return json.load(fh)["players"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="data/cs2")
    ap.add_argument("--valve", default="vendor/vrs")
    ap.add_argument("--current", default="docs/rankings/cs2/data/rankings.json")
    ap.add_argument("--out", default="docs/rankings/cs2/data")
    ap.add_argument("--no-vrs", action="store_true", help="skip the weekly VRS history (faster; for testing)")
    args = ap.parse_args()

    data = ad.load(args.data)
    usable = [m for m in data.matches if ad.usable(m)]
    rosters = ad.assign_rosters(usable)  # same input and order as cs2_ratings.py, so the same roster ids
    roster = {f"r{r.id}": r for r in rosters.list}
    for m in usable:
        m["rid"] = (f"r{m['rosters'][0]}", f"r{m['rosters'][1]}")
    common = ad.to_common(usable)
    by_id = {m["id"]: m for m in usable}
    played = [m for m in sorted(usable, key=lambda m: (m["time"], m["id"])) if not m["walkover"]]
    first_day = datetime.fromtimestamp(played[0]["time"], timezone.utc).replace(tzinfo=None)
    last_day = datetime.fromtimestamp(played[-1]["time"], timezone.utc).replace(tzinfo=None)
    history_from = first_day + timedelta(days=365)
    as_of_date = last_day.strftime("%Y-%m-%d")

    current = {}
    if os.path.exists(args.current):
        with open(args.current, encoding="utf-8") as fh:
            current = {t["id"]: t for t in json.load(fh)["teams"]}

    logo_have = ad.logos(args.data)
    # the logos themselves go with the site (data/logos/), from data/cs2/logos
    os.makedirs(os.path.join(args.out, "logos"), exist_ok=True)
    for f_ in glob.glob(os.path.join(args.data, "logos", "*.png")) + glob.glob(os.path.join(args.data, "logos", "*.json")):
        shutil.copy2(f_, os.path.join(args.out, "logos", os.path.basename(f_)))

    def person(rid):
        r = roster.get(rid)
        c = current.get(rid, {})
        name = r.name if r else rid
        return {"id": rid, "name": ad.short_name(name), "full": name, "region": c.get("region"), **ad.logo_fields(name, logo_have)}

    # ---------------------------------------------------------------- events
    ev_matches = defaultdict(list)
    for m in played:
        ev_matches[m["event"]].append(m)
    events = {}
    for page, ms in ev_matches.items():
        t = data.tournaments.get(page) or {}
        last = ms[-1]
        finished = (t.get("end") and t["end"] < as_of_date) or (not t and last_day - datetime.fromtimestamp(last["time"], timezone.utc).replace(tzinfo=None) > timedelta(days=14))
        w = last["winner"] - 1
        ws, ls = last["teams"][w]["score"], last["teams"][1 - w]["score"]
        events[page] = {
            "page": page, "name": t.get("name") or last.get("event_name") or page.replace("_", " "),
            "tier": last["tier"], "tiertype": last["tiertype"], "valve": t.get("valve") or last["valve"],
            "lan": bool(t.get("lan")) if t else last["lan"], "start": datetime.fromtimestamp(ms[0]["time"], timezone.utc).strftime("%Y-%m-%d"),
            "end": t.get("end") or datetime.fromtimestamp(last["time"], timezone.utc).strftime("%Y-%m-%d"),
            "pool": t.get("pool") or 0, "teams": t.get("teams"),
            "champion": last["rid"][w] if finished else None, "runner_up": last["rid"][1 - w] if finished else None,
            "score": f"{ws}–{ls}" if isinstance(ws, int) and isinstance(ls, int) else "",
            "status": "finished" if finished else "live",
            "entrants": sorted({r for m in ms for r in m["rid"]}), "match_ids": [m["id"] for m in ms],
        }
    tracked = {p for p, e in events.items() if e["tier"] in TRACKED_TIERS and e["tiertype"] == ""}

    events_by_monday = defaultdict(list)
    for p in tracked:
        d = datetime.strptime(events[p]["start"], "%Y-%m-%d")
        events_by_monday[d - timedelta(days=d.weekday())].append(p)
    ev_stats = defaultdict(dict)  # page -> system -> {"field", "fav", "seed"}

    def event_stats(day, scorer, systems):
        for page in events_by_monday.get(day, []):
            e = events[page]
            for system in systems:
                sc = sorted(((scorer(system, r), r) for r in e["entrants"]), key=lambda x: (-x[0], x[1]))
                ev_stats[page][system] = {"field": sum(v for v, _ in sc[:8]) / min(8, len(sc)), "fav": sc[0][1],
                                          "seed": next((i + 1 for i, (_v, r) in enumerate(sc) if r == e["champion"]), None)}

    # ---------------------------------------------------------------- skill models, weekly (sink while out, then pure)
    SKILL = ("elo", "glicko", "openskill", "glicko_pure", "openskill_pure")
    weeks, hist = [], defaultdict(dict)
    number_one = defaultdict(list)
    WINDOWS = {"2w": last_day - timedelta(days=14), "1m": last_day - timedelta(days=30), "3m": last_day - timedelta(days=91),
               "6m": last_day - timedelta(days=182), "1y": last_day - timedelta(days=365), "2y": last_day - timedelta(days=730),
               "all": history_from}
    peaks = {win: {s_: {} for s_ in SKILL + ("vrs",)} for win in WINDOWS}
    # dominance: each week's #1 and its lead over #2 under each system; per team its biggest lead
    # {win: {system: {roster: (lead, day, the #2 that week)}}}. Leads compare across eras better than ratings do
    dominance = {win: {s_: {} for s_ in SKILL} for win in WINDOWS}

    def keep_lead(system, rid, lead, day, second):
        for win, start in WINDOWS.items():
            if day >= start:
                cur = dominance[win][system].get(rid)
                if cur is None or lead > cur[0]:
                    dominance[win][system][rid] = (lead, day, second)
    rises = {win: {s_: {} for s_ in SKILL} for win in WINDOWS}
    # peaks above the field: rating minus the average of that week's #5-#20. Ratings drift up as the pool grows
    # deeper (Glicko-2's #10 went from ~1,950 in 2018 to ~2,150 now), so raw peaks favour recent teams; the
    # distance to the chasing pack compares eras. {win: {system: {roster: (above, day, rating)}}}
    peaks_adj = {win: {s_: {} for s_ in SKILL} for win in WINDOWS}
    FIELD_FROM, FIELD_TO = 4, 20  # ranks #5-#20

    def keep_adj(system, rid, above, day, v):
        for win, start in WINDOWS.items():
            if day >= start:
                cur = peaks_adj[win][system].get(rid)
                if cur is None or above > cur[0]:
                    peaks_adj[win][system][rid] = (above, day, v)

    def keep_max(store, system, rid, v, day):
        for win, start in WINDOWS.items():
            if day >= start:
                cur = store[win][system].get(rid)
                if cur is None or v > cur[0]:
                    store[win][system][rid] = (v, day)
    prev_scores = {}
    week_index_of = {}
    # proven at the top level: PROVEN_MATCHES+ matches at S- or A-tier events (main events or their qualifiers)
    # in the year up to that week
    PROVEN_MATCHES = 15
    top_times = defaultdict(list)
    for m in played:
        if m["tier"] in TRACKED_TIERS:
            for r_ in m["rid"]:
                top_times[r_].append(m["time"])

    def top_level(rid, day):
        ts = top_times.get(rid, ())
        t1 = day.replace(tzinfo=timezone.utc).timestamp()
        return bisect.bisect_left(ts, t1) - bisect.bisect_left(ts, t1 - 365 * 86400)

    def make_on_week(suffix):
        def on_week(day, elo, g2, osk, last_match, count):
            if day < history_from:
                return
            pool = [p for p, d in last_match.items() if (day - d).days <= cr.ACTIVE_DAYS and count[p] >= cr.MIN_MATCHES]
            if not pool:
                return
            if suffix:
                w = week_index_of.get(day.strftime("%Y-%m-%d"))
                if w is None:
                    return
            else:
                w = len(weeks)
                weeks.append(day.strftime("%Y-%m-%d"))
            scores = {"glicko" + suffix: {p: (g2[p].mu - 2 * g2[p].phi) * G2_SCALE + 1500 for p in pool},
                      "openskill" + suffix: {p: osk[p].ordinal() for p in pool}}
            raw = {"glicko" + suffix: {p: g2[p].mu * G2_SCALE + 1500 for p in pool},
                   "openskill" + suffix: {p: osk[p].mu for p in pool}}
            if not suffix:
                scores["elo"] = raw["elo"] = {p: elo[p] for p in pool}
            ranks = {system: rank_of(pool, sc) for system, sc in scores.items()}
            if day.weekday() == 0 and day in events_by_monday:
                def scorer(system, r):
                    if system == "elo":
                        return elo.get(r, 1500.0)
                    if system.startswith("glicko"):
                        g = g2.get(r)
                        return (g.mu - 2 * g.phi) * G2_SCALE + 1500 if g else 800.0
                    o = osk.get(r)
                    return o.ordinal() if o else 0.0
                event_stats(day, scorer, (["elo"] if not suffix else []) + ["glicko" + suffix, "openskill" + suffix])
            # records about the top (weeks at #1, dominance, peaks) only count proven teams: a team that farms its
            # own region's small events can top Elo without ever meeting the best (TYLOO 2020-21, ViCi 2017)
            proven = [p for p in pool if top_level(p, day) >= PROVEN_MATCHES] if day.weekday() == 0 else []
            for system, rk in ranks.items():
                if day.weekday() == 0 and proven:
                    order = sorted(proven, key=lambda p: (-scores[system][p], p))
                    number_one[system].append((w, order[0]))
                    if len(order) >= 2:
                        a_, b_ = order[:2]
                        keep_lead(system, a_, scores[system][a_] - scores[system][b_], day, b_)
                for p in pool:
                    keep_max(peaks, system, p, scores[system][p], day)
                if day.weekday() == 0 and len(proven) >= FIELD_TO:
                    field = sum(scores[system][p] for p in order[FIELD_FROM:FIELD_TO]) / (FIELD_TO - FIELD_FROM)
                    for p in order[:FIELD_FROM + 1]:
                        keep_adj(system, p, scores[system][p] - field, day, scores[system][p])
            for system in raw:
                before = prev_scores.get(system, {})
                for p in pool:
                    if p in before:
                        keep_max(rises, system, p, raw[system][p] - before[p], day)
                prev_scores[system] = raw[system]
            for p in pool:
                row = hist[p].setdefault(w, {})
                for system, rk in ranks.items():
                    row[system] = rk[p]
                if not suffix:
                    row["elo_rating"] = round(elo[p])
        return on_week

    preds, preds_pure, deltas, deltas_pure = {}, {}, {}, {}
    engines.run(cr.engine_rows(common), first_day, preds, make_on_week(""), inactivity=True, periods_per_year=cr.PERIODS_PER_YEAR, deltas=deltas)
    week_index_of = {d: i for i, d in enumerate(weeks)}
    engines.run(cr.engine_rows(common), first_day, preds_pure, make_on_week("_pure"), inactivity=False, periods_per_year=cr.PERIODS_PER_YEAR, deltas=deltas_pure)
    for key, pr in preds_pure.items():
        if key in preds:
            preds[key]["glicko_pure"], preds[key]["openskill_pure"] = pr["glicko"], pr["openskill"]
    for key, d_ in deltas_pure.items():
        if key in deltas:
            deltas[key]["openskill_pure"] = d_["openskill"]
            if "glicko" in d_:
                deltas[key]["glicko_pure"] = d_["glicko"]

    def change(key, side):
        """This side's rating change (0 winner, 1 loser): per match for Elo and OpenSkill; for Glicko-2 the
        change over the match's week, since it rates a week's results together; for VRS the change across the
        whole event, on the team's last match there (VRS counts a result once the event is over)."""
        return {k: round(v[side], 1) for k, v in deltas.get(key, {}).items() if v[side] is not None}
    for p in list(hist):
        for w in list(hist[p]):
            if min(v for k, v in hist[p][w].items() if k != "elo_rating") > HISTORY_TOP:
                del hist[p][w]
        if not hist[p]:
            del hist[p]
    week_dates = [datetime.strptime(d, "%Y-%m-%d") for d in weeks]
    print(f"history: {len(weeks)} weeks from {weeks[0]} to {weeks[-1]}")

    lineups = Lineups(usable)

    # ---------------------------------------------------------------- ATP-style points, weekly (cs2_points.py)
    pt_results = cpts.event_results(data, lambda m, i: f"r{m['rosters'][i]}")
    points_hist = defaultdict(dict)  # rid -> week -> rank
    points_by_week = {}              # week -> {rid: points}
    for w, day in enumerate(week_dates):
        led = cpts.ledger(pt_results, (day - timedelta(days=1)).strftime("%Y-%m-%d"))  # events finished before that Monday
        points_by_week[w] = led
        rk_ = cpts.ranks(led)
        if day.weekday() == 0 and rk_:
            number_one["points"].append((w, min(rk_, key=rk_.get)))
        for rid, rk in rk_.items():
            if rk <= HISTORY_TOP:
                points_hist[rid][w] = rk
        if day in events_by_monday:
            event_stats(day, lambda _s, r, led=led: float(led.get(r, 0)), ["points"])
    # "more points wins" for every match: 1 if the winner had more points that Monday, 0 if fewer, 0.5 if equal;
    # and both teams' points ranks that Monday ([winner, loser], None if unranked), shown before each match
    pts_pred, pts_rank = {}, {}
    ranks_by_week = {}
    for m in played:
        w = bisect.bisect_right(week_dates, datetime.fromtimestamp(m["time"], timezone.utc).replace(tzinfo=None)) - 1
        if w < 0:
            continue
        led = points_by_week[w]
        if w not in ranks_by_week:
            ranks_by_week[w] = cpts.ranks(led)
        wr_, lr_ = m["rid"][m["winner"] - 1], m["rid"][2 - m["winner"]]
        pa_, pb_ = led.get(wr_, 0), led.get(lr_, 0)
        pts_pred[m["id"]] = 0.5 if pa_ == pb_ else (1.0 if pa_ > pb_ else 0.0)
        pts_rank[m["id"]] = [ranks_by_week[w].get(wr_), ranks_by_week[w].get(lr_)]
    # what each match was worth, like rounds in the ATP's live ranking: wins that lift a team's guaranteed placing
    # earn the difference, the rest comes with its last match there (cs2_points.match_points)
    per_match = cpts.match_points(data, lambda m, i: f"r{m['rosters'][i]}", as_of_date)
    for m in played:
        pair = [per_match.get((m["id"], m["rid"][m["winner"] - 1])), per_match.get((m["id"], m["rid"][2 - m["winner"]]))]
        if any(v is not None for v in pair):
            deltas.setdefault(m["id"], {})["points"] = tuple(pair)
    print(f"points: {len(pt_results)} scoring placings")

    # ---------------------------------------------------------------- Valve's official standings, weekly
    # Valve publishes on the first Monday of each month; each list stays in force until the next one.
    official_hist = defaultdict(dict)  # rid -> week -> rank
    official_by_week = {}              # week -> {rid: rank}
    files = []
    for f in glob.glob(os.path.join(args.valve, "live", "*", "standings_global_*.md")):
        files.append((os.path.basename(f)[len("standings_global_"):-3].replace("_", "-"), f))
    files.sort()
    published = []
    for day, f in files:
        ts = int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
        ranks_ = {}
        for o in ad.parse_valve_standings(f):
            rid = lineups.find(o["roster"], ts)
            if rid and rid not in ranks_:
                ranks_[rid] = o["rank"]
        published.append((datetime.strptime(day, "%Y-%m-%d"), day, ranks_))
    j = -1
    for w, day in enumerate(week_dates):
        while j + 1 < len(published) and published[j + 1][0] <= day:
            j += 1
        if j < 0:
            continue
        ranks_ = published[j][2]
        official_by_week[w] = ranks_
        if day.weekday() == 0 and ranks_:
            number_one["official"].append((w, min(ranks_, key=ranks_.get)))
        for rid, rk in ranks_.items():
            if rk <= HISTORY_TOP:
                official_hist[rid][w] = rk
    official_from = next((d for d, _f in files if datetime.strptime(d, "%Y-%m-%d") <= last_day), None)
    print(f"Valve standings: {len(published)} published lists, first {files[0][0] if files else None}")

    # ---------------------------------------------------------------- VRS, weekly (Valve's code on each Monday's data)
    vrs_hist = defaultdict(dict)
    vrs_pred = {}  # match id -> P(winner) from that week's Monday VRS
    vrs_weeks = 0
    vrs_snaps = []  # (monday time, {roster: points})
    if not args.no_vrs and os.path.isdir(os.path.join(args.valve, "model")):
        with tempfile.TemporaryDirectory() as tmp:
            for w, day in enumerate(week_dates):
                if day.weekday() != 0:
                    continue
                cutoff = day.replace(tzinfo=timezone.utc)
                vi = ad.valve_input(data, cutoff - timedelta(seconds=1))
                out = run_valve(args.valve, vi, tmp)
                ts = int(cutoff.timestamp())
                res = {}
                for v in out:
                    rid = lineups.find(v.get("players", []), ts)
                    if rid and rid not in res:
                        res[rid] = v
                vrs_weeks += 1
                vrs_snaps.append((ts, {r_: v_["points"] for r_, v_ in res.items()}))
                for m in played:
                    if ts <= m["time"] < ts + 7 * 86400:
                        a, b = m["rid"][m["winner"] - 1], m["rid"][2 - m["winner"]]
                        if a in res and b in res:
                            vrs_pred[m["id"]] = 1 / (1 + 10 ** (-G_VRS * (res[a]["points"] - res[b]["points"]) / 400))
                if day in events_by_monday:
                    event_stats(day, lambda _s, r: res[r]["points"] if r in res else 0.0, ["vrs"])
                if res:
                    number_one["vrs"].append((w, min(res, key=lambda r: res[r]["rank"])))
                for rid, v in res.items():
                    if v["rank"] <= HISTORY_TOP:
                        vrs_hist[rid][w] = v["rank"]
                    keep_max(peaks, "vrs", rid, v["points"], day)
        print(f"VRS history: {vrs_weeks} weeks")
        # VRS counts a result when the event is over: each team's change across the event, on its last match there
        now_pts = {r_: c_.get("vrs") for r_, c_ in current.items() if c_.get("vrs") is not None}
        ev_ch = engines.event_vrs_changes(((m["id"], m["event"], m["time"], m["rid"][m["winner"] - 1], m["rid"][2 - m["winner"]])
                                           for m in played), vrs_snaps, now_pts)
        for mid, pair in ev_ch.items():
            if mid in deltas:
                deltas[mid]["vrs"] = pair

    # ---------------------------------------------------------------- records per match, team facts
    record = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    recent = defaultdict(list)
    prior = Counter()
    upsets = {s_: [] for s_ in SKILL}
    match_days = defaultdict(list)
    season_year = as_of_date[:4]
    season_elo = defaultdict(float)  # Elo gained or lost in matches this calendar year
    # rounds from the maps of each match: [rounds won, lost, CT rounds won, CT rounds played, T won, T played,
    # maps won, maps lost], over all matches and this calendar year; and each map's [won, lost] in the last 12 months
    rounds = defaultdict(lambda: defaultdict(lambda: [0] * 8))
    map_pool = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    pool_from = (datetime.strptime(as_of_date, "%Y-%m-%d") - timedelta(days=365)).strftime("%Y-%m-%d")
    def count_rounds(m, day):
        for mp in m.get("maps") or []:
            name, s1, s2, sides, h1, h2 = mp
            for i, rid in enumerate(m["rid"]):
                mine, theirs = (s1, s2) if i == 0 else (s2, s1)
                hm, ht = (h1, h2) if i == 0 else (h2, h1)
                for bucket in ("all", f"year:{day[:4]}"):
                    r = rounds[rid][bucket]
                    r[0] += mine
                    r[1] += theirs
                    if mine != theirs:
                        r[6 if mine > theirs else 7] += 1
                    if sides and len(sides) == len(hm):
                        for k, sd in enumerate(sides):
                            side = sd if i == 0 else ("t" if sd == "c" else "c")
                            j = 2 if side == "c" else 4
                            r[j] += hm[k]
                            r[j + 1] += hm[k] + ht[k]
                if day >= pool_from and name and mine != theirs:
                    map_pool[rid][name][0 if mine > theirs else 1] += 1
    for m in played:
        wi = m["winner"] - 1
        wr, lr = m["rid"][wi], m["rid"][1 - wi]
        ev = events[m["event"]]
        day = datetime.fromtimestamp(m["time"], timezone.utc).strftime("%Y-%m-%d")
        pr = {k: v for k, v in preds.get(m["id"], {}).items() if v is not None}  # each system's chance for the winner
        if m["id"] in vrs_pred:
            pr["vrs"] = vrs_pred[m["id"]]
        if m["id"] in pts_pred:
            pr["points"] = pts_pred[m["id"]]  # 1 / 0 / 0.5: who had more points, not a probability
        sw, sl = m["teams"][wi]["score"], m["teams"][1 - wi]["score"]
        score = f"{sw}–{sl}" if isinstance(sw, int) and isinstance(sl, int) else ""
        for rid, won in ((wr, True), (lr, False)):
            rec = record[rid]
            for bucket in ("all", "lan:" + ("LAN" if m["lan"] else "Online"), f"tier:{m['tier']}", f"year:{day[:4]}"):
                rec[bucket][0 if won else 1] += 1
            opp = lr if won else wr
            recent[rid].append({"date": day, "event": ev["name"], "page": m["event"], "tier": m["tier"], "opp": opp,
                                "opp_name": ad.short_name(roster[opp].name), "won": won, **{("opp_" + k): v for k, v in ad.logo_fields(roster[opp].name, logo_have).items()},
                                "score": score if won else (f"{sl}–{sw}" if score else ""),
                                "p": {k: round(v if won else 1 - v, 3) for k, v in pr.items()}, "d": change(m["id"], 0 if won else 1),
                                **({"pk": pts_rank[m["id"]] if won else pts_rank[m["id"]][::-1]} if m["id"] in pts_rank else {})})
            if len(recent[rid]) > 30:
                recent[rid].pop(0)
            match_days[rid].append(day)
            if day[:4] == season_year:
                season_elo[rid] += change(m["id"], 0 if won else 1).get("elo", 0)
        count_rounds(m, day)
        # upsets: both teams with 20+ earlier matches (as for tennis) at S-, A- or B-tier main events, not their
        # qualifiers (tennis: tour level)
        if (pr and prior[wr] >= 20 and prior[lr] >= 20 and m["tier"] in TITLE_TIERS and not m.get("tiertype")
                and day >= history_from.strftime("%Y-%m-%d")):
            for system in SKILL:
                if system in pr:
                    upsets[system].append((pr[system], m["id"]))
        prior[wr] += 1
        prior[lr] += 1
    last_played = {rid: ds[-1] for rid, ds in match_days.items()}

    # ---------------------------------------------------------------- prediction table
    bt_from = last_day - timedelta(days=365)
    methods = ["elo", "glicko", "glicko_pure", "openskill", "openskill_pure", "vrs", "official", "points"]
    if not vrs_pred:
        methods.remove("vrs")
        print("prediction table: no VRS predictions this run; comparing the other methods only")
    tot = {m_: [0, 0.0, 0.0] for m_ in methods}
    used = 0
    for m in played:
        day = datetime.fromtimestamp(m["time"], timezone.utc).replace(tzinfo=None)
        if day < bt_from or m["id"] not in preds or "glicko_pure" not in preds[m["id"]]:
            continue
        if vrs_pred and m["id"] not in vrs_pred:
            continue
        w = bisect.bisect_right(week_dates, day) - 1
        offr = official_by_week.get(w, {})
        a, b = m["rid"][m["winner"] - 1], m["rid"][2 - m["winner"]]
        if a not in offr or b not in offr:
            continue
        used += 1
        probs = {k: preds[m["id"]][k] for k in ("elo", "glicko", "glicko_pure", "openskill", "openskill_pure")}
        probs["vrs"] = vrs_pred.get(m["id"])
        probs["official"] = 0.5 if offr[a] == offr[b] else (1.0 if offr[a] < offr[b] else 0.0)
        ptw = points_by_week.get(w, {})
        pa_, pb_ = ptw.get(a, 0), ptw.get(b, 0)  # "more points wins"; no points counts as 0
        probs["points"] = 0.5 if pa_ == pb_ else (1.0 if pa_ > pb_ else 0.0)
        for m_ in methods:
            q, t = probs[m_], tot[m_]
            t[0] += 1
            t[1] += 1 if q > 0.5 else (0.5 if q == 0.5 else 0)
            if m_ not in ("official", "points"):
                t[2] += -math.log(min(max(q, 1e-6), 1 - 1e-6))
    backtest = {"from": bt_from.strftime("%Y-%m-%d"), "to": as_of_date, "matches": used,
                "methods": {m_: {"accuracy": round(t[1] / t[0], 4) if t[0] else None,
                                 "log_loss": round(t[2] / t[0], 4) if t[0] and m_ not in ("official", "points") else None}
                            for m_, t in tot.items()}}
    print("prediction table:", used, "matches", {m_: v["accuracy"] for m_, v in backtest["methods"].items()})

    # ---------------------------------------------------------------- events page data
    def ev_sys(page):
        e = events[page]
        out = {}
        for system, st in ev_stats.get(page, {}).items():
            ps = [vrs_pred.get(i) if system == "vrs" else pts_pred.get(i) if system == "points" else preds.get(i, {}).get(system)
                  for i in e["match_ids"]]
            ps = [x for x in ps if x is not None]
            out[system] = {"field": round(st["field"], 1 if system.startswith("openskill") else 0), "favourite": person(st["fav"]),
                           "favourite_won": st["fav"] == e["champion"], "seed": st["seed"],
                           "upsets": sum(1 for x in ps if x < UPSET), "predicted": len(ps)}
        return out
    groups = defaultdict(list)
    for page in tracked:
        groups[series_key(page)].append(events[page])
    ev_out = []
    for key, eds in groups.items():
        eds.sort(key=lambda e: e["start"])
        latest = eds[-1]
        ev_out.append({
            "key": key, "name": common_name(eds), "tier": Counter(e["tier"] for e in eds).most_common(1)[0][0],
            "month": int(latest["start"][5:7]),
            "editions": [{"page": e["page"], "year": int(e["start"][:4]), "date": e["start"], "end": e["end"], "name": e["name"],
                          "tier": e["tier"], "valve": e["valve"], "lan": e["lan"], "pool": e["pool"], "teams": e["teams"],
                          "champion": person(e["champion"]) if e["champion"] else None,
                          "runner_up": person(e["runner_up"]) if e["runner_up"] else None, "score": e["score"],
                          "vrs_weight": vrs_stakes(e["pool"]) if e["pool"] else None, "status": e["status"],
                          "matches": len(e["match_ids"]), "sys": ev_sys(e["page"]),
                          "prizes": [{"place": x["place"], "team": ad.short_name(x["team"]), "prize": x["prize"]}
                                     for x in data.placements.get(e["page"], [])[:8]],
                          "liquipedia": "https://liquipedia.net/counterstrike/" + e["page"]} for e in reversed(eds)],
        })
    ev_out.sort(key=lambda t: (t["tier"], t["month"], t["name"]))

    # S- and A-tier main events on Liquipedia's calendar that have no matches yet (fetch_cs2.py gets them once a day):
    # the events page shows them at their real dates instead of guessing from last year
    soon = (datetime.strptime(as_of_date, "%Y-%m-%d") - timedelta(days=7)).strftime("%Y-%m-%d")
    upcoming = []
    for page, t in data.tournaments.items():
        start = t.get("start") or ""
        if (page in events or t.get("tier") not in TRACKED_TIERS or t.get("tiertype") or not re.fullmatch(r"\d{4}-\d\d-\d\d", start)
                or start < soon or start[5:] == "01-01"):
            continue
        upcoming.append({"key": series_key(page), "page": page, "name": t.get("name") or page.replace("_", " "), "start": start,
                         "end": t.get("end"), "tier": t["tier"], "valve": t.get("valve") or "", "lan": bool(t.get("lan")),
                         "pool": t.get("pool") or 0, "vrs_weight": vrs_stakes(t["pool"]) if t.get("pool") else None,
                         "liquipedia": "https://liquipedia.net/counterstrike/" + page})
    upcoming.sort(key=lambda u: (u["start"], u["tier"], u["name"]))
    print(f"upcoming events: {len(upcoming)}")

    # ---------------------------------------------------------------- titles
    titles, finals_lost = defaultdict(list), Counter()
    for page, e in events.items():
        # RMRs and Major qualifiers are qualifying stages, not trophies (they don't score points either)
        if (e["champion"] and e["tier"] in TITLE_TIERS and e["tiertype"] == ""
                and e["valve"] not in ("RMR Event", "Major Qualifier")):
            item = {"year": int(e["start"][:4]), "date": e["start"], "name": e["name"], "tier": e["tier"], "valve": e["valve"],
                    "key": series_key(page) if page in tracked else None, "page": page}
            titles[e["champion"]].append(item)
            finals_lost[e["runner_up"]] += 1

    # ---------------------------------------------------------------- records, per window
    def days_out(rid, w):
        day = weeks[w]
        prev = [d for d in match_days[rid] if d < day]
        return (datetime.strptime(day, "%Y-%m-%d") - datetime.strptime(prev[-1], "%Y-%m-%d")).days if prev else None

    linked = set(current)

    def P(rid):
        linked.add(rid)
        return person(rid)

    # the name each lineup played under, by date (a lineup keeps its id through org changes, Valve's rule)
    names_of = defaultdict(list)
    for m in played:
        d_ = datetime.fromtimestamp(m["time"], timezone.utc).strftime("%Y-%m-%d")
        for i, r in enumerate(m["rid"]):
            names_of[r].append((d_, m["teams"][i].get("name") or ""))
    for v_ in names_of.values():
        v_.sort()
    PEAK_MIN_MATCHES = 40

    def name_at(rid, day):
        """The name the lineup played under on `day` (its last match up to then, else its first after)."""
        lst = names_of.get(rid)
        if not lst:
            return None
        i = bisect.bisect_right(lst, (day, "\uffff")) - 1
        return (lst[i] if i >= 0 else lst[0])[1] or None

    def records_for(win, start):
        first_w = next((i for i, d in enumerate(week_dates) if d >= start), len(weeks))

        def top_peaks(system, n=15):
            # lineups with PEAK_MIN_MATCHES+ matches only (a hot streak of a few weeks isn't an all-time peak), each
            # under the name it played under that week: Gambit's 2021 peak is Gambit's, though the lineup is Cloud9 now.
            # Skill models rank by distance above the field (see peaks_adj); VRS by points (already relative)
            store = peaks_adj[win][system] if system in peaks_adj[win] else {r: (v, d, v) for r, (v, d) in peaks[win][system].items()}
            rows_ = sorted(((r, x) for r, x in store.items() if len(names_of.get(r, ())) >= PEAK_MIN_MATCHES),
                           key=lambda kv: (-kv[1][0], kv[0]))[:n]
            dec = 1 if system.startswith("openskill") else None
            out_ = []
            for r, (above, d, v) in rows_:
                e = {k: x for k, x in P(r).items() if k not in ("org", "logo")}
                nm = name_at(r, d.strftime("%Y-%m-%d"))
                if nm:
                    e.update(name=ad.short_name(nm), full=nm, **ad.logo_fields(nm, logo_have))
                else:
                    e.update({k: x for k, x in P(r).items() if k in ("org", "logo")})
                out_.append({**e, "value": round(v, dec), "date": d.strftime("%Y-%m-%d"),
                             **({"above": round(above, dec)} if system in peaks_adj[win] else {})})
            return out_

        def era(r, d):
            """A lineup as it was named on day d (and that org's logo)."""
            e = {k: x for k, x in P(r).items() if k not in ("org", "logo")}
            nm = name_at(r, d.strftime("%Y-%m-%d"))
            if nm:
                e.update(name=ad.short_name(nm), full=nm, **ad.logo_fields(nm, logo_have))
            return e

        def top_dominance(system, n=15):
            rows_ = sorted(((r, x) for r, x in dominance[win][system].items() if len(names_of.get(r, ())) >= PEAK_MIN_MATCHES),
                           key=lambda kv: (-kv[1][0], kv[0]))[:n]
            dec = 1 if system.startswith("openskill") else 0
            return [{**era(r, d), "value": round(lead, dec) if dec else round(lead), "date": d.strftime("%Y-%m-%d"),
                     "second": {k: x for k, x in era(s2, d).items() if k in ("id", "name", "full", "org", "logo")}}
                    for r, (lead, d, s2) in rows_]

        no1 = {}
        for system, series in number_one.items():
            if system == "official":
                continue
            stats = weeks_at_one(sorted(x for x in series if x[0] >= first_w))
            rows_ = sorted(stats.items(), key=lambda kv: (-kv[1][0], -kv[1][1], kv[0]))[:10]
            if rows_:
                no1[system] = [{**era(r, datetime.strptime(weeks[z], "%Y-%m-%d")), "weeks": t, "longest": b_, "from": weeks[a_], "to": weeks[z]}
                               for r, (t, b_, a_, z) in rows_]

        def upset_rows(system):
            rows_ = sorted((u for u in upsets[system] if datetime.fromtimestamp(by_id[u[1]]["time"], timezone.utc).replace(tzinfo=None) >= start),
                           key=lambda u: (u[0], u[1]))[:20]
            out = []
            for p, mid in rows_:
                m = by_id[mid]
                wi = m["winner"] - 1
                sw, sl = m["teams"][wi]["score"], m["teams"][1 - wi]["score"]
                out.append({"winner": P(m["rid"][wi]), "loser": P(m["rid"][1 - wi]), "p": round(p, 3),
                            "date": datetime.fromtimestamp(m["time"], timezone.utc).strftime("%Y-%m-%d"),
                            "event": events[m["event"]]["name"], "tier": m["tier"], "valve": events[m["event"]].get("valve") or "",
                            "lan": bool(m.get("lan")),
                            "score": f"{sw}–{sl}" if isinstance(sw, int) and isinstance(sl, int) else ""})
            return out

        def rise_rows(system, n=15):
            rows_ = sorted(rises[win][system].items(), key=lambda kv: (-kv[1][0], kv[0]))[:n]
            return [{**P(r), "gain": round(g, 1 if system.startswith("openskill") else 0), "week": d.strftime("%Y-%m-%d")}
                    for r, (g, d) in rows_]

        gaps = {s_: {} for s_ in SKILL + ("vrs",)}
        for rid in sorted(set(hist) | set(vrs_hist)):
            for w, off in official_hist[rid].items():
                if w < first_w:
                    continue
                h = hist[rid].get(w, {})
                sys_ranks = {s_: h.get(s_) for s_ in SKILL}
                sys_ranks["vrs"] = vrs_hist[rid].get(w)
                for system, rk in sys_ranks.items():
                    if rk is None or min(rk, off) > 10:
                        continue
                    gap = off - rk
                    if rid not in gaps[system] or abs(gap) > abs(gaps[system][rid][0]):
                        gaps[system][rid] = (gap, rk, off, w)
        gap_rows = {system: [{**P(r), "system_rank": rk, "official_rank": off, "week": weeks[w], "days_out": days_out(r, w)}
                             for r, (g, rk, off, w) in sorted(d.items(), key=lambda kv: (-abs(kv[1][0]), kv[0]))[:15]]
                    for system, d in gaps.items() if d}
        return {"from": weeks[first_w] if first_w < len(weeks) else None, "weeks_at_1": no1,
                "peaks": {s_: top_peaks(s_) for s_ in SKILL + ("vrs",) if peaks_adj[win].get(s_) or (s_ == "vrs" and peaks[win][s_])},
                "dominance": {s_: top_dominance(s_) for s_ in SKILL if dominance[win][s_]},
                "upsets": {s_: upset_rows(s_) for s_ in SKILL}, "rises": {s_: rise_rows(s_) for s_ in SKILL},
                "disagreements": gap_rows}

    records = {
        "period": {"matches_from": first_day.strftime("%Y-%m-%d"), "history_from": weeks[0], "to": weeks[-1],
                   "vrs_from": weeks[min(number_one["vrs"])[0]] if number_one.get("vrs") else None,
                   "official_from": official_from},
        "inactivity": {"reset_years": INACTIVE_RESET_YEARS},
        "windows": {win: records_for(win, start) for win, start in WINDOWS.items()},
    }
    for t in ev_out:
        for e in t["editions"]:
            for k in ("champion", "runner_up"):
                if e[k]:
                    linked.add(e[k]["id"])
            for s in e["sys"].values():
                linked.add(s["favourite"]["id"])

    # ---------------------------------------------------------------- prize money, this season
    prize_all, prize_season = Counter(), Counter()
    for rid, day, usd, _page in cpts.prize_money(data, lambda m, i: f"r{m['rosters'][i]}"):
        prize_all[rid] += usd
        if day[:4] == season_year:
            prize_season[rid] += usd
    points_new_year = cpts.ledger(pt_results, f"{int(season_year) - 1}-12-31")

    # ---------------------------------------------------------------- profiles
    # every team the site links to, plus every roster with 15+ matches since the history starts
    since = Counter()
    for m in played:
        if datetime.fromtimestamp(m["time"], timezone.utc).replace(tzinfo=None) >= history_from:
            for r in m["rid"]:
                since[r] += 1
    profile_ids = linked | {r for r, n in since.items() if n >= cr.MIN_MATCHES}
    os.makedirs(os.path.join(args.out, "teams"), exist_ok=True)
    for old in glob.glob(os.path.join(args.out, "teams", "*.json")):
        os.remove(old)
    index = []
    for rid in sorted(profile_ids):
        r = roster.get(rid)
        if r is None:
            continue
        allw = sorted(set(hist[rid]) | set(official_hist[rid]) | set(vrs_hist[rid]) | set(points_hist[rid]))

        def hrow(w):
            h = hist[rid].get(w, {})
            return [w, h.get("elo"), h.get("glicko"), h.get("openskill"), h.get("elo_rating"), vrs_hist[rid].get(w),
                    official_hist[rid].get(w), h.get("glicko_pure"), h.get("openskill_pure"), points_hist[rid].get(w)]
        series = [hrow(w) for w in allw]
        cur = current.get(rid, {})
        peak = peaks["all"]["elo"].get(rid)
        best = {s: min((row[i] for row in series if row[i]), default=None)
                for s, i in (("elo", 1), ("glicko", 2), ("openskill", 3), ("vrs", 5), ("official", 6), ("glicko_pure", 7), ("openskill_pure", 8), ("points", 9))}
        flags = [ad.countries.iso(data.flags.get(x)) for x in r.players]
        names = [n for n, _c in sorted(r.names_seen.items(), key=lambda kv: -kv[1])]
        prof = {
            **person(rid), "players": r.players, "flags": flags, "names": names,
            "liquipedia": "https://liquipedia.net/counterstrike/" + r.name.replace(" ", "_"), "org": ad.org_slug(r.name),
            "current": {k: cur.get(k) for k in ("elo", "glicko", "glicko_rd", "openskill", "openskill_sigma", "vrs",
                                                 "glicko_pure", "glicko_rd_pure", "openskill_pure", "openskill_sigma_pure",
                                                 "official_rank", "official_points", "points", "points_live", "ranks",
                                                 "last_match", "region")},
            "prize": prize_all.get(rid, 0),
            # [rounds won, lost, CT won, CT played, T won, T played, maps won, maps lost]; maps in the last 12 months
            "rounds": {k: v for k, v in rounds[rid].items() if k in ("all", f"year:{season_year}")},
            "map_pool": sorted(([n, w, l] for n, (w, l) in map_pool[rid].items()), key=lambda x: (-(x[1] + x[2]), x[0])),
            # this calendar year so far, like the ATP's "YTD"
            "season": {"year": int(season_year), "record": record[rid].get(f"year:{season_year}", [0, 0]),
                       "titles": sum(1 for t in titles[rid] if str(t["year"]) == season_year),
                       "prize": prize_season.get(rid, 0), "elo": round(season_elo.get(rid, 0)),
                       "points": (cur.get("points") or 0) - points_new_year.get(rid, 0)},
            "last_match": last_played.get(rid), "matches": r.matches,
            "peak_elo": {"value": round(peak[0]), "date": peak[1].strftime("%Y-%m-%d")} if peak else None,
            "best_rank": best,
            # [week, elo_rank, glicko_rank, openskill_rank, elo_rating, vrs_rank, official_rank, glicko_pure_rank, openskill_pure_rank, points_rank]
            "history": series,
            "titles": sorted(titles[rid], key=lambda t: t["date"], reverse=True), "finals_lost": finals_lost[rid],
            "record": {k: v for k, v in record[rid].items()},
            "recent": list(reversed(recent[rid][-20:])),
        }
        with open(os.path.join(args.out, "teams", f"{rid}.json"), "w", encoding="utf-8") as fh:
            json.dump(prof, fh, ensure_ascii=False, separators=(",", ":"))
        index.append({**person(rid), "official": cur.get("official_rank"), "elo_rank": (cur.get("ranks") or {}).get("elo"),
                      "players": r.players, "titles": len(titles[rid]),
                      # when this roster played: older rosters of the same organisation are told apart by these
                      "first": match_days[rid][0] if match_days.get(rid) else None, "last": last_played.get(rid)})
    has_profile = {x["id"] for x in index}
    for rid in list(recent):
        for x in recent[rid]:
            x["opp_link"] = x["opp"] in has_profile
    # rewrite recent-match links now that the profile set is known (opponents without a profile are shown unlinked)
    for x in index:
        path = os.path.join(args.out, "teams", f"{x['id']}.json")
        with open(path, encoding="utf-8") as fh:
            prof = json.load(fh)
        prof["recent"] = list(reversed(recent[x["id"]][-20:]))
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(prof, fh, ensure_ascii=False, separators=(",", ":"))
    index.sort(key=lambda p: (p["official"] or 9999, p["elo_rank"] or 9999, p["name"]))

    def dump(name, obj):
        with open(os.path.join(args.out, name), "w", encoding="utf-8") as fh:
            json.dump(obj, fh, ensure_ascii=False, separators=(",", ":"))

    # ---------------------------------------------------------------- every match of each listed edition (event pages)
    # One file per edition, loaded when someone opens that edition: teams as named at the time, linked to the roster's
    # page when it has one, and each system's pre-match chance for the team that won.
    by_id = {m["id"]: m for m in played}
    os.makedirs(os.path.join(args.out, "events"), exist_ok=True)
    for old in glob.glob(os.path.join(args.out, "events", "*.json")):
        os.remove(old)
    n_files = 0
    for series in ev_out:
        for ed in series["editions"]:
            rows = []
            for mid in events[ed["page"]]["match_ids"]:
                m = by_id.get(mid)
                if not m:
                    continue
                probs = {k: round(v, 3) for k, v in (preds.get(mid) or {}).items() if k in SKILL and v is not None}
                if mid in vrs_pred:
                    probs["vrs"] = round(vrs_pred[mid], 3)
                if mid in pts_pred:
                    probs["points"] = pts_pred[mid]
                sides = [{"id": rid, "name": ad.short_name(t["name"]) or person(rid)["name"], "score": t["score"],
                          "link": rid in has_profile, "d": change(mid, 0 if i == m["winner"] - 1 else 1)}
                         for i, (rid, t) in enumerate(zip(m["rid"], m["teams"]))]
                row = {"time": m["time"], "bo": m["bestof"], "winner": m["winner"], "teams": sides, "p": probs}
                if mid in pts_rank:  # points ranks that week, in side order
                    row["pk"] = pts_rank[mid] if m["winner"] == 1 else pts_rank[mid][::-1]
                rows.append(row)
            ed["mfile"] = re.sub(r"[^A-Za-z0-9_-]+", "_", ed["page"])
            dump(os.path.join("events", ed["mfile"] + ".json"), {"page": ed["page"], "name": ed["name"], "matches": rows})
            n_files += 1
    print(f"event matches: {n_files} editions")

    dump("teams_index.json", index)
    dump("records.json", records)
    dump("events.json", {"as_of": as_of_date, "series": ev_out, "upcoming": upcoming})
    dump("history_meta.json", {"weeks": weeks, "matches_from": first_day.strftime("%Y-%m-%d"), "matches_to": as_of_date,
                               "official_from": official_from})
    dump("backtest.json", backtest)
    listed = set(current)
    pairs, ev_names = defaultdict(list), {}
    for m in played:
        wi = m["winner"] - 1
        w_, l_ = m["rid"][wi], m["rid"][1 - wi]
        if w_ in listed and l_ in listed:
            a_, b_ = sorted((w_, l_))
            sw, sl = m["teams"][wi]["score"], m["teams"][1 - wi]["score"]
            pairs[a_ + "|" + b_].append([datetime.fromtimestamp(m["time"], timezone.utc).strftime("%Y-%m-%d"), m["event"],
                                         0 if w_ == a_ else 1, f"{sw}–{sl}" if isinstance(sw, int) and isinstance(sl, int) else ""])
            e = events[m["event"]]
            ev_names[m["event"]] = [e["name"], e["tier"], series_key(m["event"]) if m["event"] in tracked else None]
    dump("h2h.json", {"events": ev_names, "pairs": pairs})
    print(f"h2h: {len(pairs)} pairs, {sum(len(v) for v in pairs.values())} meetings")

    # the head-to-head widget's default match-up: the best-ranked scheduled match still to come at an S-tier event (then
    # an A-tier one between two top-20 teams), else #1 against #2. "Best-ranked": both teams' ranks added up
    # (#3 v #4 beats #1 v #13); on a tie, the match with the highest-ranked team in it. Ranks come from whichever system
    # predicted the last 12 months best (lowest log loss in the prediction table), not Valve's official standings,
    # which only change about once a month; Valve's ranking is the fallback if there's no prediction table.
    SYSTEM_LABEL = {"elo": "Elo", "glicko": "Glicko-2", "glicko_pure": "Glicko-2", "openskill": "OpenSkill",
                    "openskill_pure": "OpenSkill", "vrs": "VRS"}
    scored = [(v["log_loss"], m_) for m_, v in backtest["methods"].items() if v.get("log_loss") is not None and m_ in SYSTEM_LABEL]
    pick_by = min(scored)[1] if scored else None
    latest_of = {}
    for rid in current:
        r = roster.get(rid)
        if r and (r.name.lower() not in latest_of or (last_played.get(rid) or "") > (last_played.get(latest_of[r.name.lower()]) or "")):
            latest_of[r.name.lower()] = rid
    def vrank(rid):
        cur_ = current.get(rid, {})
        return ((cur_.get("ranks") or {}).get(pick_by) if pick_by else cur_.get("official_rank")) or 999
    try:
        with open(os.path.join(args.data, "scheduled.json"), encoding="utf-8") as fh:
            scheduled = json.load(fh)
    except (OSError, ValueError):
        scheduled = []
    picks = []
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    for sm in scheduled:
        if sm["date"] < now:
            continue  # started or played since the schedule was fetched
        ids = [latest_of.get(t["name"].lower()) for t in sm["teams"]]
        if None in ids or ids[0] == ids[1] or sm.get("tiertype") or sm["tier"] not in ("1", "2"):
            continue
        ranks_ = sorted(vrank(i) for i in ids)
        if sm["tier"] == "2" and ranks_[1] > 20:
            continue
        picks.append((sm["tier"], sum(ranks_), ranks_[0], sm["date"], ids, sm))
    if picks:
        *_rest, ids, sm = min(picks, key=lambda x: x[:4])
        featured = {"a": ids[0], "b": ids[1], "event": sm["event_name"], "page": sm["event"], "tier": sm["tier"],
                    "date": sm["date"], "bestof": sm.get("bestof")}
    else:
        top = sorted((r for r in current if vrank(r) < 999), key=vrank)[:2]
        featured = {"a": top[0], "b": top[1], "event": None} if len(top) == 2 else None
    if featured:
        featured["by"] = SYSTEM_LABEL.get(pick_by, "Valve")
    dump("featured.json", featured)
    print(f"featured match-up: {featured}")

    # head-to-head between organisations, across all their rosters: one file per organisation of a listed roster
    # (h2h/<org>.json), so a page loads only the two it compares. A meeting: [date, event page, 1 if this org won,
    # score from this org's side, this org's roster, the opponent's roster, rounds won, rounds lost, maps won, maps
    # lost (from the maps; 0s where the maps aren't known)]
    orgs = {ad.org_slug(roster[r].name) for r in has_profile if r in roster}
    by_org, org_name = defaultdict(lambda: defaultdict(list)), {}
    for m in played:
        wi = m["winner"] - 1
        sides = [(ad.org_slug(roster[r].name), r) for r in m["rid"]]
        if sides[0][0] == sides[1][0] or not ({sides[0][0], sides[1][0]} & orgs):
            continue
        day = datetime.fromtimestamp(m["time"], timezone.utc).strftime("%Y-%m-%d")
        s0, s1 = m["teams"][0]["score"], m["teams"][1]["score"]
        for i in (0, 1):
            (me, my_r), (them, their_r) = sides[i], sides[1 - i]
            org_name[me] = roster[my_r].name
            if me in orgs:
                sc = f"{(s0, s1)[i]}–{(s0, s1)[1 - i]}" if isinstance(s0, int) and isinstance(s1, int) else ""
                rw_ = sum(mp[1] if i == 0 else mp[2] for mp in m.get("maps") or [])
                rl_ = sum(mp[2] if i == 0 else mp[1] for mp in m.get("maps") or [])
                mw_ = sum(1 for mp in m.get("maps") or [] if (mp[1] > mp[2]) == (i == 0) and mp[1] != mp[2])
                ml_ = sum(1 for mp in m.get("maps") or [] if mp[1] != mp[2]) - mw_
                by_org[me][them].append([day, m["event"], 1 if wi == i else 0, sc, my_r, their_r, rw_, rl_, mw_, ml_])
        e = events[m["event"]]
        ev_names[m["event"]] = [e["name"], e["tier"], series_key(m["event"]) if m["event"] in tracked else None]
    os.makedirs(os.path.join(args.out, "h2h"), exist_ok=True)
    for old in glob.glob(os.path.join(args.out, "h2h", "*.json")):
        os.remove(old)
    for org, vs in by_org.items():
        evs = {e for ms in vs.values() for x in ms for e in [x[1]]}
        dump(os.path.join("h2h", org + ".json"), {"org": org_name.get(org, org), "names": {o: org_name.get(o, o) for o in vs},
                                                  "vs": vs, "events": {e: ev_names[e] for e in evs}})
    print(f"h2h by organisation: {len(by_org)} files")
    print(f"profiles {len(index)}, event series {len(ev_out)} ({sum(len(t['editions']) for t in ev_out)} editions)")


if __name__ == "__main__":
    main()
