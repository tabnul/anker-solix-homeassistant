first version of a Gielz inspired Anker Solix Max AC charging solution, utilizing 2 anker units in parallel

# Automation Reference

Adjust the frequency of the automation according to your P1 sensors.
For DSMR5 (each second an update) i advise to set it to 5-10 seconds.

For DSMR4 (each 10 seconds an update) i advise to set it to 20 seconds.


# Anker Smart Control — Helper Reference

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