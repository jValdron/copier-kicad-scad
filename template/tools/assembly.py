#!/usr/bin/env python3
"""Assembly sheet for a board: where each part goes, in soldering order.

Usage: assembly.py BOARD.kicad_pcb OUT_PREFIX [--paper letter|a4]

Writes OUT_PREFIX-assembly-<n>.svg, plain paper: an overview of the board
with every part labelled, then one numbered step per group of parts, lowest
first, each with a small drawing of the board (this step's parts in black,
pin 1 filled; earlier steps shaded; later ones dashed) and its parts by
value, with their polarity. SMD parts come before through-hole ones; parts
on the bottom are drawn as seen from below. Then the meter checks between
the power nets, and the parts that go in after them: modules on headers and
ICs in sockets.

Groups come from the reference prefix and footprint (R, D, C, Q, U, J...).
Two optional footprint fields steer it:

    Assembly_Note   a note printed after the part ("33 Ω, not 330 Ω")
    Assembly_Step   the group to put the part in instead: a group key below
                    (e.g. "connectors", "later"), or any other name, which
                    makes a step of its own, where its first part would go

Parts marked DNP are listed as not fitted; mounting holes and parts without
pads (logos) are left out. Needs only python3 (reads the board file).

Managed by the copier-kicad-scad template: `copier update` overwrites this file.
"""
import argparse
import re
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kicad2scad import Frame, child, children, layer_of, natural, nums, parse, read_board, shape_paths  # noqa: E402
from fabsheets import FONT, MARGIN, PAPER, esc, text  # noqa: E402

# --- groups ------------------------------------------------------------------
LED_POL = "Cathode (short leg, flat side) on pad 1."
# key, step title, polarity line (None: no polarity), and whether pin 1's net
# is worth naming for each part. In soldering order (lowest first).
POL_PIN1 = "Pin 1 on pad 1."
GROUPS = [
    ("wires", "Wire links", None, False),
    ("resistors", "Resistors", None, False),
    ("diodes", "Diodes", "Cathode (band) on pad 1.", True),
    ("inductors", "Inductors and ferrites", None, False),
    ("capacitors", "Capacitors", None, False),
    ("crystals", "Crystals", None, False),
    ("fuses", "Fuses and PTCs", None, False),
    ("ics", "ICs", "Pin 1 (dot or notch end) on pad 1.", True),
    ("sockets", "IC sockets", "Notch toward pad 1. The ICs go in later.", True),
    ("transistors", "Transistors", "Check the part's pinout against pad 1.", True),
    ("leds", "LEDs", LED_POL, True),
    ("switches", "Switches", None, False),
    ("electrolytics", "Electrolytic capacitors", "+ (long leg) on pad 1; the stripe on the can is −.", True),
    ("relays", "Relays", POL_PIN1, True),
    ("other", "Other parts", POL_PIN1, True),
    ("headers", "Pin headers", POL_PIN1, True),
    ("modules", "Headers for the modules",
     "Solder the header strips only, not the module: plug them onto the module as a jig to keep them square, "
     "then take it off. The module goes in after the checks.", True),
    ("connectors", "Connectors", POL_PIN1 + " Push them flat against the board before soldering.", True),
]
GROUP = {g[0]: g for g in GROUPS}
LED_MULTI = "Check the LED's pinout (flat side) against pad 1."
LATER = "later"     # Assembly_Step: fitted after the checks, no step of its own

GND_NET = re.compile(r"^(A|D|P)?GND\w*$|^VSS$|^0V$", re.I)
RAIL_NET = re.compile(r"^[+-]|^V(CC|DD|BUS|IN|BAT|SYS)\w*$|^\d+V\d*\w*$|^VBAT$", re.I)


def prefix(ref):
    return re.match(r"[A-Za-z]*", ref).group(0).upper()


