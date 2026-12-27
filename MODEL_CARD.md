# Model card

**Use it for** narrowing a long list to players worth watching. **Do not use it for** deciding a signing, agreeing a fee, or judging a player's fitness or character.

## Data

Outfield players with 900+ league minutes: 1,383 in 2024/25 and 1,396 in 2025/26, with 883 in both. Rankings use 2025/26 and do not include this season's form or transfers.

- 184 source rows use SofaScore xG where Understat was missing. On players with both, the two correlate at 0.99 for xG and 0.93 for expected assists.
- Values are Transfermarkt's published estimates. They are not fees, and no public source can verify what a club would accept. 1,393 of 1,396 players have one: 287 from October 2026 (Premier League squads), the rest from late May or June 2026.
- 1,274 players have a listed contract end date. 17 contracts were blanked because the source still listed the player at an earlier club. Deals signed after July 2026 are missing outside the Premier League. For a player on loan, the date may be the end of the loan.
- Twenty-five players listed under another first name are matched through a short alias table, and birth year and club still have to agree.
- Role is EA's best position, or for about one player in seven it is inferred (85% agreement out of fold, against 25% for always guessing the commonest role).

## Similarity

28 statistics, standardised within season, weighted by a metric learned from the 883 repeat players. Tested with five-fold cross-validation in which tested players were not used to learn the metric. Three variants of the learned metric scored within noise of each other. Cosine was kept because it reads as a percentage. That percentage is a style score, not a probability.

## Projections

Eight statistics, best of five methods by cross-validated error. Because the same folds chose the method and scored it, those scores are slightly generous. The 2026/27 test is free of that.

- Ranges are built to hold 80% of players. They held 79% to 80% in cross-validation and 69% to 83% on 2026/27, so treat them as a little narrow for some statistics.
- Trained only on players who kept 900+ minutes in both seasons, so it is optimistic for anyone at risk of losing their place.
- One season-to-season change was available for training.

## Moves

Output at a new club is the projection, plus a share of the gap in style between the two clubs, plus a league shift. Scored on 173 players who changed club, 75 of them between leagues, with each player left out. Error is 14% below repeating last season (11% to 18%), against 12% for the projection alone. The 80% ranges held 77% to 82%.

- One summer and winter of moves. Players who moved and then played under 900 minutes are not in the test, so it is optimistic about moves that fail.
- League shifts are mostly uncertain. The clearest is expected assists: lower in the Premier League, higher in Ligue 1.

## Fees and contracts

Fitted on 918 permanent sales by big five clubs from autumn 2014 to summer 2022, with market value, age and years left. The 80% range held for 80% of later sales.

- It says what sold players fetched. Players who were not sold, and frees, are not in it.
- Loans are detected by the player returning to the seller, so some loan fees may remain. Leaving out very small fees changes the last-year effect from −44% to −38%.
- FIFA squad files can miss a contract signed after the autumn. That blurs the effect rather than inventing one.
- Release clauses, options, wages and competition for the player are not included.
- The effect of extensions on value is an association. Form and minutes are only partly controlled for, through earlier value growth.

## Known limits

- Team style leaks into player numbers. Style matches are weaker for players who changed club (54% against 71%).
- Players above their role's average are pulled toward it, so real breakouts are under-projected.
- The figure check covers numbers, not reasoning.
- The evaluation requests were written by the author of the rule-based reader.
- The optional write-up has been tested with scripted replies only. Claude's accuracy has not been measured.
