#!/usr/bin/env python

"""Create a yearly "wrapped" style HTML report of the tracked Lutris playtime.

Reads the CSV files written by `track_lutris_playtime.py`.
Each file holds the cumulative playtime of one game per recording date,
so the difference between two consecutive rows
is attributed to the date of the earlier row.
After a gap in the recordings (machine turned off),
the playtime of the whole gap lands on the last recorded day before it.
"""

import argparse
import csv
import datetime as dt
import html
import re
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Callable, NamedTuple

DATA_PATH = Path(__file__).parent / "data"
LAUNCHER_PATTERN = re.compile(r"\((?:launcher|hoyoplay)\)$", re.IGNORECASE)
# Launching a game counts as playtime in Lutris even when it is closed right away.
MIN_PLAY_HOURS = 1 / 60
TOP_GAME_COUNT = 7

# Dark categorical palette, in this fixed order (validated for CVD separation).
SERIES_COLORS = ["#338ced", "#e76624", "#00a888", "#d28e05", "#e24d8b", "#0aac23", "#9887ef"]
OTHER_COLOR = "#6b6b6b"
# Sequential ramp for the calendar heatmap, from "no play" to "a lot".
HEAT_COLORS = ["#2a2a2a", "#0f4a96", "#1b64be", "#257de0", "#519ced", "#9dc8f7"]
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


@dataclass
class Game:
    name: str
    first_seen: dt.date
    daily: dict[dt.date, float] = field(default_factory=lambda: defaultdict(float))


@dataclass
class Record:
    date: dt.date
    hours: float


# --- Loading ----------------------------------------------------------------


def read_records(path: Path) -> list[Record]:
    with path.open(newline="") as f:
        return [Record(dt.date.fromisoformat(row["date"]), float(row["playtime"])) for row in csv.DictReader(f)]


def load_games() -> tuple[list[Game], list[dt.date]]:
    """Return all non-launcher games and the sorted list of all recording dates."""
    records_by_name = {}
    for path in sorted(DATA_PATH.glob("*.csv")):
        name = path.stem.split("_", 1)[1]
        if LAUNCHER_PATTERN.search(name):
            continue
        if records := read_records(path):
            records_by_name[name] = records

    record_dates = sorted({record.date for records in records_by_name.values() for record in records})
    tracking_start = record_dates[0]

    games = []
    for name, records in records_by_name.items():
        game = Game(name, records[0].date)
        # A game added after tracking started was first played on the day it appeared.
        if game.first_seen > tracking_start:
            game.daily[game.first_seen] += records[0].hours
        for previous, current in pairwise(records):
            if (delta := current.hours - previous.hours) > 0:
                game.daily[previous.date] += delta
        games.append(game)
    return games, record_dates


# --- Statistics -------------------------------------------------------------


@dataclass
class YearStats:
    year: int
    start: dt.date
    end: dt.date
    hours_by_game: dict[str, float]  # sorted descending, only played games
    daily: dict[dt.date, dict[str, float]]  # only days with play

    @property
    def total(self) -> float:
        return sum(self.hours_by_game.values())

    @property
    def ranking(self) -> list[str]:
        return list(self.hours_by_game)

    def day_total(self, day: dt.date) -> float:
        return sum(self.daily.get(day, {}).values())


def year_stats(games: list[Game], year: int, last_record: dt.date) -> YearStats:
    start = dt.date(year, 1, 1)
    end = min(dt.date(year, 12, 31), last_record)
    daily: dict[dt.date, dict[str, float]] = defaultdict(dict)
    hours_by_game: dict[str, float] = defaultdict(float)
    for game in games:
        for day, hours in game.daily.items():
            if day.year != year or hours < MIN_PLAY_HOURS:
                continue
            daily[day][game.name] = hours
            hours_by_game[game.name] += hours
    ranked = dict(sorted(hours_by_game.items(), key=lambda item: item[1], reverse=True))
    return YearStats(year, start, end, ranked, dict(daily))


def days_in(start: dt.date, end: dt.date) -> list[dt.date]:
    return [start + dt.timedelta(days=offset) for offset in range((end - start).days + 1)]


class Run(NamedTuple):
    length: int
    first: dt.date
    last: dt.date


def longest_run(days: list[dt.date], predicate: Callable[[dt.date], bool]) -> Run | None:
    """Return the longest run of consecutive days matching `predicate`."""
    best = None
    run_start, run_length = days[0], 0
    for day in days:
        if not predicate(day):
            run_length = 0
            continue
        if run_length == 0:
            run_start = day
        run_length += 1
        if best is None or run_length > best.length:
            best = Run(run_length, run_start, day)
    return best


