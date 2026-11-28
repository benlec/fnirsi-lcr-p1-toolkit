# FNIRSI LCR-P1 test-bench reference

How the tester biases and measures each component, extracted from firmware v1.1.0 by reverse
engineering (Ghidra + GhidraMCP). This is step 1 of the conformance project: it defines the
electrical bench so a SPICE simulation can reproduce each measurement at the **same bias**, and
the simulated value can be compared with the real reading.

Not yet checked on hardware except where an anchor part is noted. Treat every formula as
"from code, pending validation" until a SPICE run or a real reading confirms it.

## Documents

| File | Covers |
|---|---|
| `test-bench-passives.md` | Resistance, Capacitance, ESR, vloss, Inductance |
| `test-bench-bjt.md` | NPN and PNP (common-emitter and emitter-follower tests) |
| `test-bench-diodes.md` | Diode Vf / Ir / Cap, two-diode, Zener (Vext), reverse-insertion |
| `test-bench-fet-thyristor.md` | MOSFET Vt/Cg/Rds/body-diode, JFET, SCR, TRIAC, N/P classification |

## Shared hardware model (common to every bench)

| Item | Value | Note |
|---|---|---|
| MCU | Cortex-M0, STM32F1-like clone | exact part unidentified |
| Rail `Vcc` | 4940 mV | RAM `Vcc_mV` at 0x2000003C, initial value; self-test rewrites it from 2 × ADC ch0 |
| ADC | 12-bit, `mV = avg * Vcc >> 12`, 10 samples | registers at **0x40020800** (not 0x40012400) |
| ADC read helper | `FUN_08006604` | ≥5 ms settle per read |
| Per probe pin | one GPIO via **712 Ω** effective (≈680 Ω + ~32 Ω pin), one via **470 kΩ**, one direct GPIO = ADC channel | pin/resistor table in flash at 0x0800EE1C; ADC channels 1, 3, 6 |
| Timer | TIM3, 48 MHz | used for charge-time (C, Cg) and pulse (ESR) methods |
| Comparator threshold | ~1235 mV | used by C and L timing methods |
| Zener boost enable | GPIO PF6 (0x40011C00, mask 0x40) | raises the K-A-A socket to >33 V open |
| Calibration record | 0x0800FFD0–0x0800FFFF | not in the .bin; only Cap zero offsets (+6/+7/+8), Vcc (+0x0C), calibrated flag (+0x0E) are used |

Test flow: `FUN_08003730` → pin scan `FUN_08002454` → measurement engine (`FUN_08004e5c`
depletion/JFET path, `FUN_08008534` enhancement/BJT/thyristor path, plus `FUN_08003818` diode,
`FUN_08006e24` resistance). Results land in per-family RAM structs that the `show_*` routines read.

## Per-quantity bias summary (what SPICE must match)

| Quantity | Topology | Bias / operating point | Formula (raw → value) |
|---|---|---|---|
| Resistance (low) | drive via 712 Ω, 4 DC points, 50 samples | DC | `7120·ΔU/term`, 0.1 Ω units |
| Resistance (high) | divider against 470 kΩ | DC | `47000·U/(Vcc−U)/10`, 100 Ω; fitted correction >8 MΩ |
| Capacitance (small) | charge via 470 kΩ, TIM3 to comparator | transient | `N·680/4800` pF + offset |
| Capacitance (large) | 10 ms pulses via 712 Ω, 45-entry LUT at 0x0800ED58 | transient | units of 10 nF |
| ESR | 100× 6 µs pulse via 712 Ω, both directions | pulsed | `(0.2091·D+708)·3200/(S+x)`, 0.01 Ω; hidden ≥5 Ω |
| Inductance | current-rise time to 1.235 V + LUT | transient | `t·R/−ln(1−1235/U)`, 0.1 µH |
| BJT hFE | base via 470 kΩ, collector via 712 Ω, emitter direct | Ib≈9 µA → Ic≈2 mA, Vce≈3.5 V | `hFE·100 = 66011·(Vcc−Vc)/(Vcc−Vb)` |
| BJT Vbe | same | same | `Vb − Ve` mV |
| BJT Ie(≈Ic) | same | same | `10000·(Vcc−Vc)/7120` µA |
| Diode Vf | anode direct 4.94 V, cathode via 712 Ω | I_F ≈ 6 mA | `V(anode)−V(cathode)` mV |
| Diode Ir | cathode high, anode via 470 kΩ | reverse ~4.9 V | `U·100000/47000` nA, **shown ÷10** |
| Diode Cap | 6 µs forward pulse, ESR-style | pulsed ~6 mA | not junction C; `(E−500)/100` pF |
| Zener Vext | boost on, read ADC ch2 via 10:1 divider | **test current UNRESOLVED** | `10·U2` mV |
| MOSFET Vt | gate charged via 470 kΩ until drain (712 Ω) trips logic input | I_D ≈ 3.5–4.9 mA at V_DS ≈ 2 V | gate V vs GND at trip |
| MOSFET Rds | V_GS ≈ 4.9 V, drain via 712 Ω | I_D ≈ 6.9 mA | `7120·(Vd−Vs)/(Vcc−Vd)`, 0.1 Ω |
| JFET Idss | source direct, current = V/18.3 Ω, square-law to V_GS=0 | self-bias | projected by `FUN_0800A69C` |
| SCR/TRIAC Uf | anode & gate via 712 Ω | gate drive ≈ 5.8 mA; holds only if I_H < ~5 mA | gate-cathode V, not V_GT |

