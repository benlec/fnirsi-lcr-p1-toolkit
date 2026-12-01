# FNIRSI LCR-P1: field-effect transistor and thyristor test bench

Source: `APP_LCR-P1-EN_V1.1.0_260324.BIN` (sha256 `5ccce71c…85a5`), image base 0x08001800, analysed read-only in Ghidra (plus Capstone for code Ghidra has not made into functions).
This file reuses the infrastructure in `test-bench-bjt.md` §1 (drive table, ADC helper, `Vcc_mV` = 4940 mV, 712 Ω / 470 kΩ) and `test-bench-passives.md` §2 (capacitance). Nothing here contradicted those files.

Nothing in this file has been checked on hardware. No MOSFET, JFET, IGBT, SCR or TRIAC has been measured with the patched firmware yet.

## 0. Common facts

### 0.1 Probe naming (same as the BJT document)

`FUN_08004174(p1,p2,p3)` maps three probes to the names below. The drive table `s[]` is at 0x200007C0, and the measurement scratch array `m[]` is at 0x2000078C.

| Name | 680 Ω (712 eff) | 470 kΩ | direct GPIO = ADC input |
|---|---|---|---|
| **A** (`cfg+7`) | `s[0]` | `s[3]` | `s[6]` |
| **P** (`cfg+8`) | `s[1]` | `s[4]` | `s[7]` |
| **Q** (`cfg+9`) | `s[2]` | `s[5]` | `s[8]` |

A is always the control electrode (gate). The direct pins are PA1, PA3 and PA6 (bit masks 0x02/0x08/0x40), on ADC channels 1/3/6 (table at 0x0800EE40). In this document, "via 680" means through the 712 Ω effective resistor and "direct" means the GPIO itself.

### 0.2 Which engine runs: pin-scan state (`FUN_08002454`)

For each probe permutation, the pin scan measures `V(P)` with Q direct-high and P via 680 to GND:

- `m0`: A via 680 high.
- `m2`: A floating, after a 1 ms pulse on line 0x200.
- `m8`: A via 680 low.

It also takes the reverse orientation (`m3`, `m4`, `m5`). Then:
- If |gate high − gate low| < 288 mV in both orientations, state 3 (two-terminal part: diode or resistor).
- Else, if `m0 < 116` or `m2 ≥ 2·m0 + 20` or `m2 < 216`, state **2**. Normally-off devices go here: enhancement MOSFET, IGBT, SCR, TRIAC (and BJTs).
- Otherwise state **1**. This is a normally-on channel that conducts more than 216 mV/712 Ω ≈ 0.3 mA with the gate floating: JFET or depletion MOSFET.

State 2 runs `FUN_08008534` and state 1 runs `FUN_08004e5c`. Both write a type byte at 0x20000032 and a flags halfword at 0x20000034.

Lines 0x200 and 0x800 are not in the probe table. `FUN_08002d4c` drives 0x800 low and releases 0x200/0x800 once all probes read below 4 mV, so they look like discharge/clamp lines. **UNRESOLVED:** their hardware. The pin scan relies on the 0x200 pulse to discharge a MOSFET gate before measuring `m2`.

### 0.3 Result types, flags and screens

Result dispatcher at 0x08007824. It reads the type byte and the flags, then a Keil `switch8` at 0x08007844 picks the screen by type:

| Type | Flags | Meaning | Screen (function) | Result struct |
|---|---|---|---|---|
| 5 | 0xA2 | N-channel enhancement MOSFET | "Tube(N-E-MOS)" `FUN_0800D804(0)` | 0x20000754 |
| 5 | 0x92 | P-channel enhancement MOSFET | "Tube(P-E-MOS)" `FUN_0800D804(1)` | 0x20000770 |
| 5 | 0x24 | N "IGBT" (enhancement, V_DS > 250 mV when on) | "Tube-N-(IGBT)" `FUN_0800BEF0(Cg,0)` | 0x20000754 |
| 5 | 0x14 | P "IGBT" | "Tube-P-(IGBT)" `FUN_0800BEF0(Cg,1)` | 0x20000770 |
| 5 | 0x68 | N-JFET | "Tube(N-jEFT)" `FUN_0800C634` | 0x20000754 |
| 5 | 0x58 | P-JFET | "Tube(P-JEFT)" `FUN_0800CB48` | 0x20000770 |
| 5 | 0x62 | N depletion MOSFET (insulated gate, normally on) | **same N-JFET screen** | 0x20000754 |
| 5 | 0x52 | P depletion MOSFET | **same P-JFET screen** | 0x20000770 |
| 6 | 0x0D | SCR | "Thyristor(one way)" `FUN_0800D3B4` | 0x20000754 |
| 7 | 0x0D | TRIAC | "Thyristor(bothway)" `FUN_0800D308` | 0x20000754 |

How the dispatcher tests the flag bits (0x08007AA6 to 0x08007B9C):
- bit 3 or bit 6 set → JFET screen. Bit 5 selects N, bit 4 selects P.
- bit 1 + bit 7 set → E-MOS screen.
- bit 2 set → IGBT screen.

Before the E-MOS and IGBT screens, the dispatcher runs the discharge routine `FUN_08002D4C` and then the capacitance meter `FUN_08002D24(G, S, 0)` to get Cg.

There is no depletion-MOSFET screen. A depletion MOSFET is shown as a JFET, and its "Idss" field then contains Rds (§5.6).

