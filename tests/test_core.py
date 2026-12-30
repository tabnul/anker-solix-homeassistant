"""Tests for the pure control core. Run: python -m unittest discover tests"""
import builtins
import importlib.util
import pathlib
import unittest

builtins.pyscript_compile = lambda f: f  # no-op shim for the pyscript decorator
_CORE = pathlib.Path(__file__).resolve().parents[1] / "pyscript" / "modules" / "anker_solix_control_core.py"
_spec = importlib.util.spec_from_file_location("core", _CORE)
core = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(core)

SETTINGS = {"start_discharging_at": 100, "start_charging_at": -300, "discharge_buffer": 5,
            "charge_buffer": 50, "min_soc": 10, "max_soc": 100, "hysteresis": 10,
            "share_at": 80, "share_until": 50,
            "start_factor": 0.75, "balance_factor": 1.0, "idle_band": 30}


def bat(id, soc=50, charging=0, discharging=0, flow="charge", target=0, available=True, cap=2000):
    return {"id": id, "available": available, "soc": soc, "charging": charging,
            "discharging": discharging, "flow": flow, "target": target, "target_max": 2500,
            "quick_charge": 2400, "quick_discharge": 2300, "smart_charge": cap, "smart_discharge": cap}


def inp(batteries, mode="Smart Matching", p1=0, changed=False, lost=False, dl="1", cl="1"):
    return {"mode": mode, "mode_changed": changed, "p1": p1, "p1_lost": lost,
            "discharge_lead": dl, "charge_lead": cl, "settings": dict(SETTINGS),
            "batteries": batteries}


class FixedModes(unittest.TestCase):
    def test_quick_charge_clamped_to_device_max(self):
        b = bat("1")
        b["quick_charge"] = 3450
        r = core.decide(inp([b, bat("2")], mode="Quick Charge"))
        self.assertEqual(r["targets"], {"1": ("charge", 2500), "2": ("charge", 2400)})

    def test_quick_discharge(self):
        r = core.decide(inp([bat("1"), bat("2")], mode="Quick Discharge"))
        self.assertEqual(r["targets"]["2"], ("discharge", 2300))

    def test_standby_and_unavailable_battery_skipped(self):
        r = core.decide(inp([bat("1"), bat("2", available=False)], mode="Standby"))
        self.assertEqual(r["targets"], {"1": ("charge", 0)})

    def test_manual_only_stops_on_change(self):
        self.assertEqual(core.decide(inp([bat("1")], mode="Manual"))["targets"], {})
        self.assertEqual(core.decide(inp([bat("1")], mode="Manual", changed=True))["targets"],
                         {"1": ("charge", 0)})


class Discharge(unittest.TestCase):
    def test_start_uses_start_factor_and_lead_first(self):
        r = core.decide(inp([bat("1", soc=60), bat("2", soc=55)], p1=1005))
        self.assertEqual(r["branch"], "discharge: start")
        self.assertEqual(r["targets"], {"1": ("discharge", 750), "2": ("discharge", 0)})

    def test_high_load_is_shared(self):
        r = core.decide(inp([bat("1", soc=60), bat("2", soc=55)], p1=3005))
        self.assertEqual(r["targets"], {"1": ("discharge", 1125), "2": ("discharge", 1125)})

    def test_lead_switches_with_hysteresis(self):
        r = core.decide(inp([bat("1", soc=40), bat("2", soc=50)], p1=1005))
        self.assertEqual(r["discharge_lead"], "2")
        r = core.decide(inp([bat("1", soc=45), bat("2", soc=50)], p1=1005))
        self.assertEqual(r["discharge_lead"], "1")

    def test_no_start_while_still_charging(self):
        r = core.decide(inp([bat("1", charging=200), bat("2")], mode="Smart Discharge Only", p1=1000))
        self.assertNotEqual(r["branch"], "discharge: start")

    def test_balance_full_factor(self):
        b = [bat("1", soc=60, discharging=500, flow="discharge", target=500), bat("2", flow="discharge")]
        r = core.decide(inp(b, p1=305))
        self.assertEqual(r["branch"], "discharge: balance")
        self.assertEqual(r["targets"]["1"], ("discharge", 800))

    def test_balance_skips_when_target_right(self):
        b = [bat("1", soc=60, discharging=500, flow="discharge", target=500), bat("2", flow="discharge")]
        r = core.decide(inp(b, mode="Smart Discharge Only", p1=5))
        self.assertEqual(r["targets"], {})

    def test_smart_matching_does_not_stop_running_discharge(self):
        # old automation bug: the charge stop branch killed a discharge in Smart Matching
        b = [bat("1", soc=60, discharging=500, flow="discharge", target=500), bat("2", flow="discharge")]
        self.assertEqual(core.decide(inp(b, p1=5))["targets"], {})

    def test_stop_when_not_needed(self):
        b = [bat("1", soc=60, flow="discharge", target=500), bat("2", flow="discharge")]
        r = core.decide(inp(b, p1=-100))
        self.assertEqual(r["branch"], "discharge: stop")
        self.assertEqual(r["targets"]["1"], ("charge", 0))

    def test_stop_at_min_soc(self):
        b = [bat("1", soc=10, discharging=500, flow="discharge", target=500), bat("2", soc=8)]
        self.assertEqual(core.decide(inp(b, p1=500))["branch"], "discharge: stop")

    def test_device_limit_stricter_than_helper(self):
        # helper min 10 %, device cut-off 20 %: battery 1 (18 %) is empty for the device
        b1 = dict(bat("1", soc=18), device_min_soc=20)
        r = core.decide(inp([b1, bat("2", soc=15)], p1=1005))
        self.assertEqual(r["discharge_lead"], "2")
        self.assertEqual(r["targets"], {"1": ("discharge", 0), "2": ("discharge", 750)})

    def test_unavailable_battery_left_out(self):
        b = [bat("1", soc=60), bat("2", soc=90, available=False)]
        r = core.decide(inp(b, p1=3005))
        self.assertEqual(r["targets"], {"1": ("discharge", 2000)})


