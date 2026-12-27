# Player replacement model

Pick a club and the player leaving. The model ranks replacements from Europe's top five leagues by how alike they play and what they should produce **at that club**, and shows each one's market value, contract and likely fee.

![Replacing Bruno Guimarães at Newcastle](docs/screenshot.png)

Four models do the work, and each is tested on something that really happened:

| Question | Result | Compared with |
|---|---|---|
| How well does it predict a player's numbers after a move? 173 players who changed club | **14% less error** (95% interval 11% to 18%) | Assuming he repeats last season |
| Does it recognise the same player at his new club, among the 10 closest of 1,396? | **54%** | 45% for standard distance, 1% by chance |
| How much does a contract in its last year cut the fee? 918 sales, 2014 to 2022 | **44% lower** (37% to 52%) | A player of the same value and age with over three years left |
| Does knowing the contract help predict later fees? 290 sales in 2020 to 2022 | **11% less error** (7% to 14%) | Value and age alone |
| Projections on 2026/27 matches, which no model has seen. 114 Premier League players | **14% less error for non-penalty xG** (3% to 25%) | Repeating last season |

**What did not work as well.** Adjusting for the league is not a certain gain on its own (0.6 points, interval −0.1 to 1.5). On 2026/27 matches the other four testable statistics are not clearly better yet. Fee ranges are wide, because fees are: the 80% range runs from about half the middle estimate to double it.

## Does a contract raise market value?

Players who sign an extension gain about 39% in value that year against similar players who do not. But their value was already growing 15% faster the year before, because clubs extend players who are improving. In the year after signing the gap is about 10%. The fee is where contract length shows most clearly.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m scout build                                # downloads about 130 MB, trains and tests: about a minute
uvicorn scout.api:app                                # open http://localhost:8000
```

No API key is needed. The rankings, projections and fees never use a language model. If Claude credentials are present (`ant auth login`, or `ANTHROPIC_API_KEY`; [ant CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)), a button writes up the shortlist in plain English. Claude may not type a statistic: it writes references such as `{{934235.npxg}}`, the code fills them in, and a report with a typed number is sent back.

A `Dockerfile` is included, but the image has not been built and tested yet.

## How it works

```mermaid
flowchart LR
  A[Match statistics] --> S[Style model]
  A --> P[Projection] --> M[Move model: club style and league]
  T[Transfermarkt values and contracts] --> F[Fee model]
  S --> R[Ranking]
  M --> R
  R --> O[Shortlist with value, contract and fee range]
  F --> O
```

| File | Job |
|---|---|
| `scout/data.py`, `scout/ea.py` | Clean, validate and join the match statistics |
| `scout/market.py` | Transfermarkt values, contracts and moves, joined strictly |
| `scout/similarity.py` | Learned style metric and its retrieval test |
| `scout/projection.py`, `scout/forward.py` | Projections with ranges, and the 2026/27 test |
| `scout/transfers.py` | What changes when a player moves, and the backtest |
| `scout/contracts.py` | Contract length against fees and values |
| `scout/engine.py`, `scout/api.py`, `web/` | Ranking, FastAPI service, and the page, which also runs without a server |
| `scout/agent.py`, `scout/grounding.py`, `scout/evals.py` | The optional write-up and its figure check |

## Design choices

**Moves are the test.** A replacement model is only useful if it is right about players who change club, so that is what it is scored on. Every player is left out of the model that predicts him.

**Testing "similar" without labels.** A good style profile should recognise the same player a year later. The metric borrows within-class covariance normalisation from speaker recognition: statistics that swing between seasons for the same player count for less.

**Strict joins.** A value is attached only when name, birth year and club all agree. The published table had joined values on surname and age, so Fermín López of Barcelona carried Fer López's €7m.

**Contract length before the sale, not after.** Transfermarkt lists only today's contract. Past contract end dates come from the FIFA 15 to 22 squad files, published each autumn before the sales they are used to explain.

## Data

Nothing is redistributed here. `python -m scout build` downloads it:

- [m-mahadi/top5-football-dataset](https://github.com/m-mahadi/top5-football-dataset), pinned to one commit: FBref, Understat, SofaScore and SoFIFA for 2024/25 and 2025/26.
- [olbauday/FPL-Core-Insights](https://github.com/olbauday/FPL-Core-Insights): Premier League matches for 2025/26 and 2026/27. This one is live, so the forward test changes as rounds are played.

- [transfermarkt-datasets](https://github.com/dcaribou/transfermarkt-datasets): values, contracts and transfers for all five leagues. It stopped updating in July 2026.
- [oladeeayo/pl-catalogue](https://github.com/oladeeayo/pl-catalogue), pinned: Transfermarkt values and contracts for Premier League squads in October 2026.
- [eddwebster/football_analytics](https://github.com/eddwebster/football_analytics), pinned: FIFA 15 to 22 squad files.

Each source keeps the rights to its data. Check their terms before publishing or selling anything built on it.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

They cover the data faults above, the joins, hard limits in search, a fee model that has to recover a known contract effect, the correction loop with a scripted API, failure handling, and agreement between the Python and JavaScript engines.
