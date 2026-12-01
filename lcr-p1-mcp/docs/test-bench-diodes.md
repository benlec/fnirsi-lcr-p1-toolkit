# FNIRSI LCR-P1 v1.1.0: test bench for diodes and Zener diodes

Source: `APP_LCR-P1-EN_V1.1.0_260324.BIN`, image base 0x08001800, read-only Ghidra analysis plus Capstone disassembly of the same file.
Names are Ghidra's `FUN_xxxxxxxx` unless they were already named (`show_diode`, `show_zener`, `lcd_show_*`, `main`). Labels in *italics* are my descriptions, not symbols in the program.

"(lit)" marks a number read from a literal pool or code immediate. Everything else is derived and says so. Items the code cannot settle are tagged **UNRESOLVED**.

The shared hardware model (pin table, R_L = 712 Ω effective, R_H = 470 kΩ, direct-pin port resistance 32 Ω, Vcc = 4940 mV, ADC read `FUN_08006604`) is the one in `test-bench-passives.md` §0. It is reused here without change. Nothing found below contradicts it.

---

## 0. Result structures and call path

### 0.1 Diode result struct at 0x2000070C

Cleared by `FUN_08003760` for 6 entries. Written by the diode engine `FUN_08003818`.

| Offset | Type | Meaning |
|---|---|---|
| +0x00 | u8 | number of diode entries found over the 6 probe permutations |
| +0x02 + 2·i | u16 | probe index (0..2) of the **anode** of entry i |
| +0x0E + 2·i | u16 | probe index of the **cathode** of entry i |
| +0x1A + 2·i | u16 | Vf of entry i, in mV |

Ir and Cap are not stored in this struct. The display dispatcher measures them on the fly just before `show_diode` (see §2 and §3).

### 0.2 Zener result struct at 0x200006D8

| Offset | Type | Meaning |
|---|---|---|
| +0x00 bit 0 | flag | Zener mode on (boost enabled). Toggled by key code 0x2B in `main` (0x0800BA74 to 0x0800BABE). |
| +0x00 bit 1 | flag | 1 = normal insertion, 0 = "+/- Reverse Insertion !" |
| +0x02 | u16 | Vext in mV |

### 0.3 Call path

- Normal TEST: `main` runs the 6 permutations through `FUN_08003730(A,B,C)` (0x0800BC4C to 0x0800BC84). Each call runs `FUN_08004174` (pin map), `FUN_08002454` (pin scan), `FUN_08004e5c`, `FUN_08008534`, then **`FUN_08003818` (diode)**, then `FUN_08006e24` (resistor).
- `FUN_08003818` sets the state byte 0x20000030 to 3 and the component type byte 0x20000032 to at least 3 (diode) when it stores an entry. It is skipped when an earlier engine set state 5 or 6 (transistor/FET already found).
- Display dispatch (0x0800799A, type 3): count 1 gives the single-diode screen (`show_diode`, called at 0x080079E6). Count 2 or 3 gives the two-diode screen (`FUN_0800E398`, called at 0x08007A44). Any other count jumps to the "Unknown" screen at 0x08007D36.
- Zener: key 0x2B turns the boost on. TEST in Zener mode sets 0x2000003A bit 0 and the state machine calls **`FUN_08004790`** (0x0800BD04). That function sets type 0x0F, and the dispatcher's jump table sends type 0x0F to `show_zener` (0x08007D30).

Probe naming in this file follows `FUN_08004174(A,B,C)`. A = byte 0x2000003A+9, B = +8, C = +7. The pin array at 0x200007C0 is `[0]=R_L(C) [1]=R_L(B) [2]=R_L(A) [3]=R_H(C) [4]=R_H(B) [5]=R_H(A) [6]=D(C) [7]=D(B) [8]=D(A)`, where D is the direct pin, which is also the ADC input. The literal at 0x080041B8 is 0x2000003A, which confirms the mapping.

---

## 1. Diode forward voltage Vf

**Function:** `FUN_08003818` (0x08003818 to 0x08003A6E), one call per permutation (A,B,C).
**Display:** `show_diode` 0x0800D630 reads the u16 at 0x2000070C+0x1A. It shows `Vf` in mV if Vf ≤ 1000, otherwise `Vf/1000.0f` V through `lcd_show_float` (constant 1000.0f at 0x0800D7E0, lit).

### 1.1 Sequence (ADC reads are `FUN_08006604`, each takes a dummy conversion plus ≥ 5 ms settle plus 10 samples)