class Charge(unittest.TestCase):
    def test_start_lowest_soc_leads(self):
        r = core.decide(inp([bat("1", soc=60), bat("2", soc=40)], mode="Smart Charge Only", p1=-1050))
        self.assertEqual(r["branch"], "charge: start")
        self.assertEqual(r["charge_lead"], "2")
        self.assertEqual(r["targets"], {"1": ("charge", 0), "2": ("charge", 750)})

    def test_not_in_discharge_only_mode(self):
        r = core.decide(inp([bat("1")], mode="Smart Discharge Only", p1=-1000))
        self.assertEqual(r["targets"], {})

    def test_stop_at_max_soc(self):
        b = [bat("1", soc=100, charging=500, target=500), bat("2", soc=100)]
        self.assertEqual(core.decide(inp(b, p1=-500))["branch"], "charge: stop")

    def test_three_batteries(self):
        b = [bat("1", soc=30), bat("2", soc=20), bat("3", soc=25)]
        r = core.decide(inp(b, mode="Smart Charge Only", p1=-6050, cl="2"))
        self.assertEqual(r["targets"], {"2": ("charge", 1500), "3": ("charge", 1500), "1": ("charge", 1500)})


class Sharing(unittest.TestCase):
    """Smart power 2000 W each: join above 1600 W, leave at or below 1000 W."""

    def follow(self, loads, caps=(2000, 2000), mode="Smart Discharge Only"):
        """Run cycles on a list of house loads; returns the targets after each cycle."""
        sign, flow = (1, "discharge") if mode == "Smart Discharge Only" else (-1, "charge")
        buffer = SETTINGS["discharge_buffer" if sign == 1 else "charge_buffer"]
        watts, out = [100, 0], []  # the lead already runs at a low load
        for load in loads:
            b = [bat(str(i + 1), flow=flow, target=w, cap=c, **{flow[:-1] + "ing": w})
                 for i, (w, c) in enumerate(zip(watts, caps))]
            res = core.decide(inp(b, mode=mode, p1=sign * (load + buffer - sum(watts))))
            if res["targets"]:
                watts = [res["targets"][k][1] for k in ("1", "2")]
            self.assertEqual(sum(watts), load)
            out.append(tuple(watts))
        return out

    def test_no_switching_around_the_limit_of_one_battery(self):
        out = self.follow([1500, 2050, 1950, 2100, 1900, 1550, 2050])
        self.assertEqual(out[0], (1500, 0))
        self.assertTrue(all(w2 > 0 for _, w2 in out[1:]))

    def test_no_switching_around_the_join_point(self):
        out = self.follow([1590, 1610, 1590, 1610, 1100])
        self.assertEqual([w2 > 0 for _, w2 in out], [False, True, True, True, True])

    def test_leaves_at_low_load_and_stays_out(self):
        self.assertEqual(self.follow([1700, 1001, 1000, 1500]),
                         [(850, 850), (500, 501), (1000, 0), (1500, 0)])

    def test_charge_is_the_same(self):
        self.assertEqual(self.follow([1500, 1700, 1500, 900], mode="Smart Charge Only"),
                         [(1500, 0), (850, 850), (750, 750), (900, 0)])

    def test_proportional_to_smart_power(self):
        self.assertEqual(self.follow([2700, 3000], caps=(2000, 1000)), [(1800, 900), (2000, 1000)])

    def test_leave_point_above_join_point_is_capped(self):
        b = [dict(bat(i), smart_discharge=2000) for i in ("1", "2")]
        self.assertEqual(core.split(b, "1", 1700, "smart_discharge", "discharge", 80, 100),
                         {"1": 850, "2": 850})


