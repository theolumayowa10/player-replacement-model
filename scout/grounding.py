"""Keep language-model reports honest.

The model may not type a statistic. It writes references such as {{846036.npxg}}, and this module
fills in the value from tool results the model has actually received. A report is rejected if it
contains a bare number, or a reference to a player or figure that was never looked up. So a figure
can be badly chosen, but it cannot be invented or attached to the wrong player.
"""

from __future__ import annotations

import re

from . import config as C

REF = re.compile(r"\{\{\s*(\d+)\.([a-z_]+)(?:\.(pct|next))?\s*\}\}")
# Unit words and seasons are not statistics.
ALLOWED = re.compile(r"\bper 90\b|\b20\d\d/\d\d\b|\btop five\b", re.I)
NUMBER = re.compile(
    r"\d|\b(?:two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|hundred|"
    r"twice|double|triple)\b|%", re.I)
CARD = ("name", "clubs", "league", "age", "minutes", "value_m", "contract_end", "height_cm", "similarity")


class Evidence:
    """Everything the model has been shown, by player."""

    def __init__(self) -> None:
        self.players: dict[int, dict] = {}

    def add(self, player: dict) -> None:
        cur = self.players.setdefault(player["id"], {"stats": {}})
        cur.update({k: v for k, v in player.items() if k != "stats"})
        cur["stats"].update(player.get("stats", {}))

    def value(self, pid: int, key: str, part: str | None) -> str:
        """Format one figure, or raise KeyError if it was never looked up."""
        p = self.players.get(pid)
        if p is None:
            raise KeyError(f"player {pid} has not been looked up")
        if key in CARD and part is None:
            v = p.get(key)
            if v is None:
                raise KeyError(f"{key} is not known for {p.get('name', pid)}")
            return {"value_m": f"€{v}m", "similarity": f"{v}%", "height_cm": f"{v} cm"}.get(key) \
                or (f"{v:,}" if key == "minutes" else str(v))
        if key not in C.BY_KEY:
            raise KeyError(f"unknown figure '{key}'")
        s = p["stats"].get(key)
        if s is None:
            raise KeyError(f"{key} was not returned for {p.get('name', pid)}")
        if part == "pct":
            return ordinal(s["pct"]) + " percentile"
        if part == "next":
            if "next" not in s:
                raise KeyError(f"there is no projection for {key}")
            mid, lo, hi = (fmt(key, x) for x in s["next"])
            return f"{mid} (likely {lo} to {hi})"
        return fmt(key, s["value"])


def fmt(key: str, v: float) -> str:
    m = C.BY_KEY[key]
    return f"{v * 100:.0f}%" if m.percent else f"{v:.{m.digits}f}"


def ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def check(text: str, ev: Evidence) -> list[str]:
    """Problems with a piece of model text, or an empty list."""
    problems = []
    for pid, key, part in REF.findall(text):
        try:
            ev.value(int(pid), key, part or None)
        except KeyError as e:
            problems.append(str(e.args[0]))
    rest = ALLOWED.sub(" ", REF.sub(" ", text))
    if "{" in rest or "}" in rest:
        problems.append("a reference is malformed; use {{id.figure}}, {{id.figure.pct}} or {{id.figure.next}}")
    bare = NUMBER.search(rest)
    if bare:
        s = rest[max(0, bare.start() - 25): bare.end() + 15].strip()
        problems.append(f"write figures as references, not numbers: '...{s}...'")
    return problems


def render(text: str, ev: Evidence) -> str:
    return REF.sub(lambda m: ev.value(int(m[1]), m[2], m[3]), text)


def check_report(report: dict, ev: Evidence) -> list[str]:
    problems = [f"summary: {p}" for p in check(report["summary"], ev)]
    if not report["picks"]:
        problems.append("picks: include at least one player")
    for n, pick in enumerate(report["picks"], 1):
        pid = pick["player_id"]
        if pid not in ev.players:
            problems.append(f"pick {n}: player {pid} has not been looked up")
            continue
        for part in ("case", "concern"):
            problems += [f"pick {n} {part}: {p}" for p in check(pick[part], ev)]
            others = {int(i) for i, _, _ in REF.findall(pick[part])} - {pid}
            # Comparisons are fine, but only if the other player is named.
            for o in others:
                if not re.search(r"\{\{\s*%d\.name\s*\}\}" % o, pick[part]):
                    problems.append(f"pick {n} {part}: uses a figure of player {o} without naming them")
    return problems


def render_report(report: dict, ev: Evidence) -> dict:
    return {
        "summary": render(report["summary"], ev),
        "picks": [{"player_id": p["player_id"], "name": ev.players[p["player_id"]]["name"],
                   "case": render(p["case"], ev), "concern": render(p["concern"], ev)}
                  for p in report["picks"]],
    }
