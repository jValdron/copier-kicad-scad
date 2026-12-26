#!/usr/bin/env python3
"""Component placement drawing for an assembly guide, from a KiCad board.

    python3 tools/placement.py pcb/<board>.kicad_pcb docs/<board>-placement.svg

Plots the component side (pads, silkscreen, fab, outline) in black and white,
tidied on a temporary copy of the board so every part reads once:

- tracks, vias and zones are left out (the copper layer is there for the pads);
- the fab layer's copies of the references (and other fab-only text) are dropped;
- small parts (R, C, L, D, F, Q, Y, FB...) get one label, "R3 10k", on the
  silkscreen reference, and their value is hidden;
- mounting holes' and connectors' values are hidden (they're descriptions, and
  usually sit off the board);
- any other value that collides with another label moves just under its
  reference, or is hidden if it collides there too.

The SVG gets a white background (readable on dark themes) and a pixel size.
When parts sit on the bottom too, a second drawing, <out>-back.svg, shows that
side as seen from below. Needs KiCad's Python module (pcbnew) and kicad-cli.

Managed by the copier-kicad-scad template: `copier update` overwrites this file.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import pcbnew
except ImportError:
    sys.exit("placement.py: needs KiCad's Python module (pcbnew); run it with the Python KiCad installed it for")

JOIN = {"R", "C", "L", "D", "F", "Q", "Y", "FB", "RN", "LED"}
HIDE_VALUE = {"H", "MH", "J", "P", "TP", "CN"}


def prefix(ref):
    return re.match(r"[A-Za-z]*", ref).group(0).upper()


def overlaps(a, b):
    return a.Intersects(b)


def tidy(board, front):
    for item in list(board.GetTracks()) + list(board.Zones()):   # vias are tracks too
        board.Delete(item)
    fab = pcbnew.F_Fab if front else pcbnew.B_Fab
    fps = [fp for fp in board.GetFootprints() if (fp.GetLayer() == pcbnew.F_Cu) == front]
    for fp in fps:
        for t in fp.GraphicalItems():
            if isinstance(t, pcbnew.PCB_TEXT) and t.GetLayer() == fab:
                t.SetLayer(pcbnew.Cmts_User)   # not plotted
        p = prefix(fp.GetReference())
        if p in JOIN:
            fp.Reference().SetText(f"{fp.GetReference()} {fp.GetValue()}")
            fp.Value().SetVisible(False)
        elif p in HIDE_VALUE:
            fp.Value().SetVisible(False)

    def labels(skip):
        out = []
        for fp in fps:
            for t in [fp.Reference(), fp.Value()] + [i for i in fp.GraphicalItems() if isinstance(i, pcbnew.PCB_TEXT)]:
                if t.m_Uuid.AsString() != skip.m_Uuid.AsString() and t.IsVisible() and t.GetLayer() != pcbnew.Cmts_User:
                    out.append(t.GetBoundingBox())
        return out

    for fp in fps:
        v, r = fp.Value(), fp.Reference()
        if not v.IsVisible() or not any(overlaps(v.GetBoundingBox(), b) for b in labels(v)):
            continue
        # just under the reference, across the reference's text direction
        step = pcbnew.FromMM(2.5 * max(pcbnew.ToMM(r.GetTextHeight()), 0.8))
        dy = pcbnew.VECTOR2I(0, step) if r.GetDrawRotation().AsDegrees() % 180 == 0 else pcbnew.VECTOR2I(step, 0)
        v.SetTextAngle(r.GetTextAngle())
        v.SetPosition(r.GetPosition() + dy)
        if any(overlaps(v.GetBoundingBox(), b) for b in labels(v)):
            v.SetVisible(False)
    return bool(fps)


def finish(svg_path, width_px):
    svg = svg_path.read_text()
    m = re.search(r'width="([\d.]+)mm" height="([\d.]+)mm" viewBox="([^"]+)">', svg)
    w, h, vb = float(m[1]), float(m[2]), m[3]
    x, y, vw, vh = vb.split()
    head = (f'width="{width_px}" height="{round(width_px * h / w)}" viewBox="{vb}">\n'
            f'<rect x="{x}" y="{y}" width="{vw}" height="{vh}" fill="#ffffff"/>')
    svg = svg[:m.start()] + head + svg[m.end():]
    svg = re.sub(r"<title>.*?</title>", "<title>Component placement</title>", svg, flags=re.S)
    svg = re.sub(r"<desc>.*?</desc>\s*", "", svg, flags=re.S)   # no date: stable output
    svg_path.write_text(svg)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("board", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--width", type=int, default=800, help="SVG width in px (default 800)")
    ap.add_argument("--kicad-cli", default=os.environ.get("KICAD_CLI", "kicad-cli"))
    a = ap.parse_args()
    if not shutil.which(a.kicad_cli):
        sys.exit(f"placement.py: {a.kicad_cli} not found")
    a.out.parent.mkdir(parents=True, exist_ok=True)
    back = a.out.with_name(a.out.stem + "-back.svg")
    for front, out, side in ((True, a.out, "F"), (False, back, "B")):
        board = pcbnew.LoadBoard(str(a.board))
        if not tidy(board, front):
            out.unlink(missing_ok=True)
            continue
        with tempfile.TemporaryDirectory() as tmp:
            pcb = Path(tmp) / a.board.name
            board.Save(str(pcb))
            cmd = [a.kicad_cli, "pcb", "export", "svg", "--mode-single", "--black-and-white",
                   "--page-size-mode", "2", "--exclude-drawing-sheet",
                   "-l", f"{side}.Cu,{side}.Silkscreen,{side}.Fab,Edge.Cuts", "-o", str(out.resolve()), str(pcb)]
            if not front:
                cmd.insert(5, "--mirror")
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode:
                sys.exit(r.stdout + r.stderr)
        finish(out, a.width)
        print(out)


if __name__ == "__main__":
    main()