def recorded_span(day: dt.date, record_dates: list[dt.date]) -> int:
    """Number of days whose playtime is attributed to `day` because of recording gaps."""
    later = [d for d in record_dates if d > day]
    return (later[0] - day).days if later else 1


# --- Formatting -------------------------------------------------------------


def fmt_hours(hours: float) -> str:
    if hours < 1:
        return f"{round(hours * 60)} min"
    if hours < 10:
        return f"{hours:.1f} h"
    return f"{hours:,.0f} h"


def fmt_date(day: dt.date) -> str:
    return f"{MONTHS[day.month - 1]} {day.day}"


def fmt_range(first: dt.date, last: dt.date) -> str:
    return fmt_date(first) if first == last else f"{fmt_date(first)} - {fmt_date(last)}"


def esc(text: str) -> str:
    return html.escape(text, quote=True)


class Colors:
    """Assigns each game a fixed color by its rank in the report year."""

    def __init__(self, ranking: list[str]):
        self.top = ranking[:TOP_GAME_COUNT]

    def __call__(self, name: str) -> str:
        return SERIES_COLORS[self.top.index(name)] if name in self.top else OTHER_COLOR

    def group(self, hours_by_game: dict[str, float]) -> dict[str, float]:
        """Fold games outside the top into "Other"."""
        grouped = {name: hours_by_game.get(name, 0.0) for name in self.top}
        grouped["Other"] = sum(hours for name, hours in hours_by_game.items() if name not in self.top)
        return {name: hours for name, hours in grouped.items() if hours > 0}


def slide(title: str, body: str, kicker: str = "") -> str:
    kicker_html = f'<p class="kicker">{esc(kicker)}</p>' if kicker else ""
    return f'<section class="slide">{kicker_html}<h2>{esc(title)}</h2>{body}</section>'


def stat_tiles(tiles: list[tuple[str, str, str]]) -> str:
    items = "".join(
        f'<div class="tile"><div class="value">{esc(value)}</div>'
        f'<div class="label">{esc(label)}</div><div class="note">{esc(note)}</div></div>'
        for value, label, note in tiles
    )
    return f'<div class="tiles">{items}</div>'


def swatch(color: str) -> str:
    return f'<span class="swatch" style="background:{color}"></span>'


def legend(names: list[str], colors: Colors) -> str:
    items = "".join(f"<li>{swatch(colors(name))}{esc(name)}</li>" for name in names)
    return f'<ul class="legend">{items}</ul>'


def nice_max(value: float) -> float:
    for step in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500):
        if value <= step * 4:
            return step * 4
    return value


# --- Sections ---------------------------------------------------------------


def intro_section(stats: YearStats, games: list[Game], record_dates: list[dt.date]) -> str:
    play_days = len(stats.daily)
    tracked_days = (stats.end - stats.start).days + 1
    new_games = [game.name for game in games if game.first_seen.year == stats.year and game.first_seen > record_dates[0]]
    tiles = [
        (f"{stats.total / 24:.1f} days", "spent gaming", "around the clock"),
        (str(play_days), "days with gaming", f"{play_days / tracked_days:.0%} of {tracked_days} days"),
        (str(len(stats.hours_by_game)), "games played", f"{len(new_games)} of them new" if new_games else "no new ones"),
        (fmt_hours(stats.total / play_days), "per gaming day", f"{fmt_hours(stats.total / tracked_days)} per day overall"),
    ]
    period = "" if stats.end.month == 12 and stats.end.day == 31 else f"until {fmt_date(stats.end)}"
    body = f'<p class="hero">{fmt_hours(stats.total)}</p>' + stat_tiles(tiles)
    return slide(f"Your {stats.year} in games", body, kicker=period or "Lutris Wrapped")


def ranking_section(stats: YearStats, colors: Colors) -> str:
    top_hours = next(iter(stats.hours_by_game.values()))
    rows = []
    for rank, (name, hours) in enumerate(stats.hours_by_game.items(), start=1):
        width = hours / top_hours * 100
        rows.append(
            f'<tr><td class="rank">{rank}</td><td>{swatch(colors(name))}{esc(name)}</td>'
            f'<td class="bar-cell"><div class="bar" style="width:{width:.1f}%;background:{colors(name)}"></div></td>'
            f'<td class="num">{fmt_hours(hours)}</td><td class="num muted">{hours / stats.total:.0%}</td></tr>'
        )
    top = stats.ranking[0]
    body = (
        f'<p class="lead"><strong>{esc(top)}</strong> took {stats.hours_by_game[top] / stats.total:.0%} of your time.</p>'
        f'<table class="ranking">{"".join(rows)}</table>'
    )
    return slide("Your top games", body)


