"""Command line: python -m scout <command>"""

from __future__ import annotations

import argparse
import json
import sys

from . import config as C
from .util import write_json


def _print_result(r: dict) -> None:
    who = f"written by Claude ({C.MODEL})" if r["mode"] == "claude" else "automatic summary"
    print(f"\n{r['report']['summary']}\n[{who}]" + (f"\n{r['note']}" if r["note"] else ""))
    cards = {x["id"]: x for x in r["search"]["results"]} if r["search"] else {}
    for p in r["report"]["picks"]:
        c = cards.get(p["player_id"], {})
        print(f"\n{p['name']}  {c.get('clubs', '')}, {c.get('age', '')}\n  + {p['case']}\n  - {p['concern']}")


def main() -> int:
    ap = argparse.ArgumentParser(prog="scout", description="Player replacement model")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="download data, train, evaluate and write the web data")
    b.add_argument("--refresh", action="store_true", help="download the sources again")
    a = sub.add_parser("ask", help="answer a scouting request")
    a.add_argument("text")
    a.add_argument("--no-claude", action="store_true")
    e = sub.add_parser("eval", help="evaluate the AI layer")
    e.add_argument("--claude", action="store_true", help="also run the briefs through Claude (costs money)")
    args = ap.parse_args()

    from . import data, evals, forward, similarity
    from .engine import Engine

    if args.cmd == "build":
        df = data.load(force=True) if args.refresh else data.load()
        print(f"{len(df):,} player-seasons")
        eng = Engine.load(rebuild=True)
        reports = {
            "similarity": similarity.evaluate(df), "projection": eng.projector.report,
            "transfers": eng.transfer_report, "contracts": eng.contract_report,
            "forward": forward.evaluate(df, eng.projector, force=args.refresh),
            "ai": {"briefs": evals.eval_briefs(eng), "grounding": evals.eval_grounding(eng)},
            "data": json.loads((C.REPORTS / "data_audit.json").read_text()),
        }
        for k, v in reports.items():
            if k != "data":
                write_json(C.REPORTS / f"{k}.json", v)
        from .export import export

        print(f"web/data.json: {export(eng, reports) / 1e6:.1f} MB")
    elif args.cmd == "ask":
        from .agent import scout

        _print_result(scout(args.text, Engine.load(), use_llm=False if args.no_claude else None))
    else:
        eng = Engine.load()
        res = {"briefs": evals.eval_briefs(eng), "grounding": evals.eval_grounding(eng)}
        if args.claude:
            res["claude"] = evals.eval_claude(eng)
            write_json(C.REPORTS / "ai_claude.json", res["claude"])
        print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
