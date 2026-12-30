"""Anker Solix control core: pure decision logic, no Home Assistant access.

One call to decide() is one control cycle. Input and output are plain dicts
(see docs/technical.md §3). Every function is @pyscript_compile so it runs as
native Python inside pyscript; the tests provide a no-op shim for it.

The smart logic follows gielz (Zendure smart control): a start branch with a
damped factor while the batteries are idle, a balance branch with the full
factor while they run, and a stop branch when nothing is needed.
"""

SMART_DISCHARGE = ("Smart Matching", "Smart Discharge Only")
SMART_CHARGE = ("Smart Matching", "Smart Charge Only")


@pyscript_compile  # noqa: F821
def phase(batteries, band):
    """Charging / Discharging / Standby from actual power, with an idle band in W."""
    dis = sum(b["discharging"] for b in batteries if b["available"])
    chg = sum(b["charging"] for b in batteries if b["available"])
    if dis > band:
        return "Discharging"
    if chg > band:
        return "Charging"
    return "Standby"


@pyscript_compile  # noqa: F821
def soc_min(b, setting):
    """Effective min SOC: the stricter of the helper and the device's own limit."""
    return max(setting, b.get("device_min_soc") or 0)


@pyscript_compile  # noqa: F821
def soc_max(b, setting):
    """Effective max SOC: the stricter of the helper and the device's own limit."""
    dev = b.get("device_max_soc")
    return setting if dev is None else min(setting, dev)


@pyscript_compile  # noqa: F821
def _all(batteries, flow, target):
    return {b["id"]: (flow, target) for b in batteries if b["available"]}


@pyscript_compile  # noqa: F821
def _clamp(b, watt):
    return int(max(min(watt, b["target_max"]), 0))


@pyscript_compile  # noqa: F821
def pick_lead(batteries, current, discharge, hysteresis):
    """Lead battery id with SOC hysteresis.

    Discharge: the highest SOC leads, charge: the lowest. The current lead
    stays until another battery is at least `hysteresis` % better. A lead
    that is not in `batteries` is replaced by the best one.
    """
    if not batteries:
        return current
    sign = 1 if discharge else -1
    best = max(batteries, key=lambda b: sign * b["soc"])
    cur = [b for b in batteries if b["id"] == current]
    if not cur:
        return best["id"]
    if sign * (best["soc"] - cur[0]["soc"]) >= hysteresis and best["id"] != current:
        return best["id"]
    return current


