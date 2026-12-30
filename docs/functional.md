# Anker Solix control — functional description

What the control does, as seen from Home Assistant. Code structure: [technical.md](technical.md).

## 1. Purpose

The control keeps the grid connection near 0 W by charging and discharging 1–3 Anker Solix batteries. It does this according to an operation mode that a person or a planner chooses.

Two layers sit on top of each other:

| Layer | Repo | Role |
|---|---|---|
| Management (planner) | battery-control-package | Decides *which mode* to use and when (prices, forecast) |
| Control (this repo) | anker-solix-homeassistant | Executes the mode: *how many watts per battery*, every cycle |

They touch only through these interfaces:
- `input_select.anker_operation_mode`: the planner writes it, the control reads it.
- The total sensors (`sensor.anker_total_*`) and `sensor.anker_control_status`: the control writes them, the planner reads them.

The control knows nothing about prices or plans.

## 2. Operation modes

| Mode | What the control does |
|---|---|
| Standby | All batteries: `charge` at 0 W. Enforced every cycle. |
| Smart Matching | Charges on export and discharges on import (§3) |
| Smart Discharge Only | Only the discharge half of §3 |
| Smart Charge Only | Only the charge half of §3 |
| Quick Charge | Each battery charges at its quick charge power. Enforced every cycle. |
| Quick Discharge | Each battery discharges at its quick discharge power. Enforced every cycle. |
| Manual | On entering: stop once. After that the control writes nothing. |

A **mode change** acts immediately and doesn't wait for the interval. When a smart mode is entered, the batteries first stop; from the next cycle on they start cleanly from the current grid reading.

Targets never exceed the `max` attribute of `number.*_target_grid_power`. Since Anker integration 1.6.0 that is a fixed 99999, so in practice only the quick and smart power helpers limit the target. Set them to values the battery can handle.

## 3. Smart logic (after Gielz)

Each cycle uses:
- **P1**: grid power (+ import, − export);
- **actual battery power**: Σ(discharging − charging) of the available batteries;
- **needed discharge** = (P1 + battery power − discharge buffer) × factor;
- **needed charge** = (−battery power − P1 − charge buffer) × factor.

Both are capped at the sum of the smart powers of the batteries that still have room.

Discharge and charge each have three branches, checked in this order:

| Branch | When | Factor |
|---|---|---|
| Start | P1 is past the start threshold, all targets are 0, the batteries are not running the other way, and a battery has room | 0.75 |
| Stop | The control is discharging (or charging) and either nothing is needed or no battery has room left | — |
| Balance | It is running, something is needed, and the needed value differs from the current total target | 1.00 |

The damped start (0.75) prevents overshoot: the battery ramps up while P1 still shows the old load.

Stop and balance look only at the direction that is actually running. In Smart Matching, a running discharge is never stopped by the charge branches, and the other way round.

**Room:** a battery may discharge while SOC > min SOC, and charge while SOC < max SOC.

Each battery uses the stricter of two limits: the helper, or the device's own limit (`number.*_discharge_limit` / `*_charging_limit`, set in the Anker app). The device also stops by itself at its limit. Without this rule, the control would keep a battery the device has already cut off as lead, and the other batteries would only get the remainder.

**Idle band (30 W):** a battery that still draws or delivers less than 30 W counts as idle. A discharge does not start while the batteries are still charging above 30 W, and a charge does not start while they are discharging. This stops the control from switching direction while a battery is still winding down.

## 4. Lead battery and load sharing

- **Discharge:** the battery with the highest SOC leads. **Charge:** the lowest SOC leads.
- The lead changes only when another battery is at least *hysteresis* % better. If the lead has no room, or is unavailable, the best battery takes over at once.
- **Low load:** the lead runs alone. Batteries that aren't needed get 0 W in the same direction.
- **Joining:** the next battery (by SOC) joins when the need is above *share at* % of the smart power of the batteries already running.
- **Leaving:** the last battery leaves when the need is at or below *share until* % of the smart power of the batteries that remain.
- **Sharing:** the batteries that run divide the need in proportion to their smart power. They do not fill up one by one.

Example with 2000 W smart power each, share at 80 % and share until 50 %:

