"""Draw one measured component as a "component card" SVG, matching the FNIRSI LCR-P1 screen.

Only the component is drawn, not a circuit. The layout copies the tester's result screen:
black background, white leads, a green component symbol, and coloured pin squares at the
bottom (1 blue, 2 red, 3 yellow, matching the tester's test-socket colours) reached by
leads that rise in a U to the symbol. Title on top, measured values underneath.

Symbols follow IEC 60617 and IEEE 315. For the parts this tester measures, the two standards
differ only on the resistor: a rectangle (style="iec", the default, and what the tester draws)
or a zigzag (style="ieee"). Pass style=None to pick from the system locale.

    from lcr_draw import render_card
    svg = render_card(measurement)                 # measurement = a record from the MCP server
    svg = render_card(measurement, style="ieee")

Pure standard library, no dependencies.
"""
import math
from html import escape

W = 260
BG = "#000000"
LEAD = "#f2f2f2"          # leads are white on the tester
SYMBOL = "#5bd94a"        # component symbol is green
TITLE = "#e8f0ff"
VALUE = "#f2f2f2"
PIN_FILL = {"1": "#2f6bff", "2": "#e5231b", "3": "#f5a623"}
PIN_UNKNOWN = "#6b7280"
PIN_TEXT = "#ffffff"
RED = "#ff5a52"
MONO = "Consolas,'DejaVu Sans Mono',monospace"

# Geometry: symbol band around CY; pin squares sit on a bottom row and connect with U-leads.
CY = 118
PIN_ROW = 150
LX, RX = 118, 176        # left / right lead x where it leaves the pin column (two-pin parts)
BOX = 26


def _esc(s):
    return escape(str(s), quote=True)


def _poly(points, w=3, color=LEAD):
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in points)
    return (f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="{w}" '
            f'stroke-linecap="round" stroke-linejoin="round"/>')


def _text(x, y, s, size=15, color=VALUE, anchor="start", weight="normal"):
    return (f'<text x="{x:.1f}" y="{y:.1f}" font-family="{MONO}" font-size="{size}" '
            f'font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{_esc(s)}</text>')


def _pin(cx, cy, label):
    fill = PIN_FILL.get(str(label), PIN_UNKNOWN)
    x, y = cx - BOX / 2, cy - BOX / 2
    return (f'<rect x="{x:.1f}" y="{y:.1f}" width="{BOX}" height="{BOX}" rx="4" fill="{fill}"/>'
            + _text(cx, cy + 6, label, size=16, color=PIN_TEXT, anchor="middle", weight="bold"))


def _arrow(p_from, p_to, color=SYMBOL, size=12, at=1.0):
    x1, y1 = p_from
    x2, y2 = p_to
    ang = math.atan2(y2 - y1, x2 - x1)
    tip = (x1 + (x2 - x1) * at, y1 + (y2 - y1) * at)
    s = 0.42
    b = (tip[0] - size * math.cos(ang - s), tip[1] - size * math.sin(ang - s))
    c = (tip[0] - size * math.cos(ang + s), tip[1] - size * math.sin(ang + s))
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in (tip, b, c))
    return f'<polygon points="{pts}" fill="{color}"/>'


def _u_leads(left_pin, right_pin, sym_l, sym_r, y=CY):
    """White U leads: pin box (bottom) up to the symbol row, then in to the symbol ends."""
    lx, rx = 40, W - 40
    out = [
        _poly([(lx, PIN_ROW - BOX / 2 - 2), (lx, y), (sym_l, y)]),
        _poly([(rx, PIN_ROW - BOX / 2 - 2), (rx, y), (sym_r, y)]),
        _pin(lx, PIN_ROW, left_pin),
        _pin(rx, PIN_ROW, right_pin),
    ]
    return out


# ---------------------------------------------------------------- two-pin symbols
def _sym_resistor(style, pins):
    bl, br = 108, 152
    out = _u_leads(pins[0], pins[1], bl, br)
    if style == "ieee":
        zig, n, amp = [(bl, CY)], 6, 14
        for i in range(n):
            x = bl + (br - bl) * (i + 0.5) / n
            zig.append((x, CY - amp if i % 2 == 0 else CY + amp))
        zig.append((br, CY))
        out.append(_poly(zig, color=SYMBOL))
    else:
        out.append(f'<rect x="{bl}" y="{CY-13}" width="{br-bl}" height="26" rx="2" '
                   f'fill="none" stroke="{SYMBOL}" stroke-width="3"/>')
    return out


