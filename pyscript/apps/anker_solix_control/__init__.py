"""Anker Solix control glue (pyscript): read Home Assistant, decide, write.

- loop:    one task; waits for the interval or a change of mode / on-off switch
- decide:  anker_solix_control_core.decide (pure)
- write:   grid_flow select + target_grid_power number per battery, only on change
           (order and forced first write: core.write_steps)
- publish: status sensor (heartbeat), aggregate sensors, logbook events

Entity IDs come from the app config (docs/technical.md §6).
Every tunable is a Home Assistant helper or an app config value.
"""
import time

import anker_solix_control_core as core

CFG = pyscript.app_config  # noqa: F821  (pyscript built-in)
OUT = CFG["sensors"]

# Branches worth a logbook entry; balance adjustments only go to the debug log.
EVENTS = ("discharge: start", "discharge: stop", "charge: start", "charge: stop",
          "smart: stop on mode change", "manual: stop", "failsafe: P1 lost")

_state = {"mode": None, "enabled": None, "p1_lost_since": None, "p1_lost": False,
          "available": {}, "settings_ok": True,
          "synced": set()}  # battery ids written since start; others get a forced write
_triggers = []


# --------------------------------------------------------------------------
# read
# --------------------------------------------------------------------------
def _get(entity):
    try:
        return state.get(entity)
    except Exception:
        return None


def _float(entity):
    """Numeric state of an entity, or None when missing/unavailable."""
    try:
        return float(state.get(entity))
    except Exception:
        return None


def _attr(entity, name):
    try:
        return (state.getattr(entity) or {}).get(name)
    except Exception:
        return None


def _settings():
    """Helper values from the app config; None when one is missing."""
    out = {key: _float(entity) for key, entity in CFG["settings"].items()}
    if any(v is None for v in out.values()):
        return None
    out.update(start_factor=float(CFG["start_factor"]), balance_factor=float(CFG["balance_factor"]),
               idle_band=float(CFG["idle_band_w"]))
    return out


def _battery(b):
    """Battery dict for the core. available=False when a device entity is unavailable."""
    out = {"id": str(b["id"])}
    for key in ("soc", "charging", "discharging", "target", "capacity"):
        out[key] = _float(b[key])
    out["flow"] = _get(b["flow"])
    out["target_max"] = _attr(b["target"], "max")
    for key in ("quick_charge", "quick_discharge", "smart_charge", "smart_discharge"):
        out[key] = _float(b[key])
    # Optional: the device's own SOC limits (None when not configured or unavailable).
    out["device_min_soc"] = _float(b["device_min_soc"]) if b.get("device_min_soc") else None
    out["device_max_soc"] = _float(b["device_max_soc"]) if b.get("device_max_soc") else None
    device =("soc", "charging", "discharging", "target")
    out["available"] = (all(out[k] is not None for k in device)
                        and out["flow"] in ("charge", "discharge"))
    if out["target_max"] is None:
        out["target_max"] = float("inf")
    return out


def _batteries():
    return [_battery(b) for b in CFG["batteries"]]


def _helpers_ok(bats):
    return all(b[k] is not None for b in bats
               for k in ("quick_charge", "quick_discharge", "smart_charge", "smart_discharge"))


# --------------------------------------------------------------------------
# write
# --------------------------------------------------------------------------
def _write(bats, targets):
    """Write grid_flow and target in the order of core.write_steps; skip what matches.

    Forced (everything written) when:
    - it is the first write per battery after a start, or after it was unavailable,
      because the integration then shows charge/0 whatever the device is doing;
    - the battery runs against its command (core.out_of_sync).
    Returns the number of writes, so events are only logged when something changed.
    """
    by_id = {b["id"]: (b, cfg) for b, cfg in zip(bats, CFG["batteries"])}
    band = float(CFG["idle_band_w"])
    writes = 0
    for bid, (flow, watt) in targets.items():
        b, cfg = by_id[bid]
        force = bid not in _state["synced"] or core.out_of_sync(b, band)
        for kind, value in core.write_steps(b["flow"], b["target"], flow, watt, force):
            # blocking: the integration's grid_flow handler rewrites the setpoint itself;
            # without waiting, that rewrite can land after our next write.
            if kind == "flow":
                service.call("select", "select_option", entity_id=cfg["flow"], option=value,
                             blocking=True)
            else:
                service.call("number", "set_value", entity_id=cfg["target"], value=value,
                             blocking=True)
            writes += 1
        _state["synced"].add(bid)
    return writes


def _set_lead(entity, lead):
    if lead is None or _get(entity) == lead:
        return
    if lead not in (_attr(entity, "options") or []):
        log.warning(f"anker control: {entity} has no option '{lead}'")
        return
    service.call("input_select", "select_option", entity_id=entity, option=lead)
    _logbook(f"{'Discharge' if 'discharge' in entity else 'Charge'} lead is now battery {lead}")


