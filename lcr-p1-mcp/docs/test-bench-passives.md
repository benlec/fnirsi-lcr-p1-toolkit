# FNIRSI LCR-P1 v1.1.0: test bench for passive components

Source: `APP_LCR-P1-EN_V1.1.0_260324.BIN` (MD5 `6eb868954ef22cc69ddfde555ffd811e`), image base 0x08001800, read-only Ghidra analysis.
Function names below are Ghidra's default `FUN_xxxxxxxx` names. Labels in *italics* are my descriptions, not symbols in the program.

Every number marked "(lit)" was read from a literal pool or from the decompressed RW-data image. Everything else is derived and says so. Items that the code cannot settle are tagged **UNRESOLVED**.

---

## 0. Shared hardware model

### 0.1 Probe wiring (from the pin tables at 0x0800EE1C to 0x0800EE4F and the GPIO helpers)

Each test probe TPn (index 0, 1, 2 = TP1, TP2, TP3) connects to three MCU pins:

| Role | Table | TP1 | TP2 | TP3 | Constant the firmware uses |
|---|---|---|---|---|---|
| Low resistor "R_L" | 0x0800EE1C | PA4 | PA7 | PB2 | 712.0 Ω (`7120` in 0.1 Ω, lit at 0x08007134 and 0x08004D14) |
| High resistor "R_H" | 0x0800EE28 | PA5 | PB1 | PB10 | 470 kΩ (`47000` in 10 Ω, lit at 0x08007118) |
| Direct pin, also the ADC input | 0x0800EE34 | PA1 / ADC ch1 | PA3 / ch3 | PA6 / ch6 | port resistance 32.0 Ω (`320` in 0.1 Ω, `3200` in 0.01 Ω) |
| Comparator input select | 0x0800EE4C | 0x00 | 0x10 | 0x20 | n/a |

- The firmware never uses 680 Ω or 470 kΩ as raw resistor values. It uses **effective** values: R_L = 712.0 Ω (680 Ω plus about 32 Ω of port resistance, by my reading) and R_H = 470 kΩ. A port resistance of 32.0 Ω appears in the ESR and inductance code. The literal 680 (0x2A8) appears only as a scale factor in the small-capacitance formula. **UNRESOLVED:** the actual fitted resistor values on the PCB. Measure them on the board or read them from the schematic.
- GPIO helpers: `FUN_08006890(pin_id, level)` drives a pin as a push-pull output at that level. `FUN_080066b0(id)` puts a pin back in analog/hi-Z mode. Group 0x800 is all R_L and R_H pins, 0x200 is the three direct pins, and 0x1000 is everything. The registers are laid out MODER-style with 2 bits per pin (+0 mode, +4 otype, +0x14 ODR) at 0x40010800 (A) and 0x40010C00 (B). The register table sits in RAM at 0x200006B0.
- `FUN_08004174(A, B, C)` loads the per-permutation pin array at 0x200007C0. Its indices are `[0..2]` = R_L of C/B/A, `[3..5]` = R_H of C/B/A, `[6..8]` = direct pin of C/B/A. The main loop (0x0800BC4C to 0x0800BC84) calls the orchestrator `FUN_08003730(A, B, C)` once for each of the 6 permutations. It then calls the capacitor routine `FUN_08002D24(A, B, 0)` for the pairs (TP3,TP2), (TP3,TP1), (TP2,TP1).

### 0.2 Supply and ADC

