#!/usr/bin/env python3
"""Documentation images and BOM for one board, for the README (`make docs`).

    python3 tools/docs.py pcb/<board>.kicad_pcb docs/ [--kicad-cli kicad-cli]

Writes, next to each other in the output directory:

    <board>-schematic.svg         the schematic (root sheet; one more SVG per
                                  sub-sheet, <board>-schematic-<sheet>.svg)
    <board>-3d.png                the assembled board in 3D, at an angle
    <board>-top.png, -bottom.png  the same, flat, from above and below
    <board>-copper-top.svg        copper as seen from the top, and
    <board>-copper-bottom.svg     as seen from below (mirrored), for the
                                  sides that carry copper
    <board>-bom.csv               bill of materials, one row per value and
                                  footprint, with quantities

SVGs get a white background, so they read on GitHub's dark theme too. The
renders use whatever 3D models KiCad has installed; a footprint without one
shows as its pads only.
"""
import argparse
import csv
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"failed: {' '.join(cmd)}\n{r.stdout}{r.stderr}")
    return r.stdout


def white(svg):
    """Add a white background rectangle as the SVG's first child."""
    text = open(svg, encoding="utf-8").read()
    if 'id="docs-background"' in text:
        return
    m = re.search(r"<svg\b[^>]*>", text)
    bg = '\n<rect id="docs-background" x="-1e5" y="-1e5" width="2e5" height="2e5" fill="#ffffff"/>'
    text = text[:m.end()] + bg + text[m.end():]
    open(svg, "w", encoding="utf-8").write(text)


def copper_sides(pcb):
    """'top' / 'bottom' for the sides with copper, from kicad2scad's fab-layer logic."""
    out = run([sys.executable, "-I", os.path.join(HERE, "kicad2scad.py"), "--fab-layers", pcb]).split()
    return [side for side, layer in (("top", "F.Cu"), ("bottom", "B.Cu")) if layer in out]


def crop(png, width=1600, margin=0.04):
    """Crop a render to the board (plus a margin) and scale it to `width`.
    Needs Pillow; without it the render stays as it is."""
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return
    img = Image.open(png).convert("RGB")
    w, h = img.size
    bg = img.crop((0, 0, 1, h)).resize((w, h))          # the background varies by row only
    mask = ImageChops.difference(img, bg).convert("L").point(lambda v: 255 if v > 24 else 0)
    box = mask.getbbox()
    if not box:
        return
    m = round(margin * max(box[2] - box[0], box[3] - box[1]))
    box = (max(0, box[0] - m), max(0, box[1] - m), min(w, box[2] + m), min(h, box[3] + m))
    img = img.crop(box)
    img = img.resize((width, round(img.height * width / img.width)), Image.LANCZOS)
    img.save(png, optimize=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("pcb")
    ap.add_argument("outdir")
    ap.add_argument("--kicad-cli", default="kicad-cli")
    a = ap.parse_args()
    cli = a.kicad_cli
    pcb = os.path.abspath(a.pcb)
    name = os.path.splitext(os.path.basename(pcb))[0]
    sch = os.path.splitext(pcb)[0] + ".kicad_sch"
    out = a.outdir
    os.makedirs(out, exist_ok=True)

    if os.path.exists(sch):
        tmp = tempfile.mkdtemp()
        run([cli, "sch", "export", "svg", "-o", tmp, sch])     # absolute path: loads the project
        for svg in sorted(glob.glob(os.path.join(tmp, "*.svg"))):
            base = os.path.splitext(os.path.basename(svg))[0]
            dest = os.path.join(out, f"{name}-schematic.svg" if base == name
                                else f"{name}-schematic-{base[len(name) + 1:] if base.startswith(name + '-') else base}.svg")
            shutil.move(svg, dest)
            white(dest)
            print(dest)
        bom = os.path.join(out, f"{name}-bom.csv")
        run([cli, "sch", "export", "bom", "-o", bom, "--fields", "Reference,Value,Footprint,${QUANTITY},${DNP}",
             "--labels", "Refs,Value,Footprint,Qty,DNP", "--group-by", "Value,Footprint,${DNP}",
             "--ref-range-delimiter", "", "--sort-field", "Reference", sch])
        # Drop parts that never get bought: mounting holes, fiducials, logos
        rows = list(csv.reader(open(bom, newline="", encoding="utf-8")))
        keep = [rows[0]] + [r for r in rows[1:] if not re.match(r"^(H|FID|LOGO|G)\d", r[0])]
        with open(bom, "w", newline="", encoding="utf-8") as f:
            csv.writer(f, lineterminator="\n").writerows(keep)
        print(bom)

    png = os.path.join(out, f"{name}-3d.png")
    run([cli, "pcb", "render", "--perspective", "--rotate", "-50,0,20", "--quality", "high", "--background", "opaque",
         "--width", "2400", "--height", "1800", "-o", png, pcb])
    crop(png)
    print(png)

    for side in ("top", "bottom"):
        png = os.path.join(out, f"{name}-{side}.png")
        run([cli, "pcb", "render", "--side", side, "--quality", "basic", "--background", "opaque",
             "--width", "2400", "--height", "2400", "-o", png, pcb])
        crop(png)
        print(png)

    for side in copper_sides(pcb):
        svg = os.path.join(out, f"{name}-copper-{side}.svg")
        layer = "F.Cu" if side == "top" else "B.Cu"
        cmd = [cli, "pcb", "export", "svg", "--mode-single", "-l", f"{layer},Edge.Cuts", "--fit-page-to-board",
               "--exclude-drawing-sheet", "--black-and-white", "-o", svg, pcb]
        if side == "bottom":
            cmd.insert(4, "--mirror")
        run(cmd)
        white(svg)
        print(svg)


if __name__ == "__main__":
    main()
