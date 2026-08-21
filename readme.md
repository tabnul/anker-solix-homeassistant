first version of a Gielz inspired Anker Solix Max AC charging solution, utilizing 2 anker units in parallel.
At this moment it is fixed to 2 batteries. If requested i will make it configurable, same with the entity and sensor names.

# Anker Smart Control for Home Assistant

Smart matching automation for **Anker SOLIX Solarbank Max AC** batteries. Automatically charges from solar surplus and discharges to cover house load, with SOC-based load sharing across multiple batteries.

Inspired by and based on the logic of [gielz/gielz1986](https://github.com/gielz/gielz1986) (Zendure Smart Control).

---

## Features

- **Smart Matching** — automatically charges from solar surplus and discharges to cover grid import
- **Smart Charge Only / Smart Discharge Only** — single-direction modes
- **Quick Charge / Quick Discharge** — immediate full-power modes
- **SOC-based lead election** — highest SOC battery discharges first, lowest SOC charges first
- **10% SOC hysteresis** — prevents constant battery swapping
- **Dual battery threshold** — single battery handles small loads, both batteries activate in parallel for larger demand
- **Anti-oscillation** — gielz-style start/balance/stop branches with 0.75 start factor
- **Dashboard** — 4-tab ApexCharts dashboard with daily charts, 7-day history with brush, temperature monitoring

---

## Requirements

### Home Assistant integrations

| Integration | Type | Purpose |
|---|---|---|
| [Anker SOLIX](https://www.home-assistant.io/integrations/anker_solix/) | Official HA | Battery sensors and controls |
| [custom:apexcharts-card](https://github.com/RomRider/apexcharts-card) v2.2.3+ | HACS | All dashboard charts |
| P1 / HomeWizard / any grid meter | Any | Grid power sensor |
| GoodWe / SolarEdge / any solar inverter | Any (optional) | Solar chart only — remove if not applicable |

### Anker hardware requirement

Enable **Third-Party Control (Modbus TCP)** in the Anker app under your device settings. Without this, Home Assistant cannot read or write battery targets.

---

## Files

| File | Description |
|---|---|
| `anker_smart_control_package.yaml` | All helpers and template sensors — place in `packages/` |
| `anker_smart_control_automation.yaml` | Smart matching automation — import via HA UI or `automations/` |
| `anker_smart_control_dashboard.yaml` | Dashboard — import via HA dashboard editor |


---

## Installation

### 1. Install dependencies

Install **custom:apexcharts-card** via HACS → Frontend → search "ApexCharts Card".

### 2. Enable packages in configuration.yaml

```yaml
homeassistant:
  packages:
    anker_smart_control: !include packages/anker_smart_control_package.yaml
```

### 3. Copy package file

Place `anker_smart_control_package.yaml` in your `config/packages/` folder. Create the folder if it doesn't exist.

### 4. Import the automation

In Home Assistant go to **Settings → Automations → ⋮ → Import automation** and paste the contents of `anker_smart_control_automation.yaml`.

Alternatively place it in your `automations/` folder if you use `automation: !include_dir_merge_list automations/`.

### 5. Import the dashboard

In Home Assistant go to your dashboard → **Edit → ⋮ → Raw configuration editor** and paste the contents of `anker_smart_control_dashboard.yaml`.

### 6. Restart Home Assistant

After restarting, all helpers and template sensors will be created. Set the initial helper values as described in the Helper Reference section below.

---

## Configuration

### Modbus configuration

The package includes Modbus TCP sensors for additional data not exposed by the official Anker integration. Update the IP addresses in `anker_smart_control_package.yaml` to match your devices:

```yaml
modbus:
  - name: anker_solix_1_extra
    host: 10.100.4.50  # ← your Solix 1 IP address
  - name: anker_solix_2_extra
    host: 10.100.4.49  # ← your Solix 2 IP address
```

Find your device IP addresses in the Anker app or your router's DHCP table.

**Modbus TCP must be enabled** in the Anker app under your device settings → Third-Party Control before these sensors will work.

The following registers are read per unit:

| Register | Sensor | Interval |
|---|---|---|
| 10015 | State of Health (%) | 3600s |
| 10156 | Battery temperature (°C) | 60s |
| 10199 | Grid voltage (V) | 60s |
| 10224 | Backup voltage (V) | 60s |
| 10233 | Backup power (W) | 5s |
| 60003 | Backup reserve enabled (binary) | — |

### Entity IDs to change

Two entity IDs need to match your setup:

**Grid power sensor** — replace `sensor.p1_meter_power` with your grid meter entity in both the automation and the dashboard.
- Must be positive when importing from grid, negative when exporting (solar surplus).
- In the automation: search and replace all occurrences of `sensor.p1_meter_power`.
- In the dashboard: search and replace all occurrences of `sensor.p1_meter_power`.

**Solar power sensor** — replace `sensor.goodwe_pv_power` with your solar inverter entity in the dashboard only.
- Used in the solar vs battery chart only.
- Remove the solar chart entirely from the dashboard if you have no solar sensor.

Search for `sensor.p1_meter_power` in both files to find all places that need updating. The dashboard also has `# ← CHANGE` comments to mark these locations.

### Battery entity IDs

The automation and dashboard assume your Anker batteries are named `anker_solix_1` and `anker_solix_2` by the integration. Check your actual entity IDs in **Developer Tools → States** and search for `anker_solix`.

If your entities use different names (e.g. `anker_solix_e1600_1`), do a find-and-replace:
- `anker_solix_1` → your Solix 1 entity prefix
- `anker_solix_2` → your Solix 2 entity prefix

### Single battery setup

> ⚠️ **Single battery is not currently supported out of the box.** The automation has hardcoded references to both `anker_solix_1` and `anker_solix_2` throughout — removing sections is not sufficient. Running with one battery will cause errors when the automation tries to set targets on the non-existent second battery.
>
> Single battery support is planned for a future release as part of the 1–3 battery configurability work.

---

## How it works

### Operating modes

Switch modes via `input_select.anker_operation_mode` on the dashboard.

**Standby** — automation sets both batteries to Grid Import at 0W. Batteries are idle.

**Smart Matching** — the main mode. Every 20 seconds the automation:
1. Reads grid power (`sensor.p1_meter_power`)
2. Reads actual battery power output
3. Calculates how much charge or discharge is needed
4. Sets battery targets accordingly

**Smart Discharge Only / Smart Charge Only** — same as Smart Matching but locked to one direction.

**Quick Charge / Quick Discharge** — immediately sets both batteries to their configured maximum power. Useful for scheduled charge windows.

**Manual** — automation stops. You control the batteries directly.

### Smart Matching logic

The automation uses three branches per direction (based on gielz):

**Start** (battery idle, 0.75 factor) — fires when grid exceeds threshold and battery is not yet active. Uses 75% of calculated demand to avoid overshoot.

**Balance** (battery active, 1.00 factor) — fires every 20 seconds while battery is running. Adjusts target power based on current grid reading.

**Stop** — fires when demand drops to zero. Resets both batteries to Grid Import at 0W.

### Lead battery election

For discharge, the battery with the **highest SOC** leads. For charge, the battery with the **lowest SOC** leads.

A battery only becomes lead when its SOC is at least `anker_setting_soc_hysteresis` percent more favorable than the current lead. This prevents constant swapping when SOC values are close.

The lead is stored in `input_select.anker_discharge_lead` and `input_select.anker_charge_lead` — these are managed automatically.

### Dual battery threshold

Below `anker_setting_smart_discharge_power_2` (the smaller battery's max) — only the lead battery is active. Above this threshold — both batteries discharge in parallel, split proportionally by SOC.

Same logic applies for charging — lead battery fills first, second battery handles the remainder above the threshold.

---

---

## Automation Reference

## Trigger interval

The automation runs on a time pattern trigger. Adjust the interval to match your P1 meter update frequency.

```yaml
triggers:
  - trigger: time_pattern
    seconds: /20  # ← adjust this
```

| P1 meter type | Update frequency | Recommended interval |
|---|---|---|
| DSMR5 | Every 1 second | `/5` or `/10` |
| DSMR4 | Every 10 seconds | `/20` |

Setting the interval faster than your P1 update frequency does not improve accuracy — the automation will just read the same stale value multiple times per cycle. Setting it slower than your P1 update frequency means you may miss brief load spikes but reduces unnecessary writes to the battery.

---

## Mode trigger

In addition to the time pattern, the automation also triggers immediately on any change to `input_select.anker_operation_mode`. This ensures Quick Charge, Quick Discharge and Standby take effect instantly without waiting for the next cycle.

---

## Automation mode

The automation runs in `mode: restart`. Each new trigger cancels the previous run before starting fresh. This is intentional — it ensures the automation always works with the latest sensor values and never queues up stale calculations.

---

## Trace storage

```yaml
trace:
  stored_traces: 50
```

50 traces are stored for debugging. Each trace shows the full variable values and which branch fired. Useful for diagnosing unexpected behaviour — check via **Settings → Automations → Anker Smart Control → Traces**.


---

## Known limitations

- **Target power cap** — the Anker integration may report a lower `max` on `number.anker_solix_X_target_grid_power` than the physical spec (e.g. 2500W instead of 3250W). Check Developer Tools → States for the actual device limit and set your power helpers accordingly.
- **20-second update interval** — the automation runs every 20 seconds. With a slow P1 meter (10-second updates) there can be a brief lag between grid changes and battery response.
- **Setting target to 0W does not stop the Anker** — unlike Zendure, the Anker only limits power to 0W but stays active. The automation handles this with explicit stop branches that switch `grid_flow` back to `charge` mode.
- **AC-side sensors only** — the Anker integration exposes only AC-side power sensors. DC-side power is not available, so real-time efficiency calculation is not possible.
- **SOC in 1% increments** — the Anker reports SOC in whole percentages, which limits hysteresis precision.

---

## Recommended initial values

See the Helper Reference section below for full documentation. Quick start values:

| Setting | Value |
|---|---|
| Start discharging at | 100 W |
| Start charging at | -300 W |
| Discharge buffer | 5 W |
| Charge buffer | 50 W |
| Minimum SOC | 10 % |
| Maximum SOC | 100 % |
| SOC hysteresis | 10 % |
| Smart / Quick power limits | Set to your device's actual hardware max |

---

---

## Helper Reference

This document describes all input helpers created by `anker_smart_control_package.yaml` and their recommended initial values.

---

## Input Selects

### `input_select.anker_operation_mode`
Controls the operating mode of the automation.

| Option | Description |
|---|---|
| `Standby` | Batteries idle, no charge or discharge |
| `Smart Matching` | Automatic charge and discharge based on grid power |
| `Smart Discharge Only` | Only discharge when grid is importing |
| `Smart Charge Only` | Only charge from solar surplus |
| `Quick Charge` | Charge at configured max power immediately |
| `Quick Discharge` | Discharge at configured max power immediately |
| `Manual` | No automation — manual control only |

**Default:** `Standby`

---

### `input_select.anker_discharge_lead`
Tracks which battery is currently leading discharge. Managed automatically by the automation — do not set manually.

The lead battery is the one with the **highest SOC**. It will only switch when the other battery's SOC is at least `anker_setting_soc_hysteresis` percent higher.

| Option | Description |
|---|---|
| `1` | Solix 1 is discharge lead |
| `2` | Solix 2 is discharge lead |

**Default:** `1`

---

### `input_select.anker_charge_lead`
Tracks which battery is currently leading charge. Managed automatically by the automation — do not set manually.

The lead battery is the one with the **lowest SOC**. Same hysteresis logic as discharge lead.

| Option | Description |
|---|---|
| `1` | Solix 1 is charge lead |
| `2` | Solix 2 is charge lead |

**Default:** `1`

---

## Smart Matching Thresholds

### `input_number.anker_setting_start_discharging_at`
Grid import level (W) above which Smart Matching will start discharging.

| Property | Value |
|---|---|
| Unit | W |
| Range | 0 – 1000 |
| Step | 10 |
| **Recommended** | **100** |

The battery will only start discharging when grid import exceeds this threshold. Higher values mean the battery waits longer before activating, reducing unnecessary cycling on small loads.

---

### `input_number.anker_setting_start_charging_at`
Grid export level (W, negative) below which Smart Matching will start charging from solar surplus.

| Property | Value |
|---|---|
| Unit | W |
| Range | -1000 – 0 |
| Step | 10 |
| **Recommended** | **-300** |

The battery will only start charging when grid export exceeds this threshold. A value of -300 means at least 300W of solar surplus before charging starts.

---

### `input_number.anker_setting_discharge_buffer`
Buffer (W) subtracted from discharge target to prevent slight grid export during discharge.

| Property | Value |
|---|---|
| Unit | W |
| Range | 0 – 200 |
| Step | 5 |
| **Recommended** | **5** |

Keeps a small margin so the battery doesn't accidentally export to the grid while trying to match consumption.

---

### `input_number.anker_setting_charge_buffer`
Buffer (W) subtracted from charge target to prevent slight grid import during solar charging.

| Property | Value |
|---|---|
| Unit | W |
| Range | 0 – 200 |
| Step | 5 |
| **Recommended** | **50** |

Keeps a margin so the battery doesn't accidentally pull from the grid while absorbing solar surplus.

---

## SOC Limits

### `input_number.anker_setting_min_soc`
Minimum allowed State of Charge (%). The automation will stop discharging when any battery reaches this level.

| Property | Value |
|---|---|
| Unit | % |
| Range | 0 – 100 |
| Step | 1 |
| **Recommended** | **10** |

Setting this too low may reduce battery longevity. Anker recommends not discharging below 10%.

---

### `input_number.anker_setting_max_soc`
Maximum allowed State of Charge (%). The automation will stop charging when any battery reaches this level.

| Property | Value |
|---|---|
| Unit | % |
| Range | 0 – 100 |
| Step | 1 |
| **Recommended** | **100** |

Can be set lower (e.g. 90%) to preserve battery longevity if daily cycling is heavy.

---

### `input_number.anker_setting_soc_hysteresis`
SOC difference (%) required before the lead battery switches to another unit.

| Property | Value |
|---|---|
| Unit | % |
| Range | 0 – 30 |
| Step | 1 |
| **Recommended** | **10** |

Prevents constant switching between batteries when SOC values are close. A battery only becomes lead when its SOC is at least this many percent higher (discharge) or lower (charge) than the current lead.

---

## Smart Mode Power Limits

Maximum power the automation may set per battery in Smart Matching modes. Set these to the actual hardware maximum of each unit.

### `input_number.anker_setting_smart_discharge_power_1`
Maximum discharge power for Solix 1 in Smart Matching / Smart Discharge Only.

| Property | Value |
|---|---|
| Unit | W |
| Range | 0 – 3450 |
| Step | 50 |
| **Recommended** | **3450** (or actual device max) |

---

### `input_number.anker_setting_smart_discharge_power_2`
Maximum discharge power for Solix 2 in Smart Matching / Smart Discharge Only.

Also used as the **dual battery threshold** — below this wattage only the lead battery discharges; above it both batteries discharge in parallel.

| Property | Value |
|---|---|
| Unit | W |
| Range | 0 – 3450 |
| Step | 50 |
| **Recommended** | **3450** (or actual device max) |

---

### `input_number.anker_setting_smart_charge_power_1`
Maximum charge power for Solix 1 in Smart Matching / Smart Charge Only.

| Property | Value |
|---|---|
| Unit | W |
| Range | 0 – 3450 |
| Step | 50 |
| **Recommended** | **3450** (or actual device max) |

---

### `input_number.anker_setting_smart_charge_power_2`
Maximum charge power for Solix 2 in Smart Matching / Smart Charge Only.

| Property | Value |
|---|---|
| Unit | W |
| Range | 0 – 3450 |
| Step | 50 |
| **Recommended** | **3450** (or actual device max) |

---

## Quick Mode Power Limits

Maximum power used when Quick Charge or Quick Discharge mode is activated. These are applied immediately on mode change.

### `input_number.anker_setting_quick_charge_power_1`
Charge power for Solix 1 in Quick Charge mode.

| Property | Value |
|---|---|
| Unit | W |
| Range | 0 – 3450 |
| Step | 50 |
| **Recommended** | **3450** (or actual device max) |

---

### `input_number.anker_setting_quick_charge_power_2`
Charge power for Solix 2 in Quick Charge mode.

| Property | Value |
|---|---|
| Unit | W |
| Range | 0 – 3450 |
| Step | 50 |
| **Recommended** | **3450** (or actual device max) |

---

### `input_number.anker_setting_quick_discharge_power_1`
Discharge power for Solix 1 in Quick Discharge mode.

| Property | Value |
|---|---|
| Unit | W |
| Range | 0 – 3450 |
| Step | 50 |
| **Recommended** | **3450** (or actual device max) |

---

### `input_number.anker_setting_quick_discharge_power_2`
Discharge power for Solix 2 in Quick Discharge mode.

| Property | Value |
|---|---|
| Unit | W |
| Range | 0 – 3450 |
| Step | 50 |
| **Recommended** | **3450** (or actual device max) |

---

## Recommended Initial Values Summary

| Helper | Recommended Value |
|---|---|
| `anker_setting_start_discharging_at` | 100 W |
| `anker_setting_start_charging_at` | -300 W |
| `anker_setting_discharge_buffer` | 5 W |
| `anker_setting_charge_buffer` | 50 W |
| `anker_setting_min_soc` | 10 % |
| `anker_setting_max_soc` | 100 % |
| `anker_setting_soc_hysteresis` | 10 % |
| `anker_setting_smart_discharge_power_1` | device max W |
| `anker_setting_smart_discharge_power_2` | device max W |
| `anker_setting_smart_charge_power_1` | device max W |
| `anker_setting_smart_charge_power_2` | device max W |
| `anker_setting_quick_discharge_power_1` | device max W |
| `anker_setting_quick_discharge_power_2` | device max W |
| `anker_setting_quick_charge_power_1` | device max W |
| `anker_setting_quick_charge_power_2` | device max W |

> **Note on device max:** Check `number.anker_solix_X_target_grid_power` in Developer Tools → States for the `max` attribute to find the actual hardware limit reported by your device. This may differ from the spec sheet.

---

## Template Sensors (auto-generated, no configuration needed)

These sensors are created by the package and used internally by the automation and dashboard. No configuration required.

| Sensor | Description |
|---|---|
| `sensor.anker_charging_mode` | `Charging` / `Discharging` / `Standby` based on actual power |
| `sensor.anker_solix_1_power` | Signed power Solix 1 (positive = discharge, negative = charge) |
| `sensor.anker_solix_2_power` | Signed power Solix 2 |
| `sensor.anker_total_power` | Combined signed power both batteries |
| `sensor.anker_total_discharging_power` | Total discharge watts |
| `sensor.anker_total_charging_power` | Total charge watts |
| `sensor.anker_indication_available_energy` | Estimated kWh available for discharge (incl. 95% efficiency) |
| `sensor.anker_indication_required_energy` | Estimated kWh needed to fully charge (incl. 95% efficiency) |
| `sensor.anker_indication_remaining_discharge_time` | Estimated time until minimum SOC at current discharge rate |
| `sensor.anker_indication_remaining_charge_time` | Estimated time until maximum SOC at current charge rate |


---

## Credits

Smart matching logic based on the excellent work of [gielz/gielz1986](https://github.com/gielz/gielz1986) — the original Zendure Smart Control for Home Assistant.