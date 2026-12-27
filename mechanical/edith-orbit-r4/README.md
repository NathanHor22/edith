# Edith Orbit · 04

[Rotate the case and personalize the card](prototype/Edith-Orbit.html) · [Visual fit guide](prototype/Assembly.html) · [Editable STEP](prototype/Edith-Orbit.step)

### Direct side port

Viewed from the front, the Waveshare board and its attached display turn 90° counterclockwise from their USB-down position. The native USB-C socket faces the right edge. The speaker is horizontal at upper left. Three independent flat PETG bars bridge the space from the left edge to the original switches. From top to bottom they operate PLUS, PWR and BOOT. The central key projects farther and has three scallops. No hub, adapter or extension is in the enclosure.

The visor, seven swept intakes and bottom rail are modeled in solid CAD. The number label and name card are replaceable graphics. Select **Controls** in the standalone viewer to hold each key, or **USB-C** to insert a virtual plug. The upright instrument dial is concept artwork. With the board turned, an image originally upright at USB-down needs 90° clockwise compensation. Check the actual firmware orientation first. This package changes no firmware.

## Size on a lanyard

| Outline | Width × height | Thickness |
| --- | --- | --- |
| Original wide case | 184 × 110 mm | 16 mm |
| Orbit body | 104 × 132 mm | 15.2 mm |
| Orbit with card rails | 104 × 132 mm | 17.4 mm maximum |
| Medium event pass | 70 × 100 mm | Paper or card |
| A6 event pass | 105 × 148 mm | Paper or card |

