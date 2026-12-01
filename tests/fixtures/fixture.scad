// Generated from fixture.kicad_pcb by tools/kicad2scad.py. Do not edit: change the
// board in KiCad and run `make`.
//
// Board frame: origin at the lower-left of the outline's bounding box, +X right,
// +Y up (KiCad's -Y), z = 0 on the bottom face, z = thickness on the top face.

fixture_size = [55, 30];
fixture_thickness = 1.6;

// Outer Edge.Cuts loop (CCW) and inner loops (slots, windows)
fixture_outline = [
    [0, 0], [40, 0], [41.3073, 0.0571], [42.6047, 0.2279], [43.8823, 0.5111], [45.1303, 0.9046],
    [46.3393, 1.4054], [47.5, 2.0096], [48.6036, 2.7127], [49.6418, 3.5093], [50.6066, 4.3934], [51.4907, 5.3582],
    [52.2873, 6.3964], [52.9904, 7.5], [53.5946, 8.6607], [54.0954, 9.8697], [54.4889, 11.1177], [54.7721, 12.3953],
    [54.9429, 13.6927], [55, 15], [54.9429, 16.3073], [54.7721, 17.6047], [54.4889, 18.8823], [54.0954, 20.1303],
    [53.5946, 21.3393], [52.9904, 22.5], [52.2873, 23.6036], [51.4907, 24.6418], [50.6066, 25.6066], [49.6418, 26.4907],
    [48.6036, 27.2873], [47.5, 27.9904], [46.3393, 28.5946], [45.1303, 29.0954], [43.8823, 29.4889], [42.6047, 29.7721],
    [41.3073, 29.9429], [40, 30], [0, 30]
];
fixture_cutouts = [
    [
        [20, 10], [30, 10], [30, 20], [20, 20]
    ],
];

// Mounting holes: [x, y, drill, ref]
fixture_holes = [
    [4, 26, 3.2, "H1"],
    [4, 4, 3.2, "H2"],
];

// Footprints: [ref, value, [x, y], rotation, side, [[x0, y0], [x1, y1]] courtyard,
//              height (footprint field "Height", mm) or undef, footprint, mounting hole?]
fixture_parts = [
    ["H1", "MountingHole", [4, 26], 0, "top", [[0.55, 22.55], [7.45, 29.45]], undef, "MountingHole:MountingHole_3.2mm_M3", true],
    ["H2", "MountingHole", [4, 4], 0, "top", [[0.55, 0.55], [7.45, 7.45]], undef, "MountingHole:MountingHole_3.2mm_M3", true],
    ["J1", "Conn_01x02", [10, 15], 90, "top", [[8.2, 13.2], [14.35, 16.8]], 8.5, "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical", false],
    ["J2", "Conn_01x02", [35, 25], 180, "bottom", [[33.2, 20.65], [36.8, 26.8]], undef, "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical", false],
];

function fixture_part(ref) =
    let (i = search([ref], fixture_parts, 1, 0)[0])
    assert(i != [], str("fixture: no footprint ", ref))
    fixture_parts[i];

// Board shape, including cutouts (2D)
module fixture_outline_2d() {
    difference() {
        polygon(fixture_outline);
        for (c = fixture_cutouts) polygon(c);
    }
}

// Bare board with mounting holes, z = 0 .. thickness
module fixture_board() {
    color("darkgreen") linear_extrude(height = fixture_thickness) difference() {
        fixture_outline_2d();
        for (h = fixture_holes) translate([h[0], h[1]]) circle(d = h[2], $fn = 32);
    }
}

// Board plus a box over each footprint's courtyard ("Height" field, else 3 mm),
// on its side of the board. Quick clearance check without 3D models.
module fixture_mock(default_height = 3) {
    fixture_board();
    for (p = fixture_parts) if (p[5] != undef && !p[8]) {
        h = p[6] == undef ? default_height : p[6];
        color("dimgray")
            translate([p[5][0][0], p[5][0][1], p[4] == "top" ? fixture_thickness : -h])
            cube([p[5][1][0] - p[5][0][0], p[5][1][1] - p[5][0][1], h]);
    }
}

// KiCad's 3D view of the board (fixture.stl, made by `make` with kicad-cli; not
// committed). Preview / assembly only: don't build printed parts from it.
module fixture_model() {
    color("darkgreen") import("fixture.stl");
}