def new_games_section(stats: YearStats, games: list[Game], record_dates: list[dt.date]) -> str:
    new_games = sorted(
        (game for game in games if game.first_seen.year == stats.year and game.first_seen > record_dates[0]),
        key=lambda game: game.first_seen,
    )
    if not new_games:
        return ""
    items = "".join(
        f"<li><strong>{esc(game.name)}</strong> <span class='muted'>since {fmt_date(game.first_seen)}, "
        f"{fmt_hours(stats.hours_by_game.get(game.name, 0))} this year</span></li>"
        for game in new_games
    )
    return slide("New in your library", f'<ul class="plain">{items}</ul>')


def monthly_chart(stats: YearStats, colors: Colors) -> str:
    monthly: list[dict[str, float]] = [defaultdict(float) for _ in range(12)]
    for day, hours_by_game in stats.daily.items():
        for name, hours in hours_by_game.items():
            monthly[day.month - 1][name] += hours
    grouped = [colors.group(month) for month in monthly]
    y_max = nice_max(max((sum(month.values()) for month in grouped), default=1))

    width, height, left, bottom, top = 720, 300, 44, 24, 10
    plot_height = height - bottom - top
    slot = (width - left) / 12
    bar_width = slot * 0.62
    parts = []
    for tick in range(5):
        value = y_max * tick / 4
        y = top + plot_height - value / y_max * plot_height
        parts.append(f'<line class="grid" x1="{left}" x2="{width}" y1="{y:.1f}" y2="{y:.1f}"/>')
        parts.append(f'<text class="axis" x="{left - 8}" y="{y + 4:.1f}" text-anchor="end">{value:g}</text>')
    for index, month in enumerate(grouped):
        x = left + index * slot + (slot - bar_width) / 2
        y = top + plot_height
        for name, hours in month.items():
            segment = hours / y_max * plot_height
            # 2px gap between stacked segments keeps adjacent colors apart.
            drawn = max(segment - 2, 1)
            y -= segment
            parts.append(
                f'<rect x="{x:.1f}" y="{y + 2:.1f}" width="{bar_width:.1f}" height="{drawn:.1f}" rx="2" '
                f'fill="{colors(name)}"><title>{MONTHS[index]}: {esc(name)} {fmt_hours(hours)}</title></rect>'
            )
        total = sum(month.values())
        hit_title = f"{MONTHS[index]}: {fmt_hours(total)} total"
        parts.append(
            f'<rect class="hit" x="{left + index * slot:.1f}" y="{top}" width="{slot:.1f}" height="{y - top:.1f}">'
            f"<title>{hit_title}</title></rect>"
        )
        parts.append(
            f'<text class="axis" x="{left + index * slot + slot / 2:.1f}" y="{height - 6}" '
            f'text-anchor="middle">{MONTHS[index]}</text>'
        )
    names = list(dict.fromkeys(name for month in grouped for name in month))
    return f'<svg viewBox="0 0 {width} {height}" class="chart">{"".join(parts)}</svg>' + legend(names, colors)


def game_of_the_month(stats: YearStats) -> str:
    monthly: list[dict[str, float]] = [defaultdict(float) for _ in range(12)]
    for day, hours_by_game in stats.daily.items():
        for name, hours in hours_by_game.items():
            monthly[day.month - 1][name] += hours
    items = []
    for index, month in enumerate(monthly):
        if not month:
            continue
        name, hours = max(month.items(), key=lambda item: item[1])
        items.append(f"<li><span class='muted'>{MONTHS[index]}</span> {esc(name)} <span class='muted'>{fmt_hours(hours)}</span></li>")
    return f'<h3>Game of the month</h3><ul class="months">{"".join(items)}</ul>'