### 0.4 Result struct fields used here (u32 slots; display reads them as u16)

| Offset | E-MOS / IGBT | JFET / depletion | SCR / TRIAC |
|---|---|---|---|
| +0x04 | Rds, 0.1 Ω units (E-MOS only) | Idss µA (JFET) or Rds 0.1 Ω (depletion) | **Uf** = V_GK mV (displayed) |
| +0x08 | – | Id at self-bias, µA | – |
| +0x0C | – | V_GS(off) magnitude, mV | – |
| +0x14 | **Vt**, mV | Vg at self-bias, mV | V_AK(on), mV (not displayed) |
| +0x18 / +0x19 / +0x1A | G / D / S | G / (Q) / (P) | G / A / K |
| +0x1B | counter | – | counter |

Values that come from outside the struct:
- **Cg** is read from the capacitance struct, u32 at 0x20000028 (0x20000018 + 0x10), masked to 16 bits.
- **Uf** on the MOS and IGBT screens is read from the diode list, u16 at 0x20000726 (0x2000070C + 0x1A = diode[0].Vf).

---

## 1. MOSFET threshold Vt

### 1.1 Firmware
- `FUN_08008534`. N-channel: the acceptance/Rds block is at 0x08008CEA–0x08008D26 and the Vt loop at 0x08008D28–0x08008E46. P-channel: acceptance/Rds at 0x080087D6–0x08008810, Vt loop at 0x08008812–0x080088DA.
- Helpers:
  - `FUN_0800222C(ADC, ch, rank 1, smp 3)` selects the gate's ADC channel.
  - `FUN_08006C64(pin, lvl, 10)` drives a pin for 10 ms, then releases it.
- Literals: GPIOA base 0x40010800, with IDR read at +0x10; ADC 0x40020800; data register at +0x50.

### 1.2 Topology and sequence (N-channel; D = Q, S = P, G = A)
1. Release every pin. Switch the **drain's direct pin (Q) to digital input** by clearing its 2 MODER bits (masks 0xC / 0xC0 / 0x3000 for PA1/PA3/PA6, via the GPIOA MODER pointer at 0x200006C8).
2. Drain Q **via 680 Ω to Vcc**. Source P **direct to GND**.
3. Repeat 11 times:
   - Gate A **via 680 Ω to GND for 10 ms** (discharge), then release it.
   - Gate A **via 470 kΩ to Vcc**. The gate now charges slowly.
   - Busy-wait **while IDR(Q) = 1**. There is no timeout.
   - As soon as the drain reads logic 0, release the 470 kΩ. The gate floats and holds its charge.
   - Run one ADC conversion of the gate pin (no dummy conversion, no settle delay).
4. Discard the first sample and average the other 10 (the sum starts at 1, which adds +0.1 LSB):
   `Vt[mV] = ((1 + Σraw₂..₁₁)/10) · Vcc_mV >> 12`. The result is stored at 0x20000754+0x14.

P-channel is the mirror image (S = Q, D = P):
- Source Q direct to Vcc. Drain P via 680 Ω to GND; P's direct pin is the digital input.
- Each cycle: gate via 680 Ω **high** for 10 ms, then gate via 470 kΩ **to GND**. Wait **while IDR(P) = 0**.
- Each sample is `4096 − raw`. The compiler forms 4096 as `(0x40020840 >> 18)`. So:
  `Vt[mV] = Vcc − V(G)`, i.e. |V_GS| referenced to the rail, stored at 0x20000770+0x14.

### 1.3 Operating point at which Vt is declared
- The trip happens when the drain node crosses the GPIO input threshold.
  - N-channel: falling edge, V_IL.
  - P-channel: rising edge, V_IH.
- Drain current at the trip:
  - N: `I_D = (Vcc − V_IL)/712 Ω`.
  - P: `I_D = V_IH/712 Ω`.
- V_DS at the trip ≈ V_IL (N) or Vcc − V_IH (P), minus the source-pin drop.
- **UNRESOLVED:** the MCU's input thresholds; the MCU itself is unidentified. For a Schmitt input at VDD ≈ 4.94 V:

  | Assumed threshold | I_D (N-channel) |
  |---|---|
  | V_IL = 0.3·VDD = 1.48 V | 4.86 mA |
  | V_IL = 0.5·VDD = 2.47 V | 3.47 mA |

  **Working value: I_D ≈ 4 mA ± 0.7 mA at V_DS ≈ 2 V.** The resulting error on Vt is roughly 10–30 mV for a 2N7000-class part (Vgs changes about 50–100 mV per decade of Id near threshold).
- The ADC reads the gate pin against GND, not against the source. The source pin carries I_D through the GPIO low-side resistance R_pin. So **displayed Vt = V_GS + I_D·R_pin**.
  - The firmware uses R_pin = 18.3 Ω (literal 0xB7 = 183 in `FUN_08004E5C`, §5). The BJT document assumed about 25 Ω.
  - This adds about +70–90 mV. For P-channel the same applies with the high-side resistance.
- Gate ramp: τ = 470 kΩ·C_iss, about 0.5 ms for 1 nF. That is much slower than the polling loop, so the measurement is quasi-static. The 470 kΩ charging current (≈ 7 µA) is far smaller than Cgd·dV_D/dt, so the gate sits on the Miller plateau when the drain crosses the threshold. The plateau voltage is the V_GS that supports I_D at that V_DS.
- The gate floats during the ADC sample, so the ADC sample capacitor shares charge with C_iss. **UNRESOLVED:** the sample capacitance of this MCU. It matters only for C_iss below about 100 pF.

