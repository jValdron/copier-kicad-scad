#!/usr/bin/env python3
"""Lay a board's home-fab masks out on print-ready pages, 1:1.

Usage: fabsheets.py BOARD.kicad_pcb SVG_DIR DRILL.drl OUT_PREFIX [--paper letter|a4]

SVG_DIR holds one full-page `kicad-cli pcb export svg` plot per layer, named
after the layer (B_Cu.svg, F_Silkscreen.svg, B_Mask.svg, ...), each with
Edge.Cuts, F.* layers plotted with --mirror, B.* without (as `make fab` does).
Writes, one SVG per page:

    OUT_PREFIX-transfer-<n>.svg      toner transfer paper: copper and
                                     silkscreen, a cut template, a ruler
    OUT_PREFIX-transparency-<n>.svg  laser transparency: solder masks and a
                                     drill map: a symbol per hole size
    OUT_PREFIX-steps-<n>.svg         plain paper: the making-it checklist for
                                     this board (faces, sizes, drills), with
                                     blanks to log the settings that worked

A sheet whose pieces don't fit across a portrait page is laid out on a
landscape page (CUPS turns it onto the paper when printing). Every layer that's needed comes once; a spare copy of each is added while it
still fits on the last page. Each piece goes printed side down on its own
face of the board, like the single-layer PDFs.

Managed by the copier-kicad-scad template: `copier update` overwrites this file.
"""
import argparse
import re
import textwrap
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kicad2scad import read_board  # noqa: E402

PAPER = {"letter": (215.9, 279.4), "a4": (210.0, 297.0)}
MARGIN = 15        # mm: page edge to content (printers can't print the edge)
GAP = 6            # mm between pieces
TITLE = 6          # mm: caption above each piece
HEADER = 24        # mm: page heading with three lines of notes; 4.5 more per extra line
FOOTER = 14        # mm: ruler at the bottom
RULER = 100        # mm: length of the scale check
FONT = "DejaVu Sans, Helvetica, Arial, sans-serif"

FACE = {"F": "top", "B": "bottom"}
KIND = {"Cu": "COPPER", "Silkscreen": "SILKSCREEN", "Mask": "SOLDER MASK"}


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=3.0, bold=False, anchor="start"):
    w = ' font-weight="bold"' if bold else ""
    return (f'<text x="{x:.2f}" y="{y:.2f}" font-family="{FONT}" font-size="{size}"{w} '
            f'text-anchor="{anchor}" fill="#000">{esc(s)}</text>')


class Piece:
    def __init__(self, title, w, h, body):
        self.title, self.w, self.h, self.body = title, w, h, body   # body(x, y) -> svg

    def svg(self, x, y):
        return text(x, y + TITLE - 2, self.title, 3.2, bold=True) + self.body(x, y + TITLE)


PIN = 1.0          # mm: pilot hole drilled at each mounting hole's cross, for a pin
                   # that lines every sheet up (see reg_mark)


def reg_mark(cx, cy, d, inside=False):
    """Registration mark on a mounting hole: a cross through its centre (drill
    the pilot where the arms meet, or centre a pin on it) and the hole's circle.
    inside: the cross stays within the circle (silkscreen: no toner on the board
    around the hole)."""
    r = d / 2
    arm = r if inside else r + 2.0
    st = 'fill="none" stroke="#000" stroke-width="0.15"'
    return (f'<path d="M{cx - arm:.3f} {cy:.3f}h{2 * arm:.3f}M{cx:.3f} {cy - arm:.3f}v{2 * arm:.3f}" {st}/>'
            f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{r:.3f}" {st}/>')


def hole_marks(board, mirrored, inside=False):
    """reg_mark()s on the board's mounting holes, in a piece's own frame
    (top-left of the board's bounding box; mirrored for F.* layers)."""
    w, h = board["size"]

    def draw(x, y):
        return "".join(reg_mark(x + (w - hx if mirrored else hx), y + h - hy, d, inside) for (hx, hy), d, _ in board["holes"])
    return draw


WING_ANGLES = (0, 120, 240)   # degrees, SVG frame (0 = right, 90 = down): three tabs, compact enough
                              # for two pieces side by side on letter and A4
WING_L = 12        # mm past the board edge: wraps round the edge with room for tape
WING_W = 12        # mm wide
WING_CUT = 1.0     # mm: the cut line runs this far outside the wing, so the wing
                   # itself carries no toner (folded over, it faces the other face)


def ray_hit(poly, o, d):
    """Farthest distance t > 0 at which the ray o + t*d crosses polygon poly."""
    best = None
    for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1]):
        ex, ey = bx - ax, by - ay
        den = d[0] * ey - d[1] * ex
        if abs(den) < 1e-12:
            continue
        qx, qy = ax - o[0], ay - o[1]
        t = (qx * ey - qy * ex) / den
        u = (qx * d[1] - qy * d[0]) / den
        if t > 0 and -1e-9 <= u <= 1 + 1e-9 and (best is None or t > best):
            best = t
    return best


