# Anker Solix control — technical description

How the control is built. Behaviour: [functional.md](functional.md). This file is also the handoff for later work on this repo.

## 1. Structure

```
anker_smart_control_package.yaml           helpers, app config (pyscript: apps:), modbus
pyscript/apps/anker_solix_control/__init__.py   glue: reads HA, calls the core, writes HA
pyscript/modules/anker_solix_control_core.py    core: pure decision logic, no HA access
tests/test_core.py                          unit tests for the core
anker_dashboard.yaml                        dashboard (pasted by hand)
deploy.sh                                   copies package + app + module to /config
```

The split follows the battery planner (battery-control-package):
- The **core** is plain Python with `@pyscript_compile`, so it runs natively in pyscript and is testable without HA.
- The **glue** is thin. It turns entity states into dicts, calls the core, and turns the result into service calls and `state.set`.

## 2. Data flow

```
             ┌───────────── loop (one task) ─────────────┐
 startup ──▶ │ read: mode, switch, P1, batteries, helpers │
             │ core.decide(inp) ─▶ {branch, targets,     │
             │                     discharge_lead/charge_lead} │
             │ write: core.write_steps (on change)        │
             │ write: lead selects (on change)            │
             │ publish: sensor.anker_control_status       │
             │ wait_until(mode or switch change,          │
             │            timeout = interval helper)      │
             └────────────────────────────────────────────┘

 state_trigger(battery power/SOC/capacity, min/max SOC) ─▶ publish_totals()
```

**One loop instead of a time_trigger.**
- The interval is a helper, read again on every loop, so a change takes effect at the next cycle.
- Cycles never overlap.
- A mode or switch change ends `task.wait_until` early. That cycle then gets `mode_changed=True`.
- `task.unique` makes sure a reload never leaves two loops running.
- Each cycle is wrapped in try/except, so an error doesn't stop the loop.

**Aggregate sensors are event driven,** like the template sensors they replace. They are independent of the interval.

## 3. Core API (`anker_solix_control_core.py`)

### `decide(inp) -> {branch, targets, discharge_lead?, charge_lead?}`

`inp` fields:

| Key | Type | Meaning |
|---|---|---|
| `mode` | str | Operation mode option |
| `mode_changed` | bool | True on a mode change, on start, and when switched on |
| `p1` | float or None | Grid W (+ import); None when unavailable |
| `p1_lost` | bool | P1 has been unavailable longer than the timeout |
| `discharge_lead`, `charge_lead` | str | Current lead ids |
| `settings` | dict | `start_discharging_at, start_charging_at, discharge_buffer, charge_buffer, min_soc, max_soc, hysteresis, share_at, share_until, start_factor, balance_factor, idle_band` |
| `batteries` | list | Per battery: `id, available, soc, charging, discharging, flow, target, target_max, quick_charge, quick_discharge, smart_charge, smart_discharge` |

Output:
- `targets`: `{id: (flow, watt)}` for the available batteries, or `{}` when there is nothing to do.
- `branch`: one of `standby`, `quick charge`, `quick discharge`, `manual: stop`, `smart: stop on mode change`, `failsafe: P1 lost`, `discharge: start|stop|balance`, `charge: start|stop|balance`, `no battery` or `none`.

### Helpers

| Function | Purpose |
|---|---|
| `phase(batteries, band)` | Charging / Discharging / Standby from actual power |
| `soc_min(b, setting)`, `soc_max(b, setting)` | Effective SOC limits: the stricter of the helper and the optional `device_min_soc` / `device_max_soc` |
| `pick_lead(eligible, current, discharge, hysteresis)` | Lead with hysteresis; replaces a lead that is not eligible |
| `split(eligible, lead, needed, cap_key, flow, share_at, share_until)` | Chooses how many batteries run (join / leave points in %) and divides the need by cap. Keeps no state: the batteries with `flow` in this direction and target > 0 count as running. |
| `totals(batteries, min_soc, max_soc, efficiency)` | Aggregates over the available batteries; None when there are none |
| `duration(kwh, watt)` | "Xh Ym" |
| `write_steps(cur_flow, cur_target, flow, watt, force)` | Ordered `("target", w)` / `("flow", f)` writes. On a direction change the target goes to 0 first, because the integration resends the old wattage with the new sign when `grid_flow` changes. A battery at target 0 that must stay at 0 gets no writes, also when the direction differs. `force` ignores the current state and writes everything. |
| `out_of_sync(b, band)` | True when the battery runs against its command (power > band with target 0, or opposite to `flow`). |