### 1.4 SPICE bench (DC equivalent of the trip point, N-channel)
```spice
* LCR-P1 N-MOSFET Vt bench, FUN_08008534 @0x08008D28
.param VCC=4.94 VIL=2.0 RPIN=18.3
VCC  vcc 0  {VCC}
RD   vcc d  712            ; drain via 680 ohm + pin resistance
VG   g   0  0              ; swept: stands in for the slowly charged floating gate
M1   d g s s  DUT          ; vendor model or VDMOS
RS   s   0  {RPIN}         ; source on the direct GPIO (low side)
.dc VG 0 4.94 1m
.meas dc Vt WHEN V(d)={VIL} FALL=1   ; displayed Vt = V(g) at the trip (gate referred to GND)
.meas dc Id_trip FIND I(RD) WHEN V(d)={VIL} FALL=1
.end
```
- Run it at VIL = 1.5, 2.0 and 2.5 V to bracket the unresolved threshold.
- A `.tran` version (VG replaced by 4.94 V through 470 kΩ, gate starting at 0 V, `.meas WHEN V(d)=VIL`) gives the same value within a few mV, because the ramp is slow.
- P-channel: mirror the circuit (source at vcc through RPIN, drain to GND through 712 Ω). Measure `Vcc − V(g)` WHEN V(d) = VIH RISE=1.

### 1.5 Modelability
**Good for small-signal and logic-level parts. Fair for power MOSFETs.** Vendor VDMOS and subcircuit models are usually fitted at the datasheet V_GS(th) point (250 µA or 1 mA at V_DS = V_GS) and at amps. A few mA at about 2 V V_DS lies between those points. Expect the model to be within about 50–150 mV for power parts and better for 2N7000/BS170-class parts. Model RPIN and the input threshold, or the result will be off by about 0.1 V before any model error.

---

## 2. Gate capacitance Cg

### 2.1 Firmware
- Run by the result dispatcher (0x08007AE8 for E-MOS N, 0x08007B1E for P; 0x08007B44 onward for IGBT), not by the engine:
  1. `FUN_08002D4C`: discharge every probe below 5 mV (up to 10 × 500 tries).
  2. `FUN_08002D24(struct+0x18, struct+0x1A, 0)`: capacitance between **gate and source**. Both structs store the source pin at +0x1A.
- `FUN_08002D24` calls `FUN_08004174`, then the large-C method `FUN_08002928`, then the small-C method `FUN_08007FB4`. The method is described in `test-bench-passives.md` §2.
- The display (`FUN_0800D804` and `FUN_0800BEF0`) uses `Cg = (u32 @0x20000028) & 0xFFFF`. It shows "pF" when Cg ≤ 1000 and `Cg/1000` "nF" otherwise.

### 2.2 Topology, formula, bias
- For any gate below about 46 µF, the small-C path runs:
  - Source direct to GND. Gate charged from 0 V **via 470 kΩ to Vcc**. Drain floating.
  - TIM3 (48 MHz) counts until the comparator on the gate pin trips at about **1.235 V**.
- Formula (from the passives document): `C[pF] = N·680/4800`, then the empirical corrections (k-term, the 4970 asymptote, offset subtraction).
- The gate therefore swings only 0 → 1.235 V.
  - If Vt > 1.24 V, the channel stays off, and the firmware measures `Cg ≈ Cgs + Cgd·Cds/(Cgd + Cds)`, with the drain floating and Cds including the body-diode junction.
  - This is **less than datasheet C_iss**, which is defined with the drain AC-grounded at a stated V_DS. On a power MOSFET, Cgd and Cds at V_DS ≈ 0 are large, so the difference is usually below 10–20 %.
- Before the small-C path, the large-C path applies one 10 ms pulse via 680 Ω. That fully charges the gate (the FET turns on, but the drain is floating). **UNRESOLVED:** whether the gate is discharged again between that pulse and the small-C timing. The passives analysis says `FUN_08002D4C` discharges first; the large-C → small-C hand-off inside `FUN_08002928` was not re-checked here.

### 2.3 Quirks
- The 16-bit mask wraps Cg values above 65 535 pF (65.5 nF).
- The display ignores the exponent byte (+0x0C). If the small-C path switched to nF scale (N > 4 294 967, i.e. C > about 608 nF), the number would be shown as pF/nF, 1000× off. Neither case occurs for normal gates.

### 2.4 SPICE bench
```spice
* LCR-P1 Cg bench (small-C method), gate-source, drain floating
VCC vcc 0 4.94
RG  vcc g 470k
M1  d g s s DUT
RS  s 0 18.3
RDF d 0 1G           ; floating drain (DC path for the solver only)
.ic V(g)=0 V(d)=0
.tran 0.1u 20m
.meas tran ttrip WHEN V(g)=1.235 RISE=1
* N = ttrip*48e6 ; C_pF = N*680/4800 ; then apply the passives-doc corrections
.end
```

### 2.5 Modelability
**Fair.** A VDMOS model needs CGS, CGDMAX/CGDMIN and CJO (body diode) for this to work. A level-1 model with constant CGSO/CGDO is too crude. The firmware's empirical corrections were fitted to real capacitors, so apply them to the simulated time, not to the simulated capacitance.