def _sym_capacitor(pins):
    gap, plate = 8, 22
    cx = W / 2
    out = _u_leads(pins[0], pins[1], cx - gap, cx + gap)
    out.append(_poly([(cx - gap, CY - plate), (cx - gap, CY + plate)], color=SYMBOL))
    out.append(_poly([(cx + gap, CY - plate), (cx + gap, CY + plate)], w=5, color=SYMBOL))
    return out


def _sym_inductor(pins):
    bl, br, humps = 104, 156, 4
    out = _u_leads(pins[0], pins[1], bl, br)
    step = (br - bl) / humps
    d = f"M {bl} {CY}"
    for i in range(humps):
        d += f" A {step/2:.1f} {step/2:.1f} 0 0 1 {bl + (i+1)*step:.1f} {CY}"
    out.append(f'<path d="{d}" fill="none" stroke="{SYMBOL}" stroke-width="3"/>')
    return out


def _diode_body(a_x, c_x, zener=False, with_arrow=False):
    """Triangle a_x -> c_x with cathode bar at c_x."""
    tri = f"{a_x:.0f},{CY-15:.0f} {a_x:.0f},{CY+15:.0f} {c_x:.0f},{CY:.0f}"
    out = [f'<polygon points="{tri}" fill="{SYMBOL}" stroke="{SYMBOL}" stroke-width="2" stroke-linejoin="round"/>',
           _poly([(c_x, CY - 15), (c_x, CY + 15)], color=SYMBOL)]
    if zener:  # cathode bar gets the two little hooks
        out.append(_poly([(c_x, CY - 15), (c_x - 6, CY - 21)], color=SYMBOL))
        out.append(_poly([(c_x, CY + 15), (c_x + 6, CY + 21)], color=SYMBOL))
    if with_arrow:  # the tester draws an arrow through the body (conduction direction)
        out.append(_poly([(c_x + 4, CY), (a_x + 6, CY)], color=SYMBOL))
        out.append(_arrow((c_x + 4, CY), (a_x + 2, CY), size=16))
    return out


def _sym_diode(pins, zener=False):
    # The firmware draws the cathode number first (left, by the bar) then the anode (right); the
    # patch sends them in that order, so pins[0]=cathode, pins[1]=anode. Confirmed on hardware:
    # flipping the diode swaps the two numbers (ids 11/12 "1 3" vs 14/16 "3 1"). Draw cathode (bar)
    # on the left, anode (triangle apex) on the right: triangle points left.
    k_pin = pins[0] if pins else "K"
    a_pin = pins[1] if len(pins) > 1 else "A"
    # Square body: triangle 30 wide (apex->bar) and 30 tall, centred at x=130.
    out = _u_leads(k_pin, a_pin, 115, 145)
    out += _diode_body(145, 115, zener=zener, with_arrow=zener)
    # K/A below the pin badges so they do not overlap the leads.
    out += [_text(40, PIN_ROW + BOX / 2 + 16, "K", size=16, color=TITLE, anchor="middle"),
            _text(W - 40, PIN_ROW + BOX / 2 + 16, "A", size=16, color=TITLE, anchor="middle")]
    return out


def _sym_battery(pins):
    cx = W / 2
    out = _u_leads(pins[0], pins[1], cx - 14, cx + 14)
    out.append(_poly([(cx - 14, CY - 22), (cx - 14, CY + 22)], color=SYMBOL))          # long +
    out.append(_poly([(cx + 14, CY - 11), (cx + 14, CY + 11)], w=6, color=SYMBOL))     # short -
    out.append(_text(cx - 14, CY - 28, "+", size=16, color=SYMBOL, anchor="middle", weight="bold"))
    out.append(_text(cx + 14, CY - 28, "-", size=16, color=SYMBOL, anchor="middle", weight="bold"))
    return out


