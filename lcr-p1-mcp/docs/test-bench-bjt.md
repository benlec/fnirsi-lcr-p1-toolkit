# FNIRSI LCR-P1: bipolar transistor test bench (NPN and PNP)

Source: `APP_LCR-P1-EN_V1.1.0_260324.BIN` (sha256 `5ccce71c…85a5`), image base 0x08001800, analysed read-only in Ghidra.
All addresses are flash addresses in that image. "mV" values are the firmware's ADC results after scaling.

## 1. Common infrastructure

### 1.1 Call chain

| Function | Address | Role |
|---|---|---|
| `FUN_08003730` | 0x08003730 | Test step for one pin permutation: `FUN_08004174` (select pins) → `FUN_08002454` (pin scan) → `FUN_08004e5c` → **`FUN_08008534` (BJT / SCR / MOSFET engine)** → `FUN_08003818` → `FUN_08006e24` (resistor) |
| `FUN_08003760` | 0x08003760 | Clears the NPN result struct (0x20000754) and PNP result struct (0x20000770) before a test |
| `FUN_08004174` | 0x08004174 | Fills the 9-entry drive table at 0x200007C0 from the flash table at 0x0800EE1C and stores the three probe indices at 0x20000041..43 |
| `FUN_08002454` | 0x08002454 | "Check Pin" scan. Measures the leakage offsets `m[0]`, `m[2]` and sets the state byte 0x20000030 (state 2 = run the BJT engine) |
| `FUN_08008534` | 0x08008534 | BJT measurement: PNP CC, PNP CE, NPN CC, NPN CE, plus SCR/TRIAC and MOSFET branches |
| `show_transistor_npn` | 0x0800C454 | Displays struct 0x20000754 |
| `FUN_0800C958` | 0x0800C958 | PNP display ("Transistor(PNP)" at 0x0800CB0C), displays struct 0x20000770 |

Helpers:

| Function | Address | Behaviour |
|---|---|---|
| `FUN_080066b0(id)` | 0x080066B0 | Sets a pin to high-Z (MODER bits = 11, analog). `id = 0x1000` releases all nine drive lines |
| `FUN_08006890(id, lvl)` | 0x08006890 | Sets a pin to push-pull output at level `lvl` (MODER=01, OTYPER=0, ODR bit = lvl) |
| `FUN_08006604(id, d)` | 0x08006604 | ADC read of a probe node. Waits `d-5` ms, then one dummy conversion, then averages N conversions (N = byte at 0x20000040, initial value 10). Returns `mV = (avg_raw * Vcc_mV) >> 12`. Pin id → ADC channel: 0x02→ch1, 0x08→ch3, 0x40→ch6 |
| `FUN_0800ebb4(a, b)` | 0x0800EBB4 | Saturating subtract: `a > b ? a - b : 0` |
| `FUN_0800ebc4(v)` | 0x0800EBC4 | `Vcc_mV - v` (saturating), i.e. the voltage dropped across a resistor tied to the high rail |
| `FUN_080018f4` | 0x080018F4 | Unsigned integer divide |
| `FUN_0800a184(n)` | 0x0800A184 | SysTick delay, `n` ms (50 ms chunks) |

The ADC peripheral used here is at **0x40020800** (status +0x00, CR2 +0x08 with SWSTART|EXTTRIG = 0x500000, sample-time registers +0x0C/+0x10/+0x14, sequence +0x30/+0x34/+0x38, data +0x50). This is not the 0x40012400 given in the brief. GPIO register pointers come from a RAM table at 0x200006B0 that is filled at run time. Which physical port each pin uses is UNRESOLVED, and the measurement does not depend on it.

### 1.2 Drive table and resistor assignment (confirmed)

`FUN_08004174(p1, p2, p3)` copies three rows of the flash table at 0x0800EE1C into `s[0..8]` at 0x200007C0:

| Row (flash) | Probe 0 | Probe 1 | Probe 2 | Meaning (proved by `FUN_08006e24` resistor maths) |
|---|---|---|---|---|
| row 0 → `s[0..2]` | 0x10 | 0x80 | 0x04 | GPIO through **680 Ω** (R_L) |
| row 1 → `s[3..5]` | 0x20 | 0x100 | 0x400 | GPIO through **470 kΩ** (R_H) |
| row 2 → `s[6..8]` | 0x02 | 0x08 | 0x40 | GPIO tied **directly** to the probe node; it also carries the ADC input |