def months_section(stats: YearStats, colors: Colors) -> str:
    busiest_month = max(range(1, 13), key=lambda month: sum(stats.day_total(day) for day in stats.daily if day.month == month))
    month_hours = sum(stats.day_total(day) for day in stats.daily if day.month == busiest_month)
    body = (
        f'<p class="lead">Your busiest month was <strong>{dt.date(stats.year, busiest_month, 1):%B}</strong> '
        f"with {fmt_hours(month_hours)}.</p>" + monthly_chart(stats, colors) + game_of_the_month(stats)
    )
    return slide("Month by month", body, kicker="hours per month")


def heat_level(hours: float, max_hours: float) -> int:
    if hours < MIN_PLAY_HOURS:
        return 0
    return 1 + min(int(hours / max_hours * (len(HEAT_COLORS) - 1)), len(HEAT_COLORS) - 2)


def calendar_heatmap(stats: YearStats, record_dates: list[dt.date]) -> str:
    cell, gap, left, top = 12, 3, 30, 18
    first_monday = stats.start - dt.timedelta(days=stats.start.weekday())
    max_hours = max(stats.day_total(day) for day in stats.daily)
    parts = []
    for index, name in enumerate(WEEKDAYS):
        if index % 2 == 0:
            parts.append(f'<text class="axis" x="0" y="{top + index * (cell + gap) + 10}">{name}</text>')
    for day in days_in(stats.start, dt.date(stats.year, 12, 31)):
        week = (day - first_monday).days // 7
        x = left + week * (cell + gap)
        y = top + day.weekday() * (cell + gap)
        if day.day == 1:
            parts.append(f'<text class="axis" x="{x}" y="{top - 6}">{MONTHS[day.month - 1]}</text>')
        if day > stats.end:
            parts.append(f'<rect class="future" x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2"/>')
            continue
        hours = stats.day_total(day)
        detail = ", ".join(f"{esc(name)} {fmt_hours(h)}" for name, h in sorted(stats.daily.get(day, {}).items(), key=lambda item: -item[1]))
        span = recorded_span(day, record_dates) if hours else 1
        span_note = f" (covers {span} days without records)" if span > 1 else ""
        title = f"{day.isoformat()}: {fmt_hours(hours) if hours else 'no play'}{span_note}" + (f" - {detail}" if detail else "")
        parts.append(
            f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2" fill="{HEAT_COLORS[heat_level(hours, max_hours)]}">'
            f"<title>{title}</title></rect>"
        )
    width = left + 54 * (cell + gap)
    height = top + 7 * (cell + gap)
    scale = "".join(f'<span class="swatch" style="background:{color}"></span>' for color in HEAT_COLORS)
    return (
        f'<svg viewBox="0 0 {width} {height}" class="chart heatmap">{"".join(parts)}</svg>'
        f'<p class="scale muted">less {scale} more</p>'
    )


def weekday_chart(stats: YearStats) -> str:
    day_counts = [0] * 7
    hours = [0.0] * 7
    for day in days_in(stats.start, stats.end):
        day_counts[day.weekday()] += 1
        hours[day.weekday()] += stats.day_total(day)
    averages = [total / count if count else 0 for total, count in zip(hours, day_counts)]
    top_average = max(averages) or 1
    rows = "".join(
        f'<tr><td class="muted">{name}</td><td class="bar-cell"><div class="bar" '
        f'style="width:{average / top_average * 100:.1f}%;background:{SERIES_COLORS[0]}"></div></td>'
        f'<td class="num">{fmt_hours(average)}</td></tr>'
        for name, average in zip(WEEKDAYS, averages)
    )
    favourite = WEEKDAYS[averages.index(top_average)]
    return f'<h3>Average per weekday <span class="muted">(favourite: {favourite})</span></h3><table class="ranking">{rows}</table>'


def calendar_section(stats: YearStats, record_dates: list[dt.date]) -> str:
    busiest_day = max(stats.daily, key=stats.day_total)
    span = recorded_span(busiest_day, record_dates)
    span_note = f" <span class='muted'>(includes {span - 1} more days without records)</span>" if span > 1 else ""
    weeks: dict[tuple[int, int], float] = defaultdict(float)
    for day in stats.daily:
        weeks[day.isocalendar()[:2]] += stats.day_total(day)
    (iso_year, iso_week), week_hours = max(weeks.items(), key=lambda item: item[1])
    week_start = dt.date.fromisocalendar(iso_year, iso_week, 1)
    body = (
        f'<p class="lead">Busiest day: <strong>{fmt_date(busiest_day)}</strong> with '
        f"{fmt_hours(stats.day_total(busiest_day))}{span_note}.<br>"
        f"Busiest week: <strong>{fmt_range(week_start, week_start + dt.timedelta(days=6))}</strong> "
        f"with {fmt_hours(week_hours)}.</p>" + calendar_heatmap(stats, record_dates) + weekday_chart(stats)
    )
    return slide("Your gaming calendar", body)