---

## 3. Id, Rds (enhancement) and the MOSFET/IGBT split

### 3.1 Firmware (N-channel, `FUN_08008534` 0x08008BB8 → 0x08008CEA)
This block is shared with the NPN common-emitter test.

1. Source P direct to GND. Gate A via 680 Ω high for 5 ms (precharge), then released. Drain Q via 680 Ω to Vcc. Gate A **via 470 kΩ to Vcc**.
2. After 5 ms: `m4 = V(D)`, `m15 = Vcc − V(D)`, `m11 = V(G)`, `m16 = Vcc − V(G)`, `m8 = V(S)`.
3. Tests in order:
   - `m16 > 2557 mV` → the gate draws current, so it is an NPN BJT (see the BJT document).
   - Otherwise, if `m2 > 96 mV` (pin-scan open-gate leakage) or `m15 ≤ 3400 mV`, it is rejected (state 3). **So acceptance needs I_D > 3400/712 = 4.78 mA at V_GS ≈ 4.94 V − V_S.**
   - Type 5, flags 0xA2. If `V(D) > V(S) + 250 mV`, the flags become **0x24 (IGBT)** and Rds is not computed.
   - Otherwise `Rds[0.1 Ω] = 7120·(V(D) − V(S)) / (Vcc − V(D))` = V_DS/I_D. Stored at +0x04.

Before this block, the device has already passed the SCR pre-check (0x08008A12):
- With the gate via 680 Ω high, V(D) must be below 4400 mV.
- With the gate via 680 Ω low, V(D) must rise by at least 150 mV (the FET turns off), which rules out an SCR.

P-channel (0x0800860E → 0x080087D6):
1. Source Q direct to Vcc, drain P via 680 Ω to GND.
   - With the gate via 680 Ω low, V(D) must exceed 4000 mV (the PNP detect; I_D > 5.6 mA).
   - Then with the gate **via 470 kΩ to GND**: V(G) < 2001 mV (no gate current) and V(D) ≥ 2001 mV (I_D ≥ 2.81 mA), and `m2 ≤ 96`.
2. Type 5, flags 0x92. If `V(S) > V(D) + 250`, the flags become 0x14 (IGBT).
3. Otherwise `Rds[0.1 Ω] = 7120·(V(S) − V(D))/V(D)`, stored at 0x20000770+4.

### 3.2 Bias condition
- V_GS ≈ +(4.94 − V_S) V for N, or −(4.94 − V_S) V for P.
- I_D = (4.94 − V_DS − V_S)/712 ≈ **6.6–6.9 mA**. V_DS is the small on-state drop.
- Resolution: 1 mV/6.9 mA ≈ 0.15 Ω per ADC millivolt (ADC LSB ≈ 1.2 mV). Rds below about 1 Ω is mostly quantisation.
- The probe nodes are read directly, so the measurement is Kelvin-like at the pins. Lead and contact resistance beyond the pins is included.
- IGBT boundary: V_DS > 250 mV at about 6.5 mA, which is **Rds > about 38 Ω**. A MOSFET whose Rds at V_GS ≈ 4.9 V is above about 38 Ω (a high-Vt part barely on) is reported as an IGBT. A real IGBT always lands there because of its ≈ 0.6–0.7 V collector junction drop.

### 3.3 Id
There is no Id field on the E-MOS screen. "Id" exists only on the JFET screen (§5).

### 3.4 SPICE bench
```spice
* LCR-P1 Rds bench (N-channel), FUN_08008534 @0x08008CEA
VCC vcc 0 4.94
RD  vcc d 712
RG  vcc g 470k
M1  d g s s DUT
RS  s 0 18.3
.op
* Rds = (V(d)-V(s))/((4.94-V(d))/712); accept if 4.94-V(d) > 3.4; IGBT if V(d)-V(s) > 0.25
.end
```

### 3.5 Modelability
**Good if the model is accurate at V_GS ≈ 4.9 V and I_D ≈ 7 mA.** That is the linear region near the knee of logic-level parts. For standard 10 V-gate power MOSFETs at 4.9 V V_GS, models are often poorly constrained, and the IGBT/MOSFET split depends on that region.

---

## 4. Body diode Uf (MOS and IGBT screens)

### 4.1 Firmware
- Generic diode test `FUN_08003818`. It runs only when the engine did **not** end in state 5 or 6, i.e. in another permutation, the one where the body diode's anode is Q and its cathode is P.
- Results go to the diode list at 0x2000070C: count at +0, anode at +2+2i, cathode at +0xE+2i, Vf at +0x1A+2i.
- The MOS and IGBT screens display **diode[0].Vf**, whichever pair that is. **UNRESOLVED:** the firmware never checks that diode[0] actually lies between D and S. A gate-protection Zener, or a second diode, could be shown instead.

### 4.2 Topology, formula, bias
1. Discharge loop: Q's 470 kΩ, Q direct and P direct low, up to 200 × 5 ms until V(Q) < 18 mV.
2. The gate is driven via 680 Ω low for 10 ms and then floats discharged, so the FET is off.
3. Main reading: **anode Q direct to Vcc, cathode P via 680 Ω to GND**. `Vf = V(Q) − V(P)`, taken twice; it must be stable within 20 mV.
4. Alternate reading: anode via 680 Ω high, cathode direct low. If this gives a larger Vf, that value is used.
5. Rejected if Vf > 4500 mV, or if the reverse reading (cathode via 680 Ω high) is below 4800 mV.