The resistor measurement (`FUN_08006e24`) computes `R = 47000·V/(Vcc−V)` (0x08007118 = 47000, units of 10 Ω) when it drives through row 1, and `R = 7120·ΔV/(Vcc−V)` (0x08007134 = 7120, units of 0.1 Ω) when it drives through row 0. That proves row 1 = 470 kΩ and row 0 = 712 Ω effective (680 Ω plus about 32 Ω GPIO output resistance).

Naming used below, from the `FUN_08004174` mapping (indices are 0-based; the debug printf adds 1):
- **A** = `cfg+7` → `s[0]` (680 Ω), `s[3]` (470 kΩ), `s[6]` (direct/ADC). A is the **base** for both NPN and PNP.
- **P** = `cfg+8` → `s[1]` (680 Ω), `s[4]` (470 kΩ), `s[7]` (direct/ADC). P is the NPN **emitter** and the PNP **collector**.
- **Q** = `cfg+9` → `s[2]` (680 Ω), `s[5]` (470 kΩ), `s[8]` (direct/ADC). Q is the NPN **collector** and the PNP **emitter**.

The result structs store the pins as `+0x18 = B`, `+0x19 = C`, `+0x1A = E` for both polarities.

### 1.3 Constants (literal pools 0x08008934.., 0x08008D4C..)

| Constant | Value | Meaning |
|---|---|---|
| 0x08008944 / 0x08008D54 | **66011** | `100 · R_H / R_L,eff = 100 · 470000 / 712` (66011.2). This is the hFE×100 scale |
| 0x0800894C / 0x08008D70 | **10000** | µA scale numerator |
| 0x08008950 / 0x08008D74 | **7120** | R_L,eff in 0.1 Ω units (712.0 Ω). `I[µA] = V[mV] · 10000 / 7120` |
| 0x08008D6C | 2557 mV | NPN CE accept threshold on the base-resistor drop |
| 0x08008D5C | 4400 mV | "collector not pulled down" threshold (SCR/TRIAC pre-check) |
| 0x08008D60 / 0x08008D78 | 3000 / 3400 mV | SCR and MOSFET thresholds |

### 1.4 Reference voltage / rail (Vcc)

- `Vcc_mV` is the ushort at **0x2000003C**. It is both the ADC full-scale value and the "high rail" in `FUN_0800ebc4`. The GPIOs drive the probes from the same rail, and the ADC references that rail (ratiometric).
- Its initial value comes from the Keil-compressed RW image (src 0x0800FAD8, decompressed offline): **0x134C = 4940 mV**. The sample count at 0x20000040 starts at 10.
- At power-up and on self-test (`FUN_08003e60` → `FUN_080041c4`, and `FUN_08002c8c` → `FUN_080041c4`), the firmware overwrites it with `Vcc = 2 × ADC(ch0)` (`FUN_080022d0(0, …)`), so ch0 must sense the rail through a 1:2 divider. The calibrated value is therefore the real rail, about 5 V.
- Both validated hardware readings of the 2N2222 (§2.6) back-solve to **Vcc ≈ 4.93–4.94 V**, which matches the 4940 mV default. Use **4.94 V** in SPICE.

### 1.5 Leakage offsets from the pin scan (`FUN_08002454`)

`m[]` is the ushort array at 0x2000078C.
- `m[0]` = V(P) with Q direct-high, P via 680 Ω to GND, and A via 680 Ω high (base driven hard).
- `m[2]` = the same with A floating (open-base leakage, I_CEO·712 Ω).
- A second orientation (Q via 680 Ω high, P direct-low) is measured as well. If its sum is smaller, `m[0]` and `m[2]` are replaced by `m[4]` and `m[5]` from that orientation.
- `m[2]` is subtracted from the collector or emitter resistor voltage in every hFE formula. For a healthy silicon part it is a few mV, so it is ≈ 0 in SPICE.
- The struct also stores `I_CEO,disp = 10000·m[2]/7120` µA (+0x0C) and `10000·m[0]/7120` µA (+0x10 NPN, +0x14 PNP). These are not displayed on the transistor card.

## 2. NPN

### 2.1 Firmware

`FUN_08008534`. The NPN CC block starts at 0x08008902, the SCR/TRIAC check at 0x08008A12, and the NPN CE block at 0x08008BB8 to 0x08008CE8. Results go to **0x20000754**:

| Offset | Content |
|---|---|
| +0x00 | hFE×100 |
| +0x04 | Vbe (mV) |
| +0x08 | "Ie" (µA) |
| +0x0C | I_CEO (µA) |
| +0x10 | I(base driven) (µA) |
| +0x18 / +0x19 / +0x1A | B / C / E |

The NPN path runs when V(P) ≤ 4000 mV in the PNP probe at 0x0800860E (Q direct-high, P via 680 Ω low, A via 680 Ω low).