def group_of(p):
    """Default group key of a part, from its reference prefix and footprint."""
    pre, fp = prefix(p["ref"]), p["footprint"]
    lib, name = (fp.split(":", 1) + [""])[:2] if ":" in fp else ("", fp)
    low = fp.lower()
    if pre == "W" or "wire" in low:
        return "wires"
    if pre in ("R", "RN", "RV"):
        return "resistors"
    if pre == "LED" or (pre == "D" and "led" in low):
        return "leds"
    if pre == "D":
        return "diodes"
    if pre in ("L", "FB"):
        return "inductors"
    if pre == "C":
        return "electrolytics" if re.search(r"CP_|_Elec|Tantal", fp) else "capacitors"
    if pre in ("Y", "X") and "crystal" in low:
        return "crystals"
    if pre == "F":
        return "fuses"
    if pre == "Q":
        return "transistors"
    if pre == "SW":
        return "switches"
    if pre == "K":
        return "relays"
    if pre in ("U", "IC", "A", "M"):
        if lib.startswith("Package_"):
            return "sockets" if "socket" in name.lower() else "ics"
        return "modules"
    if pre in ("J", "P", "CN", "X", "TB", "JP"):
        return "headers" if re.search(r"PinHeader|PinSocket", fp) else "connectors"
    return "other"


# --- board -------------------------------------------------------------------

def read_parts(path, board):
    """Parts to fit, from the board file: read_board()'s parts plus pads,
    attributes, fab-layer outline and the two Assembly_ fields."""
    pcb = parse(Path(path).read_text())
    x0, y1 = board["origin"]
    to_b = lambda p: (p[0] - x0, y1 - p[1])
    by_ref = {p["ref"]: p for p in board["parts"]}
    out = []
    for fp in children(pcb, "footprint"):
        at = nums(child(fp, "at"))
        frame = Frame(at[0], at[1], at[2] if len(at) > 2 else 0.0)
        props = {c[1]: c[2] for c in children(fp, "property") if len(c) > 2}
        ref = props.get("Reference", "")
        attr = set(child(fp, "attr")[1:]) if child(fp, "attr") else set()
        side = "B" if layer_of(fp) == "B.Cu" else "F"
        pads, body = [], []
        for g in fp[1:]:
            if not (isinstance(g, list) and g):
                continue
            if g[0] == "pad" and len(g) > 3 and g[2] != "np_thru_hole":
                a = nums(child(g, "at"))
                net = child(g, "net")
                pads.append({
                    "num": g[1], "smd": g[2] in ("smd", "connect"), "shape": str(g[3]),
                    "pos": to_b(frame(tuple(a[:2]))), "angle": a[2] if len(a) > 2 else 0.0,
                    "size": tuple(nums(child(g, "size"))[:2]),
                    "net": re.sub(r"^.*/", "", net[-1]) if net and isinstance(net[-1], str) and len(net) > 1 else "",
                })
            elif g[0] in ("fp_line", "fp_arc", "fp_rect", "fp_circle", "fp_poly") and layer_of(g) in ("F.Fab", "B.Fab"):
                o, l = shape_paths(g, frame)
                body += [[to_b(q) for q in path] for path in o] + [[to_b(q) for q in loop] + [to_b(loop[0])] for loop in l]
        base = by_ref.get(ref)
        if not base or base["hole"] or not pads or "board_only" in attr:
            continue
        p = dict(base, side=side, pads=pads, body=body, dnp="dnp" in attr or "DNP" in props,
                 smd=not any(not q["smd"] for q in pads),
                 note=props.get("Assembly_Note", "").strip(), step=props.get("Assembly_Step", "").strip())
        out.append(p)
    return out


def net1(p):
    """Pin 1's net, if it has a name worth printing."""
    one = pin1(p)
    n = one["net"] if one else ""
    return "" if not n or n.startswith(("Net-(", "unconnected-")) else n


def pin1(p):
    ones = [q for q in p["pads"] if q["num"] == "1"] or [q for q in p["pads"] if q["shape"] in ("rect", "roundrect")]
    return ones[0] if ones else None