| Step | Drive | Read | Name |
|---|---|---|---|
| pre | (pin scan `FUN_08002454`) D(A) → Vcc, R_L(B) → GND | V(B) stored at 0x2000078C+4 | must be ≥ 455 mV (lit 0x1C7), else state 4 and exit |
| discharge | R_H(A) → GND, then repeat {D(A), D(B) → GND for 5 ms, release D(A), read V(A)} | V(A) | until V(A) < 18 mV, at most 200 times |
| L1 | R_H(A) → Vcc, D(B) → GND. R_L(C) → Vcc for 10 ms, then released | U_L1 = V(A) | low-current Vf, A side resistor |
| L2 | D(A) → Vcc, R_H(B) → GND. R_L(C) → GND for 10 ms, then released | U_L2 = Vcc − V(B) | low-current Vf, B side resistor |
| **H1** | **D(A) → Vcc, R_L(B) → GND** | **Vf1 = V(A) − V(B)** (V(B) read first, then V(A)) | high-current Vf |
| H1' | same drive, read again | Vf1' = V(A) − V(B) | settling check |
| R | D(A) → GND, R_L(B) → Vcc | U_R = V(B) | reverse block check, 10 ms settle |
| H2 | R_L(A) → Vcc, D(B) → GND. R_L(C) → Vcc for 10 ms, then released | Vf2 = V(A) − V(B) | high-current Vf, other resistor side |
| L3 | if Vf2 > Vf1: R_H(A) → Vcc, D(B) → GND; else D(A) → Vcc, R_H(B) → GND with R_L(C) pulsed low | U_L3 = V(A) − 50, or Vcc − V(B) | low-current Vf on the chosen side |

`FUN_0800EBB4(x,y)` is saturating `x − y` and `FUN_0800EBC4(x)` is `Vcc − x` (the literal at 0x0800EBD4 is 0x2000003A, and +2 is Vcc).

The R_L(C) pulses charge or discharge a possible MOSFET gate on the third probe. For a two-lead diode C is open, so the pulses do nothing and SPICE can leave C floating.

### 1.2 Value and acceptance

`Vf = max(Vf1, Vf2)` (Vf2 replaces Vf1 only if larger). Let `VL = U_L1` if Vf2 won, else `U_L2`, and `VL' = U_L3`. The entry is stored only if all of these hold:

1. Vf1' ≤ Vf1 + 20 mV. Otherwise state 6 (still charging, treated as not a diode).
2. Vf1' ≤ 4500 mV (lit 0x1194) and U_R ≥ 4800 mV (lit 0x12C0). U_R ≥ 4800 mV means the reverse current at about 4.8 V through 712 Ω is below about (4940 − 4800)/712 ≈ 0.2 mA.
3. 151 ≤ Vf ≤ 4639 mV.
4. Vf > VL'.
5. Vf > VL + k, where k = VL/8 (k − 200 if VL/8 > 200).
6. VL > Vf/100 if Vf < 1000, else VL > Vf/16.

Store: anode = A at +0x02, cathode = B at +0x0E, Vf at +0x1A, count++.

### 1.3 Topology, bias, formula

- Forward current at H1 (derived): Vcc → 32 Ω (D(A) port) → anode → DUT → cathode → 712 Ω (R_L(B)) → GND.
  `I_F = (Vcc − Vf)/(32 + 712) Ω`. This is 5.79 mA at Vf = 636 mV and 6.29 mA at Vf = 263 mV. If the 32 Ω port of D(A) is neglected, I_F = (Vcc − Vf)/712, which is 4 % higher.
- ADC: the direct pins of A and B (TP1 = ch1/PA1, TP2 = ch3/PA3, TP3 = ch6/PA6). The firmware reads mV = avg·Vcc/4096 with Vcc = 4940 mV. Both taps are on the probe nodes, so `Vf = V(anode) − V(cathode)` is the device voltage itself. Port drops affect only the current.
- H2 is the mirror (R_L on the anode side, direct pin on the cathode). It gives the same current within the port asymmetry. The larger of the two readings wins.
- Low-current reads L1/L2 are at `I ≈ (Vcc − V)/470 kΩ ≈ 9 to 10 µA`. They are only used for the acceptance tests, never displayed.

### 1.4 SPICE bench

