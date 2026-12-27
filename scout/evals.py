"""Evaluations for the AI layer.

briefs    Does a request become the right search? "dev" briefs were used while writing the rule-based
          parser. "held_out" briefs were written before it was run on them and it was not changed after.
          Both sets were written by the author of the parser, so treat scores as an upper guide.
grounding Does the figure check catch invented, misattributed and unsupported figures? Valid reports
          are broken on purpose and the check has to reject each one.
"""

from __future__ import annotations

import copy
import random

from . import config as C
from .brief import parse
from .engine import DEFAULT_PRIORITIES, Brief, Engine
from .grounding import Evidence, check_report

# request, exact constraints expected, metrics of which at least one must be prioritised, player to resemble
BRIEFS = {
    "dev": [
        ("A young left-footed centre-back under 23, good in the air, below €30m",
         dict(role="CB", max_age=22, foot="Left", max_value_m=30), {"aerials_won", "aerial_success"}, None),
        ("A striker like Haaland under 25", dict(role="ST", max_age=24), set(), "Erling Haaland"),
        ("Winger who beats his man, not in the Premier League, max €40m",
         dict(role="AM", max_value_m=40, leagues=["La Liga", "Serie A", "Bundesliga", "Ligue 1"]), {"dribbles"}, None),
        ("Ball-winning midfielder aged 24 to 28 in Serie A",
         dict(role="CM", min_age=24, max_age=28, leagues=["Serie A"]), {"tackles", "ground_duels_won"}, None),
        ("Right-back who can cross, contract ending by 2027",
         dict(role="FB", foot="Right", contract_until=2027), {"crosses"}, None),
        ("Replacement for Bukayo Saka", dict(), set(), "Bukayo Saka"),
        ("Creative playmaker from the Bundesliga, 25 or under",
         dict(role="AM", max_age=25, leagues=["Bundesliga"]), {"xa", "key_passes"}, None),
        ("Tall centre-back who is comfortable on the ball", dict(role="CB", min_height_cm=188),
         {"pass_accuracy", "xg_buildup"}, None),
        ("Goalscoring striker in Ligue 1 worth less than 20 million",
         dict(role="ST", max_value_m=20, leagues=["Ligue 1"]), {"npxg"}, None),
        ("Full-back with at least 2500 minutes who intercepts a lot", dict(role="FB", min_minutes=2500),
         {"interceptions"}, None),
        ("Midfielder similar to Rodri but younger than 24", dict(role="CM", max_age=23), set(), "Rodri"),
        ("Pressing forward who wins the ball high, up to €25m", dict(role="ST", max_value_m=25),
         {"high_regains"}, None),
    ],
    "held_out": [
        ("We need a no 9 who scores goals, 21 or younger", dict(role="ST", max_age=21), {"npxg"}, None),
        ("Find me the next Virgil van Dijk", dict(), set(), "Virgil van Dijk"),
        ("Cheap left-back from Spain, budget 10m", dict(role="FB", foot="Left", leagues=["La Liga"], max_value_m=10),
         set(), None),
        ("Box-to-box midfielder who tackles and recovers the ball", dict(role="CM"), {"tackles", "recoveries"}, None),
        ("Someone to replace Pedri at half the price", dict(), set(), "Pedri"),
        ("Experienced centre-half over 29 in England", dict(role="CB", min_age=30, leagues=["Premier League"]),
         set(), None),
        ("Dribbly winger in France or Germany below 22", dict(role="AM", max_age=21, leagues=["Bundesliga", "Ligue 1"]),
         {"dribbles"}, None),
        ("Defensive midfielder whose deal runs out in 2027, max fee €15m",
         dict(role="CM", contract_until=2027, max_value_m=15), set(), None),
        ("Target man who wins headers, at least 190cm", dict(role="ST", min_height_cm=190),
         {"aerials_won", "aerial_success"}, None),
        ("A centre-back like Saliba who plays outside the Premier League",
         dict(role="CB", leagues=["La Liga", "Serie A", "Bundesliga", "Ligue 1"]), set(), "William Saliba"),
        ("Attack-minded right wing-back with good delivery", dict(role="FB", foot="Right"), {"crosses", "xa"}, None),
        ("Deep-lying passer who progresses play, not at Real Madrid", dict(role="CM", exclude_clubs=["Real Madrid"]),
         {"final_third_passes", "pass_accuracy", "xg_buildup"}, None),
    ],
}
FIELDS = ["role", "leagues", "min_age", "max_age", "max_value_m", "min_height_cm", "foot", "contract_until",
          "min_minutes", "exclude_clubs"]


def score_brief(got: Brief | None, want: dict, any_of: set, like: str | None, eng: Engine) -> list[str]:
    """Names of the fields that are wrong."""
    if got is None:
        return ["no search was made"]
    wrong = []
    default = Brief()
    for f in FIELDS:
        a, b = getattr(got, f), want.get(f, getattr(default, f))
        if (sorted(a) if isinstance(a, list) else a) != (sorted(b) if isinstance(b, list) else b):
            wrong.append(f)
    if any_of and not any_of & set(got.priorities):
        wrong.append("priorities")
    name = eng.players.player[eng.row(got.like_player)] if got.like_player is not None else None
    if name != like:
        wrong.append("like_player")
    return wrong


