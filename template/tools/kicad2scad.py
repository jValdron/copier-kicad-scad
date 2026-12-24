#!/usr/bin/env python3
"""Generate an OpenSCAD include from a KiCad board (.kicad_pcb).

Usage: kicad2scad.py BOARD.kicad_pcb OUT.scad [--stl NAME.stl]
       kicad2scad.py --origin BOARD.kicad_pcb   (prints kicad-cli's --user-origin
                                                 for an STL in the board frame)
       kicad2scad.py --fab-layers BOARD.kicad_pcb  (prints the copper, mask and
                                                 silkscreen layers `make fab` plots)
       kicad2scad.py --gerber-layers BOARD.kicad_pcb (the layers `make gerber` plots)

Managed by the copier-kicad-scad template: `copier update` overwrites this file.

Reads the board file directly (python3 stdlib only, no KiCad install needed)
and writes the numbers an enclosure needs, in the board frame:

    origin at the lower-left corner of the Edge.Cuts bounding box,
    +X right, +Y up (KiCad's Y points down, so it is flipped),
    z = 0 on the board's bottom face, z = thickness on its top face.

Everything is prefixed with the board's file name (non-identifier characters
become "_"), so several boards can be included into one file:

    <b>_size        [w, h]  outline bounding box
    <b>_thickness   board thickness
    <b>_outline     outer Edge.Cuts loop, CCW points
    <b>_cutouts     inner Edge.Cuts loops (slots, windows)
    <b>_holes       mounting holes: [[x, y, d, ref], ...]
    <b>_parts       every footprint: [ref, value, [x, y], rotation, side,
                    [[x0, y0], [x1, y1]] courtyard bbox, height, footprint,
                    hole]
                    side is "top" or "bottom"; height is the footprint's
                    "Height" field in mm, or undef; hole is true for
                    mounting holes
    <b>_part(ref)   the <b>_parts row for one reference
    <b>_outline_2d(), <b>_board(), <b>_mock(), <b>_model()

Output is deterministic (sorted, fixed precision) so `make verify` can
compare it byte for byte.
"""
import argparse
import math
import re
import sys
from pathlib import Path

ARC_SEG_DEG = 5        # arc / circle flattening: one point every N degrees
JOIN_TOL = 0.01        # mm: segment endpoints closer than this are joined
MOCK_HEIGHT = 3        # mm: <b>_mock() box height for parts without "Height"


# --- s-expression parsing -------------------------------------------------

TOKEN = re.compile(r'\s*(?:(\()|(\))|"((?:[^"\\]|\\.)*)"|([^\s()"]+))')


class Sym(str):
    """An unquoted atom (keyword or number), as opposed to a quoted string."""


def parse(text):
    stack, cur = [], []
    pos = 0
    while True:
        m = TOKEN.match(text, pos)
        if not m or m.end() == pos:
            break
        pos = m.end()
        if m.group(1):
            stack.append(cur)
            cur = []
        elif m.group(2):
            done = cur
            cur = stack.pop()
            cur.append(done)
        elif m.group(3) is not None:
            cur.append(re.sub(r"\\(.)", r"\1", m.group(3)))
        else:
            cur.append(Sym(m.group(4)))
    if text[pos:].strip() or stack:
        raise ValueError("malformed s-expression")
    return cur[0]


def children(node, name):
    return [c for c in node[1:] if isinstance(c, list) and c and c[0] == name]


def child(node, name):
    found = children(node, name)
    return found[0] if found else None


def nums(node):
    return [float(v) for v in node[1:] if isinstance(v, Sym) and re.fullmatch(r"-?[\d.]+(e-?\d+)?", v)]


def xy(node, name):
    c = child(node, name)
    return tuple(nums(c)[:2]) if c else None


def layer_of(node):
    c = child(node, "layer")
    return c[1] if c else None


# --- geometry -------------------------------------------------------------