def rails(parts):
    nets = {q["net"] for p in parts if not p["dnp"] for q in p["pads"] if q["net"]}
    gnd = sorted(n for n in nets if GND_NET.match(n))
    return gnd, sorted((n for n in nets if RAIL_NET.match(n) and n not in gnd), key=natural)


# --- steps -------------------------------------------------------------------

def plan(parts):
    """[(title, polarity, [parts], side, name pin 1's net)] in soldering order, the parts fitted
    after the checks, the DNP parts."""
    fit = [p for p in parts if not p["dnp"]]
    later, steps = [], {}
    order = {g[0]: i for i, g in enumerate(GROUPS)}
    for p in fit:
        g = group_of(p)
        want = p["step"].lower()
        if want == LATER:
            later.append(p)
            continue
        if want in GROUP:
            g = want
        key = (0 if p["smd"] else 1, p["side"],   # SMD first
               order[g], p["step"] if p["step"] and want not in GROUP else "")
        steps.setdefault(key, []).append(p)
        if g in ("modules", "sockets"):
            later.append(p)
    out = []
    both = len({p["side"] for p in fit}) > 1
    for key in sorted(steps, key=lambda k: (k[0], k[1] != "B", k[2], k[3])):
        tht, side, i, custom = key
        _, title, pol, named = GROUPS[i]
        if custom:
            title, pol = custom, None
        if pol == LED_POL and any(len(p["pads"]) > 2 for p in steps[key]):
            pol = LED_MULTI
        tags = ([] if tht else ["SMD"]) + ([f"{'bottom' if side == 'B' else 'top'} face"] if both else [])
        if tags:
            title += f" ({', '.join(tags)})"
        ps = sorted(steps[key], key=lambda p: (p["height"] if p["height"] is not None else 0, natural(p["ref"])))
        out.append((title, pol, ps, side, named))
    return out, sorted(later, key=lambda p: natural(p["ref"])), sorted((p for p in parts if p["dnp"]), key=lambda p: natural(p["ref"]))


def refs_text(refs):
    """R1, R2, R3, R5 -> R1–R3, R5."""
    out, run = [], []

    def flush():
        if len(run) > 2:
            out.append(f"{run[0][0]}–{run[-1][0]}")
        else:
            out.extend(r for r, _ in run)
        run.clear()
    for r in sorted(refs, key=natural):
        m = re.fullmatch(r"([A-Za-z]+)(\d+)", r)
        n = (m[1], int(m[2])) if m else None
        if run and n and run[-1][1] and run[-1][1][0] == n[0] and run[-1][1][1] + 1 == n[1]:
            run.append((r, n))
        else:
            flush()
            run.append((r, n))
    flush()
    return ", ".join(out)


def step_lines(ps, named_pin1):
    """Text lines of a step: one per part with its pin-1 net when its group has
    a polarity, else one per value (and one per part with a note)."""
    if named_pin1:
        return [f"{p['ref']}" + (f" {p['value']}" if p["value"] else "")
                + "".join(f": {b}" if i == 0 else f"; {b}" for i, b in enumerate(
                    ([f"pad 1 on {net1(p)}"] if net1(p) else []) + ([p["note"]] if p["note"] else [])))
                for p in sorted(ps, key=lambda p: natural(p["ref"]))]
    vals = {}
    for p in ps:
        vals.setdefault(p["value"], []).append(p["ref"])
    lines = [f"{refs_text(r)}: {v}" if v else refs_text(r) for v, r in vals.items()]
    lines += [f"{p['ref']}: {p['note']}" for p in sorted(ps, key=lambda p: natural(p["ref"])) if p["note"]]
    return lines


# --- drawing -----------------------------------------------------------------

GREY = "#999"
BADGE = 1.8        # mm: radius of a step-number badge