```
* Diode Vf, step H1 of FUN_08003818
VCC  vcc 0   4.94
RPA  vcc a   32          ; D(A) push-pull high, port resistance
D1   a   k   DUT         ; anode a, cathode k
RLB  k   0   712         ; R_L(B) to GND (680 R + its port)
.op
.meas op VF  param='V(a)-V(k)'
.meas op IF  param='I(RLB)'
* acceptance helpers (optional): repeat with RPA->470k (L1/L2 bias, ~9.5 uA)
* and with the diode reversed, R_L 712 R to 4.94 V (step R, need V >= 4.80 V)
```

Use `.op`. The firmware waits ≥ 5 ms before sampling, which is far longer than any diode time constant at these currents. Compare `VF` (in mV, truncated to integer) with the screen value.

### 1.5 Anchor check

| Part | Screen Vf | Implied I_F | Datasheet / typical at that current | Consistent? |
|---|---|---|---|---|
| 1N4007 | 636 mV | 5.79 mA | Silicon PN rectifier, typically about 0.62 to 0.67 V at 5 to 10 mA at 25 °C | yes |
| 1N5817 | 262 to 265 mV | 6.29 mA | Schottky, typically about 0.24 to 0.29 V at 5 to 10 mA at 25 °C | yes |

Both readings fit a forward bias of about 6 mA. The 3 mV spread on the 1N5817 is 2 to 3 ADC LSB (1.206 mV per LSB), within what temperature drift and averaging allow. No simulator was run. The "typical" ranges come from the usual datasheet curves, not from a simulation.

### 1.6 Germanium diodes: spotting fakes (domain: guitar amps / pedals)

Germanium diodes (1N34A, 1N60, OA-series, D9x) are prized in guitar amps and pedals (clipping,
"germanium sound") and are hard to source, so they are **often faked** — typically a silicon or
Schottky diode relabelled as germanium. The LCR-P1 catches the common fake well, because germanium
has a distinct signature across the three diode readings (Vf §1, Ir §2, "Cap" §3).

User-captured field rule (verbatim, validated on the LCR-P1), typically for 1N60 / 1N34A but
expected to hold for other germanium diodes:

> - **Real germanium diode** shows Vf in the 200's mV and **µA (microamps) of leakage**.
>   You want to see something below 300 mV of Vf, **no capacitance**, and **around 1 µA of leakage**.
> - **Fake germanium diode** shows Vf in the 300's mV, shows **capacitance** (on many testers), and
>   only **nA (nanoamps) of leakage** (like 46 nA).
> - Basically, **no leakage is clearly a "no germanium".**

How this maps to the LCR-P1's readings and the benches above:

- **Vf (§1):** real Ge sits in the 200's mV (want < 300 mV); a silicon fake lands ~600–700 mV, a
  Schottky fake ~250–350 mV. Vf alone separates a silicon fake cleanly but can overlap a Schottky.
- **Leakage (§2) is the decisive tell, and remember the ÷10 display (§2.2):** the screen shows
  `Ir_shown = physical / 10`. "Around 1 µA of leakage" on a real Ge means the **physical** current is
  ~1 µA, i.e. the screen shows roughly **~100 nA**. A fake reading "like 46 nA" on screen is ~460 nA
  physical — still far below a real Ge. The point stands regardless of the factor: **real Ge leaks
  much more than silicon/Schottky; near-zero leakage means not germanium.**
- **"Cap" (§3) does NOT discriminate reliably — Vf and Ir do.** The field rule says one *sometimes*
  observes more "Cap" on a fake and little/none on a real germanium, but hardware says otherwise: a
  known-good 1N34A read 5 pF while two confirmed fakes read 8 pF (ids 26 vs 24/25) — a 3 pF spread,
  i.e. noise. The "Cap" figure is an artefact (§3.2), not junction C. Use it at most as a faint hint
  that corroborates a verdict already reached on Vf and leakage; never let it move a verdict.

Screening verdict logic (for a future `check-diode-consistency` skill): declared germanium is
**consistent** when Vf < ~300 mV AND leakage is clearly present (µA-level physical, i.e. not
near-zero on screen). It is **inconsistent / likely fake** when Vf is in the 600's (silicon) or when
leakage is near-zero (nA-level with the ÷10 already accounted for). A Schottky relabelled as Ge is
the one case the tester may not resolve on Vf alone — lean on the leakage and note the limitation.
As always this flags a gross mismatch at the tester's single bias; it is not proof of authenticity.

---

## 2. Diode reverse current Ir

