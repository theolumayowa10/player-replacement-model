"""The AI scout: Claude plans the search with tools and writes a report it cannot make figures up in.

Flow: request -> Claude calls find_player / search_players / get_profile -> submit_report, which runs the
grounding check and hands any problems back so Claude can correct them. If no report passes, or there
are no credentials, a plain template report is returned instead and labelled as such.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from . import config as C
from .brief import parse
from .engine import Brief, Engine
from .grounding import Evidence, check_report, render_report

log = logging.getLogger(__name__)
MAX_TURNS = 12

SYSTEM = f"""You are a football scout's analyst. You answer requests by searching a database of outfield \
players from Europe's top five leagues in {C.LATEST}, then submitting a short report.

How to work
- If the request names a player to resemble or replace, call find_player first to get the id.
- Turn the request into one search_players call. Use filters only for limits the person actually set. Use \
priorities for the qualities they want.
- If he would join a known club, set for_club. Projections are then adjusted for that club and league.
- If nothing matches, loosen one limit, search again, and say in the summary what you loosened.
- Look at get_profile for players you are seriously considering, so the concern you raise is a real one.
- Finish by calling submit_report with three to five picks. If it returns problems, fix them and submit again.

Writing the report
- Never type a figure, in digits or words. Write a reference and the system fills it in:
  {{{{id.metric}}}} the {C.LATEST} value, {{{{id.metric.pct}}}} the percentile within the role, {{{{id.metric.next}}}} \
the projection for next season with its likely range (only where the tool returned "next"), and \
{{{{id.name}}}}, {{{{id.age}}}}, {{{{id.value_m}}}}, {{{{id.minutes}}}}, {{{{id.contract_end}}}}, {{{{id.height_cm}}}}, \
{{{{id.similarity}}}}.
- Only use figures a tool returned to you. Percentiles run so that high is always good.
- Each pick needs a case (why he fits this request) and a concern (what the numbers or the data leave open).
- value_m is a Transfermarkt market value, which is an estimate and not a transfer fee. contract_end is the year his \
contract runs out. club_now is set if he has changed club since. The data has no video, injuries, wages demands or character.
- Plain English, two or three sentences per field. State what the numbers show, not what they prove.