class Frame:
    """Footprint placement: local (x, y) -> board (x, y), KiCad coordinates."""

    def __init__(self, x=0.0, y=0.0, angle=0.0):
        self.x, self.y = x, y
        a = math.radians(angle)
        self.c, self.s = math.cos(a), math.sin(a)

    def __call__(self, p):
        px, py = p
        return (self.x + px * self.c + py * self.s, self.y - px * self.s + py * self.c)


def arc_points(start, mid, end):
    (x1, y1), (x2, y2), (x3, y3) = start, mid, end
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-12:
        return [start, end]
    ux = ((x1**2 + y1**2) * (y2 - y3) + (x2**2 + y2**2) * (y3 - y1) + (x3**2 + y3**2) * (y1 - y2)) / d
    uy = ((x1**2 + y1**2) * (x3 - x2) + (x2**2 + y2**2) * (x1 - x3) + (x3**2 + y3**2) * (x2 - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    a1, a2, a3 = (math.atan2(y - uy, x - ux) for x, y in (start, mid, end))
    # sweep from a1 to a3 in the direction that passes through a2
    ccw = (a2 - a1) % (2 * math.pi) < (a3 - a1) % (2 * math.pi)
    sweep = (a3 - a1) % (2 * math.pi) if ccw else -((a1 - a3) % (2 * math.pi))
    n = max(2, math.ceil(abs(math.degrees(sweep)) / ARC_SEG_DEG))
    pts = [(ux + r * math.cos(a1 + sweep * i / n), uy + r * math.sin(a1 + sweep * i / n)) for i in range(n + 1)]
    pts[0], pts[-1] = start, end
    return pts


def circle_points(center, r):
    n = max(8, round(360 / ARC_SEG_DEG))
    return [(center[0] + r * math.cos(2 * math.pi * i / n), center[1] + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def shape_paths(node, frame):
    """Edge.Cuts graphic -> (open paths, closed loops), in board coordinates."""
    kind = node[0].split("_", 1)[1]   # gr_line / fp_line -> line
    if kind == "line":
        return [[frame(xy(node, "start")), frame(xy(node, "end"))]], []
    if kind == "arc":
        return [[frame(p) for p in arc_points(xy(node, "start"), xy(node, "mid"), xy(node, "end"))]], []
    if kind == "rect":
        (x0, y0), (x1, y1) = xy(node, "start"), xy(node, "end")
        return [], [[frame(p) for p in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))]]
    if kind == "circle":
        c, e = xy(node, "center"), xy(node, "end")
        return [], [[frame(p) for p in circle_points(c, math.dist(c, e))]]
    if kind == "poly":
        pts = child(node, "pts")
        return [], [[frame(tuple(nums(p)[:2])) for p in children(pts, "xy")]]
    raise ValueError(f"unsupported Edge.Cuts shape: {node[0]}")


def chain(paths):
    """Join open paths end to end into closed loops."""
    loops, paths = [], [list(p) for p in paths]
    while paths:
        loop = paths.pop(0)
        while math.dist(loop[0], loop[-1]) > JOIN_TOL:
            for i, p in enumerate(paths):
                if math.dist(loop[-1], p[0]) <= JOIN_TOL:
                    loop += p[1:]
                elif math.dist(loop[-1], p[-1]) <= JOIN_TOL:
                    loop += p[-2::-1]
                else:
                    continue
                paths.pop(i)
                break
            else:
                raise ValueError(f"Edge.Cuts outline is not closed near ({loop[-1][0]:.3f}, {loop[-1][1]:.3f})")
        loops.append(loop[:-1])
    return loops


def area(loop):
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(loop, loop[1:] + loop[:1])) / 2


def bbox(points):
    xs, ys = [p[0] for p in points], [p[1] for p in points]
    return (min(xs), min(ys)), (max(xs), max(ys))


# --- board extraction -----------------------------------------------------

def read_board(path):
    pcb = parse(Path(path).read_text())
    if pcb[0] != "kicad_pcb":
        raise ValueError(f"{path}: not a KiCad board")
    general = child(pcb, "general")
    thickness = nums(child(general, "thickness"))[0] if general and child(general, "thickness") else 1.6

    edge_paths, edge_loops = [], []
    for node in pcb[1:]:
        if isinstance(node, list) and node[0].startswith("gr_") and layer_of(node) == "Edge.Cuts":
            p, l = shape_paths(node, Frame())
            edge_paths += p
            edge_loops += l

    holes, parts = [], []
    for fp in children(pcb, "footprint"):
        at = nums(child(fp, "at"))
        frame = Frame(at[0], at[1], at[2] if len(at) > 2 else 0.0)
        props = {c[1]: c[2] for c in children(fp, "property") if len(c) > 2}
        ref = props.get("Reference", "")
        lib_id = fp[1] if len(fp) > 1 and isinstance(fp[1], str) else ""
        side = "bottom" if layer_of(fp) == "B.Cu" else "top"

        courtyard, pads = [], []
        for g in fp[1:]:
            if not (isinstance(g, list) and g):
                continue
            if g[0].startswith("fp_") and layer_of(g) == "Edge.Cuts":
                p, l = shape_paths(g, frame)
                edge_paths += p
                edge_loops += l
            elif g[0].startswith("fp_") and layer_of(g) in ("F.CrtYd", "B.CrtYd"):
                p, l = shape_paths(g, frame)
                courtyard += [pt for path in p + l for pt in path]
            elif g[0] == "pad":
                pos = frame(tuple(nums(child(g, "at"))[:2]))
                size = nums(child(g, "size"))[:2]
                drill = child(g, "drill")
                d = min(n for n in nums(drill)) if drill and nums(drill) else 0.0
                pads.append((pos, size, d))
        if not courtyard and pads:
            courtyard = [(x + sx * k / 2, y + sy * k / 2) for (x, y), (sx, sy), _ in pads for k in (-1, 1)]

        is_hole = "MountingHole" in lib_id or bool(re.fullmatch(r"H\d+", ref))
        if is_hole:
            drilled = [p for p in pads if p[2] > 0]
            if drilled:
                pos, _, d = max(drilled, key=lambda p: p[2])
                holes.append((pos, d, ref))

        try:
            height = float(props.get("Height", "").replace("mm", "").strip())
        except ValueError:
            height = None
        parts.append({
            "ref": ref, "value": props.get("Value", ""), "pos": frame((0, 0)),
            "rot": (at[2] if len(at) > 2 else 0.0) % 360, "side": side,
            "courtyard": bbox(courtyard) if courtyard else None,
            "height": height, "footprint": lib_id, "hole": is_hole,
        })

    loops = edge_loops + chain(edge_paths)
    if not loops:
        raise ValueError(f"{path}: no Edge.Cuts outline")
    loops.sort(key=lambda l: -abs(area(l)))
    outline, cutouts = loops[0], loops[1:]
    (x0, y0), (x1, y1) = bbox(outline)

    def to_scad(p):   # KiCad -> board frame (flip Y)
        return (p[0] - x0, y1 - p[1])

    def ccw(loop):
        loop = [to_scad(p) for p in loop]
        return loop if area(loop) > 0 else loop[::-1]

    def scad_bbox(b):
        (a, c) = to_scad(b[0]), to_scad(b[1])
        return (min(a[0], c[0]), min(a[1], c[1])), (max(a[0], c[0]), max(a[1], c[1]))

    for p in parts:
        p["pos"] = to_scad(p["pos"])
        if p["courtyard"]:
            p["courtyard"] = scad_bbox(p["courtyard"])
    return {
        "origin": (x0, y1),
        "size": (x1 - x0, y1 - y0),
        "thickness": thickness,
        "outline": ccw(outline),
        "cutouts": [ccw(c) for c in cutouts],
        "holes": sorted(((to_scad(pos), d, ref) for pos, d, ref in holes), key=lambda h: (h[2], h[0])),
        "parts": sorted(parts, key=lambda p: (natural(p["ref"]), p["pos"])),
    }


def natural(s):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


# --- output ---------------------------------------------------------------

def f(v):
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def vec(p):
    return "[" + ", ".join(f(v) for v in p) + "]"


def q(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def points(loop, indent):
    rows = [", ".join(vec(p) for p in loop[i:i + 6]) for i in range(0, len(loop), 6)]
    return "[\n" + ",\n".join(indent + r for r in rows) + "\n" + indent[:-4] + "]"


def render(board, name, source, stl):
    b = re.sub(r"\W", "_", name)
    if b[0].isdigit():
        b = "pcb_" + b
    out = [
        f"// Generated from {source} by tools/kicad2scad.py. Do not edit: change the",
        "// board in KiCad and run `make`.",
        "//",
        "// Board frame: origin at the lower-left of the outline's bounding box, +X right,",
        "// +Y up (KiCad's -Y), z = 0 on the bottom face, z = thickness on the top face.",
        "",
        f"{b}_size = {vec(board['size'])};",
        f"{b}_thickness = {f(board['thickness'])};",
        "",
        "// Outer Edge.Cuts loop (CCW) and inner loops (slots, windows)",
        f"{b}_outline = {points(board['outline'], '    ')};",
        f"{b}_cutouts = [" + "".join(f"\n    {points(c, '        ')}," for c in board["cutouts"]) + ("\n" if board["cutouts"] else "") + "];",
        "",
        "// Mounting holes: [x, y, drill, ref]",
        f"{b}_holes = [" + "".join(f"\n    [{f(p[0])}, {f(p[1])}, {f(d)}, {q(r)}]," for p, d, r in board["holes"]) + ("\n" if board["holes"] else "") + "];",
        "",
        "// Footprints: [ref, value, [x, y], rotation, side, [[x0, y0], [x1, y1]] courtyard,",
        '//              height (footprint field "Height", mm) or undef, footprint, mounting hole?]',
        f"{b}_parts = [",
    ]
    for p in board["parts"]:
        cy = f"[{vec(p['courtyard'][0])}, {vec(p['courtyard'][1])}]" if p["courtyard"] else "undef"
        h = f(p["height"]) if p["height"] is not None else "undef"
        out.append(f"    [{q(p['ref'])}, {q(p['value'])}, {vec(p['pos'])}, {f(p['rot'])}, {q(p['side'])}, {cy}, {h}, {q(p['footprint'])}, {'true' if p['hole'] else 'false'}],")
    out += [
        "];",
        "",
        f"function {b}_part(ref) =",
        f"    let (i = search([ref], {b}_parts, 1, 0)[0])",
        f"    assert(i != [], str(\"{name}: no footprint \", ref))",
        f"    {b}_parts[i];",
        "",
        "// Board shape, including cutouts (2D)",
        f"module {b}_outline_2d() {{",
        "    difference() {",
        f"        polygon({b}_outline);",
        f"        for (c = {b}_cutouts) polygon(c);",
        "    }",
        "}",
        "",
        "// Bare board with mounting holes, z = 0 .. thickness",
        f"module {b}_board() {{",
        f"    color(\"darkgreen\") linear_extrude(height = {b}_thickness) difference() {{",
        f"        {b}_outline_2d();",
        f"        for (h = {b}_holes) translate([h[0], h[1]]) circle(d = h[2], $fn = 32);",
        "    }",
        "}",
        "",
        f"// Board plus a box over each footprint's courtyard (\"Height\" field, else {MOCK_HEIGHT} mm),",
        "// on its side of the board. Quick clearance check without 3D models.",
        f"module {b}_mock(default_height = {MOCK_HEIGHT}) {{",
        f"    {b}_board();",
        f"    for (p = {b}_parts) if (p[5] != undef && !p[8]) {{",
        "        h = p[6] == undef ? default_height : p[6];",
        "        color(\"dimgray\")",
        f"            translate([p[5][0][0], p[5][0][1], p[4] == \"top\" ? {b}_thickness : -h])",
        "            cube([p[5][1][0] - p[5][0][0], p[5][1][1] - p[5][0][1], h]);",
        "    }",
        "}",
    ]
    if stl:
        out += [
            "",
            f"// KiCad's 3D view of the board ({stl}, made by `make` with kicad-cli; not",
            "// committed). Preview / assembly only: don't build printed parts from it.",
            f"module {b}_model() {{",
            f"    color(\"darkgreen\") import({q(stl)});",
            "}",
        ]
    return "\n".join(out) + "\n"


def fab_layers(path):
    """Layers worth a mask: copper and solder mask on each side that carries
    copper (tracks, arcs, zones, SMD pads; vias mean both), silkscreen on each
    side that has parts. A board with no copper yet gets both sides, unless
    its .kicad_dru disallows tracks on F.Cu (the single-sided starter rule)."""
    pcb = parse(Path(path).read_text())
    copper, parts = set(), set()

    def add(layers):
        for l in layers:
            if l in ("F.Cu", "B.Cu"):
                copper.add(l[0])
            elif l in ("*.Cu", "F&B.Cu"):
                copper.update("FB")

    for node in pcb[1:]:
        if not (isinstance(node, list) and node):
            continue
        if node[0] in ("segment", "arc"):
            add([layer_of(node)])
        elif node[0] == "via":
            copper.update("FB")
        elif node[0] == "zone":
            add([layer_of(node)] + (child(node, "layers") or [None])[1:])
        elif node[0] == "footprint":
            parts.add("B" if layer_of(node) == "B.Cu" else "F")
            for pad in children(node, "pad"):
                if len(pad) > 2 and pad[2] == "smd":
                    add((child(pad, "layers") or [None])[1:])
    if not copper:
        dru = Path(path).with_suffix(".kicad_dru")
        single = dru.is_file() and re.search(r'\(layer "F\.Cu"\)\s*\(constraint disallow[^)]*\btrack', dru.read_text())
        copper = {"B"} if single else {"F", "B"}
    return ([f"{s}.Cu" for s in "FB" if s in copper] + [f"{s}.Mask" for s in "FB" if s in copper]
            + [f"{s}.Silkscreen" for s in "FB" if s in parts])


def gerber_layers(path):
    """Layers `make gerber` sends to a fab house: the copper `make fab` plots
    (a single-sided board stays one layer), inner copper from the board's
    layer table, then solder mask, silkscreen and paste on both sides (empty
    ones plot empty) and Edge.Cuts."""
    pcb = parse(Path(path).read_text())
    table = child(pcb, "layers") or []
    inner = sorted((c[1] for c in table[1:] if isinstance(c, list) and len(c) > 1
                    and re.fullmatch(r"In\d+\.Cu", c[1])), key=lambda l: int(l[2:-3]))
    copper = [l for l in fab_layers(path) if l.endswith(".Cu")]
    if inner:
        copper = ["F.Cu"] + inner + ["B.Cu"]
    return copper + [f"{s}.{k}" for k in ("Mask", "Silkscreen", "Paste") for s in "FB"] + ["Edge.Cuts"]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("board")
    ap.add_argument("out", nargs="?")
    ap.add_argument("--origin", action="store_true", help="print the board frame origin as kicad-cli --user-origin")
    ap.add_argument("--fab-layers", action="store_true", help="print the layers `make fab` plots (copper, mask, silkscreen)")
    ap.add_argument("--gerber-layers", action="store_true", help="print the layers `make gerber` plots (for a fab house)")
    ap.add_argument("--stl", help="file name of the kicad-cli STL export, next to OUT (adds <b>_model())")
    a = ap.parse_args()
    if a.fab_layers or a.gerber_layers:
        try:
            print(" ".join((fab_layers if a.fab_layers else gerber_layers)(a.board)))
        except (ValueError, OSError) as e:
            sys.exit(f"kicad2scad: {e}")
        return
    try:
        board = read_board(a.board)
    except (ValueError, OSError) as e:
        sys.exit(f"kicad2scad: {e}")
    if a.origin:
        print("{}x{}mm".format(*(f(v) for v in board["origin"])))
        return
    if not a.out:
        ap.error("OUT is required")
    text = render(board, Path(a.board).stem, a.board, a.stl)
    Path(a.out).write_text(text)


if __name__ == "__main__":
    main()