def _logbook(text):
    log.info(f"anker control: {text}")
    try:
        service.call("logbook", "log", name="Anker control", message=text, entity_id=OUT["status"])
    except Exception as err:
        log.warning(f"anker control: logbook failed: {err}")


# --------------------------------------------------------------------------
# cycle
# --------------------------------------------------------------------------
def _p1():
    """P1 value or None; tracks how long it has been unavailable."""
    p1 = _float(CFG["p1"])
    now = time.monotonic()
    if p1 is not None:
        if _state["p1_lost"]:
            _logbook("P1 meter is back, control resumes")
        _state.update(p1_lost_since=None, p1_lost=False)
        return p1
    if _state["p1_lost_since"] is None:
        _state["p1_lost_since"] = now
    timeout = _float(CFG["p1_timeout"])
    if (timeout is not None and not _state["p1_lost"]
            and now - _state["p1_lost_since"] >= timeout * 60):
        _state["p1_lost"] = True
        _logbook(f"P1 meter unavailable for {timeout:g} min: batteries stopped")
    return None


def _track_availability(bats):
    for b in bats:
        before = _state["available"].get(b["id"])
        if before is not None and before != b["available"]:
            _logbook(f"Battery {b['id']} {'is back' if b['available'] else 'unavailable, left out'}")
        _state["available"][b["id"]] = b["available"]
        if not b["available"]:
            _state["synced"].discard(b["id"])  # may come back with a reset integration


def _status(mode, res, bats):
    """Status text from the mode and the targets after this cycle."""
    if res["branch"] == "failsafe: P1 lost":
        return "failsafe"
    if res["branch"] == "no battery":
        return "no battery"
    if mode in ("Standby", "Manual", "Quick Charge", "Quick Discharge"):
        return mode.lower()
    targets = res["targets"] or {b["id"]: (b["flow"], b["target"] or 0) for b in bats if b["available"]}
    if any(f == "discharge" and w > 0 for f, w in targets.values()):
        return "discharging"
    if any(f == "charge" and w > 0 for f, w in targets.values()):
        return "charging"
    return "idle"


def _publish_status(text, attrs):
    """Set every cycle: an unchanged state only refreshes last_reported (the heartbeat)."""
    state.set(OUT["status"], text, dict(attrs, friendly_name="Anker control status",
                                        icon="mdi:battery-sync"))


def cycle(mode_changed):
    mode = _get(CFG["mode"])
    bats = _batteries()
    _track_availability(bats)
    settings = _settings()
    if settings is None or not _helpers_ok(bats):
        if _state["settings_ok"]:
            _logbook("A setting helper is unavailable: control paused")
        _state["settings_ok"] = False
        _publish_status("invalid settings", {"mode": mode})
        return
    if not _state["settings_ok"]:
        _logbook("Settings available again: control resumes")
    _state["settings_ok"] = True

    inp = {"mode": mode, "mode_changed": mode_changed, "p1": _p1(), "p1_lost": _state["p1_lost"],
           "discharge_lead": _get(CFG["discharge_lead"]), "charge_lead": _get(CFG["charge_lead"]),
           "settings": settings, "batteries": bats}
    res = core.decide(inp)
    writes = _write(bats, res["targets"])
    _set_lead(CFG["discharge_lead"], res.get("discharge_lead"))
    _set_lead(CFG["charge_lead"], res.get("charge_lead"))

    if res["branch"] in EVENTS and writes:
        _logbook(f"{mode}: {res['branch']} {_fmt(res['targets'])}".strip())
    elif writes:
        log.debug(f"anker control: {mode}: {res['branch']} {_fmt(res['targets'])}")

    _publish_status(_status(mode, res, bats), {
        "mode": mode,
        "interval_s": _interval(),
        "available": [b["id"] for b in bats if b["available"]],
        "discharge_lead": _get(CFG["discharge_lead"]),
        "charge_lead": _get(CFG["charge_lead"]),
    })


def _fmt(targets):
    return ", ".join(f"{bid}: {flow} {watt} W" for bid, (flow, watt) in sorted(targets.items()))


def _interval():
    value = _float(CFG["interval"])
    return value if value and value > 0 else float(CFG["default_interval_s"])


def _stop_all(reason):
    bats = _batteries()
    _write(bats, {b["id"]: ("charge", 0) for b in bats if b["available"]})
    _logbook(reason)  # always: switching off is an event even when already stopped