def pad_svg(q, place, s, mirror, fill):
    x, y = place(q["pos"])
    w, h = q["size"][0] * s, q["size"][1] * s
    a = q["angle"] if mirror else -q["angle"]
    st = f'fill="{fill}" stroke="#000" stroke-width="0.15"'
    if q["shape"] == "circle":
        return f'<circle cx="{x:.3f}" cy="{y:.3f}" r="{w / 2:.3f}" {st}/>'
    r = min(w, h) / 2 if q["shape"] == "oval" else (min(w, h) * 0.2 if q["shape"] == "roundrect" else 0)
    return (f'<rect x="{-w / 2:.3f}" y="{-h / 2:.3f}" width="{w:.3f}" height="{h:.3f}" rx="{r:.3f}" {st} '
            f'transform="translate({x:.3f} {y:.3f}) rotate({a:.2f})"/>')


def board_svg(board, parts, x, y, s, side, step_of, polar):
    """The board at (x, y) top-left, scale s, seen from side (B: from below,
    mirrored): each part's outline, pads (pin 1 filled), reference and step
    number. Through-hole parts of the other face show as pads only."""
    w, h = board["size"]
    mirror = side == "B"
    place = lambda q: (x + s * ((w - q[0]) if mirror else q[0]), y + s * (h - q[1]))
    path = lambda pts, close: "M" + " L".join(f"{a:.3f} {b:.3f}" for a, b in map(place, pts)) + ("Z" if close else "")
    out = [f'<path d="{"".join(path(l, True) for l in [board["outline"]] + board["cutouts"])}" '
           f'fill="#fff" stroke="#000" stroke-width="0.4"/>']
    for (hx, hy), d, _ in board["holes"]:
        cx, cy = place((hx, hy))
        out.append(f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{d * s / 2:.3f}" fill="none" stroke="{GREY}" stroke-width="0.25"/>')
    labels = []
    for p in parts:
        here = p["side"] == side
        if not here and p["smd"]:
            continue                  # SMD on the other face: not seen from here
        one = pin1(p)
        if here and p["courtyard"]:
            (ax, ay), (bx, by) = p["courtyard"]
            (x0, y0), (x1, y1) = place((ax, ay)), place((bx, by))
            rx, ry, rw, rh = min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)
            out.append(f'<rect x="{rx:.3f}" y="{ry:.3f}" width="{rw:.3f}" height="{rh:.3f}" fill="none" '
                       f'stroke="{GREY}" stroke-width="0.2" stroke-dasharray="1 0.7"/>')
        if here and p["body"]:
            out.append(f'<path d="{"".join(path(b, False) for b in p["body"])}" fill="none" stroke="#555" stroke-width="0.2"/>')
        for q in p["pads"]:
            out.append(pad_svg(q, place, s, mirror, ("#000" if q is one and p["ref"] in polar else "#fff") if here else "#e4e4e4"))
        if here and p["courtyard"]:
            cx, cy = (rx + rw / 2, ry + rh / 2)
            f = max(2.0, min(3.2, 0.35 * min(rw, rh), 1.4 * rw / max(1, len(p["ref"]))))
            labels.append(f'<text x="{cx:.3f}" y="{cy + f * 0.35:.3f}" font-family="{FONT}" font-size="{f:.2f}" '
                          f'font-weight="bold" text-anchor="middle" fill="#000" stroke="#fff" stroke-width="{f * 0.3:.2f}" '
                          f'paint-order="stroke">{esc(p["ref"])}</text>')
            n = step_of.get(p["ref"])
            if n:
                bx_, by_ = rx, ry
                labels.append(f'<circle cx="{bx_:.3f}" cy="{by_:.3f}" r="{BADGE:.2f}" fill="#000"/>'
                              f'<text x="{bx_:.3f}" y="{by_ + 0.85:.3f}" font-family="{FONT}" font-size="2.4" '
                              f'font-weight="bold" text-anchor="middle" fill="#fff">{n}</text>')
    return "".join(out + labels)


# --- page --------------------------------------------------------------------