# ---------------------------------------------------------------- three-pin symbols
def _three_pin_boxes(roles, top_role, bot_role, left_role):
    """Left pin mid-height; two pins stacked on the right. Returns (svg, right lead xs)."""
    lx = 40
    rx = W - 40
    top_y, bot_y = 78, 158
    out = [
        _pin(lx, CY, roles.get(left_role, "?")),
        _pin(rx, top_y, roles.get(top_role, "?")),
        _pin(rx, bot_y, roles.get(bot_role, "?")),
    ]
    return out, lx, rx, top_y, bot_y


def _sym_bjt(roles, pnp=False):
    bar_x = 128
    out, lx, rx, top_y, bot_y = _three_pin_boxes(roles, "C", "E", "B")
    out += [_poly([(lx + BOX / 2 + 2, CY), (bar_x, CY)]),           # base lead (white)
            _poly([(bar_x, CY - 24), (bar_x, CY + 24)], color=SYMBOL)]   # base bar (green)
    c_join, e_join = (bar_x, CY - 12), (bar_x, CY + 12)
    # Collector and emitter diagonals from the base bar out to the right-side elbows.
    c_diag_end, e_diag_end = (164, CY - 24), (164, CY + 24)
    out += [_poly([c_join, c_diag_end, (164, top_y)], color=SYMBOL),
            _poly([e_join, e_diag_end, (164, bot_y)], color=SYMBOL),
            _poly([(164, top_y), (rx - BOX / 2 - 2, top_y)]),        # white lead to C box
            _poly([(164, bot_y), (rx - BOX / 2 - 2, bot_y)])]        # white lead to E box
    # Emitter arrow on the emitter diagonal: toward the base bar for PNP, away for NPN.
    if pnp:
        out.append(_arrow(e_diag_end, e_join, at=1.0, size=16))
    else:
        out.append(_arrow(e_join, e_diag_end, at=1.0, size=16))
    out += [_text(lx + BOX / 2 + 6, CY - 8, "B", size=16, color=TITLE),
            _text(164, top_y - 14, "C", size=16, color=TITLE, anchor="middle"),
            _text(164, bot_y + 20, "E", size=16, color=TITLE, anchor="middle")]
    return out


def _fet_frame(roles, p_channel, gate_arrow, top_role="D", bot_role="S"):
    """Shared FET body: gate plate, channel rail, leads to the stacked right-side boxes.
    gate_arrow: 'none' (MOSFET) or 'gate' (JFET arrow handled by the caller).
    top_role/bot_role: which of D/S sits on top (MOSFET D-top; JFET S-top)."""
    gx, chan_x = 112, 119
    out, lx, rx, top_y, bot_y = _three_pin_boxes(roles, top_role, bot_role, "G")
    out += [_poly([(lx + BOX / 2 + 2, CY), (gx, CY)]),               # gate lead (white)
            _poly([(gx, CY - 22), (gx, CY + 22)], color=SYMBOL)]     # gate plate (green)
    # channel rail and the leads out to the top and bottom boxes
    out.append(_poly([(chan_x + 6, CY - 22), (chan_x + 6, CY + 22)], color=SYMBOL))
    out += [_poly([(chan_x + 6, CY - 16), (160, CY - 16), (160, top_y)], color=SYMBOL),
            _poly([(160, top_y), (rx - BOX / 2 - 2, top_y)]),
            _poly([(chan_x + 6, CY + 16), (160, CY + 16), (160, bot_y)], color=SYMBOL),
            _poly([(160, bot_y), (rx - BOX / 2 - 2, bot_y)])]
    out += [_text(lx + BOX / 2 + 6, CY - 8, "G", size=16, color=TITLE),
            _text(160, top_y - 14, top_role, size=16, color=TITLE, anchor="middle"),
            _text(160, bot_y + 20, bot_role, size=16, color=TITLE, anchor="middle")]
    return out, gx, chan_x