### 2.2 Measurement 1: common-collector / emitter-follower (0x08008902)

Topology:
- Collector Q: **direct to Vcc** (`s[8]=1`).
- Emitter P: **680 Ω (712 eff) to GND** (`s[1]=0`).
- Base A: **470 kΩ to Vcc** (`s[3]=1`).

Readings: `m7 = V(P)` (5 ms settle), `m10 = V(A)`, `m16 = Vcc − V(A)`.

- If `m7 > m2 + 100`: `hFE_CC×100 = 66011·(m7 − m2) / m16`. This is I_E/I_B, i.e. β+1.
- Otherwise (very low gain) the base is re-driven through 680 Ω high (`s[0]=1`) and `hFE_CC×100 = 100·((m7 − m2) − m16) / m16`, i.e. (I_E − I_B)/I_B.

The result is stored in the scratch word 0x20000050 (`pcVar7+8`).

### 2.3 Measurement 2: common-emitter (0x08008BB8), the one that produced the anchor

Topology:
- Emitter P: **direct to GND** (`s[7]=0`).
- Base A: precharged for 5 ms through 680 Ω high (`s[0]=1`), released, then held at **470 kΩ to Vcc** (`s[3]=1`).
- Collector Q: **680 Ω (712 eff) to Vcc** (`s[2]=1`).

Readings (ADC, 0–5 ms settle):
- `m4 = V(Q)` → `m15 = Vcc − V(Q)` = voltage across R_C
- `m11 = V(A)` → `m16 = Vcc − V(A)` = voltage across R_B
- `m8 = V(P)` = emitter pin (a few tens of mV from the GPIO low-side resistance)

Acceptance: `m16 > 2557 mV`, so the base is pulled down by a forward B-E junction. Then the type byte at 0x20000032 is set to 4 (BJT) with flags 0x0D (NPN).

Formulas (integer maths):
```
hFE×100 = 66011 · (m15 − m2) / m16
        = [ (Vcc−V_C − V_leak)/712 Ω ] / [ (Vcc−V_B)/470 kΩ ] × 100     → Ic/Ib
Vbe[mV] = m11 − m8 = V(B) − V(E)                         (probe-node voltages)
Ie[µA]  = 10000 · m15 / 7120 = (Vcc − V_C)/712 Ω           (the collector current, labelled "Ie")
```

Selection: the struct keeps a running maximum over permutations and repeats.
- If `hFE_CE > stored`, the CE hFE, Vbe and Ie are written.
- Then, if `stored < hFE_CC`, the firmware writes **hFE = hFE_CE** (quirk at 0x08008C90, `ldr r0,[r6,#4]`), **Vbe = m10 − m7** (CC reading), and **Ie = 10000·m7/7120 + 10000 µA** (0x08008CAC adds a literal 10000, so the display would read about 10 mA too high).
- The anchor's Ie = 2.10 mA has no +10 mA offset, so the anchor came from the **CE** branch.

Display (`show_transistor_npn`):
- hFE = `+0 / 100` (integer).
- Ie: ≤1000 µA is shown as an integer "uA". Otherwise it is shown as `Ie/1000.0f` "mA" (constant 0x447A0000 = 1000.0f).
- Ube: ≤1000 mV is shown as "mV".

### 2.4 Operating point

The base current is set by a 470 kΩ resistor from the rail. It is almost constant:

`Ib = (Vcc − Vbe − V_E) / 470 kΩ ≈ (4.94 − 0.65 − 0.05) / 470k ≈ 9.0 µA`

The collector is then current-driven: `Ic = β·Ib ≈ 221 × 9.0 µA ≈ 2.0 mA`. The drop across R_C is 2.0 mA × 712 Ω ≈ 1.42 V, so V_CE ≈ 3.5 V and the part is well into the active region. Saturation would only start when Ic·712 Ω approaches Vcc, at roughly β > 700.

That is why a part with gain near 200 lands at about 2 mA: the bench applies a fixed Ib of about 9 µA.

### 2.5 SPICE bench (NPN, CE: the reported measurement)