def eval_briefs(eng: Engine, get_brief=None) -> dict:
    get_brief = get_brief or (lambda text: parse(text, eng))
    out = {}
    for split, cases in BRIEFS.items():
        rows = []
        for text, want, any_of, like in cases:
            wrong = score_brief(get_brief(text), want, any_of, like, eng)
            rows.append({"request": text, "wrong": wrong})
        n_fields = len(FIELDS) + 2
        out[split] = {
            "requests": len(rows), "fully_correct": sum(not r["wrong"] for r in rows),
            "field_accuracy": 1 - sum(len(r["wrong"]) for r in rows) / (n_fields * len(rows)),
            "misses": [r for r in rows if r["wrong"]],
        }
    return out


def _corruptions(report: dict, ev: Evidence, eng: Engine, rng: random.Random):
    """Yield (kind, broken report)."""
    def edit(fn):
        r = copy.deepcopy(report)
        fn(r)
        return r

    pid, other = report["picks"][0]["player_id"], report["picks"][1]["player_id"]
    unseen = int(rng.choice([p for p in eng.players.player_id if p not in ev.players]))
    missing = rng.choice([k for k in C.STYLE if k not in ev.players[pid]["stats"]])

    def add(txt, where="case"):
        return edit(lambda r: r["picks"][0].__setitem__(where, r["picks"][0][where] + " " + txt))

    yield "typed decimal", add(f"He averages {rng.uniform(0, 3):.2f} per 90.")
    yield "typed percentage", add(f"He wins {rng.randint(30, 80)}% of his duels.", "concern")
    yield "number in words", add("He scored twenty goals.")
    yield "transfer fee typed", edit(lambda r: r.__setitem__("summary", r["summary"] + f" He costs €{rng.randint(5, 90)}m."))
    yield "player never looked up", add(f"Better than {{{{{unseen}.name}}}}.")
    yield "recommends unseen player", edit(lambda r: r["picks"][0].__setitem__("player_id", unseen))
    yield "statistic never returned", add(f"He records {{{{{pid}.{missing}}}}}.")
    yield "invented statistic", add(f"He records {{{{{pid}.sprint_speed}}}}.")
    yield "another player's figure", add(f"He records {{{{{other}.{next(iter(ev.players[other]['stats']))}}}}}.")
    yield "malformed reference", add(f"He records {{{{{pid}-npxg}}}}.")


def _raw_report(res: dict) -> dict:
    picks = []
    for r in res["results"][:4]:
        k = next(iter(r["stats"]))
        picks.append({"player_id": r["id"],
                      "case": f"{{{{{r['id']}.name}}}} posts {{{{{r['id']}.{k}}}}} on {C.BY_KEY[k].label.replace(' per 90', '')}.",
                      "concern": f"That is the {{{{{r['id']}.{k}.pct}}}}, from {{{{{r['id']}.minutes}}}} minutes."})
    return {"summary": "A shortlist ranked on the requested qualities.", "picks": picks}


def eval_grounding(eng: Engine) -> dict:
    rng = random.Random(C.SEED)
    caught: dict[str, list[bool]] = {}
    clean = []
    for role in DEFAULT_PRIORITIES:
        for league in C.LEAGUES.values():
            res = eng.search(Brief(role=role, leagues=[league]))
            ev = Evidence()
            for r in res["results"]:
                ev.add(r)
            good = _raw_report(res)
            clean.append(not check_report(good, ev))
            for kind, bad in _corruptions(good, ev, eng, rng):
                caught.setdefault(kind, []).append(bool(check_report(bad, ev)))
    total = [x for v in caught.values() for x in v]
    return {"valid_reports": len(clean), "valid_reports_accepted": sum(clean),
            "broken_reports": len(total), "broken_reports_rejected": sum(total),
            "by_kind": {k: f"{sum(v)}/{len(v)}" for k, v in caught.items()},
            "not_covered": "A true figure used to support a wrong conclusion is not detected."}


def eval_claude(eng: Engine) -> dict:
    """Same briefs, planned by Claude. Needs credentials and costs money."""
    from .agent import scout

    runs = {"claude": 0, "template": 0, "rejected_drafts": 0, "input_tokens": 0, "output_tokens": 0}

    def get(text: str):
        r = scout(text, eng, use_llm=True)
        runs[r["mode"]] += 1
        runs["rejected_drafts"] += r["rejected_drafts"]
        for k in ("input_tokens", "output_tokens"):
            runs[k] += r["usage"][k]
        return Brief(**r["brief"]) if r["mode"] == "claude" else None

    return {"model": C.MODEL, "briefs": eval_briefs(eng, get), "runs": runs}
