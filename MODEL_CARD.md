# Model card

**Use it for** narrowing a long list to players worth watching. **Do not use it for** deciding a signing, setting a fee, or judging a player's fitness or character.

## Data

Outfield players with 900+ league minutes: 1,383 in 2024/25 and 1,396 in 2025/26, with 883 in both. Rankings use 2025/26 and do not include this season's form or transfers.

- 184 source rows use SofaScore xG where Understat was missing. On players with both, the two correlate at 0.99 for xG and 0.93 for expected assists.
- Values, contracts, height and foot are from EA FC 26. Values are a game's estimates, not market prices. Players without a certain match are left blank, and a value filter reports how many it left out.
- Role is EA's best position, or for about one player in seven it is inferred (85% agreement out of fold, against 25% for always guessing the commonest role).

## Similarity

28 statistics, standardised within season, weighted by a metric learned from the 883 repeat players. Tested with five-fold cross-validation in which tested players were not used to learn the metric. Three variants of the learned metric scored within noise of each other. Cosine was kept because it reads as a percentage. That percentage is a style score, not a probability.

## Projections

Eight statistics, best of five methods by cross-validated error. Because the same folds chose the method and scored it, those scores are slightly generous. The 2026/27 test is free of that.

- Ranges are built to hold 80% of players. They held 79% to 80% in cross-validation and 69% to 83% on 2026/27, so treat them as a little narrow for some statistics.
- Trained only on players who kept 900+ minutes in both seasons, so it is optimistic for anyone at risk of losing their place.
- One season-to-season change was available for training.

## Known limits

- Leagues are not adjusted for strength.
- Team style leaks into player numbers. Results are weaker for players who changed club (54% against 71%).
- Players above their role's average are pulled toward it, so real breakouts are under-projected.
- The figure check covers numbers, not reasoning.
- The evaluation requests were written by the author of the rule-based reader.
- Claude's planning accuracy on those requests has not been measured.