def streaks_section(stats: YearStats, colors: Colors) -> str:
    days = days_in(stats.start, stats.end)
    streak = longest_run(days, lambda day: day in stats.daily)
    pause = longest_run(days_in(min(stats.daily), max(stats.daily)), lambda day: day not in stats.daily)
    tiles = [
        (f"{streak.length} days", "longest streak", fmt_range(streak.first, streak.last)) if streak else ("0 days", "longest streak", ""),
        (f"{pause.length} days", "longest break", fmt_range(pause.first, pause.last)) if pause else ("0 days", "longest break", "never took one"),
    ]
    rows = []
    for name in stats.ranking[:TOP_GAME_COUNT]:
        game_days = [day for day, hours_by_game in stats.daily.items() if name in hours_by_game]
        run = longest_run(days, lambda day: name in stats.daily.get(day, {}))
        assert run is not None  # every ranked game was played on at least one day
        rows.append(
            f"<tr><td>{swatch(colors(name))}{esc(name)}</td><td class='num'>{len(game_days)} days</td>"
            f"<td class='num'>{fmt_hours(stats.hours_by_game[name] / len(game_days))}/day</td>"
            f"<td class='num'>{run.length} in a row</td><td class='muted'>{fmt_range(run.first, run.last)}</td></tr>"
        )
    header = "<tr class='muted'><th>Game</th><th>played on</th><th>average</th><th>streak</th><th></th></tr>"
    body = stat_tiles(tiles) + f'<table class="ranking details">{header}{"".join(rows)}</table>'
    return slide("Streaks and habits", body)


def year_over_year_section(stats: YearStats, previous: YearStats, colors: Colors) -> str:
    if not previous.hours_by_game:
        return ""
    delta = stats.total - previous.total
    direction = "more" if delta >= 0 else "less"
    rows = []
    for rank, name in enumerate(stats.ranking[:TOP_GAME_COUNT], start=1):
        before = previous.hours_by_game.get(name, 0.0)
        previous_rank = previous.ranking.index(name) + 1 if name in previous.ranking else None
        if previous_rank is None:
            movement = "new"
        elif previous_rank == rank:
            movement = "="
        else:
            movement = f"{'+' if previous_rank > rank else '-'}{abs(previous_rank - rank)}"
        change = stats.hours_by_game[name] - before
        rows.append(
            f"<tr><td class='rank'>{rank}</td><td>{swatch(colors(name))}{esc(name)}</td>"
            f"<td class='num muted'>{fmt_hours(before) if before else '-'}</td>"
            f"<td class='num'>{fmt_hours(stats.hours_by_game[name])}</td>"
            f"<td class='num'>{'+' if change >= 0 else '-'}{fmt_hours(abs(change))}</td>"
            f"<td class='num muted'>{movement}</td></tr>"
        )
    header = (
        f"<tr class='muted'><th></th><th>Game</th><th>{previous.year}</th><th>{stats.year}</th>"
        "<th>change</th><th>rank</th></tr>"
    )
    dropped = [name for name in previous.ranking if name not in stats.hours_by_game]
    dropped_html = (
        f"<p class='muted'>Not touched this year: {esc(', '.join(dropped))}</p>" if dropped else ""
    )
    partial = "" if previous.end.month == 12 and previous.end.day == 31 else " (partial year)"
    body = (
        f'<p class="lead">{fmt_hours(abs(delta))} {direction} than in {previous.year}{partial} '
        f"({fmt_hours(previous.total)}).</p>"
        f'<table class="ranking details">{header}{"".join(rows)}</table>{dropped_html}'
    )
    return slide(f"Compared to {previous.year}", body)


# --- Page -------------------------------------------------------------------