So `Uf = V_F at I_F ≈ (4.94 − V_F − I·R_pin)/712 ≈ 6 mA`, in mV. Displayed as mV when ≤ 1000, otherwise V with 2 decimals.

### 4.3 SPICE bench
```spice
VCC vcc 0 4.94
RA  vcc s 18.3      ; source = anode (N-MOS) on the direct pin
M1  d 0 s s DUT     ; gate held at 0 V (discharged)
RK  d 0 712         ; drain = cathode via 680 ohm
.op
* Uf = V(s)-V(d)
```
For a P-channel MOSFET, the anode is the drain and the cathode the source.

### 4.4 Modelability
**Good.** VDMOS and subcircuit models include the body diode (IS, N, RS). At 6 mA the diode is in its exponential region, which those models usually fit. Level-1 MOSFET models have no explicit body diode: add a D element between S and D.

---

## 5. JFET (and depletion MOSFET) specifics

### 5.1 Firmware
- `FUN_08004E5C` runs in pin-scan state 1.
- Literals at 0x080051B8: 599 mV, 0x1000, 10000, 7120, 977 mV, and the 18.3 Ω constant `0xB7` inline.
- Square-law extrapolator: `FUN_0800A69C(Vp, Vgs, I)`. Display: `FUN_0800C634` (N) and `FUN_0800CB48` (P).

### 5.2 N-channel sequence (D = Q, S = P, G = A)

| Step | Drive | Reading | Stored / meaning |
|---|---|---|---|
| 1 | Q direct Vcc, P via 680 → GND, A via 470 kΩ → GND, 10 ms | `V_S1 = V(P)`, `V_G1 = V(A)` | **Id** (+0x08) = `10000·V_S1/7120` µA = V_S1/712 Ω. **Vg** (+0x14) = `V_S1 − V_G1` mV = −V_GS at the self-bias point |
| 2 | A via 470 kΩ → **Vcc** | `V_S2 = V(P)` | N-channel if `V_S2 > V_S1 + 599 mV` (the gate junction forward-biases and Id rises by > 0.84 mA). Otherwise the P-channel test (§5.3) runs |
| 3 | Q via 680 → Vcc, P direct GND, A via 470 kΩ → Vcc | `V(A)` | `V(A) > 3911 mV` (4096 − 185): no gate junction, flags **0x62** (depletion MOSFET). Otherwise flags **0x68** (JFET: gate clamped at about 0.6 V) |
| 4 | Q direct Vcc, P via **470 kΩ** → GND, A via 470 kΩ → GND, 10 ms | `V(P) − V(A)` | **V_GS(off)** (+0x0C), shown as "Id: 0 uA  Vg: … " (the 0 is hard-coded). Real bias: I_D = V_S/470 kΩ ≈ 2–10 µA |
| 5a (JFET) | Q direct Vcc, P **direct** GND, A via 470 kΩ → GND, 10 ms | `V_P = V(P)`, the drop across the source GPIO | `I_meas = 10000·V_P/183` µA = V_P/18.3 Ω. **Idss** (+0x04) = `FUN_0800A69C(Vgs_off, V_P, I_meas)` |
| 5b (depletion) | Q via 680 → Vcc, P direct GND, A **direct** GND | `V(Q)`, `V(A)` | +0x04 = `7120·(V(Q) − V(A))/(Vcc − V(Q))`: Rds at V_GS = 0, 0.1 Ω units |

Before step 5a, `FUN_0800A69C(Vgs_off, Vg1, Id1)` is called as a plausibility check. If it returns 0 (overflow or no convergence), Idss = 0.

Extrapolator `FUN_0800A69C(p1, p2, I)`:
- Start from x = p1 − p2.
- Each iteration multiplies x by (1 + 1/256) and I by (1 + 2/256), carrying fractions in 8 bits, until x > p1.
- Returns 0 if I passes about 59 900 (60 mA), or after 60 000 iterations.
- This is the square law `Idss = I·(Vp/(Vp − |V_GS|))^≈2`. A Python re-implementation (via uv) agrees with the closed form to within 0.1–0.6 % (for example Vp = 2000, Vgs = 50, I = 8000 gives 8446, closed form 8416).

### 5.3 P-channel sequence (S = Q, D = P, G = A)
1. Q via 680 → Vcc, P direct GND, A via 470 kΩ → **Vcc**: `V_S1 = V(Q)`, `V_G1 = V(A)`. Then A via 470 kΩ → GND: `V(Q)`.
2. P-channel if `V_S1 > V(P) + 650` and `V_S1 > V(Q, gate low) + 100` (current rises with the gate low). Otherwise state 3.
3. Q direct Vcc, A via 470 kΩ → GND: `V(A) < 977 mV` gives flags **0x52** (depletion). Otherwise **0x58** (JFET).
4. Stored values:
   - **Vg** (+0x14) = `V_G1 − V_S1`.
   - **Id** (+0x08) = `10000·(Vcc − V_S1)/7120` µA.
   - **V_GS(off)** (+0x0C) = `V(A) − V(Q)`, with Q via 470 kΩ → Vcc, P direct GND, A via 470 kΩ → Vcc.
