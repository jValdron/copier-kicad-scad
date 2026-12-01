"""Regenerate the template's starter board and the test fixture with KiCad's
pcbnew Python module (the files are committed; run this only to change them):

    python3 tests/fixtures/make-boards.py starter "template/{% if layout == 'single' %}pcb{% endif %}/{% if include_example %}{{ board_name }}.kicad_pcb{% endif %}"
    python3 tests/fixtures/make-boards.py fixture tests/fixtures/fixture.kicad_pcb
    (cd tests/fixtures && python3 -I ../../template/tools/kicad2scad.py fixture.kicad_pcb fixture.scad --stl fixture.stl)
"""
import sys, pcbnew
mm = pcbnew.FromMM
V = lambda x, y: pcbnew.VECTOR2I(mm(x), mm(y))

def board():
    b = pcbnew.BOARD()
    b.SetCopperLayerCount(2)
    b.GetDesignSettings().SetBoardThickness(mm(1.6))
    return b

def edge(b, shape, **kw):
    s = pcbnew.PCB_SHAPE(b); s.SetShape(shape); s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(mm(0.1))
    for k, v in kw.items(): getattr(s, k)(v)
    b.Add(s); return s

def mounting_hole(b, ref, x, y):
    fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); fp.SetValue("MountingHole")
    fp.SetFPIDAsString("MountingHole:MountingHole_3.2mm_M3")
    fp.SetBoardOnly(True); fp.SetExcludedFromPosFiles(True); fp.SetExcludedFromBOM(True)
    fp.Reference().SetLayer(pcbnew.F_Fab); fp.Reference().SetPosition(V(0, -4.2))
    fp.Value().SetLayer(pcbnew.F_Fab); fp.Value().SetPosition(V(0, 4.2))
    p = pcbnew.PAD(fp); p.SetAttribute(pcbnew.PAD_ATTRIB_NPTH); p.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
    p.SetSize(V(3.2, 3.2)); p.SetDrillSize(V(3.2, 3.2)); p.SetLayerSet(pcbnew.PAD.UnplatedHoleMask()); fp.Add(p)
    c = pcbnew.PCB_SHAPE(fp); c.SetShape(pcbnew.SHAPE_T_CIRCLE); c.SetLayer(pcbnew.F_CrtYd); c.SetWidth(mm(0.05))
    c.SetCenter(V(0, 0)); c.SetEnd(V(3.45, 0)); fp.Add(c)
    fp.SetPosition(V(x, y)); b.Add(fp); return fp

def connector(b, ref, x, y, rot, back=False, height=None):
    fp = pcbnew.FOOTPRINT(b); fp.SetReference(ref); fp.SetValue("Conn_01x02")
    fp.SetFPIDAsString("Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical")
    for i in range(2):
        p = pcbnew.PAD(fp); p.SetAttribute(pcbnew.PAD_ATTRIB_PTH); p.SetShape(pcbnew.PAD_SHAPE_CIRCLE)
        p.SetSize(V(1.7, 1.7)); p.SetDrillSize(V(1.0, 1.0)); p.SetLayerSet(pcbnew.PAD.PTHMask())
        p.SetNumber(str(i + 1)); p.SetPosition(V(0, 2.54 * i)); fp.Add(p)
    r = pcbnew.PCB_SHAPE(fp); r.SetShape(pcbnew.SHAPE_T_RECT); r.SetLayer(pcbnew.F_CrtYd); r.SetWidth(mm(0.05))
    r.SetStart(V(-1.8, -1.8)); r.SetEnd(V(1.8, 4.35)); fp.Add(r)
    if height is not None:
        fp.SetField("Height", str(height))
    fp.SetPosition(V(x, y)); fp.SetOrientationDegrees(rot)
    if back: fp.Flip(fp.GetPosition(), pcbnew.FLIP_DIRECTION_LEFT_RIGHT)
    b.Add(fp); return fp

kind, out = sys.argv[1], sys.argv[2]
b = board()
if kind == "starter":
    edge(b, pcbnew.SHAPE_T_RECT, SetStart=V(100, 100), SetEnd=V(160, 140))
    for i, (x, y) in enumerate([(104, 104), (156, 104), (104, 136), (156, 136)]):
        mounting_hole(b, f"H{i+1}", x, y)
else:
    # fixture: 50 x 30 outline with a rounded right end (arc) and a square cutout
    edge(b, pcbnew.SHAPE_T_SEGMENT, SetStart=V(100, 100), SetEnd=V(140, 100))
    a = pcbnew.PCB_SHAPE(b); a.SetShape(pcbnew.SHAPE_T_ARC); a.SetLayer(pcbnew.Edge_Cuts); a.SetWidth(mm(0.1))
    a.SetArcGeometry(V(140, 100), V(155, 115), V(140, 130)); b.Add(a)
    edge(b, pcbnew.SHAPE_T_SEGMENT, SetStart=V(140, 130), SetEnd=V(100, 130))
    edge(b, pcbnew.SHAPE_T_SEGMENT, SetStart=V(100, 130), SetEnd=V(100, 100))
    edge(b, pcbnew.SHAPE_T_RECT, SetStart=V(120, 110), SetEnd=V(130, 120))
    mounting_hole(b, "H1", 104, 104)
    mounting_hole(b, "H2", 104, 126)
    connector(b, "J1", 110, 115, 90, height=8.5)
    connector(b, "J2", 135, 105, 0, back=True)
pcbnew.SaveBoard(out, b)