```spice
* LCR-P1 NPN hFE bench (common emitter), reproduces FUN_08008534 @0x08008BB8
VCC  vcc 0   DC 4.94         ; rail: firmware default 4940 mV, confirmed by both hardware readings
RC   vcc c   712             ; 680 ohm + ~32 ohm GPIO high-side (firmware constant 7120/10)
RB   vcc b   470k            ; R_H
Q1   c   b   e   Q2N2222
REP  e   0   25              ; GPIO low-side output resistance of the direct emitter pin (UNRESOLVED exact, ~20-30 ohm)
.model Q2N2222 NPN(IS=14.34f BF=255.9 NF=1 VAF=74.03 IKF=.2847 ISE=14.34f NE=1.307 BR=6.092 RB=10 RC=1 CJE=22.01p CJC=7.306p TF=411.1p TR=46.91n XTB=1.5)
.op
* firmware equivalents:
.meas op Vrc   param='V(vcc)-V(c)'
.meas op Vrb   param='V(vcc)-V(b)'
* hFE  = (Vrc/712)/(Vrb/470k)          -> 66011*Vrc_mV/Vrb_mV/100
* Vbe  = V(b)-V(e)
* Ie   = Vrc/712   (actually Ic)
.end
```

Use `.op` and evaluate `hFE = (V(vcc)−V(c))·470000 / (712·(V(vcc)−V(b)))`, `Vbe = V(b) − V(e)`, `Ie = (V(vcc)−V(c))/712`. Omitting `REP` (0 Ω) changes Ib by about 1 %.

Optional CC cross-check: `VCC → Q1 collector direct`, `RB 470k vcc→b`, `RE 712 e→0`. Then `hFE_CC = V(e)/712 / ((V(vcc)−V(b))/470k)`, which is β+1 at Ie ≈ 1.5 mA.

### 2.6 Check against the 2N2222 anchor (hFE 221, Ie 2.10 mA, Vbe 649 mV)

The firmware formulas give `Ib = Ie/hFE` exactly: `(10000·m15/7120) / (660.11·m15/m16) = m16/470 µA`.

So the firmware's own numbers fix the rail: `Vcc = Ie·470 kΩ/hFE + Vbe + V_E`.

| Reading | hFE | Ie | Ube | Ib = Ie/hFE | Vcc − V_B | Implied Vcc (V_E ≈ 0–50 mV) |
|---|---|---|---|---|---|---|
| Hardware, F-only protocol (`.kiro` rules table) | 221 | 2.00 mA | 651 mV | 9.05 µA | 4.25 V | 4.90–4.95 V |
| Hardware, after F/G split | 232 | 2.105 mA | 647 mV | 9.07 µA | 4.26 V | 4.91–4.96 V |
| Brief's anchor | 221 | 2.10 mA | 649 mV | 9.50 µA | 4.47 V | 5.12–5.17 V |

Both real readings give Ib ≈ 9.05 µA and a rail of about 4.94 V, matching the firmware default of 4940 mV. The brief's anchor appears to combine the hFE from the first reading (221) with the Ie from the second (2.10 mA). No single measurement at this bench produces that pair unless the rail is 5.15 V.

Bench at Vcc = 4.94 V, V_E ≈ 25 mV: Ib ≈ 9.0 µA.
- β = 221 → Ic ≈ 2.00 mA, Vbe ≈ 0.65 V (first reading reproduced).
- β = 232 → Ic ≈ 2.10 mA (second reading reproduced).

**Consistent** with both hardware readings to within about 1 %. The brief's anchor is not consistent as a single point: it would need hFE ≈ 232 at 2.10 mA, or Ie ≈ 2.00 mA at hFE 221.

## 3. PNP

### 3.1 Firmware

`FUN_08008534`. The PNP CC block is at 0x08008546 to 0x080085F0, the PNP detect at 0x0800860E, and the PNP CE block at 0x08008654 to 0x080087D4. Results go to **0x20000770**, with the same layout as the NPN struct; pins `+0x18 = B (A)`, `+0x19 = C (P)`, `+0x1A = E (Q)`. Display: `FUN_0800C958`.

### 3.2 Measurement 1: common-collector (0x08008546)

Topology:
- Emitter Q: **680 Ω (712 eff) to Vcc** (`s[2]=1`).
- Collector P: **direct to GND** (`s[7]=0`).
- Base A: **470 kΩ to GND** (`s[3]=0`).

Readings: `m3 = V(Q)`, `m15 = Vcc − V(Q)`, `m10 = V(A)`.

- If `m15 > m2 + 100`: `hFE_CC×100 = 66011·(m15 − m2) / m10` (I_E/I_B = β+1).
- Otherwise the base is re-driven via 680 Ω to GND (`s[0]=0`) and `hFE×100 = 100·((m15_old − m2) − m10)/m10`. Quirk: this uses the m15 value from the 470 kΩ reading taken before the re-drive.

The result is stored in 0x20000054 (`pcVar7+0xC`).

### 3.3 PNP detect (0x0800860E)

Q is driven direct-high, P goes via 680 Ω to GND, and A via 680 Ω to GND. If V(P) > 4000 mV, the part is a PNP; otherwise the NPN path runs.