def wing_paths(board, mirrored):
    """Cut lines of the wings, in the piece's frame (top-left of the board's
    bounding box): [[(x, y), ...]], each from the outline out and back to it."""
    import math
    w, h = board["size"]
    poly = [((w - px) if mirrored else px, h - py) for px, py in board["outline"]]
    c = (w / 2, h / 2)
    out = []
    for a in WING_ANGLES:
        d = (math.cos(math.radians(a)), math.sin(math.radians(a)))
        n = (-d[1], d[0])
        tip = ray_hit(poly, c, d) + WING_L + WING_CUT
        pts = []
        for side in (-1, 1):
            k = side * (WING_W / 2 + WING_CUT)
            o = (c[0] + n[0] * k, c[1] + n[1] * k)
            root = ray_hit(poly, o, d)
            if root is None or root > tip:
                raise ValueError(f"wing at {a} degrees misses the board outline")
            pts.append([(o[0] + d[0] * t, o[1] + d[1] * t) for t in (root, tip)])
        out.append(pts[0] + pts[1][::-1])
    return out


def winged(piece, board, mirrored):
    """The piece with WING_ANGLES tabs round it (cut lines only, dashed), to
    fold over the edge and tape on the other face, clear of the heat."""
    paths = wing_paths(board, mirrored)
    xs = [0, piece.w] + [x for p in paths for x, _ in p]
    ys = [0, piece.h] + [y for p in paths for _, y in p]
    ox, oy = -min(xs), -min(ys)
    st = 'fill="none" stroke="#000" stroke-width="0.15" stroke-dasharray="1 1"'

    def draw(x, y):
        s = piece.body(x + ox, y + oy)
        for p in paths:
            s += f'<path d="M' + " L".join(f"{x + ox + px:.3f} {y + oy + py:.3f}" for px, py in p) + f'" {st}/>'
        return s
    return Piece(piece.title, max(xs) + ox, max(ys) + oy, draw)


PIN_DOT = 0.6      # mm: the dot to pierce on a solder mask, for a pin into the pilot


def pin_dots(board, mirrored):
    """A white dot (thin black ring) on each mounting hole's centre, in a
    piece's own frame: pierce it and pin the transparency into the pilot.
    It shows on the black of a pad opening and on clear film alike."""
    w, h = board["size"]

    def draw(x, y):
        return "".join(f'<circle cx="{x + (w - hx if mirrored else hx):.3f}" cy="{y + h - hy:.3f}" r="{PIN_DOT / 2:.3f}" '
                       f'fill="#fff" stroke="#000" stroke-width="0.1"/>' for (hx, hy), _, _ in board["holes"])
    return draw


def layer_piece(svg_path, crop, mirrored, title, marks=None):
    """A KiCad plot cropped to the board's bounding box, at 1:1, with
    marks(x, y) drawn over it if given."""
    s = svg_path.read_text()
    page_w = float(re.search(r'viewBox="\s*[-\d.]+\s+[-\d.]+\s+([\d.]+)', s).group(1))
    body = s[s.index(">", s.index("<svg")) + 1: s.rindex("</svg>")]
    body = re.sub(r"<title>.*?</title>|<desc>.*?</desc>", "", body, flags=re.S)
    x0, y0, w, h = crop
    if mirrored:               # kicad-cli mirrors about the page's vertical centre line
        x0 = page_w - x0 - w

    def draw(x, y):
        return (f'<svg x="{x:.3f}" y="{y:.3f}" width="{w:.4f}" height="{h:.4f}" '
                f'viewBox="{x0:.4f} {y0:.4f} {w:.4f} {h:.4f}" overflow="visible">{body}</svg>'
                + (marks(x, y) if marks else ""))
    return Piece(title, w, h, draw)