## Anchor reconciliation (real readings that validate a bench)

| Part | Reading | Bench says | Verdict |
|---|---|---|---|
| 2N2222 | hFE 221, Ie 2.00 mA, Vbe 651 mV | Ib≈9.0 µA → Ic≈2.0 mA at β=221, Vce≈3.5 V | consistent at Vcc 4.94 V |
| 2N2222 | hFE 232, Ie 2.105 mA, Vbe 647 mV | same bench | consistent |
| 1N4007 | Vf 636 mV | silicon at ~5.8 mA | consistent |
| 1N5817 | Vf 262–265 mV, Ir 52–62 nA | Schottky at ~6.3 mA; real leakage ~0.5 µA (shown ÷10) | consistent |
| 1N4733A | Vext 5.24 V | within 5.1 V ±5 %; test current not derivable | consistent, current unknown |

The hFE 221 / Ie 2.10 mA "anchor" is a mix of two separate readings; each individual reading
reconciles at Vcc 4.94 V to ~1 %.

## Modelability for SPICE (step 5 outlook)

| Family | SPICE match | Caveat |
|---|---|---|
| R, L, C | exact | nominal value + tolerance; no model needed |
| Diode Vf, Ir | good | standard `.model D`, bias at ~6 mA / reverse |
| BJT hFE, Vbe, Ie | good | `.model NPN/PNP`; hFE is a constant `BF` in simple models, use tolerant ranges |
| JFET | best of the actives | square-law matches firmware |
| MOSFET Vt, Rds | good small-signal, fair power | model must be valid at V_GS ≈ 4.9 V and the logic-trip current |
| Diode junction Cap | poor | firmware "Cap" is a pulse artefact, not junction C; do not use for matching |
| Zener Vext | blocked | test current unknown → can't place the knee; needs a hardware probe |
| SCR, TRIAC | poor | holding/trigger pass-fail not reliably modelable |

## Cross-cutting UNRESOLVED (needed for high-fidelity benches)

1. **MCU identity** → logic-input threshold (sets MOSFET Vt trip current), comparator reference, timer clock.
2. **Real PCB resistor values** (only effective 712 Ω / 470 kΩ / ~18–32 Ω pin resistance are in code).
3. **ADC reference** (routine scales Vcc by Vcc → assume a separate reference; use 4.94 V).
4. **Calibration record** contents (not in the .bin; dump from a real unit).
5. **Zener test current** and divider ratio (boost circuit behind PF6) — blocks the Zener bench.
6. **Diode "Cap" ADC sample window**; whether the Ir ÷10 is intentional.
7. **Pin ordering of the diode card** (cathode may be sent first; the steering note may be wrong) — check with a known diode.
8. **FET/thyristor pass-fail thresholds** certain from code but unconfirmed on hardware; two display bugs noted (Idss ÷10 too low; depletion MOSFET shown on JFET screen).

## False detections: parts outside the tester's domain

The LCR-P1 always forces one of its known types (R, L, C, diode, transistor, FET, thyristor,
battery — manual section 3.2). It has no "unsupported" verdict for an **active IC**. Faced with a
component outside that set (a voltage regulator / op-amp / any multi-transistor IC), the firmware
does not refuse: it returns the **least-wrong known type**, with meaningless values.

The manufacturer admits this. Manual **section 6 (Precautions):** *"Testing component parameters
outside the specified range may result in incorrect identification of component types."*

**Observed example (hardware, 2026-11):** an **MCP1700 LDO voltage regulator** read as a
`Field-Effect Tube(P-JEFT)` with pins `G 1 S 1 D 1` (all three electrodes on hole 1) and
`Id 5.00 mA, Vg 0, Idss 0`. Not a JFET — a false detection.

**How to recognise a false detection (used by `lcr_interpret.plausibility`, conservative so a real
borderline part is never flagged):**
- a 3-pin type whose pin numbers are **not three distinct holes** (e.g. `G 1 S 1 D 1`): physically
  impossible for a real 3-terminal part → strongest signal;
- a transistor/FET whose **every numeric field is zero**: a flat, degenerate reading.

When either holds, the MCP attaches `plausibility: {ok:false, reason}` to the record. The agent
still shows the card (it is what the tester believed), then explains why the detection is not
trustworthy. This is value the bare tester does not provide: the tester asserts "P-JFET", the
agent can say "this is not a credible JFET — likely an IC outside the tester's domain".

## Next steps (project plan)

- **Step 2 — freeze the benches as data:** one record per component type holding rail, resistors,
  bias, measured quantity and raw→value formula, derived from these docs.
- **Step 3 — expose them as MCP resources** so the SPICE server and a human can read them.
- **Step 4 — validate in SPICE** against the anchor parts (NPN, diodes) before trusting any bench.
- **Step 5 — build the SPICE MCP** (`simulate_part`, `check_conformance`) on the validated benches.
