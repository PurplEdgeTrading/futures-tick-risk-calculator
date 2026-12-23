import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import tick_risk_calc as trc  # noqa: E402

SPECS = {
    "MNQ": ("0.25", "0.50", "2.00"),
    "NQ": ("0.25", "5.00", "20.00"),
    "MES": ("0.25", "1.25", "5.00"),
    "ES": ("0.25", "12.50", "50.00"),
    "MGC": ("0.10", "1.00", "10.00"),
    "GC": ("0.10", "10.00", "100.00"),
    "MCL": ("0.01", "1.00", "100.00"),
    "CL": ("0.01", "10.00", "1000.00"),
}


class TestContractSpecs(unittest.TestCase):
    def test_exactly_eight_contracts(self):
        self.assertEqual(set(trc.CONTRACTS), set(SPECS))

    def test_all_eight_specs_match_table(self):
        for sym, (tick, tv, pv) in SPECS.items():
            with self.subTest(sym=sym):
                s = trc.contract_spec(sym)
                self.assertEqual(s["tick_size"], Decimal(tick))
                self.assertEqual(s["tick_value"], Decimal(tv))
                self.assertEqual(s["point_value"], Decimal(pv))
                # tick value must equal tick size x point value
                self.assertEqual(s["tick_size"] * s["point_value"], s["tick_value"])

    def test_symbol_case_insensitive(self):
        self.assertEqual(trc.contract_spec(" mnq ")["symbol"], "MNQ")

    def test_micro_full_equivalence_is_ten(self):
        for micro, full in (("MNQ", "NQ"), ("MES", "ES"), ("MGC", "GC"), ("MCL", "CL")):
            with self.subTest(pair=micro):
                self.assertEqual(trc.contract_spec(full)["point_value"],
                                 10 * trc.contract_spec(micro)["point_value"])
                self.assertEqual(trc.EQUIVALENTS[full], (micro, Decimal("10")))
                self.assertEqual(trc.EQUIVALENTS[micro][0], full)


class TestTicks(unittest.TestCase):
    def test_ticks_to_dollars_all_contracts(self):
        for sym, (_tick, tv, _pv) in SPECS.items():
            with self.subTest(sym=sym):
                self.assertEqual(trc.ticks_to_dollars(sym, 10), float(Decimal(tv) * 10))

    def test_ticks_and_points_give_same_risk(self):
        for sym, (tick, _tv, _pv) in SPECS.items():
            with self.subTest(sym=sym):
                ticks = 40
                pts = Decimal(tick) * ticks
                a = trc.position_size(sym, 100000, ticks, unit="ticks")
                b = trc.position_size(sym, 100000, pts, unit="points")
                self.assertEqual(a["risk_per_contract"], b["risk_per_contract"])
                self.assertEqual(a["contracts"], b["contracts"])

    def test_decimal_ticks_no_float_drift(self):
        # 3 ticks GC = 0.30 points = $30; $300 must give exactly 10 contracts.
        r = trc.position_size("GC", 300, 3, unit="ticks")
        self.assertEqual(r["risk_per_contract"], 30.0)
        self.assertEqual(r["contracts"], 10)
        self.assertEqual(r["unused_budget"], 0.0)


class TestPositionSize(unittest.TestCase):
    def test_pillar_table_b_mnq_200(self):
        rows = {12: (24.0, 8, 192.0, 8.0), 20: (40.0, 5, 200.0, 0.0),
                31: (62.0, 3, 186.0, 14.0), 40: (80.0, 2, 160.0, 40.0)}
        for stop, (rpc, n, planned, unused) in rows.items():
            with self.subTest(stop=stop):
                r = trc.position_size("MNQ", 200, stop)
                self.assertEqual((r["risk_per_contract"], r["contracts"],
                                  r["planned_risk"], r["unused_budget"]),
                                 (rpc, n, planned, unused))

    def test_always_rounds_down(self):
        r = trc.position_size("ES", 499.99, 4)  # $200 per contract -> 2.49
        self.assertEqual(r["contracts"], 2)
        self.assertLessEqual(r["total_exposure"], 499.99)

    def test_zero_contracts_when_budget_too_small(self):
        r = trc.position_size("NQ", 399, 20)  # $400 per contract
        self.assertEqual(r["contracts"], 0)
        self.assertEqual(r["planned_risk"], 0.0)
        self.assertEqual(r["unused_budget"], 399.0)
        self.assertEqual(r["equivalent_contracts"], 0.0)

    def test_commission_counted_and_never_overflows_budget(self):
        r = trc.position_size("MNQ", 200, 20, commission="1.24")  # 41.24 each -> 4
        self.assertEqual(r["contracts"], 4)
        self.assertEqual(r["planned_risk"], 160.0)
        self.assertEqual(r["fees"], 4.96)
        self.assertEqual(r["total_exposure"], 164.96)
        self.assertEqual(r["unused_budget"], 35.04)

    def test_commission_pushes_to_zero(self):
        r = trc.position_size("MNQ", 40, 20, commission=0.5)
        self.assertEqual(r["contracts"], 0)
        self.assertEqual(r["total_exposure"], 0.0)

    def test_full_to_micro_equivalent(self):
        r = trc.position_size("NQ", 1000, 20)  # $400 each -> 2 NQ
        self.assertEqual(r["contracts"], 2)
        self.assertEqual((r["equivalent_symbol"], r["equivalent_contracts"]), ("MNQ", 20.0))

    def test_crude_oil_point_value(self):
        r = trc.position_size("CL", 1000, 0.45)  # $450 each
        self.assertEqual(r["contracts"], 2)
        self.assertEqual(r["stop_ticks"], 45.0)