**Function:** `FUN_08003A8C(cathode, anode)` (0x08003A8C to 0x08003AEC). It is called by the dispatcher at 0x080079B6 with the stored cathode (+0x0E) and anode (+0x02). The call repeats until the result is non-zero, at most 20 tries (counter r6 at 0x080079AE; its starting value was not traced).
**Display:** `show_diode` param_1. It shows `Ir/10.0f` with one decimal through `lcd_show_float_b`, unit "nA" (strings 0x0800D7EC "Ir:", 0x0800D7F4 "nA", constant 10.0f at 0x0800D7F0, lit).

### 2.1 Sequence

1. D(cathode) → Vcc (table 0x0800EE34, lit at 0x08003AF0).
2. R_L(anode) → GND (table 0x0800EE1C, lit at 0x08003AF4). This briefly holds the anode near 0 V through 712 Ω and charges the junction capacitance quickly.
3. prev = Vcc. Loop:
   - U = ADC(D(anode)), with a dummy conversion, 5 ms, and 10 samples.
   - Release R_L(anode). Drive R_H(anode) → GND (table 0x0800EE28, lit at 0x08003AFC).
   - Repeat while U < prev, with prev = U.
   In practice the first read (via 712 Ω) is about 0 mV and the second (via 470 kΩ) is the leakage voltage, so the loop exits on the second pass.
4. If U = 0, return 0 (pins left driven, and the caller retries).
5. `Ir_raw = U_mV · 100000 / 47000` (lit 0x186A0 and 0xB798 at 0x08003B00/0x08003B04, integer division). Release all pins.

### 2.2 Topology, bias, formula

- Vcc → 32 Ω → cathode, DUT reversed, anode → 470 kΩ (R_H(anode)) → GND. The ADC taps the anode node.
- Reverse voltage: `V_R = Vcc − 32·I − U ≈ 4.94 V − U`. This is about 4.65 to 4.93 V for the readings seen.
- Physical current: `I_R = U/470 kΩ`, which is `2.128·U_mV` nA. That equals `Ir_raw` in nA.
- Displayed: `Ir_shown [nA] = Ir_raw/10 = U_mV/4.7`. **The screen shows one tenth of U/470 kΩ.** Either the firmware's "nA" is really units of 10 nA, or the resistor that is switched in is 4.7 MΩ and not 470 kΩ. The resistor routine and the small-capacitance timing both use 470 kΩ (see the passives document), so 470 kΩ is the better-supported value. **UNRESOLVED:** whether the ×0.1 is intended. Settle it on the bench with a known resistor of about 47 MΩ in the diode position.
- Resolution: 1 mV in U gives Ir_raw = 2, shown as 0.2 nA. Below about 1 mV (≈ 2 nA physical), the function returns 0.
- MCU pin leakage on the 470 kΩ node (typically ±1 µA max, nA typical) adds directly to U. **UNRESOLVED:** the real value for this MCU.

### 2.3 SPICE bench

```
* Diode Ir, FUN_08003A8C
VCC  vcc 0   4.94
RPK  vcc k   32          ; D(cathode) high
D1   a   k   DUT         ; reverse biased
RHA  a   0   470k        ; R_H(anode) to GND, ADC on node a
.op                      ; or .tran 20m to include the 712R pre-charge then 5 ms settle
.meas op U   param='V(a)*1000'               ; mV
.meas op IRP param='V(a)/470k'               ; physical reverse current
.meas op IRS param='floor(floor(U)*100000/47000)/10'   ; value the screen shows, "nA"
```

The model's IS, N and especially the reverse-leakage parameters (ISR, NR, or a parallel R) set this result. Most vendor SPICE diode models do not fit reverse leakage, so expect large errors unless you fit them.

### 2.4 Anchor check

| Part | Screen Ir | U implied | Physical I_R at about 4.7 V | Comment |
|---|---|---|---|---|
| 1N5817 | 51.7 to 62.5 nA | 243 to 294 mV | 0.52 to 0.63 µA | A plausible room-temperature leakage for a 1 A Schottky at 4.7 V. 52 to 62 nA "physical" would be very low for this part. This favours the reading that the screen is 10× low. |
| 1N4007 | "nA" range (exact value not given) | a few mV | 10× the shown value | Within typical PN leakage (nA to tens of nA at 5 V). |

Use the physical value for SPICE and multiply by 0.1 to compare with the screen.

---

## 3. Diode "Cap" (not junction capacitance)