def read_drill(path):
    """Excellon from kicad-cli (metric, decimal, absolute): [(x, y, d, slot)]
    in KiCad coordinates (Y down; the file has Y up). x, y is the centre;
    slot is None for a hole, ((x1, y1), (x2, y2)) for a routed slot (G85)."""
    tools, holes, cur = {}, [], None
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if m := re.match(r"T(\d+)C([\d.]+)", line):
            tools[m[1]] = float(m[2])
        elif m := re.fullmatch(r"T(\d+)", line):
            cur = tools.get(m[1])
        elif (m := re.match(r"X(-?[\d.]+)Y(-?[\d.]+)(?:G85X(-?[\d.]+)Y(-?[\d.]+))?", line)) and cur:
            a = (float(m[1]), -float(m[2]))
            if m[3]:
                b = (float(m[3]), -float(m[4]))
                holes.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, cur, (a, b)))
            else:
                holes.append((*a, cur, None))
    return holes


def outline_path(board, x, y):
    """Board outline (board frame, Y up) as an SVG path at (x, y) top-left."""
    h = board["size"][1]
    loops = [board["outline"]] + board["cutouts"]
    return "".join("M" + " L".join(f"{x + px:.3f} {y + h - py:.3f}" for px, py in loop) + "Z" for loop in loops)


def is_round(board):
    """The outline is a circle centred on its bounding box (tolerance 0.05 mm)."""
    w, h = board["size"]
    r = [((px - w / 2) ** 2 + (py - h / 2) ** 2) ** 0.5 for px, py in board["outline"]]
    return abs(w - h) < 0.05 and max(r) - min(r) < 0.05


def cut_piece(board):
    w, h = board["size"]
    round_ = is_round(board)

    def draw(x, y):
        s = f'<path d="{outline_path(board, x, y)}" fill="none" stroke="#000" stroke-width="0.2"/>'
        s += hole_marks(board, False)(x, y)
        if round_:          # pivot: a nail through a pilot here, spin the blank to cut it round
            s += reg_mark(x + w / 2, y + h / 2, PIN)
            s += text(x + w / 2, y + h / 2 + 8, f"Ø{w:g} mm: spin on the centre", 3.0, anchor="middle")
        else:
            s += text(x + w / 2, y + h / 2, f"{w:g} x {h:g} mm", 3.0, anchor="middle")
        return s
    return Piece("CUT TEMPLATE" + (" (on the top face)" if board["holes"] else ""), w, h, draw)


MARK = 1.4         # mm: drill-map symbol size (KiCad's map uses the same idea)


def mark(i, cx, cy, r=MARK / 2):
    """Drill-map symbol number i at (cx, cy): one per hole size, like KiCad's
    drill map (x, o, +, square, diamond, ...). Each marks the centre."""
    st = 'fill="none" stroke="#000" stroke-width="0.15"'
    dot = f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="0.12" fill="#000"/>'
    x = f'<path d="M{cx - r:.3f} {cy - r:.3f}l{2 * r:.3f} {2 * r:.3f}M{cx - r:.3f} {cy + r:.3f}l{2 * r:.3f} {-2 * r:.3f}" {st}/>'
    plus = f'<path d="M{cx - r:.3f} {cy:.3f}h{2 * r:.3f}M{cx:.3f} {cy - r:.3f}v{2 * r:.3f}" {st}/>'
    circle = f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{r:.3f}" {st}/>'
    square = f'<rect x="{cx - r * 0.8:.3f}" y="{cy - r * 0.8:.3f}" width="{1.6 * r:.3f}" height="{1.6 * r:.3f}" {st}/>'
    diamond = f'<path d="M{cx:.3f} {cy - r:.3f}L{cx + r:.3f} {cy:.3f}L{cx:.3f} {cy + r:.3f}L{cx - r:.3f} {cy:.3f}Z" {st}/>'
    tri = (f'<path d="M{cx:.3f} {cy - r:.3f}L{cx + 0.87 * r:.3f} {cy + 0.5 * r:.3f}'
           f'L{cx - 0.87 * r:.3f} {cy + 0.5 * r:.3f}Z" {st}/>')
    shapes = [x, circle + dot, plus, square + dot, diamond + dot, tri + dot, circle + x, square + plus, diamond + plus]
    return shapes[i % len(shapes)] + (circle if i >= len(shapes) else "")