5. JFET Idss: Q direct Vcc, P direct GND, A via 470 kΩ → Vcc. `V_P = Vcc − V(Q)`; `Idss = FUN_0800A69C(Vgs_off, V_P, 10000·V_P/183)`.
6. Depletion: Q direct Vcc, A direct Vcc, P via 680 → GND: `Rds[0.1 Ω] = 7120·(V(Q) − V(P))/V(P)`.

### 5.4 Bias conditions SPICE must match
- **Id/Vg row:** self-bias with R_S = 712 Ω, R_G = 470 kΩ to the source's return rail, V_DS ≈ 4.94 − V_S. The point satisfies I_D·712 = −V_GS.
- **V_GS(off) row:** the same with R_S = 470 kΩ. I_D ≈ |V_GS(off)|/470 kΩ (µA level), so this is "V_GS at about 4 µA", not the model's VTO. For a square-law device the gap is `|VTO|·√(I/Idss)`, about 50–60 mV at Idss = 5 mA and |VTO| = 2 V.
- **Idss:** V_DS ≈ 4.94 V minus the pin drops, V_GS = −I·R_pin. The extrapolated value is the square-law projection to V_GS = 0 from that point.

### 5.5 SPICE bench
```spice
* LCR-P1 N-JFET bench, FUN_08004E5C
.param VCC=4.94 RPIN=18.3
VCC vcc 0 {VCC}
* (1) self-bias row: Id, Vg
J1 vcc g1 s1 DUT
RS1 s1 0 712
RG1 g1 0 470k
* (4) pinch-off row: Vgs(off)
J2 vcc g2 s2 DUT
RS2 s2 0 470k
RG2 g2 0 470k
* (5a) Idss raw point
J3 vcc g3 s3 DUT
RS3 s3 0 {RPIN}
RG3 g3 0 470k
.model DUT NJF(VTO=-2 BETA=1.25m LAMBDA=2m IS=1f)   ; example only
.op
* Id   = V(s1)/712 ; Vg = V(s1)-V(g1)
* Voff = V(s2)-V(g2)
* Vp_  = V(s3); Iraw = V(s3)/18.3 ; Idss = Iraw*(Voff/(Voff-Vp_))^2
.end
```
For P-channel, use the mirror circuit (sources toward vcc).

### 5.6 Quirks
- **Idss display bug:** above 1000 µA the screen shows `Idss/10000.0f` (literal 0x461C4000 at 0x0800C954 / 0x0800CE68) with the unit "mA". A real 12.3 mA would therefore read "1.23 mA", 10× low. The Id row correctly uses /1000. Not checked on hardware.
- **Depletion MOSFETs** (flags 0x62/0x52) are shown on the JFET screen with Rds (0.1 Ω units) in the "Idss" field, labelled µA/mA.
- Pin labels in the structs differ between the two polarities: N stores S at +0x1A, while P-JFET stores the drain (P) at +0x1A.
- The 18.3 Ω pin resistance is a firmware constant. **UNRESOLVED:** the real value, which depends on the unknown MCU and on temperature. Idss scales directly with it.

### 5.7 Modelability
**Best of the parts in this document.** The SPICE JFET (Shichman–Hodges) is square-law, and the firmware's extrapolation is square-law too. With a vendor NJF/PJF model:
- the self-bias row, the V_GS(off) row and Idss should all reproduce within the 18.3 Ω uncertainty;
- set the model's gate-diode IS/N realistically, because step 3 (JFET vs depletion decision) relies on the gate junction clamping V(A) below 3.9 V.

Real JFETs follow an exponent of about 2.0–2.3, so displayed Idss can differ from a true V_GS = 0 bench measurement. A square-law SPICE model will not show that difference. Depletion MOSFETs: a VDMOS model with negative VTO works for the Rds step.

---

## 6. N/P and enhancement/depletion classification (summary)

| Decision | Where | Rule |
|---|---|---|
| Normally on vs off | `FUN_08002454` | Channel current with the gate floating (after the 0x200 discharge pulse) ≥ 216 mV/712 Ω and not more than about 2× the gate-high current → state 1 (JFET/depletion). Otherwise state 2 |
| Enhancement N vs P | `FUN_08008534` | PNP detect (0x0800860E): source direct Vcc, drain via 680 → GND, gate via 680 → GND. `V(D) > 4000` → P path, otherwise N path. P needs I_D ≥ 2.81 mA with the gate via 470 kΩ to GND. N needs I_D > 4.78 mA with the gate via 470 kΩ to Vcc |
| MOS vs BJT | same | Gate (base) voltage via 470 kΩ: N `Vcc − V(G) > 2557` → BJT. P `V(G) ≥ 2001` → BJT. Otherwise insulated gate |
| MOSFET vs IGBT | same | On-state V_DS > 250 mV at about 6.5 mA → IGBT |
| Depletion N vs P | `FUN_08004E5C` | Raising the gate (470 kΩ) increases source-follower current by > 599 mV → N. Otherwise P (test of §5.3) |
| JFET vs depletion MOS | same | Gate pulled through 470 kΩ toward the far rail: N `V(G) ≤ 3911` (clamped) → JFET. P `V(G) ≥ 977` → JFET. Otherwise insulated, so depletion MOSFET |