**Function:** `FUN_08007230(cathode, anode)` (0x08007230 to about 0x08007810). It is called at 0x080079CE. The result is a u16 (`uxth`), shown by `show_diode` as `Cap/100` integer pF (`FUN_080018F4` is unsigned divide).

### 3.1 What it does

This is the ESR routine of `test-bench-passives.md` §3 (`FUN_08002F5C`), copied with the probe roles fixed to cathode/anode and with **−500** added at the end. Register-level code (GPIOA/GPIOB MODER and ODR, ADC 0x40020800, SMPR code 3, CR2 |= 0x500000 = start conversion) matches.

- Pin mapping (from the code): probe 0 → direct PA1 / R_L PA4, probe 1 → PA3 / PA7, probe 2 → PA6 / PB2. The ADC channels come from table 0x0800EE40 (1, 3, 6).
- Pre: `FUN_08002D4C` discharge. Then D(cathode) and D(anode) → GND for 10 ms. Then R_L(anode) → Vcc for 12 µs, released.
- Loop 100×:
  1. *Discarded half:* reference with R_L(anode) → Vcc into D(anode) → GND. Then a 6 µs R_L(cathode) → Vcc pulse with D(anode) → GND, which **reverse-biases the diode** and charges the junction. The ADC conversion is started 1 µs before the pulse and its result is **not read**. Then both direct pins → GND for 200 µs.
  2. *Kept half:* reference: D(cathode) → GND, R_L(cathode) → Vcc. The second of two conversions on the cathode channel gives `U_ref` (12-bit counts). Then R_L(cathode) is released, the ADC is started on the anode channel, and after 1 µs **R_L(anode) → Vcc for 6 µs with D(cathode) → GND, a forward pulse** of about 5.8 mA. `U_pulse` = that conversion's result (counts). Then both direct pins → GND for 200 µs.
- `S = 1 + ΣU_ref`, `D = max(0, (1 + ΣU_pulse) − S)`.
- `x = D − (0.79089·D − 708)` = `0.20911·D + 708`. The doubles 0x3FE94F0D844D013B and 708.0 are at 0x08007818/0x08007820 (lit), the same constants as the ESR fit.
- `E = x·3200/(S + x)` (integer), `Cap_raw = E − 500`, `Cap_shown = Cap_raw/100` pF. If E < 500, the u16 wraps and the screen would show about 650 pF.
- If state byte 0x20000032 = 9, return 0.

### 3.2 Meaning

The stored sample is the **anode voltage during the first microseconds of a forward current step** into the diode, compared with the voltage of the cathode pin's own 712 Ω/32 Ω reference divider. The quantity depends on forward voltage, forward recovery and the ADC's sample window. Junction capacitance enters only weakly, through the discarded reverse pulse that sets the starting charge. The "pF" figure is an empirical fit, not C_j. This explains why a 1N5817 (C_j about 110 pF at 4 V) reads 5 pF, as already noted in the steering file.

### 3.3 Back-calculation from the anchors (derived, assumes U_ref = 4.94·32/744 V → 176 counts, so S ≈ 17 601)

| Screen | E range | Mean U_pulse | Mean V(anode) during sample |
|---|---|---|---|
| 5 pF (1N5817) | 1000 to 1099 | 525 to 583 counts | 0.63 to 0.70 V |
| 11 pF (1N4007) | 1600 to 1699 | 984 to 1096 counts | 1.19 to 1.32 V |

Steady state at 5.8 to 6.3 mA would give V(anode) = Vf + 32 Ω·I_F ≈ 0.45 V (1N5817) and 0.82 V (1N4007). The samples are 0.2 to 0.5 V higher, which fits a forward-recovery overshoot (large for the PIN-structure 1N4007, small for a Schottky) plus ADC sample-and-hold effects. The ordering is right, but the numbers do not close without the sample instant. **UNRESOLVED:** the ADC sample window relative to the 6 µs pulse (MCU, ADC clock and SMPR code 3 unknown), and the true reference counts.

### 3.4 SPICE bench