def _body_diode_vert(dx, top_y, bot_y, up=True):
    """A full vertical line from top_y to bot_y at x=dx, with a diode symbol on it.
    up=True (N-channel): triangle points UP, cathode bar on top."""
    mid = (top_y + bot_y) / 2
    half, w = 11, 9  # triangle half-height, half-width
    out = [_poly([(dx, top_y), (dx, bot_y)], color=SYMBOL)]  # the vertical line D<->S
    if up:   # triangle points up, cathode bar above it
        tri = f"{dx-w},{mid+half} {dx+w},{mid+half} {dx},{mid-half}"
        bar = [(dx - w, mid - half), (dx + w, mid - half)]
    else:    # triangle points down, cathode bar below it
        tri = f"{dx-w},{mid-half} {dx+w},{mid-half} {dx},{mid+half}"
        bar = [(dx - w, mid + half), (dx + w, mid + half)]
    out.append(f'<polygon points="{tri}" fill="{SYMBOL}"/>')
    out.append(_poly(bar, color=SYMBOL))
    return out


def _sym_mosfet(roles, p_channel=False):
    # Layout, left to right: gate plate (vertical) | three channel segments | a short vertical
    # "drain-source rail" that the D (top) and S (bottom) leads tap off and that the body diode
    # sits beside. A horizontal substrate arrow points left (toward the gate) for N-channel.
    out, lx, rx, top_y, bot_y = _three_pin_boxes(roles, "D", "S", "G")
    gx = 112          # gate plate x
    seg_x = 125       # the three channel segments x
    rail_x = 138      # vertical rail the D/S leads come off
    # gate plate (green) + a single straight horizontal gate lead meeting the plate at its BOTTOM
    # end (a clean 90 degree corner).
    out += [_poly([(gx, CY - 22), (gx, CY + 22)], color=SYMBOL),
            _poly([(lx + BOX / 2 + 2, CY + 22), (gx, CY + 22)])]
    # three channel segments
    for yc in (CY - 16, CY, CY + 16):
        out.append(_poly([(seg_x, yc - 6), (seg_x, yc + 6)], color=SYMBOL))
    # D lead comes off the TOP channel segment; S lead comes off the middle rail (which is tied
    # only to S). The substrate arrow sits on that rail.
    out += [_poly([(seg_x, CY - 16), (160, CY - 16), (160, top_y)], color=SYMBOL),   # D from top seg
            _poly([(160, top_y), (rx - BOX / 2 - 2, top_y)]),
            _poly([(seg_x, CY + 16), (160, CY + 16), (160, bot_y)], color=SYMBOL),    # S from bottom seg
            _poly([(160, bot_y), (rx - BOX / 2 - 2, bot_y)]),
            _poly([(rail_x, CY), (rail_x, CY + 16)], color=SYMBOL)]                   # arrow rail down to S lead
    # substrate arrow: horizontal, from the rail toward the gate (left) for N, away for P
    if p_channel:
        out.append(_arrow((seg_x, CY), (rail_x, CY), at=1.0, size=16))       # points right
    else:
        out.append(_arrow((rail_x, CY), (seg_x, CY), at=1.0, size=16))       # points left
    # body diode on the vertical line joining the two right leads (D top, S bottom)
    out += _body_diode_vert(dx=192, top_y=top_y, bot_y=bot_y, up=not p_channel)
    # labels
    out += [_text(lx + BOX / 2 + 6, CY - 8, "G", size=16, color=TITLE),
            _text(160, top_y - 14, "D", size=16, color=TITLE, anchor="middle"),
            _text(160, bot_y + 20, "S", size=16, color=TITLE, anchor="middle")]
    return out