- **Vcc**, the GPIO high level and the ADC scale, is the u16 at 0x2000003C. Its RW-init value is **4940 mV** (lit, decompressed from 0x0800FAD8 by the Keil `__decompress` at 0x080021B0). The voltage limits in the code agree with a ~5 V drive: "open" means ≥ 4850 mV, and the high-R branch needs ≤ 3999 mV.
- `FUN_080041c4` overwrites Vcc with `2 × ADC_ch0_mV`, where ADC_ch0_mV is itself scaled by the old Vcc. It runs only at calibration time (`FUN_08003e60`, `FUN_08002c8c`). It also stores the result into the calibration record at +0x0C. **UNRESOLVED:** if the ADC reference is Vcc, this update carries no information (it only fixes the ratio to 2048 counts), so whether a separate reference exists is unknown. For simulation, use Vcc = 4.94 V.
- `FUN_08006604(ch, d)` is the measurement ADC read. It waits `d−5` ms if d ≠ 0, makes one dummy conversion, waits 5 ms, then sums N conversions. N is the byte at 0x20000040: 10 by default, and 50 during the resistor test. The result is `mV = (sum/N) × Vcc / 4096` (12-bit). The ADC registers are at **0x40020800** (SR +0, CR2 +8, SMPR +0x0C/0x10/0x14 at 4 bits per channel, SQR +0x30..0x38, DR +0x50). This conflicts with the 0x40012400 address given in the brief. Sample-time code 0xD is used for normal reads and 3 for ESR. **UNRESOLVED:** the MCU part number, ADC clock, and the cycles per sample-time code.
- The clock is SystemCoreClock = **48 MHz** (lit, RAM 0x200006E8). `FUN_0800a184` is a SysTick delay_ms and `FUN_0800a1f8` is delay_us. TIM3 (0x40000400) runs with prescaler 0 and ARR 0xFFFF, so it counts at **48 MHz** if APB = HCLK (assumed). A firmware constant of 20.8333 ns per tick (lit 0x4034D55555555555) supports this.
- The comparator threshold is **1235 mV** (lit double 0x40934C00…, used in the inductance formula). The comparator is set up by `FUN_08003640(probe)`: block at 0x40002410/0x40002440, positive input = the probe's direct pin, negative-input code 0x0E, and level field 0x20 written to 0x40002440. Its trip interrupt `IRQ31_Handler` latches the timer count, and `IRQ16_Handler` counts TIM3 overflows into the upper 16 bits. **UNRESOLVED:** whether the hardware reference really is 1.235 V. Only the firmware's assumed value is known.

### 0.3 Calibration record (flash 0x0800FFD0, outside this image)

`FUN_080035c0` reads 4 bytes from 0x0800FFD0. If they equal the magic `0x4B6E4564` ("dEnK"), it copies the next 16 bytes to RAM 0x20000894. Only these fields are used:

| Offset | Meaning | Written by |
|---|---|---|
| +6, +7, +8 (u8) | zero-capacitance offset in pF for pairs (TP2,TP1), (TP3,TP1), (TP3,TP2) | `FUN_080042ec` self-test, same method as §2.1 with no part fitted |
| +0x0C (u16) | Vcc in mV at calibration | `FUN_080041c4` |
| +0x0E (u8) | "calibrated" flag | `FUN_08002c8c` |

There is no resistance, ESR, or inductance offset. **UNRESOLVED:** the other 9 bytes, and the record's contents on a real unit (dump flash 0x0800FFD0 to 0x0800FFFF).

---

## 1. Resistance

**Function:** `FUN_08006e24`, called at the end of `FUN_08003730` for each permutation. Results go to the struct at 0x20000734: count u16 at +0, values u32 at +4.., probes at +0x10/+0x13, range flag at +0x16. Display: `show_resistance` 0x0800E128, dispatched from 0x080078DC.

**Sequence** (A = probe at 0x2000003A+9, B = +8). ADC averaging is set to N = 50 for the whole test.

| Step | Drive | Sense | Wait |
|---|---|---|---|
| LR1 | R_L(A) → Vcc, direct(B) → GND | U_A1 = ADC(A), U_B1 = ADC(B) | repeat until U_A rises < 3 mV per read, at most 30 reads (5 ms each) |
| check | R_L, R_H released; R_H(A) → GND, direct(B) → GND | ADC(A) must be < 56 mV | 5 ms |
| HR1 | R_H(A) → Vcc, direct(B) → GND | U_A3 = ADC(A) | 20 ms |
| LR2 | direct(A) → Vcc, R_L(B) → GND | U_A2 = ADC(A), U_B2 = ADC(B) | settle loop as LR1 |
| HR2 | direct(A) → Vcc, R_H(B) → GND | U_B4 = ADC(B) | 20 ms |

**Branch selection:**
- It is not a resistor (nothing stored) if U_A1 ≤ 3999 mV and U_A3 ≥ 98 mV.
- It is open if U_A3 ≥ 4850 mV.
- The high range applies if U_B2 < 169 mV (about R > 20 kΩ) and also needs U_B4 ≥ 38 mV. Otherwise the low range applies.

**Formulas** (integer, mV, Vcc = 0x2000003C):
- Low range (flag 0, unit 0.1 Ω):
  `R = ( 7120·(U_A1−U_B1)/(Vcc−U_A1) + 7120·(U_A2−U_B2)/U_B2 ) / 2`