```
* Diode "Cap" (FUN_08007230), one kept half-cycle; repeat 100x if desired
VCC   vcc 0 4.94
* forward pulse into anode through R_L(anode), starting 1 us after ADC start (t=0)
VP    pa  0 PULSE(0 4.94 1u 10n 10n 6u 1)
RLA   pa  a 712
D1    a   k DUT              ; use a model with TT / forward-recovery if you care
RPK   k   0 32               ; D(cathode) held low
* reference divider (separate .op): 4.94 V -> 712 R -> node r -> 32 R -> 0
.tran 1n 10u UIC             ; diode starts after the reverse pre-pulse:
.ic V(a)=0 V(k)=0            ; (or simulate the preceding 6 us reverse pulse + 200 us short)
* sample V(a) over 0..7 us; window UNRESOLVED. Convert to counts: V*4096/4.94
* then S, D, x, E, Cap as in 3.1 (sums over 100 identical cycles = 100x one cycle)
```

To reproduce the preceding conditioning, add the discarded half before t = 0: 6 µs at 4.94 V through 712 Ω into k with a held at 0 V through 32 Ω, then 200 µs with both nodes at 0 V through 32 Ω.

---

## 4. Two-diode

**Functions:** same engine `FUN_08003818`, which stores one entry per accepting permutation. Display `FUN_0800E398` ("Two diode" 0x0800E564, "Vf1:" 0x0800E578, "Vf2:" 0x0800E580, "mV" 0x0800E574, V if > 1000 with 1000.0f at 0x0800E558). Pin graphic `FUN_0800A37C`.

- Count 2 (for example a dual common-anode or common-cathode diode, or an anti-parallel pair): both entries are shown as Vf1, Vf2. Each is measured exactly as in §1, between its own two probes, with the third probe floating except for the 10 ms R_L(C) pulses.
- Count 3 (two diodes in series sharing the middle probe, which also yields the outer-to-outer series path): the dispatcher (0x080079F2 to 0x08007A14) finds the entry with the largest Vf and zeroes its anode, cathode and Vf. That entry is the series path. The display then skips zero entries.
- No Ir and no Cap are measured for two-diode parts.
- The accepted Vf of the series pair (Vf_a + Vf_b at about 6 mA) is not displayed. It still has to pass the 151 to 4639 mV and settling checks, otherwise count stays 2.

**SPICE bench:** §1.4 for each diode separately. For a series pair, also run §1.4 across the outer pins to check that its Vf is the largest, so that it is the one dropped. For anti-parallel pairs note that step R (reverse block, need V ≥ 4.80 V through 712 Ω) fails because the other diode conducts. **UNRESOLVED:** whether anti-parallel pairs are therefore reported at all; the code says they would be rejected by check 2 in §1.2. That is derived and was not tested on hardware.

---

## 5. Zener / Voltage Regulator Diode (Vext)

**Functions:**
- Boost control in `main`, key 0x2B handler, 0x0800BA74 to 0x0800BABE.
- Measurement `FUN_08004790` (0x08004790 to 0x080047E6), called at 0x0800BD04 when TEST is pressed in Zener mode.
- ADC helper `FUN_080022D0(ch, smp, n)` (0x080022D0), channel setup `FUN_0800222C`.
- Display `show_zener` 0x08007E80 ("Voltage Regulator" 0x08007F70, "Diode" 0x08007F84, "Vext:" 0x08007F8C, "V" 0x08007F98, 1000.0f at 0x08007F94).
- Busy screen `FUN_0800C1D8(0,4)`: "Voltage Regulation / Diode / Test In Process".

### 5.1 Boost control

GPIO helpers: `FUN_080040FA(port, mask)` = `str mask,[port,#0x18]` (BSRR, set high). `FUN_080040F6(port, mask)` = `str mask,[port,#0x28]` (BRR, set low). `FUN_080040E8` reads IDR (+0x10). Ports are 0x40010800 + 0x400·n, so 0x40011C00 is port F.

- Zener key 0x2B while off: **PF6 → high** (`FUN_080040FA(0x40011C00, 0x40)`). Then 0x200006EC = 1, 0x200006D8 bit 0 = 1, and EXTI IMR (0x40010400) bit 11 is cleared.
- Zener key 0x2B while on, and also at power-off (key 0x25, 0x0800B9FE): **PF6 → low**, bit 0 cleared. EXTI IMR bits 1 and 11 are restored if 0x20000802 bit 2 is set.
- The boost therefore runs continuously for the whole time Zener mode is on. The measurement happens later, when TEST is pressed. No settling delay is coded before the read, but seconds of user time have normally passed.
- **Boost enable = PF6, active high** (derived from the set/clear pairing and the power-off path). **UNRESOLVED:** the boost circuit (switch, inductor, feedback). PF6 is a plain GPIO level, not PWM or a timer, so the boost has its own controller or regulates by itself.

