"""The page's JavaScript engine must agree with the Python one."""

import json
import shutil
import subprocess

import pytest

from scout import config as C
from scout.engine import Brief

SCRIPT = """
import { readFileSync } from 'node:fs';
import { makeEngine } from '%s';
const E = makeEngine(JSON.parse(readFileSync('%s', 'utf8')));
const briefs = JSON.parse(readFileSync(0, 'utf8'));
const ev = new E.Evidence(); const p = E.profile(E.D.players[0].id); ev.add(p);
console.log(JSON.stringify({
  searches: briefs.map(b => E.search(b)),
  checks: [`{{${p.id}.touches}} per 90`, 'He scored 12', 'He scored twelve', '{{1.npxg}}', `{{${p.id}.touches.next}}`].map(t => E.check(t, ev).length > 0),
}));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_javascript_matches_python(eng, tmp_path):
    if not (C.WEB / "data.json").exists():
        pytest.skip("run `python -m scout build` first")
    pid = eng.find("Bukayo Saka")[0]["id"]
    briefs = [Brief(role=r, limit=25) for r in C.ROLES] + [
        Brief(like_player=pid, limit=25), Brief(like_player=pid, max_age=23, priorities={"dribbles": 3, "xa": 1}),
        Brief(role="CB", foot="Left", max_value_m=30, min_height_cm=186, priorities={"aerials_won": 2}),
        Brief(role="FB", leagues=["La Liga"], contract_until=2028, exclude_clubs=["Real Madrid"], min_minutes=1500),
        Brief(like_player=pid, for_club="Arsenal", max_value_m=60, limit=25), Brief(role="CM", for_club="Lens", limit=25, available=True),
    ]
    f = tmp_path / "t.mjs"
    f.write_text(SCRIPT % ((C.WEB / "engine.js").as_uri(), C.WEB / "data.json"))
    out = subprocess.run(["node", str(f)], input=json.dumps([b.model_dump() for b in briefs]), text=True,
                         capture_output=True, check=True)
    got = json.loads(out.stdout)
    for b, js in zip(briefs, got["searches"]):
        py = eng.search(b)
        assert js["matching"] == py["matching"]
        assert [s["left"] for s in js["steps"]] == [s["left"] for s in py["steps"]]
        # Page vectors are rounded, so near-ties may swap. Scores must still line up.
        assert [r["score"] for r in js["results"]] == pytest.approx([r["score"] for r in py["results"]], abs=1.0 if b.for_club else 0.11)
    assert got["checks"] == [False, True, True, True, True]