**UNRESOLVED:** the permutation gating at the top of `FUN_08008534`. It compares a fresh CC "hFE" (scratch at 0x20000048+8/+0xC) with stored maxima and the previous flags at 0x20000036. For a MOSFET, that hFE divides by `Vcc − V(G)` ≈ 0 (N) or V(G) ≈ 0 (P), and the behaviour of `FUN_080018F4` on division by zero was not established. This affects which of the six permutations is allowed to write results. It does not affect the measured values.

---

## 7. Thyristor (SCR, one way)

### 7.1 Firmware
- `FUN_08008534`, 0x08008A12–0x08008B16, reached after the NPN CC block.
- Literals: 4400 mV (0x08008D5C) and 3000 mV (0x08008D60). The margin of 150 mV is inline.
- Display `FUN_0800D3B4`: "Uf:" = `(u16)(0x20000754+4)` in mV, shown as an integer.

### 7.2 Topology and sequence (G = A, anode = Q, cathode = P)

| Step | Drive | Reading | Test |
|---|---|---|---|
| T1 | Anode Q via 680 → Vcc, cathode P direct GND, gate A via 680 → **Vcc**, 5 ms | `m3 = V(Q)`, `m11 = V(A)`, `m8 = V(P)` | `m3 < 4400`, otherwise release 0x200 and stop. Needs I_A > 0.76 mA |
| T2 | Gate via 680 → **GND**, 5 ms | `m6 = V(Q)` | `m6 < m3 + 150`: stays on with the gate pulled low. A MOSFET or BJT fails here |
| T3 | Gate released (hi-Z), 5 ms | `m5 = V(Q)` | `m5 < 3000`: latched. I_A ≥ 2.7 mA |
| T4 | Anode via 680 → **GND** for 5 ms (current interrupted), then back via 680 → Vcc, 5 ms | `m4 = V(Q)` | `m4 > 4400`: stays off without a gate signal (no dV/dt false trigger from the 680 Ω step) |

When all four tests pass: type 6, flags 0x0D.
- **Uf** (+0x04) = `m11 − m8` = **V_GK while the gate is driven by Vcc through 712 Ω and the device conducts**. I_G ≈ (4.94 − V_GK)/712 ≈ 5.8 mA, I_A ≈ 5.6 mA.
- +0x14 = `m3 − m8` = V_AK(on) at I_A = (Vcc − m3)/712 with the gate driven. Stored, **not displayed**.
- Pins: +0x18 G, +0x19 A, +0x1A K.

### 7.3 What Uf is and isn't
- Uf is a gate-cathode forward voltage at about 6 mA of gate drive. It is **not V_GT**: the firmware never searches for the minimum trigger current or voltage.
- Uf is also not the on-state forward drop V_T (that is +0x14, which is not shown).
- On a two-transistor model, Uf ≈ V_BE(NPN) + I_G·R_GK-internal, typically 0.6–0.9 V.

### 7.4 Device constraints that follow from the bench
- Latch and hold current: the device must stay on at I_A ≈ (4.94 − V_T)/712 ≈ 5.5 mA with the gate open, and step T3 requires I_A ≥ 2.7 mA. So **I_H must be below about 5.5 mA.** Standard SCRs (I_H 10–50 mA) are not recognised as SCRs. Sensitive-gate parts such as 2N5060, MCR100 and BT169 are.
- The trigger current available is about 5.8 mA (I_GT must be below that). V_GT must be below about 4.9 V.
- Timing: every step is about 5 ms of settle before the ADC (the `FUN_08006604` delay), so the test is quasi-DC. The anode interruption lasts 5 ms, far longer than t_q.

### 7.5 SPICE bench
```spice
* LCR-P1 SCR bench, FUN_08008534 @0x08008A12 (transient, PWL switches emulate GPIO states)
VCC vcc 0 4.94
* anode: 712 ohm to a GPIO that is high, except low 15-20 ms (T4)
VQA qa 0 PWL(0 4.94 15m 4.94 15.001m 0 20m 0 20.001m 4.94)
RQ  qa a 712
* gate: 712 ohm to a GPIO: high 0-5 ms (T1), low 5-10 ms (T2), hi-Z after 10 ms
VGA ga 0 PWL(0 4.94 5m 4.94 5.001m 0)
SG  ga gx ctl 0 SWOPEN
VCTL ctl 0 PWL(0 1 10m 1 10.001m 0)
RG  gx g 712
X1  a g k  SCR_DUT          ; two-transistor or vendor subcircuit
RK  k 0 18.3                ; cathode on the direct GPIO
.model SWOPEN SW(RON=1 ROFF=1G VT=0.5 VH=0.1)
.tran 10u 25m
.meas tran m3 FIND V(a) AT=4.9m
.meas tran Uf FIND PAR('V(g)-V(k)') AT=4.9m
.meas tran m6 FIND V(a) AT=9.9m
.meas tran m5 FIND V(a) AT=14.9m
.meas tran m4 FIND V(a) AT=24.9m
* SCR if m3<4.4 & m6<m3+0.15 & m5<3.0 & m4>4.4
.end
```

### 7.6 Modelability
**Poor to fair.** SPICE has no native thyristor.
- Two-BJT subcircuits (PNP+NPN plus R_GK) reproduce latching, and Uf ≈ V_BE at 6 mA reasonably well.
- I_H and I_GT depend on the β product and on R_GK. Generic subcircuits are rarely fitted at mA-level holding currents, so the pass/fail of T3 and T4 is the least trustworthy part of the result.
- Vendor behavioural SCR models (switch plus diode) often do not model the gate junction well enough for Uf.

