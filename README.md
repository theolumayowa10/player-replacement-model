# AI player scout

Ask for a player in plain English and get a shortlist from Europe's top five leagues, with a report in which every figure is checked against the data.

> "Replacement for Bukayo Saka under €60m"

Claude turns the request into a search, reads the results and writes the report. It is not allowed to type a statistic. It writes a reference such as `{{934235.npxg}}`, and the code fills in the value from what the tools returned. A report with a typed number, or a figure that was never looked up, goes back for correction.

Works without an API key too: a rule-based reader and a template report take over, and the page says so.

## Results

| Question | Result | Compared with |
|---|---|---|
| Given a player's 2024/25 numbers, is the same player among the 10 closest of 1,396 in 2025/26? | **71%** | 61% for standard distance, 1% by chance |
| The same, for the 173 players who changed club | **54%** | 45% for standard distance |
| Error of next-season projections, cross-validated on 883 players | **2% to 14% lower** on all 8 statistics | Repeating last season's rate |
| The same projections on 2026/27 matches (114 Premier League players, 17 rounds) | **14% lower for non-penalty xG** (95% interval 3% to 25%) | Repeating last season's rate |
| Deliberately broken reports caught by the figure check | **250 of 250**, with 25 of 25 sound reports accepted | |
| Requests fully understood by the rule-based reader | **7 of 12** unseen requests | 12 of 12 it was written against |

On the 2026/27 test, expected assists, key passes and interceptions also improved, but the intervals include zero, and aerial duels did not improve. Three more statistics could not be tested because the live source leaves them blank or counts them differently. Claude's own score on the 24 requests has **not been measured yet**: `python -m scout eval --claude` does it, and needs credentials.

Full numbers are in [`reports/`](reports), and limits are in the [model card](MODEL_CARD.md).

## Run it

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m scout build                                # downloads data, trains, evaluates: about a minute
uvicorn scout.api:app                                # open http://localhost:8000
```

To have Claude write the reports:

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
python -m scout ask "Ball-playing centre-back, left-footed, 24 or under"
```

`docker build -t scout . && docker run -p 8000:8000 -e ANTHROPIC_API_KEY scout` also works in principle, but the image has not been built and tested yet.

## How it works

```mermaid
flowchart LR
  R[Request] --> C[Claude]
  C -- find_player, search_players, get_profile --> E[Engine]
  E -- figures --> V[Evidence]
  C -- submit_report --> G{Figure check}
  V --> G
  G -- problems --> C
  G -- accepted --> O[Report with figures filled in]
```

| File | Job |
|---|---|
| `scout/data.py`, `scout/ea.py` | Clean and validate the sources, and join them |
| `scout/similarity.py` | Learned style metric and its retrieval test |
| `scout/projection.py`, `scout/forward.py` | Projections with ranges, cross-validation, and the 2026/27 test |
| `scout/engine.py` | Search, ranking and profiles |
| `scout/agent.py`, `scout/grounding.py` | Claude tool use and the figure check |
| `scout/evals.py` | Evaluation sets for the AI layer |
| `scout/api.py`, `web/` | FastAPI service and the page, which also runs without a server |

## Design choices

**Testing "similar" without labels.** Nobody can say who is truly similar to whom, but a good style profile should recognise the same player a year later. That gives a measurable test.

**The learned metric.** Borrowed from speaker recognition (within-class covariance normalisation). Statistics that swing from season to season for the same player count for less.

**Two data faults found and fixed.** In the source table, players who moved mid-season carry whole-season totals against one club's minutes, which inflates their rates. And values were joined on surname and age, so Fermin López of Barcelona had Fer López's €7m value. This project rebuilds both.

**References instead of a second model as judge.** Checking numbers in code is exact and free. Its limit is that a true number can still support a weak argument.

## Data

Nothing is redistributed here. `python -m scout build` downloads it:

- [m-mahadi/top5-football-dataset](https://github.com/m-mahadi/top5-football-dataset), pinned to one commit: FBref, Understat, SofaScore and SoFIFA for 2024/25 and 2025/26.
- [olbauday/FPL-Core-Insights](https://github.com/olbauday/FPL-Core-Insights): Premier League matches for 2025/26 and 2026/27. This one is live, so the forward test changes as rounds are played.

Each source keeps the rights to its data. Check their terms before publishing or selling anything built on it.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

They cover the data faults above, hard limits in search, the correction loop with a scripted API, failure handling, and agreement between the Python and JavaScript engines.