| Need | Battery 1 | Battery 2 |
|---|---|---|
| rises to 1500 W | 1500 W | 0 W |
| rises to 1700 W (above 1600 W) | 850 W | 850 W |
| drops to 1100 W | 550 W | 550 W |
| drops to 900 W (below 1000 W) | 900 W | 0 W |

The gap between the two points keeps the second battery from switching on and off when the house load moves around the limit of one battery. If *share until* is set higher than *share at*, *share at* is used for both and there is no gap.

The split follows power, not energy. A battery with less capacity for the same smart power therefore empties sooner; lower its smart power to give it a smaller share.

- The leads are stored in `input_select.anker_discharge_lead` and `anker_charge_lead`.

## 5. Safety and robustness

| Situation | Behaviour |
|---|---|
| P1 unavailable, shorter than the timeout | Smart modes write nothing; the batteries keep their last setting |
| P1 unavailable, longer than the timeout | Smart modes stop all batteries (failsafe). They resume when P1 returns. |
| Battery unavailable | Left out of control and totals; the others take its share |
| All batteries unavailable | Nothing is written; status `no battery` |
| A setting helper unavailable | Nothing is written; status `invalid settings` |
| Control switched off | Stop once, then nothing; status `off` |
| Control switched on | Like a mode change: smart modes stop once, then start cleanly |
| HA start or app reload | Like a mode change; Manual keeps what was set by hand |
| Error in a cycle | Logged; the next cycle runs as normal |

A battery counts as unavailable when its SOC, charging power, discharging power or target number is unavailable, or its `grid_flow` select is.

**Write only on change:** before every write, the control compares with the current state. In a stable situation, nothing is written to Modbus. A battery that is at 0 W and must stay there gets no write at all, because direction has no meaning at 0 W (the integration always shows it as `charge`).

Special cases:

- **First write after a start:** after a restart, Home Assistant may not show the battery's real setpoint yet. So the first write per battery after a start, or after the battery was unavailable, writes everything.
- **Direction change:** when the integration's `grid_flow` changes, it immediately resends the old wattage with the new direction. So on a direction change, the control first sets the target to 0, then `grid_flow`, then the new target. This way a discharge of 500 W never briefly turns into a 500 W charge. Every write waits until the integration has finished, so its own rewrite cannot overtake the next step.
- **Self-heal:** if a battery runs against its command, everything is written again. That means more power than the idle band while the target is 0, or power in the opposite direction.

## 6. Status, heartbeat and logbook

`sensor.anker_control_status` is set every cycle. Its attributes are mode, interval, available batteries and leads.

When nothing changes, HA only refreshes `last_reported`. That is the **heartbeat**: no recorder rows, but a consumer can see whether the control is alive.

Logbook entries (on the status sensor) appear **only for events**, never for a normal balance step:
- control switched on or off, operation mode changed;
- discharge or charge started or stopped, stop on a mode change, failsafe, Manual stop (only when something was actually written);
- lead changed;
- P1 lost or back;
- battery unavailable or back;
- settings unavailable or available again.

## 7. Aggregate sensors

These are updated when the battery power, SOC, capacity or SOC limits change, independent of the control cycle. Only available batteries count.

| Sensor | Meaning |
|---|---|
| `sensor.anker_charging_mode` | Charging / Discharging / Standby (30 W band) |
| `sensor.anker_solix_N_power` | Signed power per battery |
| `sensor.anker_total_power`, `_charging_power`, `_discharging_power` | Totals in W |
| `sensor.anker_total_soc` | Capacity-weighted SOC |
| `sensor.anker_total_energy` | Stored kWh. Attributes: battery count and summed quick/smart powers. |
| `sensor.anker_total_capacity` | Capacity in kWh |
| `sensor.anker_indication_available_energy` | (SOC − min) × capacity × efficiency |
| `sensor.anker_indication_required_energy` | (max − SOC) × capacity ÷ efficiency |
| `sensor.anker_indication_remaining_discharge_time` / `_charge_time` | "Xh Ym", "Not Discharging" or "Not Charging" |

## 8. Settings

See the helper reference in the [readme](../readme.md#helper-reference). The constants live in the app config:

| Constant | Value |
|---|---|
| Start factor | 0.75 |
| Balance factor | 1.0 |
| Idle band | 30 W |
| Indication efficiency | 0.95 |
| Fallback interval | 20 s |