def drill_piece(board, crop, holes, sizes):
    """Drill map at 1:1: a symbol per hole size (see the legend), and holes
    bigger than the symbol also drawn at their real size."""
    x0, y0, w, h = crop
    index = {d: i for i, d in enumerate(sorted(sizes))}

    def draw(x, y):
        s = f'<path d="{outline_path(board, x, y)}" fill="none" stroke="#000" stroke-width="0.15"/>'
        for hx, hy, d, slot in holes:
            cx, cy = x + hx - x0, y + hy - y0
            s += mark(index[d], cx, cy)
            if slot:
                (ax, ay), (bx, by) = slot
                s += (f'<path d="M{x + ax - x0:.3f} {y + ay - y0:.3f}L{x + bx - x0:.3f} {y + by - y0:.3f}" '
                      f'stroke="#000" stroke-width="{d:.3f}" stroke-linecap="round" stroke-opacity="0.25"/>')
            elif d > MARK:
                s += f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{d / 2:.3f}" fill="none" stroke="#000" stroke-width="0.12"/>'
        return s
    return Piece("DRILL MAP (bottom face)", w, h, draw)


def legend_piece(sizes, slots, mounting, w=70):
    """Hole sizes with their drill-map symbols."""
    lines = ["", "Etched pads have a centre dot:", "drill from the copper side."]

    def draw(x, y):
        s = ""
        for i, (d, n) in enumerate(sorted(sizes.items())):
            s += mark(i, x + 1.5, y + 3 + 5 * i)
            s += text(x + 5, y + 4 + 5 * i, f"{d:.2f} mm  x {n}" + (f" ({slots[d]} slots, shaded)" if slots.get(d) else "")
                     + ("  (mounting)" if d in mounting else ""), 3.0)
        y += 5 * len(sizes)
        return s + "".join(text(x, y + 4 + 5 * i, t, 3.0) for i, t in enumerate(lines))
    return Piece("DRILL SIZES", w, 5 * (len(sizes) + len(lines)) + 2, draw)


def ruler(x, y):
    s = f'<rect x="{x}" y="{y}" width="{RULER}" height="1.5" fill="#000"/>'
    for i in range(0, RULER + 1, 10):
        s += f'<rect x="{x + i - 0.15:.2f}" y="{y - 2}" width="0.3" height="2" fill="#000"/>'
    return s + text(x + RULER + 3, y + 1.5, f"{RULER} mm: measure before using the print", 2.8)


def layout(required, spares, paper, header=HEADER):
    """Flow the pieces into rows and pages; spares only fill the last page."""
    pw, ph = paper
    right, bottom = pw - MARGIN, ph - MARGIN - FOOTER
    pages, cur = [], []
    x, y, row_h = MARGIN, MARGIN + header, 0

    def fits(p):
        nonlocal x, y, row_h
        nx, ny, nrow = x, y, row_h
        if nx > MARGIN and nx + p.w > right:
            nx, ny, nrow = MARGIN, ny + nrow + GAP, 0
        if ny + TITLE + p.h > bottom:
            return None
        return nx, ny, max(nrow, TITLE + p.h)

    for p in required:
        if p.w > pw - 2 * MARGIN or TITLE + p.h > bottom - MARGIN - header:
            raise ValueError(f"{p.title}: {p.w:g} x {p.h:g} mm doesn't fit on the page")
        pos = fits(p)
        if pos is None:
            pages.append(cur)
            cur, x, y, row_h = [], MARGIN, MARGIN + header, 0
            pos = fits(p)
        x, y, row_h = pos[0], pos[1], pos[2]
        cur.append(p.svg(x, y))
        x += p.w + GAP
    for p in spares:
        pos = fits(p)
        if pos is None:
            break
        x, y, row_h = pos
        cur.append(p.svg(x, y))
        x += p.w + GAP
    return pages + [cur]