### Differences from the old YAML automation (deliberate)

1. Stop and balance are direction-aware, using `flow` plus target > 0. The old version could stop its own run in Smart Matching.
2. There is a stop when no battery has room in the running direction.
3. Load sharing with separate join and leave points, for any number of batteries, replaces the two-battery "≤ smart power 2" threshold. (Until 2026-12-30 this was a waterfall: the next battery got only the remainder, and switched on and off when the load was around the limit of the lead.)
4. Lead persistence is the same for both directions.
5. Targets are clamped to the number's `max`. Since integration 1.6.0 this no longer limits anything in practice (see §4, Integration behaviour).

## 4. Glue (`pyscript/apps/anker_solix_control/__init__.py`)

| Part | Notes |
|---|---|
| `_battery(cfg)` | Builds the core dict. `available` = SOC, charging, discharging and target are numeric, and `flow` is charge/discharge. `target_max` comes from the number's `max` attribute (∞ if missing; a fixed 99999 since integration 1.6.0). |
| `_settings()` | All `settings:` helpers. Returns None if one is unavailable, which gives the status `invalid settings`. |
| `_p1()` | Tracks the time since P1 was lost (`time.monotonic`). Sets `p1_lost` after `p1_timeout` minutes, and logs lost/back once. |
| `_write(bats, targets)` | Writes the steps of `core.write_steps` per battery with `blocking=True`. It forces them for batteries not yet in `_state["synced"]` (after a start, or after the battery was unavailable) and for batteries where `core.out_of_sync` holds. Returns the number of writes. |
| `_set_lead(entity, lead)` | Only when it changed and the option exists |
| `cycle(mode_changed)` | One cycle. Logs an event branch only when `_write` actually wrote something. |
| `_status(...)` | The status text (see functional §6) |
| `publish_totals()` | All aggregate sensors via `state.set` |
| `_setup()` | Builds the triggers as closures from the app config, so no entity IDs appear in decorators. References are kept in `_triggers`. |

Run state lives in the module dict `_state`: last mode, switch, P1-lost timer, availability per battery, settings flag and `synced` (the batteries written since start). It resets on a reload, which is the same as a start.

**Integration behaviour (anker_solix_official, 1.6.0+):**
- `grid_flow` and the target number are read back from the device's setpoint on every poll. After a write, the read-back is ignored for 10 s. Before 1.6.0 both were in memory only and never read the device.
- A setpoint of 0 W always reads as `charge`. `write_steps` therefore skips the direction write for a battery that stays at 0 W; otherwise an idle battery would get a `discharge` write nearly every cycle while another one discharges.
- The target's `max` is a fixed 99999. Before 1.6.0 it followed the power the device could accept at that moment. The power helpers are now the only limit on the HA side.
- A write that the device rejects is logged by the integration as `Write number FAILED` and does not raise an error in the app.

The first write per battery is still forced, so control never depends on a state that has not been read back yet. A battery that becomes unavailable is removed from `synced`, so it is forced again when it returns.

**Why `blocking=True`:** pyscript's `service.call` does not wait by default, and HA automations do. The integration's `grid_flow` handler rewrites the setpoint with the old wattage. On 2026-12-07 that rewrite landed after our `target 0`, so Standby kept charging at the quick-charge power. Because HA showed charge/0, the control saw nothing to correct. Waiting on each call, writing target 0 first, and `out_of_sync` each close this gap.