def _sym_jfet(roles, p_channel=False):
    # FNIRSI JFET symbol: ONE vertical channel bar. Gate enters from the left on a horizontal
    # lead carrying a small arrow (toward the channel for N, away for P). Source on top,
    # Drain on bottom, both tapped off the single bar. Pins/leads are white, symbol green.
    out, lx, rx, top_y, bot_y = _three_pin_boxes(roles, "S", "D", "G")
    bar_x = 132                      # the single vertical channel bar
    gy = CY                          # gate lead height
    out += [
        _poly([(bar_x, CY - 24), (bar_x, CY + 24)], color=SYMBOL),            # the one channel bar
        _poly([(lx + BOX / 2 + 2, gy), (bar_x, gy)]),                         # gate lead (white)
        _poly([(bar_x, CY - 16), (176, CY - 16), (176, top_y)], color=SYMBOL),  # to Source (top)
        _poly([(176, top_y), (rx - BOX / 2 - 2, top_y)]),
        _poly([(bar_x, CY + 16), (176, CY + 16), (176, bot_y)], color=SYMBOL),  # to Drain (bottom)
        _poly([(176, bot_y), (rx - BOX / 2 - 2, bot_y)]),
    ]
    # Gate arrow sitting ON the horizontal gate lead, pointing toward the channel (N) / away (P).
    tip = bar_x - 4
    if p_channel:
        out.append(_arrow((tip, gy), (tip - 22, gy), at=1.0, size=16))  # away from channel (left)
    else:
        out.append(_arrow((tip - 22, gy), (tip, gy), at=1.0, size=16))  # toward channel (right)
    out += [_text(lx + BOX / 2 + 6, CY - 8, "G", size=16, color=TITLE),
            _text(176, top_y - 14, "S", size=16, color=TITLE, anchor="middle"),
            _text(176, bot_y + 20, "D", size=16, color=TITLE, anchor="middle")]
    return out


def _body_diode(dx, top_y, bot_y, up=True, tap_top=True):
    """Body diode on a vertical line at x=dx, tapping the source lead (bot_y) and, when
    tap_top is True, the drain lead (top_y). up=True: triangle points up, cathode bar at
    the top (N-channel: conducts S->D). On the FNIRSI N-E-MOS screen the diode line joins
    S at the bottom but NOT D at the top, so tap_top=False there."""
    mid = (top_y + bot_y) / 2
    half, w = 9, 8  # triangle half-height and half-width
    if tap_top:
        out = [_poly([(160, top_y), (dx, top_y), (dx, bot_y), (160, bot_y)], color=SYMBOL)]
    else:
        out = [_poly([(dx, top_y), (dx, bot_y), (160, bot_y)], color=SYMBOL)]  # bottom (S) only
    if up:  # anode bottom, cathode bar on top
        tri = f"{dx-w},{mid+half} {dx+w},{mid+half} {dx},{mid-half}"
        bar = [(dx - w, mid - half), (dx + w, mid - half)]
    else:   # anode top, cathode bar at bottom
        tri = f"{dx-w},{mid-half} {dx+w},{mid-half} {dx},{mid+half}"
        bar = [(dx - w, mid + half), (dx + w, mid + half)]
    out.append(f'<polygon points="{tri}" fill="{SYMBOL}"/>')
    out.append(_poly(bar, color=SYMBOL))
    return out


def _sym_thyristor(pins, roles, triac=False):
    a_x, c_x = 108, 152
    out = _u_leads(pins[0] if pins else "A", pins[1] if len(pins) > 1 else "K", a_x, c_x)
    out += _diode_body(a_x, c_x)
    if triac:
        out += [f'<polygon points="{c_x:.0f},{CY-15:.0f} {c_x:.0f},{CY+15:.0f} {a_x:.0f},{CY:.0f}" '
                f'fill="{SYMBOL}" stroke="{SYMBOL}" stroke-width="2"/>']
    # gate: from the cathode bar down to a third pin box
    gate = roles.get("G") or (pins[2] if len(pins) > 2 else "G")
    out.append(_poly([(c_x, CY + 15), (c_x, PIN_ROW - BOX / 2 - 2)], color=SYMBOL))
    out.append(_pin(c_x, PIN_ROW, gate))
    out.append(_text(c_x + BOX / 2 + 4, PIN_ROW + 4, "G", size=16, color=TITLE))
    out += [_text(40, PIN_ROW - BOX / 2 - 8, "A1" if triac else "A", size=16, color=TITLE, anchor="middle"),
            _text(W - 40, PIN_ROW - BOX / 2 - 8, "A2" if triac else "K", size=16, color=TITLE, anchor="middle")]
    return out


def _sym_generic(pins):
    out = [f'<rect x="104" y="{CY-22}" width="52" height="44" rx="4" fill="none" '
           f'stroke="{SYMBOL}" stroke-width="3"/>']
    if len(pins) >= 2:
        out = _u_leads(pins[0], pins[1], 104, 156) + out
    return out