def page_svg(paper, heading, notes, content):
    pw, ph = paper
    head = text(MARGIN, MARGIN + 5, heading, 4.5, bold=True)
    head += "".join(text(MARGIN, MARGIN + 11 + 4.5 * i, s, 2.8) for i, s in enumerate(notes))
    body = (f'<rect width="{pw}" height="{ph}" fill="#fff"/>\n{head}\n' + "\n".join(content)
            + f"\n{ruler(MARGIN, ph - MARGIN - 4)}\n")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{pw}mm" height="{ph}mm" viewBox="0 0 {pw} {ph}">\n'
            + body + "</svg>\n")


# --- the checklist ----------------------------------------------------------

def faces(sides):
    names = [FACE[x] for x in "FB" if x in sides]
    return " and ".join(names) + (" faces" if len(names) > 1 else " face")


def steps(board, layers, sizes):
    """The checklist as blocks: ("h", title), ("p", text), ("c", item)."""
    w, h = board["size"]
    cu = {l[0] for l in layers if l.endswith("_Cu")}
    mask = {l[0] for l in layers if l.endswith("_Mask")}
    silk = {l[0] for l in layers if l.endswith("_Silkscreen")}
    one = len(cu) == 1
    nh = len(board["holes"])
    round_ = is_round(board)
    pin = f"pinned through the {nh} mounting holes" if nh >= 2 else "lined up with the edges"
    b = [("p", (f"Ø{w:g}" if round_ else f"{w:g} x {h:g}") + f" mm. Copper on the {faces(cu)}"
               + (f", mask on the {faces(mask)}" if mask else "")
               + (f", silkscreen on the {faces(silk)}" if silk else "")
               + f". Every piece goes printed side DOWN on its own face, {pin}.")]

    b += [("h", "Print and cut")]
    b += [("c", "Transfer sheet on transfer paper" + ("; transparency (stack its two masks)" if mask else "")
               + ". Darkest toner, scaling off")]
    b += [("c", f"Ruler 100 mm: ____  Cut template {w:g} x {h:g}: ____ x ____  (short: lp -o print-scaling=none, "
                "or scale 100 / measured %)")]
    if round_:
        b += [("c", f"Tape the cut template on the blank's top face, printed side up; drill a {PIN:g} mm pilot at each cross "
                    "(the centre one stays in the board: it must miss tracks)")]
        b += [("c", f"Cut it round, Ø{w:g}: nail through the centre pilot into scrap wood, spin the blank against "
                    "a fixed knife or scriber (or rough-cut and sand to the line, spinning). Sand the copper bright, "
                    "wipe with acetone; edges only from now on")]
    else:
        b += [("c", f"Cut the board to {w:g} x {h:g} mm, file the edges square. Sand the copper bright, "
                    "wipe with acetone; edges only from now on")]
        if nh >= 2:
            b += [("c", f"Tape the cut template on the top face, printed side up; drill a {PIN:g} mm pilot at each cross")]
    if nh >= 2:
        b += [("c", f"Line up every sheet on pins (needles, {PIN:g} mm bits) through its hole centres into the pilots")]

    b += [("h", "Copper")]
    b += [("c", f"Copper on the {faces(cu)}, wings taped on the other face: heat press ~180 °C, 60-90 s, firm. Used: ____ °C ____ s")]
    b += [("c", "Cool, peel (or soak and rub off). Fix pinholes and breaks with a marker"
               + ("; leave the other face bare (it etches off)" if one else ""))]
    b += [("c", "Etch: 2 parts 3 % peroxide : 1 part muriatic acid, acid into peroxide; gloves, glasses, air. "
                "Rock until clear. Time: ____ min")]
    b += [("c", "Rinse, strip the toner with acetone, check traces for breaks and shorts. "
                "Etchant: keep it (loose cap), never down the drain")]

    if mask:
        b += [("h", "Solder mask")]
        b += [("c", f"Thin ink layer on the {faces(mask)}, stacked masks on top"
                    + (", pinned through the dots" if nh >= 2 else "") + ", press flat. UV: ____ min")]
        b += [("c", "Wash the uncured ink off the pads; post-cure: ____ min")]

    late = silk and nh >= 2              # mounting holes stay pilots: the silkscreen is pinned through them
    mount = sorted({d for _, d, _ in board["holes"]})
    if sizes:
        b += [("h", "Drill")]
        b += [("c", "From the copper side over scrap wood, smallest first: "
                    + ", ".join(f"{d:.2f} x {n}" for d, n in sorted(sizes.items())) + " mm. Deburr"
                    + ("; mounting holes: pilots only, for now" if late else ""))]

    if silk:
        b += [("h", "Silkscreen")]
        b += [("c", f"On the {faces(silk)}, "
                    + ("pinned through the mounting-hole pilots" if late else "lined up with the edges and holes")
                    + "; press as above"
                    + (". Then open the mounting holes to " + ", ".join(f"{d:.2f}" for d in mount) + " mm" if late else "")
                    + ". Optional clear coat")]

    b += [("h", "Assemble")]
    b += [("c", "No short between the rails and GND (multimeter), before and after soldering")]
    b += [("c", "Lowest parts first; check diode, capacitor and connector orientation. First power-up current-limited")]
    b += [("h", "Notes")] + [("p", "_" * 95)] * 3
    return b