**Startup:**
- `_state["mode"]` is None, so the first cycle runs with `mode_changed=True`. Smart modes stop once.
- Manual does not, because then `mode_changed` is False on purpose.
- The switch's initial state is taken over without a log entry.

## 5. Heartbeat

`sensor.anker_control_status` is set every cycle with stable attributes. When state and attributes are unchanged, HA updates only `last_reported`, so the recorder writes nothing.

A consumer (the planner) can treat `now − last_reported > n × interval` as "control is not running". The planner-side check is not built yet; see §9.

## 6. App config

Under `pyscript: apps: anker_solix_control:` in the package. HA merges packages recursively, so this can sit next to `battery_planner`.

| Key | Meaning |
|---|---|
| `mode` | input_select with the 7 modes |
| `enabled` | input_boolean on/off |
| `interval` | input_number, seconds |
| `default_interval_s` | Fallback while `interval` is unavailable |
| `p1` | Grid power sensor (W, + import) |
| `p1_timeout` | input_number, minutes |
| `discharge_lead`, `charge_lead` | input_selects with options "1".."3" |
| `start_factor`, `balance_factor` | 0.75 / 1.0 |
| `idle_band_w` | 30 |
| `indication_efficiency` | 0.95 |
| `settings.*` | Helper entities: `start_discharging_at, start_charging_at, discharge_buffer, charge_buffer, min_soc, max_soc, hysteresis, share_at, share_until` |
| `batteries[]` | `id, soc, capacity, charging, discharging, flow, target, quick_charge, quick_discharge, smart_charge, smart_discharge, power_sensor`. Optional: `device_min_soc`, `device_max_soc`, the device's own SOC limits. The core uses the stricter of these and the helper (`soc_min` / `soc_max`). |
| `sensors.*` | Output entity IDs: `status, charging_mode, total_power, total_charging_power, total_discharging_power, total_energy, total_capacity, total_soc, available_energy, required_energy, remaining_discharge_time, remaining_charge_time` |

**Units:** the capacity sensor is in kWh and the power sensors are in W. The target number has `min`/`max` attributes; since integration 1.6.0 the max is a fixed 99999, not the device limit.

## 7. Tests

```
python -m unittest discover tests
```

`tests/test_core.py` loads the core with a no-op `pyscript_compile` shim. It covers:
- the fixed modes and the clamp;
- start, balance and stop per direction;
- lead hysteresis;
- load sharing: join, leave, and no switching around the limit of one battery;
- the Smart Matching self-stop regression;
- min/max SOC stops;
- an unavailable battery;
- three batteries;
- the P1 failsafe;
- totals;
- write order (0 before a direction change) and the forced write.

The glue has no unit tests. During development it was smoke-tested against a fake HA (mocked `state`/`service`/`task`) using the real package config.

## 8. Deploy

`./deploy.sh <config_dir>` or `./deploy.sh user@host:<config_dir>` copies:
- the package to `packages/anker_smart_control_package.yaml`;
- the app;
- the module.

pyscript reloads the app and module by itself. Package changes need a YAML reload or a restart. The dashboard is pasted by hand.

`.gitattributes` keeps `*.sh` in LF.

## 9. Open items / handoff

- **Planner**: read `sensor.anker_total_*` instead of the per-battery entities (battery-control-package repo).
- **Planner**: heartbeat check on `sensor.anker_control_status.last_reported`, with a Telegram alert.
- **Idle slots**: the planner uses Smart Charge Only for idle slots, to catch solar that wasn't forecast. Whether Standby is better there is still open.
- **Gielz newer ideas, not adopted:**
  - forced charge below min SOC;
  - full standby after a delay;
  - 5 s default interval.
- **Dashboard**: battery 3 cards are not in the dashboard; copy the Solix 2 blocks.
- **Dynamic batteries** (wish): configure only the device names and derive the entity IDs, helpers and dashboard cards from them. Today each battery is a block in the app config plus four power helpers.