Metrics
{chr(10).join(f"- {m.key}: {m.label}" for m in C.METRICS)}
"""


class Pick(BaseModel):
    player_id: int
    case: str = Field(description="Why this player fits, using references for every figure")
    concern: str = Field(description="The main doubt, using references for every figure")


class Report(BaseModel):
    summary: str
    picks: list[Pick]


class Session:
    """Tool implementations for one request. Everything returned to the model is recorded as evidence."""

    def __init__(self, eng: Engine):
        self.eng = eng
        self.ev = Evidence()
        self.brief: Brief | None = None
        self.search_result: dict | None = None
        self.report: dict | None = None
        self.rejections: list[list[str]] = []
        self.trace: list[dict] = []

    def _log(self, tool: str, args: dict, note: str) -> None:
        self.trace.append({"tool": tool, "input": args, "result": note})

    def find(self, name: str) -> dict:
        hits = self.eng.find(name)
        for h in hits:
            self.ev.add(h)
        self._log("find_player", {"name": name}, ", ".join(h["name"] for h in hits) or "no match")
        return {"players": hits} if hits else {
            "players": [], "note": f"No outfield player like '{name}' with {C.MIN_MINUTES}+ minutes in {C.LATEST}."}

    def search(self, args: dict) -> dict:
        try:
            brief = Brief(**args)
            res = self.eng.search(brief)
        except (ValidationError, KeyError) as e:
            msg = str(e.args[0]) if isinstance(e, KeyError) else "; ".join(
                f"{'.'.join(map(str, x['loc']))}: {x['msg']}" for x in e.errors())
            self._log("search_players", args, "rejected: " + msg)
            return {"error": msg}
        self.brief, self.search_result = brief, res
        for r in res["results"]:
            self.ev.add(r)
        if brief.like_player is not None:
            self.ev.add(self.eng.profile(brief.like_player, brief.for_club))
        self._log("search_players", brief.model_dump(exclude_defaults=True), f"{res['matching']} matched")
        return res

    def profile(self, player_id: int) -> dict:
        try:
            p = self.eng.profile(player_id, self.brief.for_club if self.brief else None)
        except KeyError as e:
            return {"error": e.args[0]}
        self.ev.add(p)
        self._log("get_profile", {"player_id": player_id}, p["name"])
        return p

    def submit(self, report: dict) -> dict:
        problems = check_report(report, self.ev)
        self._log("submit_report", {"picks": [p["player_id"] for p in report["picks"]]},
                  f"rejected: {len(problems)} problems" if problems else "accepted")
        if problems:
            self.rejections.append(problems)
            return {"accepted": False, "problems": problems[:12]}
        self.report = render_report(report, self.ev)
        return {"accepted": True}


def tools_for(s: Session) -> list:
    from anthropic import beta_tool

    def dump(o) -> str:
        return json.dumps(o, ensure_ascii=False)

    @beta_tool
    def find_player(name: str) -> str:
        """Look up a player by name and get their id.

        Args:
            name: Full name or surname.
        """
        return dump(s.find(name))

    @beta_tool
    def search_players(brief: Brief) -> str:
        """Search and rank players. Returns the best matches with their figures and how many each filter left.

        Args:
            brief: Filters are hard limits. Priorities map metric keys to a weight from 1 to 3 and set the ranking.
        """
        return dump(s.search(brief.model_dump()))

    @beta_tool
    def get_profile(player_id: int) -> str:
        """Get every figure held on one player.

        Args:
            player_id: The id from find_player or search_players.
        """
        return dump(s.profile(player_id))

    @beta_tool
    def submit_report(report: Report) -> str:
        """Submit the finished report. It is checked, and returned with problems if any figure is not referenced.

        Args:
            report: A summary and the picks, best first.
        """
        return dump(s.submit(report.model_dump()))

    return [find_player, search_players, get_profile, submit_report]


def has_credentials() -> bool:
    if any(os.environ.get(k) for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE")):
        return True
    return (Path.home() / ".config" / "anthropic").exists()


def _lower(key: str) -> str:
    label = C.BY_KEY[key].label
    return label if label.startswith("xG") else label[0].lower() + label[1:]


def template_report(res: dict, brief: Brief, ev: Evidence) -> dict:
    """A plain report built from the same references, for when no model report is available."""
    picks = []
    for r in res["results"][:5]:
        pid, stats = r["id"], r["stats"]
        ranked = sorted(stats, key=lambda k: -stats[k]["pct"])
        low = ranked.pop() if len(ranked) > 1 else ranked[0]
        best = [f"{_lower(k)}, {{{{{pid}.{k}}}}} ({{{{{pid}.{k}.pct}}}})" for k in ranked[:2]]
        case = "Strongest on " + " and ".join(best) + "." if best else ""
        if "similarity" in r:
            case = f"Style match {{{{{pid}.similarity}}}}. " + case
        lead = "No clear weak spot among the requested qualities. Lowest is" if stats[low]["pct"] >= 60 \
            else "Weakest of the requested qualities is"
        concern = f"{lead} {_lower(low)}, {{{{{pid}.{low}.pct}}}}. Based on {{{{{pid}.minutes}}}} minutes."
        picks.append({"player_id": pid, "case": case, "concern": concern})
    where = C.ROLES.get(brief.role or "", "Player")
    summary = f"{where} search ranked on the requested qualities. This is an automatic summary, not written by Claude."
    return render_report({"summary": summary, "picks": picks}, ev)


def scout(text: str, eng: Engine, client=None, use_llm: bool | None = None) -> dict:
    """Answer one request. `mode` says who wrote the report: "claude" or "template"."""
    s = Session(eng)
    note = None
    usage = {"input_tokens": 0, "output_tokens": 0}
    if use_llm is None:
        use_llm = client is not None or has_credentials()
    if use_llm:
        note = _run_claude(text, s, client, usage)
    if s.report:
        return _result(text, s, "claude", s.report, None, usage)
    # Never show a report that failed the check.
    brief = s.brief if s.search_result and s.search_result["results"] else parse(text, eng)
    res = s.search(brief.model_dump())
    return _result(text, s, "template", template_report(res, brief, s.ev), note, usage)


def write_up(brief: Brief, eng: Engine, client=None, use_llm: bool | None = None) -> dict:
    """Report on a search the person set up themselves. The ranking is the model's, not Claude's."""
    s = Session(eng)
    res = s.search(brief.model_dump())
    if "error" in res:
        raise KeyError(res["error"])
    text = (f"Write up the top of this shortlist, in its order. Do not run another search.\nSettings: "
            f"{brief.model_dump_json(exclude_defaults=True)}\nResults: {json.dumps(res, ensure_ascii=False)}")
    usage, note = {"input_tokens": 0, "output_tokens": 0}, None
    if not res["results"]:
        return _result(text, s, "template", {"summary": "Nobody fits all of the filters.", "picks": []}, None, usage)
    if has_credentials() or client if use_llm is None else use_llm:
        note = _run_claude(text, s, client, usage)
    if s.report:
        return _result(text, s, "claude", s.report, None, usage)
    return _result(text, s, "template", template_report(res, brief, s.ev), note, usage)


def _run_claude(text: str, s: Session, client, usage: dict) -> str | None:
    import anthropic

    client = client or anthropic.Anthropic()
    runner = client.beta.messages.tool_runner(
        model=C.MODEL, max_tokens=16000, max_iterations=MAX_TURNS, system=SYSTEM, tools=tools_for(s),
        messages=[{"role": "user", "content": text}], output_config={"effort": "medium"},
        cache_control={"type": "ephemeral"},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
    )
    try:
        for msg in runner:
            usage["input_tokens"] += msg.usage.input_tokens + (msg.usage.cache_read_input_tokens or 0) \
                + (msg.usage.cache_creation_input_tokens or 0)
            usage["output_tokens"] += msg.usage.output_tokens
            runner.generate_tool_call_response()  # run the tools now; the runner reuses this result
            if s.report:
                break  # accepted, so there is no need to pay for a closing message
            if msg.stop_reason == "refusal":
                return "Claude declined this request."
    except anthropic.AuthenticationError:
        return "The Claude credentials were rejected."
    except anthropic.RateLimitError:
        return "Claude is rate limited at the moment."
    except anthropic.APIStatusError as e:
        log.warning("Claude request failed: %s", e)
        return f"Claude returned an error ({e.status_code})."
    except anthropic.APIConnectionError:
        return "Claude could not be reached."
    finally:
        runner.close()
    return None if s.report else "Claude did not produce a report that passed the figure check."


def _result(text, s: Session, mode, report, note, usage) -> dict:
    return {"request": text, "mode": mode, "note": note, "brief": s.brief.model_dump() if s.brief else None,
            "search": s.search_result, "report": report, "rejected_drafts": len(s.rejections),
            "trace": s.trace, "usage": usage}