- High range (flag 1, unit 100 Ω):
  `R = ( (47000·U_A3/(Vcc−U_A3) + 47000·(Vcc−U_B4)/U_B4) / 2 ) · 100 / 1000`
  - If R ≥ 80000 (8 MΩ), it is replaced by `4e-6·R² + 0.3311·R + 45526` (lit doubles at 0x08007120..0x08007133). This is evidently an empirical correction for ADC/leakage loading. The output jumps at 8 MΩ: 80000 becomes 97614.
- Display: flag 0 shows R/10 Ω, or R/10000 kΩ above 1000.0 Ω. Flag 1 shows R/10 kΩ, or R/10000 MΩ above 10000.

**SPICE bench (.op, or a short .tran with the 5/20 ms settle times):** Vcc = 4.94 V. Model the source as an ideal 4.94 V behind 712 Ω (R_L, port resistance included) or 470 kΩ (R_H). Model the sink pin as 32 Ω to 0 V (direct pin), or 712 Ω / 470 kΩ to 0 V. Run the four bias points LR1, LR2, HR1, HR2 on DUT A–B. Read V(A) and V(B) as the ADC sees them (high-impedance taps), then apply the formulas above. The low-range test current is about 4.94 V/(712 Ω + R). The high-range current is about 4.94 V/(470 kΩ + R).

---

## 2. Capacitance

**Entry point:** `FUN_08002D24(A, B)` calls `FUN_08004174`, then the large-C method `FUN_08002928`, then the small-C method `FUN_08007FB4`. The state byte at 0x20000010 selects which one runs (1 = try large, 2 = small).

Result struct at 0x20000018:
- +1 vloss (u8)
- +2 ESR (u16)
- +4/+8 probes A/B
- +0x0C exponent (s8)
- +0x10 value (u32)
- The best value over the three pairs is kept.

Displayed value = value × 10^exponent F. The dispatcher at 0x08007C00 to 0x08007CF2 rescales the value to p/n/u/m and calls `show_capacitance` 0x0800D040.

### 2.1 Small C: time to a comparator threshold through R_H (`FUN_08007FB4`)
- Drive: direct(B) → GND, R_H(A) → Vcc, which starts the step. The comparator watches the direct pin of A.
- TIM3 starts at the same moment. N = (overflows << 16) | CNT latched when the comparator trips. The test aborts if overflows > 9521 (about 13 s).
- Scaling:
  - exponent = −12. If N > 4294967 (lit), then N /= 1000 and exponent = −9.
  - `C = N·680/4800`.
  - If C < 1000: `k = 4000/(C+180)`, `C = C + k + (k + C)/10 − 68`.
  - If 1000 ≤ C < 4970: `C += 70200/(4970 − C)`.
  - If exponent = −12: `C −= offset[pair]` from the calibration record (clamped at 0).
  - The corrections also run, unchanged, in nF scale when exponent = −9.
- Implied physics (derived, not in code): at 48 MHz, `C·(4800/680) = N` gives `R_eff·ln(Vcc/(Vcc−Vth)) = 147.06 kΩ`. With Vth = 1.235 V and Vcc = 4.94 V (ln = 0.2877) that is R_eff = 511 kΩ. After the ×1.1 small-C factor it is about 465 kΩ, consistent with 470 kΩ.
- Range: used when one 10 ms R_L pulse in §2.2 already gives more than 1300 mV, which means C < about 46 µF.

**SPICE bench (.tran):** a 4.94 V step through 470 kΩ into node A. The DUT runs A to B, and B goes to 0 V through 32 Ω. Use `.meas tran t_trip WHEN V(A)=1.235 RISE=1`, then compute N = t_trip·48e6 and apply the scaling. Start from 0 V initial conditions (the firmware discharges first with `FUN_08002d4c`).

### 2.2 Large C: 10 ms charge pulses through R_L (`FUN_08002928`)
- Hold: direct(A), R_L(A) and R_H(A) all → GND. U0 = ADC(B).
- Each step: R_L(B) → Vcc for **10 ms** (`FUN_0800482e`), then release, wait 50 µs, and read ΔU = ADC(B) − U0. The read itself takes ≥ 5 ms with R_L hi-Z.
- Stop when ΔU ≥ 301 mV, or after 500 pulses. The part is rejected (not a capacitor) if more than 124 pulses give ΔU < 75 mV. If the first pulse gives ΔU > 1300 mV, control goes to §2.1.
- Droop: repeat (pulses+1) times {wait 5 ms, ADC read}, which is about 10 ms each. Then droop = ΔU − ΔU_late. The part is rejected if droop ≥ 201 mV.
- Value:
  - `C = (pulses+1) · T(ΔU + droop)` with exponent −8 (units of 10 nF). While C > 100000: C /= 10 and exponent++.
  - T is `FUN_08004740`: a u16 table of 45 entries at 0x0800ED58 (23022, 21195, 19629, …), indexed by (U−300 mV)/25 with linear interpolation, clamped at index 43.
  - The table matches the classic Kübbeler RLtab shape for R_L ≈ 700 Ω and Vcc ≈ 4.94 V.