# ---------------------------------------------------------------- dispatch
def _pins_list(m):
    return [p for p in str(m.get("pins", "")).split() if p]


def _pin_roles(m):
    """Map role letter -> pin number from the pins string.

    The tester sends roles and numbers as separate space-delimited tokens,
    e.g. "G 3 S 2 D 1" (a letter token followed by its number token). Also
    accept the glued form "G3 S2 D1" for robustness.
    """
    toks = _pins_list(m)
    roles = {}
    i = 0
    while i < len(toks):
        tok = toks[i]
        if len(tok) >= 2 and tok[0].isalpha() and tok[1:].isdigit():  # glued "G3"
            roles[tok[0]] = tok[1:]
            i += 1
        elif tok.isalpha() and len(tok) == 1 and i + 1 < len(toks) and toks[i + 1].isdigit():
            roles[tok] = toks[i + 1]  # split "G" "3"
            i += 2
        else:
            i += 1
    return roles


def symbol_for(m):
    """Return (list of svg elements, subtitle or None)."""
    t = m["type"].lower()
    pins = _pins_list(m)
    roles = _pin_roles(m)
    style = m.get("_style", "iec")
    if "resistance" in t:
        return _sym_resistor(style, pins[:2] or ["1", "2"]), None
    if "capacit" in t:
        return _sym_capacitor(pins[:2] or ["1", "2"]), None
    if "inductor" in t:
        return _sym_inductor(pins[:2] or ["1", "2"]), None
    if "voltage regula" in t or "zener" in t:
        return _sym_diode(pins[:2] or ["A", "K"], zener=True), None
    if "diode" in t:
        return _sym_diode(pins[:2] or ["A", "K"]), None
    if "npn" in t:
        return _sym_bjt(roles, pnp=False), None
    if "pnp" in t:
        return _sym_bjt(roles, pnp=True), None
    if "jeft" in t or "jfet" in t:
        return _sym_jfet(roles, p_channel="p-" in t), None
    if "mos" in t or "field-effect" in t:
        return _sym_mosfet(roles, p_channel="p-" in t), None
    if "thyristor" in t:
        return _sym_thyristor(pins, roles, triac="both" in t), None
    if "battery" in t:
        return _sym_battery(pins[:2] or ["1", "2"]), None
    return _sym_generic(pins), None


# ---------------------------------------------------------------- card
def default_style():
    """IEEE (zigzag resistor) for US/Canada locales, IEC (rectangle) elsewhere."""
    import locale
    try:
        tag = (locale.getlocale()[0] or "").replace("_", "-").lower()
    except Exception:
        tag = ""
    return "ieee" if tag.endswith("-us") or tag.endswith("-ca") else "iec"


def render_card(m, style=None):
    """Return an SVG string: the component symbol, numbered pins, title and values.

    style: "iec" (rectangle resistor, the tester's own style), "ieee" (zigzag resistor),
    or None to choose from the system locale.
    """
    if style not in ("iec", "ieee"):
        style = default_style()
    m = {**m, "_style": style}
    fields = m.get("fields", [])
    n = len(fields) if not m.get("error") else 1
    height = 196 + 22 * max(1, n)
    body, subtitle = symbol_for(m)

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{height}" '
           f'viewBox="0 0 {W} {height}" font-family="{MONO}">',
           f'<rect width="{W}" height="{height}" fill="{BG}"/>',
           _text(W / 2, 28, m.get("type", "?"), size=16, color=TITLE, anchor="middle")]
    if subtitle:
        out.append(_text(W / 2, 46, subtitle, size=12, color=TITLE, anchor="middle"))
    out += body

    y = height - 22 * n - 6
    if m.get("error"):
        out.append(_text(20, y + 16, "Unknown/No Component", size=14, color=RED))
    else:
        for f in fields:
            unit = f" {f['unit']}" if f.get("unit") else ""
            out.append(_text(20, y + 16, f"{f['label']}:{f['text']}{unit}", size=15, color=VALUE))
            y += 22
    out.append("</svg>")
    return "\n".join(out)
