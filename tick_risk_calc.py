"""Futures tick-to-dollar and daily loss buffer calculator (standard library only).

Position size (Tab 1 of index.html):
    stop_points        = stop_ticks x tick_size          (when the stop is in ticks)
    risk_per_contract  = stop_points x point_value
    cost_per_contract  = risk_per_contract + commission_round_turn
    contracts          = floor(risk_budget / cost_per_contract)   # always round DOWN
    planned_risk       = contracts x risk_per_contract
    fees               = contracts x commission_round_turn
    total_exposure     = planned_risk + fees
    unused_budget      = risk_budget - total_exposure

Daily loss buffer (Tab 2 of index.html):
    remaining          = max(0, daily_loss_limit - loss_taken_today)
    net_buffer         = max(0, remaining - cushion)
    allowed_risk       = max(0, min(net_buffer, personal_max_risk))
    contracts          = floor(allowed_risk / risk_per_contract)  # 0 = done for the day

Contract specifications follow public CME specs. Always verify them on the
exchange before trading.

General educational arithmetic tool. Nothing here is investment advice,
investment marketing or portfolio management as defined in Israel Regulation
of Investment Advice, Investment Marketing and Investment Portfolio Management
Law, 5755-1995. Trading futures involves risk of financial loss.
"""

import argparse
import json
import sys
from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal, InvalidOperation

__all__ = [
    "CONTRACTS",
    "EQUIVALENTS",
    "contract_spec",
    "stop_to_points",
    "ticks_to_dollars",
    "position_size",
    "daily_loss_buffer",
    "main",
]

# symbol: (name, tick_size, tick_value_usd, point_value_usd)
CONTRACTS = {
    "MNQ": ("Micro E-mini Nasdaq-100", Decimal("0.25"), Decimal("0.50"), Decimal("2.00")),
    "NQ": ("E-mini Nasdaq-100", Decimal("0.25"), Decimal("5.00"), Decimal("20.00")),
    "MES": ("Micro E-mini S&P 500", Decimal("0.25"), Decimal("1.25"), Decimal("5.00")),
    "ES": ("E-mini S&P 500", Decimal("0.25"), Decimal("12.50"), Decimal("50.00")),
    "MGC": ("Micro Gold", Decimal("0.10"), Decimal("1.00"), Decimal("10.00")),
    "GC": ("Gold Futures", Decimal("0.10"), Decimal("10.00"), Decimal("100.00")),
    "MCL": ("Micro WTI Crude Oil", Decimal("0.01"), Decimal("1.00"), Decimal("100.00")),
    "CL": ("WTI Crude Oil", Decimal("0.01"), Decimal("10.00"), Decimal("1000.00")),
}

# micro <-> full-size pairs; 10 micro contracts = 1 full-size contract.
EQUIVALENTS = {
    "MNQ": ("NQ", Decimal("0.1")),
    "NQ": ("MNQ", Decimal("10")),
    "MES": ("ES", Decimal("0.1")),
    "ES": ("MES", Decimal("10")),
    "MGC": ("GC", Decimal("0.1")),
    "GC": ("MGC", Decimal("10")),
    "MCL": ("CL", Decimal("0.1")),
    "CL": ("MCL", Decimal("10")),
}

_CENT = Decimal("0.01")


def _num(value, name, allow_zero=True):
    if isinstance(value, bool):
        raise ValueError("%s must be a number" % name)
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("%s must be a number" % name)
    if not number.is_finite():
        raise ValueError("%s must be a finite number" % name)
    if number < 0 or (number == 0 and not allow_zero):
        raise ValueError("%s must be %s" % (name, "zero or more" if allow_zero else "greater than zero"))
    return number


def _money(value):
    return float(value.quantize(_CENT, rounding=ROUND_HALF_UP))


def contract_spec(symbol):
    """Return the contract spec dict for a symbol (case-insensitive)."""
    key = str(symbol).strip().upper()
    if key not in CONTRACTS:
        raise ValueError("unsupported symbol %r; choose one of: %s" % (symbol, ", ".join(CONTRACTS)))
    name, tick_size, tick_value, point_value = CONTRACTS[key]
    return {
        "symbol": key,
        "name": name,
        "tick_size": tick_size,
        "tick_value": tick_value,
        "point_value": point_value,
        "ticks_per_point": point_value / tick_value,
    }


def stop_to_points(symbol, stop, unit="points"):
    """Convert a stop distance in 'points' or 'ticks' to points (Decimal)."""
    spec = contract_spec(symbol)
    distance = _num(stop, "stop", allow_zero=False)
    unit = str(unit).strip().lower()
    if unit in ("points", "point", "pts", "p"):
        return distance
    if unit in ("ticks", "tick", "t"):
        return distance * spec["tick_size"]
    raise ValueError("unit must be 'points' or 'ticks'")


