"""Turn a plain-English request into a Brief without a language model.

This is the fallback when no Claude credentials are set, and the baseline the model has to beat.
"""

from __future__ import annotations

import re

from . import config as C
from .data import norm_name
from .engine import Brief, Engine

ROLE_WORDS = [
    ("CB", r"cent(?:re|er)[- ]?(?:back|half)s?|\bcbs?\b|central defenders?"),
    ("FB", r"(?:full|wing)[- ]?backs?|(?:left|right)[- ]backs?|\b[lr]bs?\b"),
    ("AM", r"wingers?|attacking midfielders?|playmakers?|\bnumber (?:10|ten)\b|\bno\.? ?10\b|wide (?:player|forward|man)s?"),
    ("CM", r"(?:central |defensive |holding |box[- ]to[- ]box )?midfielders?|\bc?d?ms?\b|number (?:6|six|8|eight)\b|\bpivot\b"),
    ("ST", r"strikers?|cent(?:re|er)[- ]forwards?|number (?:9|nine)\b|\bno\.? ?9\b|poachers?|\bforwards?\b|goalscorers?"),
]
TRAITS = [
    (r"goal ?scor|finish|goals\b|poacher|goal threat|\bxg\b", {"npxg": 3}),
    (r"creat|chance|assist|playmak|\bxa\b", {"xa": 3, "key_passes": 2}),
    (r"dribbl|take[s]? (?:on|players on)|beat(?:s|ing)? (?:a |his |their )?(?:man|men|players|defenders)|one[- ]v[- ]one|1v1", {"dribbles": 3}),
    (r"progress|final[- ]third pass|forward pass|break(?:s|ing)? lines", {"final_third_passes": 3}),
    (r"ball[- ]playing|good on the ball|comfortable on the ball|build[- ]?up|play(?:s|ing)? out from the back|pass(?:er|es|ing)\b",
     {"pass_accuracy": 2, "xg_buildup": 2}),
    (r"long (?:ball|pass)", {"long_ball_share": 2}),
    (r"cross", {"crosses": 3}),
    (r"aerial|in the air|header|heading|headed", {"aerials_won": 3, "aerial_success": 2}),
    (r"tackl|ball[- ]winn|destroyer", {"tackles": 3, "ground_duels_won": 2}),
    (r"intercept|reads? the game", {"interceptions": 3}),
    (r"press(?:es|ing)?\b|high regain|counter[- ]?press", {"high_regains": 3}),
    (r"recover", {"recoveries": 3}),
    (r"touch(?:es)? of the ball|retain|keeps? the ball|possession", {"pass_accuracy": 3}),
]
LEAGUE_WORDS = {
    "Premier League": r"premier league|\bepl\b|england|english",
    "La Liga": r"la ?liga|spain|spanish", "Serie A": r"serie a|ital(?:y|ian)",
    "Bundesliga": r"bundesliga|german(?:y)?", "Ligue 1": r"ligue 1|france|french",
}


def _num(m: re.Match | None, g: int = 1) -> int | None:
    return int(m[g]) if m else None


def parse(text: str, eng: Engine) -> Brief:
    t = " " + text.lower().replace("’", "'") + " "
    b: dict = {}

    m = re.search(r"(?:like|similar to|replace(?:ment for)?|alternatives? to|instead of|next|in the mould of)\s+(.+)", text, re.I)
    if m:
        # Longest run of words after the cue that names a player.
        words = re.split(r"[\s,.;:?!]+", m[1])[:4]
        for n in range(len(words), 0, -1):
            q = re.sub(r"'s$|’s$", "", " ".join(words[:n]))
            hits = eng.find(q, 2) if len(q) > 3 else []
            if hits and hits[0]["match"] >= 90:
                b["like_player"] = hits[0]["id"]
                break
    for role, pat in ROLE_WORDS:
        if re.search(pat, t):
            b["role"] = role
            break

    b["leagues"] = [lg for lg, pat in LEAGUE_WORDS.items() if re.search(pat, t)]
    if re.search(r"not (?:in|from) (?:the )?|outside (?:of )?(?:the )?|except", t) and b["leagues"]:
        b["leagues"] = [lg for lg in C.LEAGUES.values() if lg not in b["leagues"]]

    age = re.search(r"under[- ](\d\d)\b(?! ?m)|\bu-?(\d\d)\b|younger than (\d\d)", t)
    if age:
        b["max_age"] = int(next(g for g in age.groups() if g)) - 1
    age = re.search(r"(\d\d) (?:or|and) (?:under|younger|below)|(?:no older than|up to|max(?:imum)? age(?: of)?|aged? up to) (\d\d)(?! ?(?:m\b|mil))", t)
    if age:
        b["max_age"] = int(next(g for g in age.groups() if g))
    rng = re.search(r"(?:aged?|between) (\d\d)\s*(?:-|to|and)\s*(\d\d)\b", t)
    if rng:
        b["min_age"], b["max_age"] = int(rng[1]), int(rng[2])
    old = re.search(r"(?:over|older than) (\d\d)\b(?! ?m)", t)
    if old:
        b["min_age"] = int(old[1]) + 1
    if "max_age" not in b and re.search(r"\byoung|\bprospect|\btalent", t):
        b["max_age"] = 23

    money = re.search(r"[€£$]\s?(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s?(?:m\b|mil|million)", t)
    if money:
        b["max_value_m"] = float(money[1] or money[2])
    h = re.search(r"(\d{3}) ?cm|(?:over|above|at least) (1\.\d\d) ?m", t)
    if h:
        b["min_height_cm"] = int(h[1]) if h[1] else round(float(h[2]) * 100)
    elif re.search(r"\btall\b", t):
        b["min_height_cm"] = 188
    f = re.search(r"(left|right)[- ]foot", t)
    if f:
        b["foot"] = f[1].title()
    elif re.search(r"left[- ](?:wing[- ]?)?back|\blbs?\b", t):
        b["foot"] = "Left"
    elif re.search(r"right[- ](?:wing[- ]?)?back|\brbs?\b", t):
        b["foot"] = "Right"
    c = re.search(r"contract[^.]*?(20\d\d)|(?:expir|out of contract)[^.]*?(20\d\d)", t)
    if c:
        b["contract_until"] = int(c[1] or c[2])
    mins = re.search(r"(\d[\d,]{2,4})\+? minutes", t)
    if mins:
        b["min_minutes"] = int(mins[1].replace(",", ""))

    pri: dict[str, int] = {}
    for pat, w in TRAITS:
        if re.search(pat, t):
            for k, v in w.items():
                pri[k] = max(v, pri.get(k, 0))
    b["priorities"] = pri

    clubs = {c for s in eng.players.clubs for c in s.split(" / ")}
    ex = re.search(r"(?:not at|not from|excluding|exclude|except|other than)\s+(.+)", norm_name(text))
    if ex:
        b["exclude_clubs"] = sorted(c for c in clubs if re.search(rf"\b{re.escape(norm_name(c))}\b", ex[1]))
    return Brief(**b)