### 5.2 Measurement

```
U2  = FUN_080022D0(2, 12, N)      ; ADC channel 2 = PA2, sample-time code 12, N = byte 0x20000040 (10)
      = ((Σ/N · Vcc) & 0x0FFFFFFF) >> 12      [mV, Vcc = u16 at 0x2000003C]
Vext = 10 · U2                    ; mV, stored at 0x200006D8+2
type (0x20000032) = 0x0F; bit1 = 1
if 101 ≤ Vext ≤ 999         -> bit1 = 0 (reverse insertion)       ; lit 0x65, 0x383
elif Vext > 33000 or < 101  -> type = 0 (no component)            ; lit 0x80E8
delay 2000 ms
```

- **Divider ratio: exactly 10:1 in firmware** (`sVar5 * 10`, no calibration term). The ADC full scale is Vcc = 4.94 V, so the hardware limit is 49.4 V. The firmware accepts 1.00 to 33.00 V.
- An empty socket reads > 33.00 V (or < 0.101 V) and is reported as no component. This implies the **open-circuit boost voltage exceeds 33 V** (derived from the design intent, not measured).
- Display: `lcd_show_float(Vext/1000.0f)` shows two decimals, truncated. The resolution is 10 × 1.206 mV = 12 mV per ADC LSB.
- **UNRESOLVED:** the divider resistor values, hence the divider's own load current and its tolerance. The ratio may be nominal (for example 90 k/10 k or 100 k/11 k), and the firmware applies no calibration to it.

### 5.3 Test current (the bias that matters)

The firmware never measures or sets the Zener current. It reads one voltage at node K. The current is fixed by hardware, as `I_Z = (V_boost,loaded − Vz)/R_series` minus the divider current Vz/(R_top + R_bot).
**UNRESOLVED:** V_boost under load, R_series (or a current-limiting stage), and therefore I_Z. These cannot be found in the code.

Bounds that the code and the anchors do give:
- V_boost,open > 33 V (open socket must read > 33.00 V).
- V_boost under load ≥ 24.3 V at the current of a 24 V Zener (the 24.26 V anchor).
- If the boost were a stiff 33 to 36 V source, I_Z for a 5 V Zener would be about 9 to 10× that for a 24 V Zener with the same R_series. The two anchors were therefore taken at very different points on their knees.

How to resolve on the bench (no firmware help possible): put a 1 kΩ resistor in series with the Zener in the socket and read the voltage across it with a DMM, or measure the open-circuit socket voltage (high-impedance DMM) and the short-circuit current (µA/mA meter across K-A). Then `R_series ≈ V_open/I_short` for a resistive limiter.

### 5.4 SPICE bench

```
* Zener Vext (FUN_08004790), DC
.param VBOOST=35 RS=10k RB=10k          ; VBOOST > 33 V; RS and RB UNRESOLVED
VB   vb  0  {VBOOST}
RSER vb  k  {RS}                        ; boost output impedance / current limiter
DZ   a   k  DZENER                      ; Zener cathode on K, anode on A
VA   a   0  0                           ; socket A = ground return (UNRESOLVED: may be via a sense R)
RTOP k   t  {9*RB}                      ; 10:1 divider to ADC ch2 (PA2)
RBOT t   0  {RB}
.op
.meas op U2   param='V(t)*1000'
.meas op VEXT param='10*floor(U2)/1000'       ; volts, as stored; screen truncates to 0.01 V
.meas op IZ   param='-I(VA)'                   ; Zener test current
.step param RS list 1k 3.3k 10k 33k 100k       ; sweep until IZ matches the bench measurement
* reverse insertion: flip DZ (anode on K). V(k) = Vf(forward) ~ 0.7 V -> Vext in 0.101..0.999 V
```

Use `.op`. The read happens seconds after the boost starts. Add the boost's output ripple as a `SIN` source only if you have measured it.

### 5.5 Anchor check

- 1N4733A: Vext 5.24 V means U2 = 524 mV. The datasheet gives 5.1 V ±5 % (4.85 to 5.36 V) at I_ZT = 49 mA, Z_ZT ≈ 7 Ω. The reading is inside the tolerance band, so it is **consistent**, but it cannot be used to back out I_Z. At the low currents a boost stage is likely to supply (mA range), a 5.1 V Zener usually sits *below* its I_ZT value because of its soft knee. 5.24 V therefore points to a part on the high side of tolerance, a divider gain error of a few percent (no calibration exists), or a Vcc that differs from 4.94 V. These cannot be separated without bench data.
- 24 V Zener reading 24.26 V: U2 = 2426 mV, well inside the 33 V window. It is consistent with a 24 V ±5 % part and shows the loaded boost reaches at least 24.3 V.