**SPICE bench (.tran):** node B is driven through a switch: 4.94 V behind 712 Ω for 10 ms, then open (hi-Z) for about 5.05 ms. Repeat this PWL pattern. A sits at 0 V through 32 Ω. Count the pulses until V(B) ≥ 0.301 V. Add a parallel leakage resistor if you want to reproduce the droop and vloss.

---

## 3. ESR (`FUN_08002F5C`, called at 0x08007BF0 with the winning A/B)

- Pre-discharge: direct(A) and direct(B) → GND for 10 ms. Then R_L(B) → Vcc for 12 µs.
- Loop 100×, both directions. Direction 1 is:
  1. *Reference:* direct(B) → GND and R_L(B) → Vcc at the same time. About 6.6 mA flows into B's own port. U_ref = ADC(B), raw counts.
  2. *Pulse:* release R_L(B). Start an ADC conversion on A, wait 1 µs, drive R_L(A) → Vcc for 6 µs, release, then read U_pulse = ADC(A) at EOC.
  3. Discharge both direct pins → GND for 200 µs.
  4. Direction 2 is the same with A and B swapped.
- Raw values are 12-bit counts, not mV. Let S_ref = 1 + ΣU_ref and D = ΣU_pulse − S_ref (clamped at 0).
- Formulas (lit doubles at 0x08003598..0x080035BF):
  - `x = D − (0.7909·D − 708) = 0.2091·D + 708`
  - `E = x·3200 / (S_ref + x)` (3200 = port resistance 32.00 Ω in 0.01 Ω)
  - If E < 193: `ESR = 3.26·E − 360`. Otherwise `ESR = 0.4653·E + 128`. The two branches do not join at E = 193 (269 vs 218).
  - The double-to-uint conversion clamps negatives to 0 (assumed: standard `__aeabi_d2uiz`). If ESR ≥ 500 it is set to 0, which hides it.
- Display: `show_capacitance` shows `esr/100` Ω and only when it is non-zero, so the visible range is 0.01 to 4.99 Ω.
- **UNRESOLVED:** the exact sampling instant relative to the 6 µs pulse. It depends on the ADC clock and sample-time code 3 of this unknown MCU. Without it the integrated capacitor charge term cannot be reproduced exactly. The affine and piecewise constants are empirical fits.

**SPICE bench (.tran):** Model the DUT as C in series with ESR. Model the driving pin as 4.94 V behind 712 Ω switched on for 6 µs. The far side goes to 0 V through 32 Ω. Sample V(A) between t = 1 µs and t = 7 µs (the window is UNRESOLVED; report the whole waveform). The reference bias is `.op` of 4.94 V → 712 Ω → 32 Ω → 0 V, giving V(32 Ω) ≈ 0.21 V. Convert to counts with ×4096/4.94 and apply the formulas. Each sum has 200 contributions (100 per direction).

---

## 4. vloss

The firmware computes vloss in two ways. Both write the u8 at 0x20000019 (shown as `vloss/10` %). The second runs only if the first left 0.

1. **Large-C path** (`FUN_08002928`, see §2.2): `vloss = droop·1000/ΔU`, in 0.1 % units. The hold time after charging is about (pulses+1)×10 ms with A grounded and B hi-Z.
2. **`FUN_08004408`** (called at 0x08007BFC). This applies only for 50 ≤ C ≤ 5000 in 10 nF units (0.5 to 50 µF; the value is first rescaled to 10⁻⁸ F).
   - Drive: direct(B) → GND. R_L(A) starts low. U0 = ADC(A), raw counts.
   - R_L(A) → Vcc for `(C/2)·5 µs` (2.5 µs per 10 nF, about 0.35·R_L·C), then release all resistors. U_peak = ADC(A).
   - Wait `C·5 µs` (5 µs per 10 nF). U_late = ADC(A).
   - `vloss = 250·(ΔU_peak − ΔU_late)/ΔU_peak`, where ΔU = U − U0.
   - The factor is 250, not 1000, so the displayed "%" is 25 × the relative droop on this path. The result is stored with `strb`, so values above 255 wrap. I am reporting this as the code reads. Whether it is intended is **UNRESOLVED**.

