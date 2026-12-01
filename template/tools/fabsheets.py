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
                                     drill template with the hole sizes

Every layer that's needed comes once; a spare copy of each is added while it
still fits on the last page. Each piece goes printed side down on its own
face of the board, like the single-layer PDFs.

Managed by the copier-kicad-scad template: `copier update` overwrites this file.
"""
import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kicad2scad import read_board  # noqa: E402

PAPER = {"letter": (215.9, 279.4), "a4": (210.0, 297.0)}
MARGIN = 15        # mm: page edge to content (printers can't print the edge)
GAP = 6            # mm between pieces
TITLE = 6          # mm: caption above each piece
HEADER = 24        # mm: page heading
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


def layer_piece(svg_path, crop, mirrored, title):
    """A KiCad plot cropped to the board's bounding box, at 1:1."""
    s = svg_path.read_text()
    page_w = float(re.search(r'viewBox="\s*[-\d.]+\s+[-\d.]+\s+([\d.]+)', s).group(1))
    body = s[s.index(">", s.index("<svg")) + 1: s.rindex("</svg>")]
    body = re.sub(r"<title>.*?</title>|<desc>.*?</desc>", "", body, flags=re.S)
    x0, y0, w, h = crop
    if mirrored:               # kicad-cli mirrors about the page's vertical centre line
        x0 = page_w - x0 - w

    def draw(x, y):
        return (f'<svg x="{x:.3f}" y="{y:.3f}" width="{w:.4f}" height="{h:.4f}" '
                f'viewBox="{x0:.4f} {y0:.4f} {w:.4f} {h:.4f}" overflow="visible">{body}</svg>')
    return Piece(title, w, h, draw)


def read_drill(path):
    """Excellon from kicad-cli (metric, decimal, absolute): [(x, y, d)] in
    KiCad coordinates (Y down; the file has Y up)."""
    tools, holes, cur = {}, [], None
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if m := re.match(r"T(\d+)C([\d.]+)", line):
            tools[m[1]] = float(m[2])
        elif m := re.fullmatch(r"T(\d+)", line):
            cur = tools.get(m[1])
        elif (m := re.match(r"X(-?[\d.]+)Y(-?[\d.]+)", line)) and cur:
            holes.append((float(m[1]), -float(m[2]), cur))
    return holes


def outline_path(board, x, y):
    """Board outline (board frame, Y up) as an SVG path at (x, y) top-left."""
    h = board["size"][1]
    loops = [board["outline"]] + board["cutouts"]
    return "".join("M" + " L".join(f"{x + px:.3f} {y + h - py:.3f}" for px, py in loop) + "Z" for loop in loops)


def cut_piece(board):
    w, h = board["size"]

    def draw(x, y):
        s = f'<path d="{outline_path(board, x, y)}" fill="none" stroke="#000" stroke-width="0.2"/>'
        for (hx, hy), d, _ in board["holes"]:
            s += f'<circle cx="{x + hx:.3f}" cy="{y + h - hy:.3f}" r="{d / 2:.3f}" fill="none" stroke="#000" stroke-width="0.15"/>'
        s += text(x + w / 2, y + h / 2, f"{w:g} x {h:g} mm", 3.0, anchor="middle")
        return s
    return Piece("CUT TEMPLATE" + (f" ({len(board['holes'])} mounting holes)" if board["holes"] else ""), w, h, draw)


def drill_piece(board, crop, holes):
    x0, y0, w, h = crop

    def draw(x, y):
        s = f'<path d="{outline_path(board, x, y)}" fill="none" stroke="#000" stroke-width="0.15"/>'
        for hx, hy, d in holes:
            cx, cy = x + hx - x0, y + hy - y0
            s += (f'<circle cx="{cx:.3f}" cy="{cy:.3f}" r="{d / 2:.3f}" fill="none" stroke="#000" stroke-width="0.12"/>'
                  f'<path d="M{cx - 0.6:.3f} {cy:.3f}h1.2M{cx:.3f} {cy - 0.6:.3f}v1.2" stroke="#000" stroke-width="0.1"/>')
        return s
    return Piece("DRILL TEMPLATE (bottom face)", w, h, draw)


def notes_piece(title, lines, w=70):
    def draw(x, y):
        return "".join(text(x, y + 4 + 5 * i, s, 3.0) for i, s in enumerate(lines))
    return Piece(title, w, 5 * len(lines) + 2, draw)