Orbit has 32.2% less front area than the wide version. The center key adds 2.05 mm to the overall width at rest. The body is 1 mm narrower and 16 mm shorter than an A6 pass. It is larger than a medium conference badge and replaces the pass holder. A paper insert is 86 × 54 mm. The [Malaysian pass supplier’s size guide](https://lanyards.com.my/product/event-passes-card-printing/) provides the medium and A6 comparisons. The viewer uses an illustrative 430 mm shoulder span. It does not estimate individual comfort.

The name field on the standalone preview customizes the paper. Save the combined 123 × 54 mm SVG or use the print button and check the 50 mm scale bar. Each set contains a flexible 86 × 54 mm card and a separate 30 × 15 mm marking for thin nonmetallic adhesive stock. The nominal paper channel is 1 mm. The three palettes are [Vermilion](prototype/Vermilion.svg), [Ceramic](prototype/Ceramic.svg) and [Carbon](prototype/Carbon.svg). The swatch with a slash hides both trim parts. The single-spool view shows the PETG in graphite. All printed colors are suggestions.

## A1 files

| Plate | What it contains |
| --- | --- |
| [01 · Top fit](prototype/01-Top-fit.3mf) | A short shell and cover for testing the board, strap bridges, keys, speaker and native USB-C plug fit. Includes all three keys. |
| [02 · Orbit](prototype/02-Orbit.3mf) | The front, back and three keys. |
| [03 · Card deck](prototype/03-Card-deck.3mf) | The removable visor and card pocket. Separate parts allow use of one spool or another color. |

These are unsliced geometry-only plates. No commands are sent to a printer. Individual STLs are oriented for printing. The screen faces the bed in the shell print. The visor and name pocket also print with their visible faces down. The assembled design is saved in the STEP file. The two illustrated strap ends belong to a single separately sourced breakaway lanyard. Hardware, strap and paper are outside the plastic part count.

## What is verified

[Geometry checks](prototype/checks.txt) cover solid validity, STEP and STL readback, part count, plate separation and the intended taper interference of the cover and trim pins. The CAD checks test representative positions of the three controls. The post fits, end stops and speaker cradle all need a real print. The [Sunday check record](checks.json) contains estimated static cases for the back, key tip, peg, load distribution, strap bridge and cable. The estimates use hypothetical loads and material properties. They cannot establish printed-part strength, breakaway behavior, cable compatibility, seal, drop resistance or battery safety.

**This is an unpowered fit prototype.** The top gauge and a weighted inert dummy are for bench tests. Check retention, fit, temperature, cable routing and the two lanyard bridges off the body before any wearable use. No live-cell charging, firmware changes or suspension proof test was performed.

| Interface | Basis and remaining check |
| --- | --- |
| Board | Waveshare ESP32-S3-LCD-1.54 non-touch. The [Waveshare drawing](https://www.waveshare.com/img/devkit/ESP32-S3-LCD-1.54/ESP32-S3-LCD-1.54-details-size.jpg) shows a finished touch enclosure. No corresponding bare-board STEP was found in the [manufacturer resources](https://docs.waveshare.com/ESP32-S3-Touch-LCD-1.54/Resources-And-Documents). Confirm all board and screen datums, back stops, microphone vents and switch travel. |
| Power controls | The keys slide in two guides each. The 0.35 mm rest gap and 0.85 mm travel are assumptions. Nominal remaining stroke is 0.50 mm. With keys at opposite limits the minimum separation is 0.431 mm. Test actuation, alignment and return before continuing. The existing [firmware](../../firmware/edith/src/main.c) handles the battery latch. The device can stay powered on USB. |
| Speaker | The user's approximate 40 × 27 × 10 mm speaker is represented by a 42 × 28.4 mm seat with a relieved grille. Measure the rim, magnet, leads, cone excursion and terminal depth. Similar models do not establish this speaker's electrical rating. |
| Battery | The user's earlier Robotronik listing associates 4000 mAh with 606090. The 94 × 64 × 9 mm dummy is a reservation only. Confirm the protected end, cable exit and manufacturer's clearance and insulation requirements without squeezing the cell. No retaining pressure on the pouch is intended. See [Waveshare insulation notes](https://docs.waveshare.com/ESP32-S3-Touch-LCD-1.54/Instructions-For-Use) and [pouch protection guidance](https://www.batteryuniversity.com/article/pouch-cell-small-but-not-trouble-free). |
| USB | The native socket mouth is modeled 1.6 mm in from the right wall, 10.25 mm deep from the face. A centered 15 × 7 mm cable shoulder clears the 16.8 × 7.6 mm opening. Confirm the actual mouth position, full seating and strain relief. No load or seating depth is verified. |
| Strap and materials | Slot openings are 14 × 3.6 mm. The bridges belong to the main shell. No exact strap or spool data sheet was available. The A1 and packaged Waveshare sheet records are unreviewed. |

### Reading the checks

The upper 66 mm trial plate tests button motion, strap slots, the speaker tray and port without a battery. The guides need a physical test with your material. Static estimates for the revised 4.2 mm square push bars use an idealized 22.5 mm cantilever, an assumed modulus of 1.2 GPa and a stress limit of 12 MPa. Estimated deflection at 2 N is 0.244 mm. Sliding resistance, return force and stress at the bends remain unknown.

The attached [check record](checks.json) includes **two hypothetical external cords**. A 1 m cord with 0.05 mm² conductors fails Sunday's 3% voltage drop criterion at 0.5 A (0.36 V). The 0.20 mm² example gives 0.09 V. Actual cable construction is unknown. Neither result is a charging test. There is no internal USB lead. The battery bay, speaker routing, antenna clearance and JST positions need inspection with real hardware.

## Rebuild

[fit.json](fit.json) contains the design inputs for [case.py](case.py). Source X is right as viewed from the front, Y points to the buttons, and Z increases into the body. [export.py](export.py) reflects X at export to preserve handedness with the visible face on the bed. The full CAD build uses Python 3.12 with the pinned [requirements](requirements.txt).

```powershell
uv run --no-project --python 3.12 --with-requirements requirements.txt python export.py --visual
npm install --prefix .
npm run viewer
```

The design preview rebuilds from exported geometry and local JavaScript. The assembly guide uses the same CAD meshes with simplified component gauges. [Guide source](assembly-spec.json) holds the steps. [guide.cjs](guide.cjs) adds the exact printed parts and graphics to a newly rendered Sunday page from this spec. Run it with the unmodified Sunday HTML path as the first argument. The illustrated hardware and static mechanical checks belong to R4. Revisit these when changing dimensions. Offline viewer and guide use [Three.js](THREE-LICENSE.txt).