STYLE = """
:root { color-scheme: dark; --bg: #121212; --surface: #191919; --text: #efefef; --muted: #9c9c9c; --grid: #333; }
* { box-sizing: border-box; }
html { scroll-snap-type: y proximity; }
body { margin: 0; background: var(--bg); color: var(--text); font: 16px/1.5 system-ui, sans-serif; }
.slide { min-height: 100vh; scroll-snap-align: start; padding: 8vh max(5vw, calc(50vw - 480px));
  display: flex; flex-direction: column; justify-content: center; }
.slide:nth-child(odd) { background: linear-gradient(160deg, #1d1530, var(--bg) 60%); }
.slide:nth-child(even) { background: linear-gradient(200deg, #10233a, var(--bg) 60%); }
h2 { font-size: clamp(2rem, 5vw, 3.5rem); margin: 0 0 1.5rem; line-height: 1.1; }
h3 { margin: 2rem 0 0.75rem; font-size: 1.1rem; }
.kicker { text-transform: uppercase; letter-spacing: 0.15em; color: var(--muted); margin: 0 0 0.5rem; }
.hero { font-size: clamp(4rem, 14vw, 9rem); font-weight: 800; margin: 0 0 2rem; line-height: 1;
  background: linear-gradient(90deg, #338ced, #9887ef, #e24d8b); -webkit-background-clip: text; background-clip: text; color: transparent; }
.lead { font-size: 1.25rem; margin: 0 0 1.5rem; }
.muted { color: var(--muted); }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 1rem; margin-bottom: 1.5rem; }
.tile { background: var(--surface); border-radius: 12px; padding: 1.25rem; }
.tile .value { font-size: 2rem; font-weight: 700; }
.tile .note { color: var(--muted); font-size: 0.9rem; }
table.ranking { width: 100%; border-collapse: collapse; }
table.ranking td, table.ranking th { padding: 0.35rem 0.5rem; text-align: left; font-weight: normal; }
table.ranking tr + tr td { border-top: 1px solid var(--grid); }
.rank { color: var(--muted); width: 2rem; }
.num { text-align: right !important; white-space: nowrap; font-variant-numeric: tabular-nums; }
.bar-cell { width: 45%; }
.bar { height: 10px; border-radius: 0 4px 4px 0; min-width: 2px; }
.swatch { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 0.5rem; vertical-align: baseline; }
.legend { list-style: none; padding: 0; display: flex; flex-wrap: wrap; gap: 0.25rem 1.25rem; color: var(--muted); }
.chart { width: 100%; height: auto; display: block; }
.chart .grid { stroke: var(--grid); stroke-width: 1; }
.chart .axis { fill: var(--muted); font-size: 11px; }
.chart .hit { fill: transparent; }
.chart rect:not(.hit):hover { stroke: var(--text); stroke-width: 1.5; }
.chart .future { fill: none; stroke: #2a2a2a; }
.scale .swatch { margin: 0 2px; }
ul.plain, ul.months { list-style: none; padding: 0; }
ul.plain li { font-size: 1.2rem; margin-bottom: 0.5rem; }
ul.months { columns: 2; }
ul.months li { margin-bottom: 0.25rem; }
footer { text-align: center; padding: 2rem; color: var(--muted); font-size: 0.85rem; }
"""


def render(stats: YearStats, previous: YearStats, games: list[Game], record_dates: list[dt.date]) -> str:
    colors = Colors(stats.ranking)
    sections = [
        intro_section(stats, games, record_dates),
        ranking_section(stats, colors),
        new_games_section(stats, games, record_dates),
        months_section(stats, colors),
        calendar_section(stats, record_dates),
        streaks_section(stats, colors),
        year_over_year_section(stats, previous, colors),
    ]
    footer = (
        f"<footer>Generated {dt.date.today().isoformat()} from Lutris playtime records. "
        "Playtime after a day without records is counted on the last recorded day.</footer>"
    )
    return (
        f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Lutris Wrapped {stats.year}</title><style>{STYLE}</style></head>"
        f"<body>{''.join(sections)}{footer}</body></html>"
    )


def main():
    parser = argparse.ArgumentParser(description="Create a yearly wrapped style HTML report of the Lutris playtime.")
    parser.add_argument("year", type=int, nargs="?", default=dt.date.today().year)
    parser.add_argument("-o", "--output", type=Path, help="default: wrapped_<year>.html next to the data directory")
    args = parser.parse_args()

    games, record_dates = load_games()
    stats = year_stats(games, args.year, record_dates[-1])
    if not stats.daily:
        raise SystemExit(f"No playtime recorded in {args.year}")
    previous = year_stats(games, args.year - 1, record_dates[-1])

    output = args.output or DATA_PATH.parent / f"wrapped_{args.year}.html"
    output.write_text(render(stats, previous, games, record_dates))
    print(f"Wrote {output}")


if __name__ == "__main__":
    main()