@pyscript_compile  # noqa: F821
def split(batteries, lead, needed, cap_key, flow, share_at, share_until):
    """Choose how many batteries run and divide the need over them.

    batteries: the eligible batteries (room left in this direction).
    A battery joins when the need is above `share_at` % of the cap of those already
    running, and leaves when the need is at or below `share_until` % of the cap of
    those that remain. In between nothing changes, so a load around the limit of one
    battery does not switch the next one on and off.
    The running batteries share the need in proportion to their caps.
    Order: lead, then the ones already running, then by SOC (highest first for
    discharge, lowest for charge). Returns {id: watt}.
    """
    sign = -1 if flow == "discharge" else 1
    running = [b["id"] for b in batteries if b["flow"] == flow and b["target"] > 0]
    order = sorted(batteries, key=lambda b: (b["id"] != lead, b["id"] not in running, sign * b["soc"]))
    caps = [int(b[cap_key]) for b in order]
    share_until = min(share_until, share_at)
    n = max(len(running), 1)
    while n < len(order) and needed > sum(caps[:n]) * share_at / 100:
        n += 1
    while n > 1 and needed <= sum(caps[:n - 1]) * share_until / 100:
        n -= 1
    out, rest = {b["id"]: 0 for b in order}, int(needed)
    for i, b in enumerate(order[:n]):
        left = sum(caps[i:n])  # the last one gets the rounding remainder
        w = min(rest * caps[i] // left, caps[i]) if left else 0
        out[b["id"]] = w
        rest -= w
    return out


@pyscript_compile  # noqa: F821
def _needed(inp, avail, discharge, factor):
    s = inp["settings"]
    p1, tbp = inp["p1"], sum(b["discharging"] - b["charging"] for b in avail)
    if discharge:
        raw, cap = p1 + tbp - s["discharge_buffer"], "smart_discharge"
    else:
        raw, cap = -tbp - p1 - s["charge_buffer"], "smart_charge"
    return int(min(max(raw * factor, 0), sum(b[cap] for b in avail)))


@pyscript_compile  # noqa: F821
def _run(inp, avail, discharge, factor, branch):
    """Targets for one direction: the running batteries share the need, the others get 0."""
    s = inp["settings"]
    if discharge:
        eligible = [b for b in avail if b["soc"] > soc_min(b, s["min_soc"])]
        lead_key, cap, flow = "discharge_lead", "smart_discharge", "discharge"
    else:
        eligible = [b for b in avail if b["soc"] < soc_max(b, s["max_soc"])]
        lead_key, cap, flow = "charge_lead", "smart_charge", "charge"
    lead = pick_lead(eligible, inp[lead_key], discharge, s["hysteresis"])
    watt = split(eligible, lead, _needed(inp, avail, discharge, factor), cap, flow,
                 s["share_at"], s["share_until"])
    targets = {b["id"]: (flow, _clamp(b, watt.get(b["id"], 0))) for b in avail}
    return {"branch": branch, "targets": targets, lead_key: lead}


@pyscript_compile  # noqa: F821
def decide(inp):
    """One control cycle.

    inp:
      mode:          operation mode (input_select option)
      mode_changed:  True on a mode change, on start and when switched on
      p1:            grid power in W (+ import, - export), None when unavailable
      p1_lost:       True when P1 has been unavailable longer than the timeout
      discharge_lead, charge_lead: current lead ids
      settings:      start_discharging_at, start_charging_at, discharge_buffer,
                     charge_buffer, min_soc, max_soc, hysteresis,
                     share_at, share_until,
                     start_factor, balance_factor, idle_band
      batteries:     list of {id, available, soc, charging, discharging,
                     flow, target, target_max, quick_charge, quick_discharge,
                     smart_charge, smart_discharge}
    returns: {branch, targets: {id: (flow, watt)}, discharge_lead?, charge_lead?}
             targets is empty when nothing is to be written.
    """
    mode, s = inp["mode"], inp["settings"]
    bats = inp["batteries"]
    avail = [b for b in bats if b["available"]]
    none = {"branch": "none", "targets": {}}
    if not avail:
        return {"branch": "no battery", "targets": {}}

    # Fixed modes: enforced every cycle (only differences get written).
    if mode == "Standby":
        return {"branch": "standby", "targets": _all(bats, "charge", 0)}
    if mode == "Quick Charge":
        return {"branch": "quick charge",
                "targets": {b["id"]: ("charge", _clamp(b, b["quick_charge"])) for b in avail}}
    if mode == "Quick Discharge":
        return {"branch": "quick discharge",
                "targets": {b["id"]: ("discharge", _clamp(b, b["quick_discharge"])) for b in avail}}
    if mode == "Manual":
        if inp["mode_changed"]:
            return {"branch": "manual: stop", "targets": _all(bats, "charge", 0)}
        return none
    if mode not in SMART_DISCHARGE and mode not in SMART_CHARGE:
        return none

    # Smart modes.
    stop = _all(bats, "charge", 0)
    if inp["mode_changed"]:
        return {"branch": "smart: stop on mode change", "targets": stop}
    if inp["p1_lost"]:
        return {"branch": "failsafe: P1 lost", "targets": stop}
    if inp["p1"] is None:
        return none

    p1, band = inp["p1"], s["idle_band"]
    tbp = sum(b["discharging"] - b["charging"] for b in avail)
    now = phase(avail, band)
    idle = all(b["target"] == 0 for b in avail)
    discharging = any(b["flow"] == "discharge" and b["target"] > 0 for b in avail)
    charging = any(b["flow"] == "charge" and b["target"] > 0 for b in avail)
    current = sum(b["target"] for b in avail)
    room_dis = any(b["soc"] > soc_min(b, s["min_soc"]) for b in avail)
    room_chg = any(b["soc"] < soc_max(b, s["max_soc"]) for b in avail)

    if mode in SMART_DISCHARGE:
        if p1 > s["start_discharging_at"] and room_dis and idle and now != "Charging":
            return _run(inp, avail, True, s["start_factor"], "discharge: start")
        need = _needed(inp, avail, True, s["balance_factor"])
        if discharging and (need == 0 or not room_dis):
            return {"branch": "discharge: stop", "targets": stop}
        if room_dis and (tbp > band or discharging) and need > 0 and need != current:
            return _run(inp, avail, True, s["balance_factor"], "discharge: balance")

    if mode in SMART_CHARGE:
        if p1 < s["start_charging_at"] and room_chg and idle and now != "Discharging":
            return _run(inp, avail, False, s["start_factor"], "charge: start")
        need = _needed(inp, avail, False, s["balance_factor"])
        if charging and (need == 0 or not room_chg):
            return {"branch": "charge: stop", "targets": stop}
        if room_chg and (tbp < -band or charging) and need > 0 and need != current:
            return _run(inp, avail, False, s["balance_factor"], "charge: balance")

    return none


@pyscript_compile  # noqa: F821
def write_steps(cur_flow, cur_target, flow, watt, force=False):
    """Ordered writes to move a battery from (cur_flow, cur_target) to (flow, watt).

    Returns a list of ("target", watt) / ("flow", flow) steps.
    - The integration rewrites the setpoint with the new sign as soon as grid_flow
      changes, so on a direction change the target goes to 0 first. Otherwise the
      old wattage would briefly run in the wrong direction.
    - Idle and staying idle (target 0 -> 0): nothing to write. Direction has no meaning
      at 0 W, and the integration (1.6.0+) always shows it as charge, so writing
      "discharge" would repeat every cycle.
    - force: the current state is not trusted, so everything is written.
    """
    watt = int(watt)
    if force:
        cur_flow, cur_target = None, None
    if cur_target is not None and int(cur_target) == 0 and watt == 0:
        return []
    steps = []
    if cur_flow != flow:
        if cur_target is None or int(cur_target) != 0:
            steps.append(("target", 0))
            cur_target = 0
        steps.append(("flow", flow))
    if cur_target is None or int(cur_target) != watt:
        steps.append(("target", watt))
    return steps


@pyscript_compile  # noqa: F821
def out_of_sync(b, band):
    """True when the battery runs against its command: power above the idle band
    while the target is 0, or in the direction opposite to grid_flow.
    The glue then forces a rewrite, because HA's state no longer reflects the device."""
    if not b["available"]:
        return False
    if b["target"] == 0:
        return b["charging"] > band or b["discharging"] > band
    if b["flow"] == "charge":
        return b["discharging"] > band
    return b["charging"] > band


@pyscript_compile  # noqa: F821
def totals(batteries, min_soc, max_soc, efficiency):
    """Aggregate figures over the available batteries (those with SOC and capacity).

    batteries: list of {available, soc, capacity, charging, discharging,
               quick_charge, quick_discharge, smart_charge, smart_discharge}
    Energies in kWh, powers in W. Returns None when no battery is available.
    """
    avail = [b for b in batteries if b["available"] and b.get("capacity")]
    if not avail:
        return None
    cap = sum(b["capacity"] for b in avail)
    energy = sum(b["soc"] / 100 * b["capacity"] for b in avail)
    usable = sum(max(min(b["soc"], soc_max(b, max_soc)) - soc_min(b, min_soc), 0) / 100 * b["capacity"]
                 for b in avail)
    missing = sum(max(soc_max(b, max_soc) - min(b["soc"], soc_max(b, max_soc)), 0) / 100 * b["capacity"]
                  for b in avail)
    power = sum(b["discharging"] - b["charging"] for b in avail)
    out = {
        "batteries": len(avail),
        "capacity": round(cap, 3),
        "energy": round(energy, 3),
        "soc": round(energy / cap * 100, 1),
        "power": round(power, 1),
        "charging": round(sum(b["charging"] for b in avail), 1),
        "discharging": round(sum(b["discharging"] for b in avail), 1),
        "usable": round(usable, 3),
        "available_energy": round(usable * efficiency, 2),
        "missing": round(missing, 3),
        "required_energy": round(missing / efficiency, 2) if efficiency > 0 else None,
    }
    for key in ("quick_charge", "quick_discharge", "smart_charge", "smart_discharge"):
        out[key] = sum(b[key] for b in avail)
    return out


@pyscript_compile  # noqa: F821
def duration(kwh, watt):
    """'Xh Ym' for kwh at watt, or None when watt <= 0."""
    if watt <= 0:
        return None
    minutes = int(kwh / (watt / 1000) * 60)
    return f"{minutes // 60}h {minutes % 60}m"