def steps_pages(blocks, paper, heading):
    pw, ph = paper
    size, line = 3.0, 4.6                      # mm: font size, line height
    cols = lambda indent: int((pw - 2 * MARGIN - indent) / (size * 0.55))
    pages, cur, y = [], [], MARGIN + 14
    bottom = ph - MARGIN - FOOTER

    def need(n):
        nonlocal cur, y
        if y + n > bottom:
            pages.append(cur)
            cur, y = [], MARGIN + 14

    for kind, body in blocks:
        if kind == "h":
            need(8 + 2 * line)                  # don't strand a heading
            y += 4
            cur.append(text(MARGIN, y + 4, body, 3.8, bold=True))
            y += 7
            continue
        indent = {"p": 0, "c": 6, "c2": 12}[kind]
        rows = textwrap.wrap(body, cols(indent)) or [""]
        need(len(rows) * line)
        if kind != "p":
            cur.append(f'<rect x="{MARGIN + indent - 5:.2f}" y="{y + 0.9:.2f}" width="3" height="3" '
                       f'fill="none" stroke="#000" stroke-width="0.25"/>')
        for r in rows:
            cur.append(text(MARGIN + indent, y + 3.6, r, size))
            y += line
        y += 0.8
    pages.append(cur)
    out = []
    for i, c in enumerate(pages, 1):
        title = heading + (f" ({i}/{len(pages)})" if len(pages) > 1 else "")
        out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{pw}mm" height="{ph}mm" viewBox="0 0 {pw} {ph}">\n'
                   f'<rect width="{pw}" height="{ph}" fill="#fff"/>\n'
                   + text(MARGIN, MARGIN + 5, title, 4.5, bold=True) + "\n" + "\n".join(c)
                   + f"\n{ruler(MARGIN, ph - MARGIN - 4)}\n</svg>\n")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("board")
    ap.add_argument("svg_dir")
    ap.add_argument("drill")
    ap.add_argument("out_prefix")
    ap.add_argument("--paper", choices=sorted(PAPER), default="letter")
    a = ap.parse_args()
    try:
        board = read_board(a.board)
        holes = read_drill(a.drill)
    except (ValueError, OSError) as e:
        sys.exit(f"fabsheets: {e}")

    name = Path(a.board).stem
    w, h = board["size"]
    crop = (board["origin"][0], board["origin"][1] - h, w, h)   # KiCad coords, Y down
    svgs = {p.stem: p for p in Path(a.svg_dir).glob("*.svg")}

    def pieces(kind, copies=1, marks=None, wings=False):
        """[(the copies needed, a spare)] per face that has this layer."""
        out = []
        for side in "FB":
            layer = f"{side}_{kind}"
            if layer in svgs:
                title = f"{KIND[kind]} ({FACE[side]} face{', mirrored' if side == 'F' else ''})"
                m = marks(board, side == "F") if marks and board["holes"] else None
                wing = (lambda p: winged(p, board, side == "F")) if wings else (lambda p: p)
                need = [wing(layer_piece(svgs[layer], crop, side == "F",
                                         title + (f" {i}/{copies}" if copies > 1 else ""), m)) for i in range(1, copies + 1)]
                out.append((need, wing(layer_piece(svgs[layer], crop, side == "F", f"{KIND[kind]} {FACE[side]}, spare", m))))
        return out

    paper = PAPER[a.paper]
    sheets = []
    try:
        transfer = pieces("Cu", wings=True) + pieces("Silkscreen", marks=lambda b, m: hole_marks(b, m, inside=True), wings=True)   # copper: the pads' drill dots do it
    except ValueError as e:
        sys.exit(f"fabsheets: {e}")
    if transfer:
        sheets.append(("transfer", f"{name}: TONER TRANSFER PAPER", [
            "Print at actual size (not fit to page), darkest toner. Check the ruler. Cut each piece out along its outline",
            "and the dashed lines round its wings (they stay blank). Each goes printed side DOWN on its own face,",
            ("pinned through the mounting-hole pilots" if len(board["holes"]) >= 2 else "lined up with the board's edges")
            + "; fold the wings round the edge and tape them on the other face. Don't mirror anything.",
            "Copper before silkscreen: toner on the other face would protect its copper from the etchant.",
        ], [p for need, _ in transfer for p in need] + [cut_piece(board)], [s for _, s in transfer]))
    masks = pieces("Mask", copies=2, marks=pin_dots)    # stacked: one layer of toner lets UV through
    if masks or holes:
        sizes = {}
        slots = {}
        for *_, d, slot in holes:
            sizes[d] = sizes.get(d, 0) + 1
            if slot:
                slots[d] = slots.get(d, 0) + 1
        mounting = {d for _, d, _ in board["holes"]}
        sheets.append(("transparency", f"{name}: LASER TRANSPARENCY", [
            "Print at actual size. Toner lets some UV through: stack masks 1/2 and 2/2 of a face, both printed",
            "side down, lined up. Black = pad openings (shaded, washed out after exposure).",
            "Lay each piece printed side DOWN on its own face"
            + (", pinned through the dots on the mounting holes (pierce them) into the pilots." if len(board["holes"]) >= 2 else "."),
        ], [p for need, _ in masks for p in need] + ([drill_piece(board, crop, holes, sizes), legend_piece(sizes, slots, mounting)] if holes else []),
            [s for _, s in masks]))

    out = Path(a.out_prefix)
    for kind in ("transfer", "transparency", "steps"):
        for old in out.parent.glob(f"{out.name}-{kind}-*.svg"):
            old.unlink()
    for kind, heading, notes, required, spares in sheets:
        for sheet in (paper, paper[::-1]):          # a board too wide for portrait: landscape
            try:
                pages = layout(required, spares, sheet, HEADER + 4.5 * max(0, len(notes) - 3))
                break
            except ValueError as e:
                err = e
        else:
            sys.exit(f"fabsheets: {err}")
        for i, content in enumerate(pages, 1):
            title = heading + (f" ({i}/{len(pages)})" if len(pages) > 1 else "")
            f = out.parent / f"{out.name}-{kind}-{i}.svg"
            f.write_text(page_svg(sheet, title, notes, content))
            print(f)
    sizes = {}
    for *_, d, _ in holes:
        sizes[d] = sizes.get(d, 0) + 1
    blocks = steps(board, list(svgs), sizes)
    for i, page in enumerate(steps_pages(blocks, paper, f"{name}: MAKING THE BOARD"), 1):
        f = out.parent / f"{out.name}-steps-{i}.svg"
        f.write_text(page)
        print(f)


if __name__ == "__main__":
    main()