def ticks_to_dollars(symbol, ticks):
    """Dollar value of a number of ticks for one contract."""
    spec = contract_spec(symbol)
    return _money(_num(ticks, "ticks") * spec["tick_value"])


def _risk_per_contract(symbol, stop, unit):
    spec = contract_spec(symbol)
    points = stop_to_points(symbol, stop, unit)
    return spec, points, points * spec["point_value"]


def position_size(symbol, risk_budget, stop, unit="points", commission=0):
    """Max contracts for a risk budget. Contracts are always floored."""
    spec, points, rpc = _risk_per_contract(symbol, stop, unit)
    budget = _num(risk_budget, "risk_budget")
    fee = _num(commission, "commission")
    contracts = int((budget / (rpc + fee)).to_integral_value(rounding=ROUND_FLOOR))
    planned = contracts * rpc
    fees = contracts * fee
    total = planned + fees
    other, ratio = EQUIVALENTS[spec["symbol"]]
    return {
        "symbol": spec["symbol"],
        "stop_points": float(points),
        "stop_ticks": float(points / spec["tick_size"]),
        "risk_per_contract": _money(rpc),
        "contracts": contracts,
        "planned_risk": _money(planned),
        "fees": _money(fees),
        "total_exposure": _money(total),
        "unused_budget": _money(budget - total),
        "equivalent_symbol": other,
        "equivalent_contracts": float(contracts * ratio),
    }


def daily_loss_buffer(daily_loss_limit, loss_taken, cushion, max_risk_per_trade,
                      symbol, stop, unit="points"):
    """Remaining room before a daily loss limit and the next-trade cap."""
    limit = _num(daily_loss_limit, "daily_loss_limit")
    taken = _num(loss_taken, "loss_taken")
    pad = _num(cushion, "cushion")
    cap = _num(max_risk_per_trade, "max_risk_per_trade")
    spec, points, rpc = _risk_per_contract(symbol, stop, unit)
    zero = Decimal("0")
    remaining = max(zero, limit - taken)
    net_buffer = max(zero, remaining - pad)
    allowed = max(zero, min(net_buffer, cap))
    contracts = int((allowed / rpc).to_integral_value(rounding=ROUND_FLOOR))
    return {
        "symbol": spec["symbol"],
        "remaining_before_limit": _money(remaining),
        "net_buffer": _money(net_buffer),
        "allowed_risk": _money(allowed),
        "risk_per_contract": _money(rpc),
        "contracts": contracts,
        "done_for_the_day": contracts == 0,
    }


def _build_parser():
    p = argparse.ArgumentParser(
        prog="tick_risk_calc.py",
        description="Futures tick-to-dollar, position size and daily loss buffer arithmetic. "
                    "Educational tool only; not investment advice.",
    )
    sub = p.add_subparsers(dest="cmd")

    s = sub.add_parser("size", help="max contracts for a risk budget")
    s.add_argument("symbol")
    s.add_argument("--risk", required=True, help="risk budget in USD")
    s.add_argument("--stop", required=True, help="stop distance")
    s.add_argument("--unit", default="points", choices=["points", "ticks"])
    s.add_argument("--commission", default="0", help="round-turn commission per contract, USD")
    s.add_argument("--json", action="store_true")

    b = sub.add_parser("buffer", help="daily loss buffer and next-trade cap")
    b.add_argument("symbol")
    b.add_argument("--limit", required=True, help="daily loss limit, USD")
    b.add_argument("--taken", required=True, help="loss already taken today, USD")
    b.add_argument("--cushion", default="0", help="personal cushion for fees/slippage, USD")
    b.add_argument("--cap", required=True, help="personal max risk per trade, USD")
    b.add_argument("--stop", required=True, help="stop distance")
    b.add_argument("--unit", default="points", choices=["points", "ticks"])
    b.add_argument("--json", action="store_true")

    t = sub.add_parser("ticks", help="dollar value of N ticks")
    t.add_argument("symbol")
    t.add_argument("ticks")
    t.add_argument("--json", action="store_true")
    return p


def main(argv=None):
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        return 2
    try:
        if args.cmd == "size":
            result = position_size(args.symbol, args.risk, args.stop, args.unit, args.commission)
        elif args.cmd == "buffer":
            result = daily_loss_buffer(args.limit, args.taken, args.cushion, args.cap,
                                       args.symbol, args.stop, args.unit)
        else:
            result = {"symbol": contract_spec(args.symbol)["symbol"],
                      "ticks": float(_num(args.ticks, "ticks")),
                      "dollars": ticks_to_dollars(args.symbol, args.ticks)}
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result, sort_keys=True))
    else:
        for k, v in result.items():
            print("%-22s %s" % (k, v))
    return 0


if __name__ == "__main__":
    sys.exit(main())