---

## 8. TRIAC (both way)

### 8.1 Firmware
- `FUN_08008534`, 0x08008B18–0x08008BA6. It runs only after a part has passed all the SCR tests (§7) in the same permutation.
- Threshold 977 mV (0x08008D68); 245 mV appears as `cmp #0xF4`.
- Display `FUN_0800D308`: "Uf:" = +0x04 in mV, the same value as in §7, taken in quadrant I.

### 8.2 Reverse-direction sequence (MT2 = Q, MT1 = P, G = A)

| Step | Drive | Reading | Test |
|---|---|---|---|
| R1 | Release all. MT1 P direct → **Vcc**, wait 5 ms. MT2 Q via 680 → **GND** | `V(Q)` after 5 ms | `< 245 mV`: blocks with the gate open (< 0.34 mA) |
| R2 | Gate A via 680 → **GND** (gate negative with respect to MT1, MT2 negative: **quadrant III**) | `V(A)` after 5 ms, then `V(Q)` | `V(A) ≥ 977 mV` (gate current ≥ 1.4 mA flows from MT1 through the gate junction), and `V(Q) ≥ 733 mV` (conducting, I ≥ 1 mA) |
| R3 | Gate released | `V(Q)` after 5 ms | `≥ 733 mV`: latched with I ≈ V(Q)/712 ≈ 5 mA |
| R4 | MT2 via 680 → **Vcc** for 5 ms, then via 680 → GND | `V(Q)` after 5 ms | `< 245 mV`: turned off again |

When all pass, the type is changed from 6 to 7. The pins and Uf are the ones stored by the forward (quadrant I) SCR test: +0x18 = G, +0x19 = MT2 (Q), +0x1A = MT1 (P).

### 8.3 Bias and constraints
- Quadrant I with I_G ≈ 5.8 mA (forward test). Quadrant III with I_G ≈ (4.94 − V_GT)/712 ≈ 5.5 mA.
- In both directions the latched current is about 5–5.6 mA. So **I_H must be below about 5 mA** in both directions, and I_L below about 5.5 mA. Only sensitive-gate TRIACs whose actual I_H is well below 5 mA qualify. Check the specific part's typical I_H; datasheet maxima of parts such as MAC97A or Z0103 lie around 5–10 mA, so they are borderline. Standard TRIACs (I_H 10–50 mA) fail at T3 or R3 and are reported as something else or as unknown.
- Uf has the same meaning as for the SCR: V_G−MT1 in quadrant I at about 6 mA of gate drive.

### 8.4 SPICE bench
Use the §7.5 netlist for the forward part. For the reverse part:
```spice
VP  p 0 4.94                       ; MT1 on direct GPIO high (add 18.3 ohm series)
VQ2 q2 0 PWL(0 0 10m 0 10.001m 4.94 15m 4.94 15.001m 0)   ; MT2 GPIO: low, high pulse 10-15 ms (R4), low
RQ  q2 q 712
VGL gl 0 0
SG  gl gx ctl 0 SWOPEN             ; gate via 712 ohm to GND, closed 5-10 ms only (R2)
VCTL ctl 0 PWL(0 0 5m 0 5.001m 1 10m 1 10.001m 0)
RG  gx g 712
X1  q g p TRIAC_DUT                ; pin order MT2 G MT1 as the subcircuit expects
.tran 10u 22m
* R1: V(q)@4.9m <0.245 ; R2: V(g)@9.9m >=0.977 and V(q)@9.9m >=0.733 ; R3: V(q)@14.9m (adjust windows) ; R4: V(q)@21.9m <0.245
```

### 8.5 Modelability
**Poor.** TRIAC subcircuits (anti-parallel two-transistor structures, or behavioural models) rarely reproduce quadrant-III gate sensitivity and holding current at mA levels. Standard SPICE can reproduce the topology and Uf roughly. Whether a given TRIAC passes R2 to R4 should be treated as indicative only.

---

## 9. UNRESOLVED (consolidated)

1. **GPIO digital input thresholds (V_IL/V_IH) of the MCU.** These set the drain current at which Vt is declared (3.5–4.9 mA for the N-channel case). The MCU is unidentified.
2. **Real GPIO output resistance.** The firmware assumes 18.3 Ω (literal 183) for the JFET Idss. It is also the source-drop term in Vt and Rds.
3. **ADC sample capacitance and sampling instant** in the Vt loop: the floating gate shares charge with the ADC; matters for C_iss < ~100 pF.
4. **Gate state between the large-C pulse and the small-C timing** in the Cg measurement.
5. **Function of lines 0x200 and 0x800** (they look like discharge lines).
6. **Uf pairing:** diode[0] is not checked to be the D–S body diode.
7. **Permutation gating** via the scratch hFE at 0x20000048 and the previous flags at 0x20000036, including division by ≈ 0 for MOSFETs, and therefore which permutation's result survives.
8. **Display quirks seen in code but not on hardware:** Idss above 1 mA shown 10× low; depletion-MOSFET Rds shown in the Idss field; Cg masked to 16 bits.
9. **No hardware anchors.** Not one FET or thyristor reading has been captured yet. Every bias value here is derived from code plus the 4.94 V rail and the 712 Ω / 470 kΩ / 18.3 Ω values.
