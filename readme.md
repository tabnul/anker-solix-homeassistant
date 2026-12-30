# Anker Smart Control for Home Assistant

Smart matching control for **Anker SOLIX Solarbank Max AC** batteries (1, 2 or 3 units in parallel). Charges from solar surplus, discharges to cover house load, and shares the load across the batteries by SOC.

The control runs as a [pyscript](https://github.com/custom-components/pyscript) app. The logic is based on the work of [Gielz1986](https://github.com/Gielz1986/Zendure-HA-zenSDK) (Zendure smart control).

More detail:
- [docs/functional.md](docs/functional.md) — what it does, modes, events, settings
- [docs/technical.md](docs/technical.md) — code structure, data flow, app config, tests

---

## Features

- **Smart Matching**: charges from solar surplus and discharges to cover grid import.
- **Smart Charge Only / Smart Discharge Only**: the same, but in one direction only.
- **Quick Charge / Quick Discharge**: fixed power per battery.
- **Standby / Manual**: batteries idle, or hands off.
- **1–3 batteries**: set in the app config; nothing is hardcoded.
- **Lead battery with SOC hysteresis**: the highest SOC leads discharge, the lowest leads charge. The lead runs alone at low load.
- **Load sharing without on/off switching**: above a set load the next battery joins and they share the load. It leaves again only at a clearly lower load.
- **Gielz start/balance/stop branches**: a 0.75 factor on start and 1.00 while running.
- **Configurable control interval** (seconds), to match your P1 meter.
- **P1 failsafe**: the batteries stop when the P1 meter has been unavailable longer than a configurable number of minutes.
- **Unavailable battery**: it is left out of the control, and its share goes to the others. The totals (SOC, energy, capacity) then count only the available batteries.
- **On/off switch** for the whole control.
- **Writes only on change**: no repeated Modbus writes of the same value.
- **Logbook events** for real changes only (start/stop, lead change, P1 lost/back, battery lost/back, control on/off), not every cycle.
- **Status sensor with heartbeat**: `sensor.anker_control_status` is reported every cycle.
- **Dashboard**: 4-tab ApexCharts dashboard.

---

## Requirements

| Integration | Type | Purpose |
|---|---|---|
| [Anker SOLIX](https://www.home-assistant.io/integrations/anker_solix/) | Official HA | Battery sensors and controls |
| [pyscript](https://github.com/custom-components/pyscript) | HACS | Runs the control app |
| [custom:apexcharts-card](https://github.com/RomRider/apexcharts-card) v2.2.3+ | HACS | Dashboard charts |
| P1 / HomeWizard / any grid meter | Any | Grid power sensor (+ import, − export) |
| GoodWe / SolarEdge / any solar inverter | Any (optional) | Solar chart only |

Enable **Third-Party Control (Modbus TCP)** in the Anker app for each device.

---

## Files

| File | Destination | Description |
|---|---|---|
| `anker_smart_control_package.yaml` | `packages/` | Helpers, app config, modbus sensors |
| `pyscript/apps/anker_solix_control/__init__.py` | `pyscript/apps/anker_solix_control/` | Control app (Home Assistant side) |
| `pyscript/modules/anker_solix_control_core.py` | `pyscript/modules/` | Control logic (pure Python, tested) |
| `anker_dashboard.yaml` | paste in the dashboard raw editor | Dashboard |
| `deploy.sh` | — | Copies the first three files into your config folder |
| `tests/` | — | Unit tests: `python -m unittest discover tests` |

---

## Installation

1. Install **pyscript** and **apexcharts-card** via HACS. Add `pyscript:` to `configuration.yaml` if it isn't there already. The app config itself lives in the package.
2. Enable packages in `configuration.yaml`:
   ```yaml
   homeassistant:
     packages:
       anker_smart_control: !include packages/anker_smart_control_package.yaml
   ```
3. Copy the files: `./deploy.sh /path/to/config` on the HA host, or `./deploy.sh user@host:/config` over SSH. You can also copy the three files by hand.
4. Adjust the app config in the package to your setup: the P1 sensor, the battery entity IDs, and battery 3 if you have one (see below). Also set the modbus IP addresses.
5. Restart Home Assistant.
6. Check the settings (see *Recommended initial values*). New helpers start at their minimum: interval 5 s, P1 timeout 1 min.
7. Switch on `input_boolean.anker_setting_control_enabled`. It is **off** after the first install.
8. Paste `anker_dashboard.yaml` in the dashboard raw configuration editor.

### Migrating from the automation version

The automation is replaced by the pyscript app. To migrate:

1. **Delete the old automation** "Anker Smart Control" under Settings → Automations. Two controllers writing the same targets fight each other.
2. Deploy and restart as above.
3. The template sensors are now published by the app under the **same entity IDs**, so the dashboard and history keep working. The old template entities may remain in the entity registry as "no longer provided". Delete those in Settings → Entities if they block the ID. Check that `sensor.anker_total_power` updates after the restart.
4. Switch on `input_boolean.anker_setting_control_enabled`.

### Behaviour changes compared to the automation

- **Smart Matching no longer stops its own run.** In the old automation the charge stop branch could cancel a running discharge, and the other way round. Stop and balance now look at the direction that is actually running.
- **Stop when no battery has room left.** Discharging stops when all batteries are at the minimum SOC, and charging stops when all are at the maximum SOC. The Anker also stops by itself at its own limit, but the old automation kept the discharge target set. Each battery now uses the stricter of the helper and the device limit (`number.*_discharge_limit` / `*_charging_limit`), so a battery the device has cut off is no longer kept as lead.
- **Load sharing works for any number of batteries.** The next battery (by SOC) joins above one load and leaves below a lower one; the running batteries divide the load by smart power. This replaces the "above smart power 2, both run" threshold.
- **The lead is updated the same way for charge and discharge.**
- **Fixed modes are enforced.** Standby and Quick modes are checked every cycle. If a value was changed outside the control, it is put back.
- **Target clamp.** Targets never exceed the `max` attribute of the device's target number, so an out-of-range setting is not rewritten every cycle. Since Anker integration 1.6.0 that `max` is a fixed 99999, so the power helpers are the real limit.

---

## Configuration

### App config

Everything the control reads and writes is listed under `pyscript: apps: anker_solix_control:` in the package. Entity IDs live only there, not in the code. See [docs/technical.md](docs/technical.md#6-app-config) for every key.

### Number of batteries

- **2 batteries**: the default.
- **1 battery**: remove the second entry under `batteries:`.
- **3 batteries**: uncomment the "battery 3" blocks in the package (the four power helpers and the `batteries:` entry). The lead selects already have option "3". On the dashboard, copy a Solix 2 block and rename it.

### Control interval

`input_number.anker_setting_control_interval`, in seconds. A change takes effect from the next cycle.

| P1 meter | Updates | Interval |
|---|---|---|
| DSMR5 | every 1 s | 5–10 s |
| DSMR4 | every 10 s | 20 s |

An interval shorter than the meter's update period only reads the same value again. A change of operation mode or of the on/off switch acts immediately and does not wait for the interval.

### P1 timeout

`input_number.anker_setting_p1_timeout`, in minutes. While P1 is unavailable, the batteries keep their last setting. Once it has been unavailable longer than the timeout, the smart modes stop the batteries. When P1 comes back, control resumes. Quick, Standby and Manual do not use P1.

### Modbus extras

The package also has Modbus TCP sensors that the Anker integration does not expose. Set the IP addresses:

```yaml
modbus:
  - name: anker_solix_1_extra
    host: 10.100.4.50  # ← your Solix 1 IP address
  - name: anker_solix_2_extra
    host: 10.100.4.49  # ← your Solix 2 IP address
```

| Register | Sensor | Interval |
|---|---|---|
| 10015 | State of Health (%) | 3600 s |
| 10156 | Battery temperature (°C) | 60 s |
| 10199 | Grid voltage (V) | 60 s |
| 10224 | Backup voltage (V) | 60 s |
| 10233 | Backup power (W) | 5 s |
| 60003 | Backup reserve enabled (binary) | — |

### Dashboard entity IDs

The dashboard uses `sensor.p1_meter_power` and `sensor.goodwe_pv_power` (solar chart). Replace them with your own entities, or remove the solar chart. The lines are marked with `# ← CHANGE`.

---

## How it works (short)

Every cycle the app reads P1, the batteries and the settings. It decides the targets per battery and writes only what differs: first `grid_flow`, then `target_grid_power`. Full description: [docs/functional.md](docs/functional.md).

| Mode | Behaviour |
|---|---|
| Standby | All batteries charge at 0 W (idle) |
| Smart Matching | Charge on surplus, discharge on import |
| Smart Discharge Only | Discharge only |
| Smart Charge Only | Charge only |
| Quick Charge | Charge at the quick charge power per battery |
| Quick Discharge | Discharge at the quick discharge power per battery |
| Manual | Stop once on entering, then hands off |

---

## Known limitations

- **Setting the target to 0 W does not stop the Anker.** It only limits power. Stopping therefore also sets `grid_flow` to `charge` at 0 W.
- **AC-side sensors only.** DC power is not exposed, so efficiency is not measured; the indication sensors use a fixed 95 %, set in the app config.
- **SOC in whole percents.** This limits how fine the hysteresis can be.

---

## Recommended initial values

| Helper | Value |
|---|---|
| `anker_setting_control_interval` | 20 s (DSMR4) / 5–10 s (DSMR5) |
| `anker_setting_p1_timeout` | 2 min |
| `anker_setting_start_discharging_at` | 100 W |
| `anker_setting_start_charging_at` | −300 W |
| `anker_setting_discharge_buffer` | 5 W |
| `anker_setting_charge_buffer` | 50 W |
| `anker_setting_min_soc` | 10 % |
| `anker_setting_max_soc` | 100 % |
| `anker_setting_soc_hysteresis` | 10 % |
| `anker_setting_share_at` | 80 % |
| `anker_setting_share_until` | 50 % |
| `anker_setting_smart_*_power_N` | device max W |
| `anker_setting_quick_*_power_N` | device max W |

> **Device max:** use the maximum charge and discharge power from the specifications of your battery. Since Anker integration 1.6.0, the `max` attribute of `number.anker_solix_N_target_grid_power` is a fixed 99999 and no longer shows the limit of the device, so the control does not correct a value that is too high.

---

## Helper reference

| Helper | Unit | Range | Meaning |
|---|---|---|---|
| `input_boolean.anker_setting_control_enabled` | — | on/off | Control on/off. Switching it off stops the batteries once and then leaves them alone. |
| `input_boolean.anker_setting_help` | — | on/off | Shows the help texts on the dashboard |
| `input_select.anker_operation_mode` | — | 7 modes | See the mode table above |
| `input_select.anker_discharge_lead` | — | 1–3 | Current discharge lead; managed by the control |
| `input_select.anker_charge_lead` | — | 1–3 | Current charge lead; managed by the control |
| `input_number.anker_setting_control_interval` | s | 5–120 | Time between control cycles |
| `input_number.anker_setting_p1_timeout` | min | 1–60 | How long P1 may be unavailable before the batteries stop |
| `input_number.anker_setting_start_discharging_at` | W | 0–1000 | Grid import above which discharging starts |
| `input_number.anker_setting_start_charging_at` | W | −1000–0 | Grid export below which charging starts |
| `input_number.anker_setting_discharge_buffer` | W | 0–200 | Margin kept on discharge, to avoid exporting |
| `input_number.anker_setting_charge_buffer` | W | 0–200 | Margin kept on charge, to avoid importing |
| `input_number.anker_setting_min_soc` | % | 0–100 | A battery doesn't discharge at or below this |
| `input_number.anker_setting_max_soc` | % | 0–100 | A battery doesn't charge at or above this |
| `input_number.anker_setting_soc_hysteresis` | % | 0–30 | SOC difference needed to switch lead |
| `input_number.anker_setting_share_at` | % | 50–100 | The next battery joins when the need is above this share of the smart power already running |
| `input_number.anker_setting_share_until` | % | 0–100 | The extra battery leaves when the need is at or below this share of the smart power that remains. Keep it well below `share_at`. |
| `input_number.anker_setting_smart_discharge_power_N` | W | 0–3450 | Max discharge per battery in the smart modes |
| `input_number.anker_setting_smart_charge_power_N` | W | 0–3450 | Max charge per battery in the smart modes |
| `input_number.anker_setting_quick_discharge_power_N` | W | 0–3450 | Discharge power per battery in Quick Discharge |
| `input_number.anker_setting_quick_charge_power_N` | W | 0–3450 | Charge power per battery in Quick Charge |

## Sensors published by the app

| Sensor | Description |
|---|---|
| `sensor.anker_control_status` | `off`, `idle`, `charging`, `discharging`, `standby`, `manual`, `quick charge`, `quick discharge`, `failsafe`, `no battery` or `invalid settings`. Reported every cycle (heartbeat). |
| `sensor.anker_charging_mode` | `Charging` / `Discharging` / `Standby` from actual power (30 W band) |
| `sensor.anker_solix_N_power` | Signed power per battery (+ discharge, − charge) |
| `sensor.anker_total_power` | Signed power of the available batteries |
| `sensor.anker_total_charging_power` / `_discharging_power` | Total charge / discharge W |
| `sensor.anker_total_soc` | Capacity-weighted SOC of the available batteries |
| `sensor.anker_total_energy` | Stored kWh of the available batteries. Attributes: battery count and summed quick/smart powers. |
| `sensor.anker_total_capacity` | kWh capacity of the available batteries |
| `sensor.anker_indication_available_energy` | kWh above min SOC × efficiency |
| `sensor.anker_indication_required_energy` | kWh up to max SOC ÷ efficiency |
| `sensor.anker_indication_remaining_discharge_time` | Time to min SOC at the current power |
| `sensor.anker_indication_remaining_charge_time` | Time to max SOC at the current power |

The totals are the interface for an energy planner. When a battery is unavailable, they count only the batteries that remain.

---

## Credits

The smart matching logic is based on the work of **Gielz1986**: [Zendure-HA-zenSDK](https://github.com/Gielz1986/Zendure-HA-zenSDK), the Zendure smart control for Home Assistant.