---

## 6. Reverse-insertion detection

**Function:** `FUN_08004790`, bit 1 of 0x200006D8. **Display:** `show_zener` tests `(flag << 30) >= 0` (bit 1 clear) and adds "+/- Reverse" (0x08007F9C) and "Insertion !" (0x08007FA8) below the Vext value.

- Rule: `101 mV ≤ Vext ≤ 999 mV` gives reverse insertion. Vext is still shown, and it is then the Zener's forward voltage at the boost current.
- Physics: with the Zener reversed (anode on K), the boost forward-biases it and node K sits at Vf ≈ 0.6 to 0.9 V, which falls in the window.
- Edge cases (derived): a Zener or regulator below 1.00 V is reported as reversed. A forward drop below 0.101 V (or a short) is "no component". A Zener above 33.00 V, or an open socket, is "no component".
- There is no separate polarity sense or second ADC channel. The verdict is purely this voltage window.

**SPICE bench:** §5.4 with DZ flipped. Check `0.101 ≤ VEXT ≤ 0.999`. The forward current is the same unknown I_Z as in §5.3.

---

## 7. Bias summary for simulation

| Screen value | Bias the DUT sees | Source |
|---|---|---|
| Vf (diode, each Vf of two-diode) | forward, Vcc 4.94 V → 32 Ω → DUT → 712 Ω → 0; I_F ≈ (4.94 − Vf)/744 Ω ≈ 5.8 to 6.3 mA | `FUN_08003818` step H1/H2 |
| Ir | reverse, 4.94 V → 32 Ω → DUT → 470 kΩ → 0; V_R ≈ 4.94 V − U; shown = U_mV/4.7 "nA" (= 0.1 × U/470 kΩ) | `FUN_08003A8C` |
| Cap | not C_j: 6 µs forward step of about 5.8 mA via 712 Ω, sampled by the ADC around 1 to 7 µs, fitted by the ESR formula − 500 | `FUN_08007230` |
| Vext | Zener reverse at hardware-set I_Z from a > 33 V boost (PF6), read via 10:1 divider on ADC ch2 | `FUN_08004790` |
| Reverse insertion | same circuit, DUT forward, 0.101 ≤ Vext ≤ 0.999 V | `FUN_08004790` |

## 8. Notes and discrepancies

- **Diode pin order on screen and serial.** `FUN_0800A22C` (called from `show_diode`) draws the symbol with the bar and the triangle tip on the left (triangle vertices x+11, x+17, x+17). It prints the **cathode** probe number (+0x0E, red box) on the left first and the anode (+0x02, blue box 0x04DB) on the right second. The serial reader therefore receives `cathode anode`. Confirmed on hardware with a diode of known orientation (cathode in hole 1 gives serial `1 3`, flipped gives `3 1`); steering `fnirsi-lcr-p1-mcp-reader.md` records it. (This file does not change the reader.)
- Battery and Vcc channels, seen in passing: ADC ch8 → battery = 2·U8 + 200 mV (`main` 0x0800B958). ADC ch0 → Vcc = 2·U0 (`FUN_080041C4`). Neither affects these benches except through Vcc.

## 9. UNRESOLVED summary

1. **Zener test current I_Z**: boost loaded voltage, series limiter and output impedance. Not in firmware. Must be measured (§5.3).
2. **Zener divider resistor values** and tolerance. The firmware ratio is exactly 10 with no calibration, so the real ratio sets the gain error.
3. Boost circuit details behind PF6 (open-circuit voltage only bounded as > 33 V).
4. Ir ×0.1 factor: the screen value is U/4.7 MΩ while the resistor is 470 kΩ elsewhere in the firmware. Intended or not is unknown. MCU pin leakage on that node is also unknown.
5. Diode "Cap": the ADC sample instant within the 6 µs forward pulse (MCU, ADC clock, SMPR code 3), so the formula cannot be closed numerically.
6. Whether anti-parallel diode pairs can ever pass the reverse-block check (derived: no).
7. Starting value of the 20-try Ir retry counter.
8. Inherited from the passives document: MCU identity, actual PCB resistor values, the ADC reference (Vcc = 4.94 V assumed).