# --------------------------------------------------------------------------
# aggregate sensors (event driven, like the template sensors they replace)
# --------------------------------------------------------------------------
def publish_totals():
    bats = _batteries()
    for b, cfg in zip(bats, CFG["batteries"]):
        if b["charging"] is not None and b["discharging"] is not None:
            state.set(cfg["power_sensor"], round(b["discharging"] - b["charging"], 1), {
                "friendly_name": f"Anker Solix {b['id']} Power", "unit_of_measurement": "W",
                "device_class": "power", "state_class": "measurement", "icon": "mdi:battery"})
    t = core.totals(bats, _float(CFG["settings"]["min_soc"]) or 0.0,
                    _float(CFG["settings"]["max_soc"]) or 100.0, float(CFG["indication_efficiency"]))
    if t is None:
        for key in ("total_power", "total_energy", "total_capacity", "total_soc"):
            state.set(OUT[key], "unavailable")
        return
    power = {"unit_of_measurement": "W", "device_class": "power", "state_class": "measurement"}
    energy = {"unit_of_measurement": "kWh", "device_class": "energy_storage",
              "state_class": "measurement"}
    state.set(OUT["charging_mode"], core.phase(bats, float(CFG["idle_band_w"])),
              {"friendly_name": "Anker Charging Mode", "icon": "mdi:battery-sync"})
    state.set(OUT["total_power"], t["power"], dict(power, friendly_name="Anker Total Power",
                                                   icon="mdi:battery"))
    state.set(OUT["total_charging_power"], t["charging"],
              dict(power, friendly_name="Anker Total Charging Power", icon="mdi:battery-charging"))
    state.set(OUT["total_discharging_power"], t["discharging"],
              dict(power, friendly_name="Anker Total Discharging Power", icon="mdi:battery-arrow-down"))
    state.set(OUT["total_energy"], t["energy"], dict(
        energy, friendly_name="Anker Total Energy", icon="mdi:battery",
        batteries=t["batteries"], quick_charge_w=t["quick_charge"],
        quick_discharge_w=t["quick_discharge"], smart_charge_w=t["smart_charge"],
        smart_discharge_w=t["smart_discharge"]))
    state.set(OUT["total_capacity"], t["capacity"], dict(
        energy, friendly_name="Anker Total Capacity", icon="mdi:battery-outline"))
    state.set(OUT["total_soc"], t["soc"], {
        "friendly_name": "Anker Total SOC", "unit_of_measurement": "%", "device_class": "battery",
        "state_class": "measurement"})
    state.set(OUT["available_energy"], t["available_energy"], {
        "friendly_name": "Anker Indication Available Energy", "unit_of_measurement": "kWh",
        "device_class": "energy", "icon": "mdi:lightning-bolt-circle",
        "available_without_loss": f"{t['usable']:.2f} kWh"})
    state.set(OUT["required_energy"], t["required_energy"], {
        "friendly_name": "Anker Indication Required Energy", "unit_of_measurement": "kWh",
        "device_class": "energy", "icon": "mdi:lightning-bolt-circle",
        "required_without_loss": f"{t['missing']:.2f} kWh"})
    band = float(CFG["idle_band_w"])
    dis = core.duration(t["available_energy"], t["power"]) if t["power"] > band else None
    chg = core.duration(t["required_energy"], -t["power"]) if t["power"] < -band else None
    state.set(OUT["remaining_discharge_time"], dis or "Not Discharging", {
        "friendly_name": "Anker Indication Remaining Discharge Time",
        "icon": "mdi:clock-time-eight-outline"})
    state.set(OUT["remaining_charge_time"], chg or "Not Charging", {
        "friendly_name": "Anker Indication Remaining Charge Time",
        "icon": "mdi:clock-time-four-outline"})


# --------------------------------------------------------------------------
# triggers (built from the app config, so no entity IDs in decorators)
# --------------------------------------------------------------------------
def _setup():
    watch = [CFG["mode"], CFG["enabled"]]
    inputs = [CFG["settings"]["min_soc"], CFG["settings"]["max_soc"]]
    for b in CFG["batteries"]:
        inputs += [b["soc"], b["capacity"], b["charging"], b["discharging"]]

    @time_trigger("startup")
    def _loop():
        task.unique("anker_solix_control_loop")
        _state["mode"] = None
        publish_totals()
        while True:
            try:
                enabled = _get(CFG["enabled"]) == "on"
                if enabled != _state["enabled"]:
                    if _state["enabled"] is not None:
                        if enabled:
                            _logbook("Control switched on")
                        else:
                            _stop_all("Control switched off: batteries stopped")
                    _state["enabled"] = enabled
                    _state["mode"] = None
                if enabled:
                    mode = _get(CFG["mode"])
                    first = _state["mode"] is None
                    changed = mode != _state["mode"]
                    if changed and not first:
                        _logbook(f"Operation mode: {mode}")
                    _state["mode"] = mode
                    # On start Manual keeps whatever was set by hand.
                    cycle(changed and not (first and mode == "Manual"))
                else:
                    _publish_status("off", {"mode": _get(CFG["mode"])})
            except Exception as err:
                log.error(f"anker control: cycle failed: {err}")
            task.wait_until(state_trigger=watch, timeout=_interval(), state_check_now=False)

    @state_trigger(inputs)
    def _on_battery(**kwargs):
        publish_totals()

    _triggers.extend([_loop, _on_battery])


_setup()