SIZE = 2.8         # mm: font size of the checklist
LINE = 3.9         # mm: its line height
COL_GAP = 6        # mm between the two checklist columns
GAP = 5
MAX_SCALE = 3.0    # the board drawing's largest scale


def wrap(s, width_mm, size=SIZE):
    return textwrap.wrap(s, max(20, int(width_mm / (size * 0.53)))) or [""]


def checklist(board, parts):
    """Steps as [(number or None, title, [(line, italic)])], and the step
    number of each part (for the badges)."""
    steps, later, dnp = plan(parts)
    gnd, rail = rails(parts)
    items, step_of, polar = [], {}, set()
    for n, (title, pol, ps, side, named) in enumerate(steps, 1):
        items.append((n, title, ([(pol, True)] if pol else []) + [(l, False) for l in step_lines(ps, named)]))
        step_of.update((p["ref"], n) for p in ps)
        if named:
            polar.update(p["ref"] for p in ps)
    n = len(steps) + 1
    meter = []
    if gnd and rail:
        meter.append(("Meter, no power: no short between " + ", ".join(f"{r} and {gnd[0]}" for r in rail)
                      + (", nor between the rails." if len(rail) > 1 else "."), False))
    meter.append(("Look over every joint: no bridges, no dry joints, no pad left unsoldered. Clip the leads.", False))
    items.append((n, "Checks before power", meter))
    if later:
        lines = []
        for p in later:
            lines.append((f"{p['ref']}" + (f" {p['value']}" if p["value"] else "")
                          + (f": pin 1 to pad 1 ({net1(p)})" if net1(p) else ": pin 1 to pad 1")
                          + (f"; {p['note']}" if p["note"] else ""), False))
        items.append((n + 1, "Fit after the first power-up checks", lines))
    if dnp:
        items.append((None, "Not fitted (DNP)", [(refs_text([p["ref"] for p in dnp]), False)]))
    items.append((None, "Then", [("First power-up (current-limited), regulators, firmware and wiring: docs/ASSEMBLY.md.", False)]))
    return items, step_of, polar


def item_svg(item, x, y, width):
    """One checklist item at (x, y): its SVG and height."""
    n, title, lines = item
    out, ty = [], y
    if n is not None:
        out.append(f'<rect x="{x:.2f}" y="{ty + 0.5:.2f}" width="3" height="3" fill="none" stroke="#000" stroke-width="0.3"/>')
    head = (f"{n}. " if n is not None else "") + title
    for r in wrap(head, width - 5, 3.1):
        out.append(text(x + (5 if n is not None else 0), ty + 3.2, r, 3.1, bold=True))
        ty += LINE + 0.3
    for l, italic in lines:
        for r in wrap(l, width - 5):
            t = text(x + 5, ty + 3.0, r, SIZE)
            out.append(t.replace("<text ", '<text font-style="italic" ') if italic else t)
            ty += LINE
    return "".join(out), ty - y + 2.5