### 3.4 Measurement 2: common-emitter (0x08008654)

Topology:
- Emitter Q: **direct to Vcc** (`s[8]=1`).
- Collector P: **680 Ω (712 eff) to GND** (`s[1]=0`).
- Base A: **470 kΩ to GND** (`s[3]=0`).

Readings (taken twice, 5 ms settle; the second set is kept): `m7 = V(P)` = voltage across R_C, `m11 = V(A)` = voltage across R_B, `m4 = V(Q)`.

Acceptance:
- `m11 > 2000 mV`, meaning the base sits near Vcc − Veb. Otherwise the code goes to the MOSFET branch at 0x080087D6.
- Then a base-off check: Q direct-high, P via 680 Ω low, A via 470 kΩ **high**. If V(P) ≥ 1024 mV (and the type byte is < 4), the type is set to 10 (not a transistor). Otherwise the type is set to 4 with flags 0x0E (PNP).

Formulas:
```
hFE×100 = 66011 · (m7 − m2) / m11            (m2 only subtracted if m2 < m7)
        = [ (V_C − V_leak)/712 Ω ] / [ V_B/470 kΩ ] × 100
Veb[mV] = m4 − m11 = V(E) − V(B)              (shown as "Ube")
Ie[µA]  = 10000 · m7 / 7120 = V_C/712 Ω       (collector current, labelled "Ie")
```

Selection:
- If `hFE_CE > stored`, the CE values are written.
- If `stored < hFE_CC`, the firmware writes **hFE = hFE_CC** (correct here, unlike NPN), `Veb = m3 − m10`, and `Ie = 10000·m15/7120 + 10000 µA` (same +10 mA literal, 0x08008794).

### 3.5 Operating point

This is the mirror of the NPN case. Ib = (Vcc − Veb − I_E·R_gpio,high)/470 kΩ ≈ (4.94 − 0.65 − 0.05)/470k ≈ 9.0 µA, so Ic ≈ β·9.0 µA ≈ 2 mA for a β ≈ 200 part, and V(collector node) ≈ 1.4 V.

### 3.6 SPICE bench (PNP, CE)

```spice
* LCR-P1 PNP hFE bench (common emitter), reproduces FUN_08008534 @0x08008654
VCC  vcc 0   DC 4.94
REP  vcc e   25              ; GPIO high-side resistance of the direct emitter pin (UNRESOLVED exact)
Q1   c   b   e   Q2N2907
RB   b   0   470k            ; R_H to GND
RC   c   0   712             ; 680 ohm + ~32 ohm GPIO low-side
.model Q2N2907 PNP(IS=650.6E-18 BF=231.7 NF=1 VAF=115.7 IKF=1.079 ISE=54.81f NE=1.829 BR=3.563 RB=10 RC=.715 CJE=19.82p CJC=14.76p TF=513.8p TR=33.82n XTB=1.5)
.op
* hFE = (V(c)/712)/(V(b)/470k);  Veb = V(e)-V(b);  Ie = V(c)/712
.end
```

The expected result for a healthy part is hFE ≈ β, Veb ≈ 0.65–0.7 V and Ie ≈ 2 mA.

### 3.7 Consistency

The circuit is the exact mirror of the NPN case and uses the same constants, so a PNP with β ≈ 220 gives about 2.1 mA and about 0.65 V. No PNP anchor was supplied, so this has not been checked against a real reading.

## 4. UNRESOLVED / caveats

- **Exact rail voltage.** The firmware default is 4940 mV, then replaced by `2 × ADC(ch0)` at calibration. The 1:2 divider ratio is inferred, and the ch0 divider resistors are not in the firmware. Both hardware 2N2222 readings imply about 4.94 V.
- **GPIO output resistance of the direct pin** (emitter for the NPN CE test, emitter for the PNP CE test). The firmware's 712 Ω covers only the resistor path. The ~25 Ω for the direct pin is an assumption, and it only moves Ib by about 1 %.
- **Physical port and pin mapping** (RAM table 0x200006B0, filled at run time) and the MCU part number. Neither affects the analog bench.
- **NPN CC-branch quirks:** hFE stays the CE value, and Ie gets +10000 µA. The PNP CC branch has the same Ie quirk. These are observed in code and were not checked on hardware.
- **Which branch wins** depends on β at about 1.5 mA in CC versus about 2.1 mA in CE. The anchor shows the CE branch won for this 2N2222.
- ADC conversion: 12-bit, `mV = avg·Vcc>>12`, 10-sample average (byte at 0x20000040; the resistor test temporarily sets 50). The settle time before each read is (arg − 5) ms, i.e. 5 ms for most BJT reads.