**SPICE bench (.tran):** C ∥ R_leak (plus ESR), charged from 0 V by 4.94 V through 712 Ω for 2.5 µs per 10 nF. Then switch to hi-Z and measure V(A) right after release and again 5 µs per 10 nF later. For path 1, use the §2.2 pulse train and a hold of (n+1)×10 ms. Each ADC read takes ≥ 5 ms of extra hi-Z time per call, which matters for leaky parts.

---

## 5. Inductance (`FUN_08004A30`, called at 0x0800786E for a single low-range resistor)

**Preconditions:** exactly one resistor was found, with flag 0 and R ≤ 2100.0 Ω (lit 21000).

**Topology:**
- If R > 43.3 Ω: series sense = R_L(B) → GND, so R_s = 7120 (0.1 Ω).
- Otherwise: direct(B) → GND, so R_s = 320 (32.0 Ω).
- `R_tot = R + R_s + 320` (0.1 Ω).
- The current is started by driving direct(A) → Vcc at the same moment TIM3 starts. The comparator watches the direct pin of B, so it trips when I·R_s = 1235 mV.

**Measurement:**
- Discharge first, until ADC(A) and ADC(B) are both < 4 mV (≤ 20 tries).
- `ticks = latched_count − 58`.
- Reject if ticks < 142, if ticks > 6000 (with R_L) or > 9000 (direct), or if overflows > 9521.

**Formula** (doubles):
- `U_f = (int)(Vcc · R_s / R_tot)` in mV (final sense voltage)
- `t_ns = ticks·20.8333 − Tab(ticks)` (`FUN_08004d5c`: linear interpolation in RAM tables)
  - no R_L: x at 0x20000060, y at 0x200001C8, 45 points
  - with R_L: x at 0x20000330, y at 0x200004F0, 56 points
  - y is about 2.9 to 156 µs. The RL x-table is not monotonic, but the lookup is a binary search that assumes it is.
- `L = (t_ns/1000) · R_tot / (−ln(1 − 1235/U_f))`, in **0.1 µH**.
  - The natural log is `FUN_0800b560`. That it is ln is inferred from its libm-style domain check and the formula's form. **UNRESOLVED (low risk).**

**Display decision** (0x0800788E): the inductor screen is shown when:
- 301 ≤ L < 20000 and R < 25.0 Ω, or
- L ≥ 20000, or
- 0 < L < 301 and R < 5.0 Ω.

Otherwise the part is shown as a resistor. The inductor screen (`FUN_0800dbe4`) shows L/10 µH, or L/10000 mH when L > 10009, plus R.

**SPICE bench (.tran):** a 4.94 V step behind 32 Ω into A. The DUT is L in series with R_dut from A to B. B goes to 0 V through 712 Ω (R > 43.3 Ω) or 32 Ω. Use `.meas tran t_trip WHEN V(B)=1.235 RISE=1` and ticks = t_trip·48e6 + 58. Feed that through the formula. The table correction is empirical (it absorbs comparator and interrupt latency), so the raw SPICE t_trip should be compared with `ticks·20.833 ns` before the table is subtracted.

---

## 6. UNRESOLVED summary

1. MCU identity. It has an ADC at 0x40020800, MODER-style GPIO at 0x40010800/0x40010C00, and a comparator/analog block at 0x40002400. This identity is needed for the ADC sample window (ESR), the comparator reference and hysteresis (small C, L), and to confirm TIM3 = 48 MHz.
2. Actual resistor values on the PCB. The firmware only encodes effective values: 712.0 Ω, 470 kΩ, and a 32.0 Ω port resistance.
3. Whether the comparator's hardware threshold equals the 1235 mV the firmware assumes, and what the 0x20 value written to 0x40002440 selects.
4. The ADC reference. Vcc is 4940 mV from RW-init, and the self-referential update in `FUN_080041c4` only makes sense with a separate reference.
5. The calibration record contents (flash 0x0800FFD0 to 0x0800FFFF are not in the image). Only the C zero offsets (+6..+8), Vcc (+0x0C) and a flag (+0x0E) are used.
6. The ESR sampling instant within the 6 µs pulse.
7. Whether the ×250 vloss factor in `FUN_08004408` and the 8-bit wrap are intended.