class TestDailyLossBuffer(unittest.TestCase):
    def test_pillar_worked_example(self):
        r = trc.daily_loss_buffer(1000, 800, 100, 250, "MNQ", 25)
        self.assertEqual(r["remaining_before_limit"], 200.0)
        self.assertEqual(r["net_buffer"], 100.0)
        self.assertEqual(r["allowed_risk"], 100.0)
        self.assertEqual(r["contracts"], 2)
        self.assertFalse(r["done_for_the_day"])

    def test_personal_cap_binds(self):
        r = trc.daily_loss_buffer(1000, 0, 100, 250, "MNQ", 25)
        self.assertEqual(r["net_buffer"], 900.0)
        self.assertEqual(r["allowed_risk"], 250.0)
        self.assertEqual(r["contracts"], 5)

    def test_cushion_larger_than_remaining_clamps_to_zero(self):
        r = trc.daily_loss_buffer(1000, 950, 100, 250, "MNQ", 25)
        self.assertEqual(r["remaining_before_limit"], 50.0)
        self.assertEqual(r["net_buffer"], 0.0)
        self.assertEqual(r["allowed_risk"], 0.0)
        self.assertEqual(r["contracts"], 0)
        self.assertTrue(r["done_for_the_day"])

    def test_loss_beyond_limit_clamps_to_zero(self):
        r = trc.daily_loss_buffer(1000, 1200, 0, 250, "ES", 4)
        self.assertEqual(r["remaining_before_limit"], 0.0)
        self.assertEqual(r["allowed_risk"], 0.0)
        self.assertTrue(r["done_for_the_day"])

    def test_allowed_risk_below_one_contract_is_done(self):
        r = trc.daily_loss_buffer(1000, 800, 100, 250, "NQ", 25)  # $500 per NQ
        self.assertEqual(r["allowed_risk"], 100.0)
        self.assertEqual(r["contracts"], 0)
        self.assertTrue(r["done_for_the_day"])

    def test_buffer_stop_in_ticks(self):
        r = trc.daily_loss_buffer(1000, 800, 100, 250, "MNQ", 100, unit="ticks")
        self.assertEqual(r["risk_per_contract"], 50.0)
        self.assertEqual(r["contracts"], 2)


class TestInvalidInputs(unittest.TestCase):
    def test_unknown_symbol(self):
        with self.assertRaises(ValueError):
            trc.position_size("XYZ", 200, 10)

    def test_zero_or_negative_stop(self):
        for stop in (0, -5):
            with self.subTest(stop=stop), self.assertRaises(ValueError):
                trc.position_size("MNQ", 200, stop)

    def test_negative_money_inputs(self):
        with self.assertRaises(ValueError):
            trc.position_size("MNQ", -1, 10)
        with self.assertRaises(ValueError):
            trc.position_size("MNQ", 200, 10, commission=-1)
        with self.assertRaises(ValueError):
            trc.daily_loss_buffer(1000, -5, 0, 250, "MNQ", 10)

    def test_non_numeric_bool_nan_inf(self):
        for bad in ("abc", True, "nan", "inf", None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                trc.position_size("MNQ", bad, 10)

    def test_bad_unit(self):
        with self.assertRaises(ValueError):
            trc.position_size("MNQ", 200, 10, unit="inches")


class TestCli(unittest.TestCase):
    def _run(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = trc.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_cli_size_json(self):
        code, out, _ = self._run(["size", "MNQ", "--risk", "200", "--stop", "12", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["contracts"], 8)

    def test_cli_buffer_json(self):
        code, out, _ = self._run(["buffer", "MNQ", "--limit", "1000", "--taken", "800",
                                  "--cushion", "100", "--cap", "250", "--stop", "25", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["allowed_risk"], 100.0)

    def test_cli_ticks(self):
        code, out, _ = self._run(["ticks", "ES", "8", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["dollars"], 100.0)

    def test_cli_error_exit_code(self):
        code, _, err = self._run(["size", "XYZ", "--risk", "200", "--stop", "12"])
        self.assertEqual(code, 1)
        self.assertIn("unsupported symbol", err)


if __name__ == "__main__":
    unittest.main()