def ruler(x, y):
    s = f'<rect x="{x}" y="{y}" width="{RULER}" height="1.5" fill="#000"/>'
    for i in range(0, RULER + 1, 10):
        s += f'<rect x="{x + i - 0.15:.2f}" y="{y - 2}" width="0.3" height="2" fill="#000"/>'
    return s + text(x + RULER + 3, y + 1.5, f"{RULER} mm: measure before using the print", 2.8)


def layout(required, spares, paper):
    """Flow the pieces into rows and pages; spares only fill the last page."""
    pw, ph = paper
    right, bottom = pw - MARGIN, ph - MARGIN - FOOTER
    pages, cur = [], []
    x, y, row_h = MARGIN, MARGIN + HEADER, 0

    def fits(p):
        nonlocal x, y, row_h
        nx, ny, nrow = x, y, row_h
        if nx > MARGIN and nx + p.w > right:
            nx, ny, nrow = MARGIN, ny + nrow + GAP, 0
        if ny + TITLE + p.h > bottom:
            return None
        return nx, ny, max(nrow, TITLE + p.h)

    for p in required:
        if p.w > pw - 2 * MARGIN or TITLE + p.h > bottom - MARGIN - HEADER:
            raise ValueError(f"{p.title}: {p.w:g} x {p.h:g} mm doesn't fit on the page")
        pos = fits(p)
        if pos is None:
            pages.append(cur)
            cur, x, y, row_h = [], MARGIN, MARGIN + HEADER, 0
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
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{pw}mm" height="{ph}mm" viewBox="0 0 {pw} {ph}">\n'
            f'<rect width="{pw}" height="{ph}" fill="#fff"/>\n{head}\n' + "\n".join(content)
            + f"\n{ruler(MARGIN, ph - MARGIN - 4)}\n</svg>\n")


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

    def pieces(kind):
        out = []
        for side in "FB":
            layer = f"{side}_{kind}"
            if layer in svgs:
                title = f"{KIND[kind]} ({FACE[side]} face{', mirrored' if side == 'F' else ''})"
                out.append((layer_piece(svgs[layer], crop, side == "F", title),
                            layer_piece(svgs[layer], crop, side == "F", f"{KIND[kind]} {FACE[side]}, spare")))
        return out

    paper = PAPER[a.paper]
    sheets = []
    transfer = pieces("Cu") + pieces("Silkscreen")
    if transfer:
        sheets.append(("transfer", f"{name}: TONER TRANSFER PAPER", [
            "Print at actual size (not fit to page), darkest toner. Check the ruler, then cut the pieces apart.",
            "Each goes printed side DOWN on its own face, lined up with the board's edges. Don't mirror anything.",
            "Copper before silkscreen: toner on the other face would protect its copper from the etchant.",
        ], [p for p, _ in transfer] + [cut_piece(board)], [s for _, s in transfer]))
    masks = pieces("Mask")
    if masks or holes:
        sizes = {}
        for *_, d in holes:
            sizes[d] = sizes.get(d, 0) + 1
        mounting = {d for _, d, _ in board["holes"]}
        table = [f"{d:.2f} mm  x {n}" + ("  (mounting)" if d in mounting else "") for d, n in sorted(sizes.items())]
        table += ["", "Etched pads have a centre dot:", "drill from the copper side."]
        sheets.append(("transparency", f"{name}: LASER TRANSPARENCY", [
            "Print at actual size. Toner lets some UV through: print this page twice and stack two masks,",
            "same way up, lined up. Black = pad openings (shaded, washed out after exposure).",
            "Lay each piece printed side DOWN on its own face.",
        ], [p for p, _ in masks] + ([drill_piece(board, crop, holes), notes_piece("DRILL SIZES", table)] if holes else []),
            [s for _, s in masks]))

    out = Path(a.out_prefix)
    for kind in ("transfer", "transparency"):
        for old in out.parent.glob(f"{out.name}-{kind}-*.svg"):
            old.unlink()
    for kind, heading, notes, required, spares in sheets:
        try:
            pages = layout(required, spares, paper)
        except ValueError as e:
            sys.exit(f"fabsheets: {e}")
        for i, content in enumerate(pages, 1):
            title = heading + (f" ({i}/{len(pages)})" if len(pages) > 1 else "")
            f = out.parent / f"{out.name}-{kind}-{i}.svg"
            f.write_text(page_svg(paper, title, notes, content))
            print(f)


if __name__ == "__main__":
    main()
