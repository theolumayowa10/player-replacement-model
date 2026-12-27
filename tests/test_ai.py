"""The AI layer, driven through the real SDK with a scripted server in place of the API."""

import json

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient

from scout import agent, evals
from scout.grounding import Evidence, check


class Script:
    """Replies with each step in turn. A step is a function from the request body to content blocks."""

    def __init__(self, *steps):
        self.steps, self.requests = list(steps), []

    def __call__(self, request):
        body = json.loads(request.content)
        self.requests.append(body)
        step = self.steps.pop(0)
        if isinstance(step, int):
            return httpx2.Response(step, json={"type": "error", "error": {"type": "x", "message": "no"}})
        content = step(body)
        return httpx2.Response(200, json={
            "id": "msg_1", "type": "message", "role": "assistant", "model": body["model"], "content": content,
            "stop_reason": "tool_use" if content[-1]["type"] == "tool_use" else "end_turn", "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 5}})

    def client(self):
        return anthropic.Anthropic(api_key="test", max_retries=0, http_client=anthropic.DefaultHttpxClient(
            transport=httpx2.MockTransport(self)))


def call(name, args):
    call.n += 1
    return [{"type": "tool_use", "id": f"toolu_{call.n}", "name": name, "input": args}]


call.n = 0


def last_result(body):
    block = body["messages"][-1]["content"][0]
    text = block["content"] if isinstance(block["content"], str) else block["content"][0]["text"]
    return json.loads(text)


def test_bad_draft_is_sent_back_then_fixed(eng):
    seen = {}

    def search(_):
        return call("search_players", {"brief": {"role": "ST", "max_age": 23, "priorities": {"npxg": 3}}})

    def draft(body):
        seen["id"] = last_result(body)["results"][0]["id"]
        return call("submit_report", {"report": {"summary": "One option.", "picks": [
            {"player_id": seen["id"], "case": "He averages 0.99 per 90.", "concern": "Few minutes."}]}})

    def fixed(body):
        seen["reply"] = last_result(body)
        i = seen["id"]
        return call("submit_report", {"report": {"summary": "One option.", "picks": [
            {"player_id": i, "case": f"He averages {{{{{i}.npxg}}}} per 90.", "concern": f"Only {{{{{i}.minutes}}}} minutes."}]}})

    script = Script(search, draft, fixed)
    r = agent.scout("young goalscorer", eng, client=script.client())
    assert r["mode"] == "claude" and r["rejected_drafts"] == 1
    assert seen["reply"]["accepted"] is False and "0.99" in seen["reply"]["problems"][0]
    i = eng.row(seen["id"])
    assert f"{eng.players.at[i, 'npxg']:.2f}" in r["report"]["picks"][0]["case"]
    assert len(script.requests) == 3  # stops as soon as the report is accepted
    assert [t["tool"] for t in r["trace"]] == ["search_players", "submit_report", "submit_report"]
    assert script.requests[0]["fallbacks"] == "default"


def test_invalid_search_is_returned_as_an_error(eng):
    def check_error(body):
        assert body["messages"][-1]["content"][0]["type"] == "tool_result"
        return [{"type": "text", "text": "I give up."}]

    script = Script(lambda _: call("search_players", {"brief": {"role": "GK"}}), check_error)
    r = agent.scout("a striker under 21", eng, client=script.client())
    assert r["mode"] == "template" and "did not produce" in r["note"]
    assert r["brief"]["role"] == "ST" and r["report"]["picks"]


@pytest.mark.parametrize("status,words", [(401, "rejected"), (429, "rate limited"), (500, "error (500)")])
def test_api_failure_falls_back_and_says_so(eng, status, words):
    r = agent.scout("a striker under 21", eng, client=Script(status).client())
    assert r["mode"] == "template" and words in r["note"] and r["report"]["picks"]


def test_figure_check(eng):
    ev = Evidence()
    p = eng.profile(int(eng.players.player_id[0]))
    ev.add(p)
    i = p["id"]
    assert check(f"{{{{{i}.touches}}}} touches per 90 in 2025/26 across the top five leagues.", ev) == []
    assert check("Scored 12 times.", ev)
    assert check("Scored twelve times.", ev)
    assert check("{{999.touches}} touches.", ev)
    assert check(f"{{{{{i}.touches.next}}}} touches.", ev)  # no projection for touches


def test_broken_reports_are_all_rejected(eng):
    r = evals.eval_grounding(eng)
    assert r["valid_reports_accepted"] == r["valid_reports"]
    assert r["broken_reports_rejected"] == r["broken_reports"]


def test_api(eng, monkeypatch):
    monkeypatch.setattr(agent, "has_credentials", lambda: False)
    from scout.api import app

    with TestClient(app) as c:
        assert c.get("/api/health").json()["ok"]
        r = c.post("/api/scout", json={"text": "winger who can dribble under 22"}).json()
        assert r["mode"] == "template" and r["report"]["picks"]
        assert c.post("/api/search", json={"role": "GK"}).status_code == 422
        assert c.get("/api/players/1").status_code == 404
        assert "Player replacement model" in c.get("/").text


def test_write_up_keeps_the_model_ranking(eng):
    from scout.engine import Brief

    b = Brief(like_player=eng.find("Bukayo Saka")[0]["id"], for_club="Arsenal", max_value_m=60)
    r = agent.write_up(b, eng, use_llm=False)
    assert [p["player_id"] for p in r["report"]["picks"]] == [x["id"] for x in eng.search(b)["results"][:5]]
    assert all("Arsenal" not in x["clubs"] for x in r["search"]["results"])