class Safety(unittest.TestCase):
    def test_p1_lost_stops(self):
        b = [bat("1", flow="discharge", target=500)]
        r = core.decide(inp(b, p1=None, lost=True))
        self.assertEqual(r["targets"], {"1": ("charge", 0)})

    def test_p1_missing_short_does_nothing(self):
        self.assertEqual(core.decide(inp([bat("1")], p1=None))["targets"], {})

    def test_quick_mode_ignores_p1(self):
        r = core.decide(inp([bat("1")], mode="Quick Charge", p1=None, lost=True))
        self.assertEqual(r["targets"], {"1": ("charge", 2400)})

    def test_mode_change_stops_first(self):
        b = [bat("1", flow="discharge", target=500)]
        self.assertEqual(core.decide(inp(b, p1=1000, changed=True))["targets"], {"1": ("charge", 0)})


class Totals(unittest.TestCase):
    def test_unavailable_reduces_total(self):
        b = [dict(bat("1", soc=50), capacity=5.0), dict(bat("2", soc=100, available=False), capacity=5.0)]
        t = core.totals(b, 10, 100, 0.95)
        self.assertEqual((t["batteries"], t["capacity"], t["energy"], t["soc"]), (1, 5.0, 2.5, 50.0))
        self.assertEqual(t["smart_charge"], 2000)

    def test_duration(self):
        self.assertEqual(core.duration(1.5, 1000), "1h 30m")
        self.assertIsNone(core.duration(1.5, 0))


class WriteSteps(unittest.TestCase):
    def test_direction_change_zeroes_target_first(self):
        # Stop of a running discharge: 0 before the flip, so 500 W never runs as charge.
        self.assertEqual(core.write_steps("discharge", 500, "charge", 0),
                         [("target", 0), ("flow", "charge")])
        self.assertEqual(core.write_steps("discharge", 500, "charge", 750),
                         [("target", 0), ("flow", "charge"), ("target", 750)])

    def test_direction_change_from_zero(self):
        self.assertEqual(core.write_steps("discharge", 0, "charge", 750),
                         [("flow", "charge"), ("target", 750)])

    def test_same_direction_only_target(self):
        self.assertEqual(core.write_steps("discharge", 500, "discharge", 800), [("target", 800)])
        self.assertEqual(core.write_steps("charge", 0, "charge", 0), [])

    def test_idle_battery_stays_idle_without_direction_write(self):
        # Integration 1.6.0+ always shows 0 W as charge, whatever direction was written.
        self.assertEqual(core.write_steps("charge", 0, "discharge", 0), [])
        self.assertEqual(core.write_steps("discharge", 0, "charge", 0), [])

    def test_out_of_sync(self):
        # The 2026-12-07 case: HA says charge/0, the device charges at 3250 W.
        self.assertTrue(core.out_of_sync(bat("1", charging=3250), 30))
        self.assertTrue(core.out_of_sync(bat("1", discharging=500, flow="charge", target=800), 30))
        self.assertTrue(core.out_of_sync(bat("1", charging=500, flow="discharge", target=800), 30))
        self.assertFalse(core.out_of_sync(bat("1", charging=20), 30))
        self.assertFalse(core.out_of_sync(bat("1", charging=700, flow="charge", target=800), 30))
        self.assertFalse(core.out_of_sync(bat("1", charging=3250, available=False), 30))

    def test_force_writes_everything(self):
        self.assertEqual(core.write_steps("charge", 0, "charge", 0, force=True),
                         [("target", 0), ("flow", "charge")])
        self.assertEqual(core.write_steps("charge", 0, "discharge", 0, force=True),
                         [("target", 0), ("flow", "discharge")])
        self.assertEqual(core.write_steps("charge", 0, "discharge", 600, force=True),
                         [("target", 0), ("flow", "discharge"), ("target", 600)])


if __name__ == "__main__":
    unittest.main()
