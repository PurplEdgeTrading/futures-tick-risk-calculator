# futures-tick-risk-calculator

A small futures tick-to-dollar, position size and daily loss buffer calculator. One self-contained bilingual web page (Hebrew / English) plus a pure Python standard library module. No dependencies, MIT licence.

> General educational arithmetic tool, not investment advice. It does not connect to any broker or platform, sends no data anywhere and does not place orders.

## What is in the box

| File | What it does |
|---|---|
| `index.html` | Interactive calculator. Open it in any browser, works offline. Hebrew (RTL) / English (LTR) toggle. No external assets, no cookies, no tracking. |
| `tick_risk_calc.py` | The same arithmetic as a Python library and command line tool. |
| `test_tick_risk_calc.py` | `unittest` suite. |

## Formulas

Position size:

```
stop_points        = stop_ticks x tick_size            (when the stop is entered in ticks)
risk_per_contract  = stop_points x point_value
contracts          = floor(risk_budget / (risk_per_contract + round_turn_commission))
planned_risk       = contracts x risk_per_contract
fees               = contracts x round_turn_commission
total_exposure     = planned_risk + fees
unused_budget      = risk_budget - total_exposure
```

Daily loss buffer and next-trade cap:

```
remaining      = max(0, daily_loss_limit - loss_taken_today)
net_buffer     = max(0, remaining - personal_cushion)
allowed_risk   = max(0, min(net_buffer, personal_max_risk_per_trade))
contracts      = floor(allowed_risk / risk_per_contract)       # 0 = done for the day
```

Always round **down**. Fees and slippage can make the real loss larger than the planned risk.

## Supported contracts

Values follow public CME contract specifications. Always verify them on the exchange before trading.

| Symbol | Name | Tick size | Tick value | Point value |
|---|---|---|---|---|
| MNQ | Micro E-mini Nasdaq-100 | 0.25 | $0.50 | $2.00 |
| NQ | E-mini Nasdaq-100 | 0.25 | $5.00 | $20.00 |
| MES | Micro E-mini S&P 500 | 0.25 | $1.25 | $5.00 |
| ES | E-mini S&P 500 | 0.25 | $12.50 | $50.00 |
| MGC | Micro Gold | 0.10 | $1.00 | $10.00 |
| GC | Gold Futures | 0.10 | $10.00 | $100.00 |
| MCL | Micro WTI Crude Oil | 0.01 | $1.00 | $100.00 |
| CL | WTI Crude Oil | 0.01 | $10.00 | $1,000.00 |

Each micro contract is one tenth of its full-size pair: 1 NQ = 10 MNQ, 1 ES = 10 MES, 1 GC = 10 MGC, 1 CL = 10 MCL.

## Use

Command line:

```
python tick_risk_calc.py size MNQ --risk 200 --stop 12
python tick_risk_calc.py size ES --risk 500 --stop 16 --unit ticks --commission 4.50 --json
python tick_risk_calc.py buffer MNQ --limit 1000 --taken 800 --cushion 100 --cap 250 --stop 25
python tick_risk_calc.py ticks NQ 10
```

As a library:

```python
from tick_risk_calc import position_size, daily_loss_buffer

position_size("MNQ", 200, 12)["contracts"]                       # 8
daily_loss_buffer(1000, 800, 100, 250, "MNQ", 25)["allowed_risk"]  # 100.0
```

A stop of zero or less, a negative money value, a non-number or an unknown symbol raises `ValueError`. A budget smaller than the cost of one contract returns `0` contracts.

## Example: MNQ with a $200 risk budget

| Stop (points) | Risk per contract | Contracts | Planned risk | Unused budget |
|---|---|---|---|---|
| 12 | $24 | 8 | $192 | $8 |
| 20 | $40 | 5 | $200 | $0 |
| 31 | $62 | 3 | $186 | $14 |
| 40 | $80 | 2 | $160 | $40 |

## Example: daily loss buffer

The numbers are illustrative only and do not describe any specific firm. $1,000 daily loss limit, $800 already lost today, $100 personal cushion, $250 personal cap per trade:

1. Left before the limit: $1,000 − $800 = $200.
2. After the cushion: $200 − $100 = $100.
3. Allowed risk on the next trade: the lower of $100 and $250 = $100.
4. MNQ with a 25-point stop risks $50 per contract, so 2 contracts.

## Tests

```
python -m unittest discover -v
```

## Disclaimer

Nothing here is investment advice, investment marketing or portfolio management as defined in Israel Regulation of Investment Advice, Investment Marketing and Investment Portfolio Management Law, 5755-1995. Educational arithmetic tool only. Trading futures involves risk of financial loss.

מידע כללי ולימודי בלבד. אין בו ייעוץ השקעות, שיווק השקעות או ניהול תיקי השקעות לפי חוק הסדרת העיסוק בייעוץ השקעות, בשיווק השקעות ובניהול תיקי השקעות, התשנ"ה-1995. כלי חישוב מתמטי בלבד. מסחר בחוזים עתידיים כרוך בסיכון להפסד כספי.

## Licence

MIT, (c) 2026 PURPLEDGE TECHNOLOGIES LTD. See `LICENSE`.

Published by [PURPLEDGE TECHNOLOGIES LTD](https://purpledge.io).
