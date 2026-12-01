# +edge (Open Board)

Bets **spreads and over/unders** at the **opening line**, the market's least-informed price, using a model built to be closer to where the line closes. No moneylines and no NHL.

Tabs: **Results** · NFL · NBA · NCAAF · NCAAB · **Bet Log** (same layout as the Elo Board, with pink highlights).

## When bets lock (ET)

| Sport | Lock | Why |
|---|---|---|
| NBA | 11pm the night before | Openers post in the evening; the league injury report (due 5pm local) is already out |
| NCAAB | 11pm the night before | Most openers post overnight; small-conference lines may come later and lock when they appear |
| NFL | Sunday 9pm before the game's week | Next week's openers post Sunday evening |
| NCAAF | Sunday 3pm before the game's week | College openers post Sunday afternoon |

- Each game locks at the first update at or after its lock time that has a line. If ESPN has no line yet, the game locks when one appears and is marked **late**.
- The decision (bet or no bet) and the line are written once and never change. Grades are also written once.
- Each game's spread and total lock separately. Each one is a bet or a no-bet, frozen once.
- **Launch day only:** games on the day the board first runs use ESPN's published opening line (the book's first number and price) instead of our lock time, so there are plays right away. These are marked "opener" in the Bet Log. Other games whose opener came before launch, such as this week's football, aren't tracked.

## The model

1. **Spread ratings.** These are the Elo Board sources: nfelo, ESPN BPI, Sagarin and Barttorvik (tempo-adjusted).
2. **Home edge.** Same as the Elo Board, plus extra for altitude (DEN +1.0, UTAH +0.5).
3. **Rest and travel.**
   - NBA: back-to-back −1.5, 2+ days rest +0.3.
   - NFL: off a bye +0.6, short week −0.5, West Coast team at a 1pm ET kickoff −0.8.
4. **NBA player availability.** Each player's value is (Game Score per game − 6) × 0.4 points, capped at 8. It's multiplied by the share of team games he has played, since the rating already reflects the games he missed. It's then weighted by his chance to sit: Out 100%, Doubtful 80%, Questionable 50%, Day-to-day 35%. An "Out" listing counts only while it's fresh (updated within 3 days); older ones are long absences the ratings already carry.
5. **Totals.**
   - NCAAB: Barttorvik adjusted offense × opponent's adjusted defense × expected possessions.
   - NFL, NBA, NCAAF: every completed game this season is fit as points = league average + team offense + opponent defense. The fit is refreshed daily, with a few games of league-average scoring blended in so early-season numbers are shrunk.
   - NBA missing players also lower the total by half their point value.
6. **Blend with the market.** Fair line = opener + *w* × (model − opener). *w* starts at 45–50% for spreads and 35% for totals. Each is replaced by its measured value once that market has 150 closed games (see below).
7. **Pink highlight.** The fair cover chance beats the price's break-even by 2.5% or more, the price is between −300 and +300, and the market isn't flagged.
8. **Flag.** If the opener is far from the model, the line probably knows something the model doesn't, so that market is not bet.
   - Spreads: NFL 6, NBA 7, NCAAF 12, NCAAB 8.
   - Totals: NFL 7, NBA 10, NCAAF 12, NCAAB 10.

## Results

- P&L, record, ROI and **CLV**, where the closing line is the last line before the game starts.
- Spreads and totals each get their own record, units, ROI and CLV.
- **Market agreement.** Measured separately for spreads and totals. For every locked game, bet or not, how far the line moved from the opener toward the model by the close.
  - **Gap closed** is the regression slope. 40% means the market moved 40% of the way to the model on average.
  - Above 0 means the model sees something real. This shows up long before W-L does.
  - After 150 closed games, this number becomes that market's trust weight, clamped to 15–75%.

## Setup

These steps are the same as for the Elo Board. No API key is needed.

1. Create a public GitHub repo named `open-board`. Upload `ob/`, `docs/`, `.github/`, `requirements.txt` and `README.md`.
2. Settings → Actions → General → Workflow permissions → **Read and write**.
3. Settings → Pages → Deploy from a branch → **main** / **/docs**.
4. Add `open-board` to the fine-grained token that your cron job uses (Actions: Read and write).
5. On cron-job.org, duplicate the Elo Board job and change `elo-board` to `open-board` in the URL. Keep it running every 15 minutes, 24/7, because the locks happen at night.
6. Actions → update → Run workflow. The site is at `https://michaelmoshier1-rgb.github.io/open-board/`.

All settings are in `ob/config.py`.