def pages(board, parts, name, paper):
    pw, ph = paper
    W = pw - 2 * MARGIN
    fit = [p for p in parts if not p["dnp"]]
    sides = sorted({p["side"] for p in fit}, key="FB".index) or ["F"]
    w, h = board["size"]
    items, step_of, polar = checklist(board, parts)
    top = MARGIN + 8
    bottom = ph - MARGIN

    intro = (f"{w:g} x {h:g} mm, {len(fit)} parts" + (" on both faces" if len(sides) > 1 else "")
             + ". Solder in the order of the numbers (lowest parts first) and tick each step. "
             "Black dots: the step a part is soldered in. Pad 1 of polarised parts is filled "
             "(the square pad on through-hole parts).")
    intro_rows = wrap(intro, W)

    # the checklist in two columns, balanced; the board gets the room above it
    colw = (W - COL_GAP) / 2
    heights = [item_svg(it, 0, 0, colw)[1] for it in items]
    total = sum(heights)
    split, acc = len(items), 0
    for i, hgt in enumerate(heights):
        if acc + hgt / 2 > total / 2:
            split = i + (1 if acc + hgt - total / 2 < total / 2 - acc else 0)
            break
        acc += hgt
    split = max(1, min(split, len(items)))
    list_h = max(sum(heights[:split]), sum(heights[split:]))

    room = bottom - top - LINE * len(intro_rows) - 2 - list_h - GAP
    if len(sides) == 1:
        lay = [(min(W / w, (room - 5) / h, MAX_SCALE), "single")]
    else:
        lay = [(min((W - GAP) / 2 / w, (room - 5) / h, MAX_SCALE), "row"),
               (min(W / w, (room - 10 - GAP) / 2 / h, MAX_SCALE), "stack")]
    s, how = max(lay)
    overflow = s < 0.5            # no room left: the board gets page 1, the list page 2
    if overflow:
        room = bottom - top - LINE * len(intro_rows) - 2
        s, how = max([(min(W / w, (room - 5) / h, MAX_SCALE), "single")] if len(sides) == 1 else
                     [(min((W - GAP) / 2 / w, (room - 5) / h, MAX_SCALE), "row"),
                      (min(W / w, (room - 10 - GAP) / 2 / h, MAX_SCALE), "stack")])

    cur, y = [], top
    for r in intro_rows:
        cur.append(text(MARGIN, y + 3.2, r, SIZE))
        y += LINE
    y += 2
    face = lambda side: "TOP FACE" if side == "F" else "BOTTOM FACE (seen from below)"
    if how == "row":
        for i, side in enumerate(sides):
            x = MARGIN + i * (W + GAP) / 2
            cur.append(text(x, y + 3.5, face(side), 3.2, bold=True))
            cur.append(board_svg(board, fit, x, y + 5, s, side, step_of, polar))
        y += 5 + h * s + GAP
    else:
        for side in sides:
            cur.append(text(MARGIN, y + 3.5, face(side) if len(sides) > 1 else "", 3.2, bold=True))
            cur.append(board_svg(board, fit, MARGIN + (W - w * s) / 2, y + 5, s, side, step_of, polar))
            y += 5 + h * s + GAP

    pg = [cur]
    if overflow:
        pg.append([])
        y = top
    for col, its in enumerate((items[:split], items[split:])):
        ty = y
        for it in its:
            svg, hgt = item_svg(it, MARGIN + col * (colw + COL_GAP), ty, colw)
            if ty + hgt > bottom:             # a list too long for one page: carry on
                pg.append([])
                ty = top
                svg, hgt = item_svg(it, MARGIN + col * (colw + COL_GAP), ty, colw)
            pg[-1].append(svg)
            ty += hgt

    out = []
    for i, c in enumerate(pg, 1):
        title = f"{name}: ASSEMBLY" + (f" ({i}/{len(pg)})" if len(pg) > 1 else "")
        out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{pw}mm" height="{ph}mm" viewBox="0 0 {pw} {ph}">\n'
                   f'<rect width="{pw}" height="{ph}" fill="#fff"/>\n'
                   + text(MARGIN, MARGIN + 5, title, 4.5, bold=True) + "\n" + "\n".join(c) + "\n</svg>\n")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("board")
    ap.add_argument("out_prefix")
    ap.add_argument("--paper", choices=sorted(PAPER), default="letter")
    a = ap.parse_args()
    try:
        board = read_board(a.board)
        parts = read_parts(a.board, board)
    except (ValueError, OSError) as e:
        sys.exit(f"assembly: {e}")
    out = Path(a.out_prefix)
    out.parent.mkdir(parents=True, exist_ok=True)
    for old in out.parent.glob(f"{out.name}-assembly-*.svg"):
        old.unlink()
    for i, page in enumerate(pages(board, parts, Path(a.board).stem, PAPER[a.paper]), 1):
        f = out.parent / f"{out.name}-assembly-{i}.svg"
        f.write_text(page)
        print(f)


if __name__ == "__main__":
    main()
