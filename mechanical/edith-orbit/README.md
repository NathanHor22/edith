# Edith Orbit · 03

[Rotate the case and personalize the card](prototype/Edith-Orbit.html) · [Visual fit guide](prototype/Assembly.html) · [Editable STEP](prototype/Edith-Orbit.step)

The screen sits at the center of the top row. The speaker shares a wall with the display pocket on the left. The right side has a cradle for a short right-angle USB-C extension. The battery gauge lies across the lower half. A removable wing crest and a slide-in printed name card turn the enclosure into a two-point lanyard badge. The deck parts can be omitted. The card and case are original designs.

## Size on a lanyard

| Outline | Width × height | Thickness |
| --- | --- | --- |
| Original wide case | 184 × 110 mm | 16 mm |
| Orbit body | 104 × 132 mm | 15.2 mm |
| Orbit with card rails | 104 × 132 mm | 17.4 mm maximum |
| Medium event pass | 70 × 100 mm | Paper or card |
| A6 event pass | 105 × 148 mm | Paper or card |

Orbit has 32.2% less front area than the wide version. The top key adds 1.55 mm to the height. The body is 1 mm narrower and 16 mm shorter than an A6 pass. It is larger than a medium conference badge and replaces the pass holder. A paper insert is 86 × 54 mm. The [Malaysian pass supplier’s size guide](https://lanyards.com.my/product/event-passes-card-printing/) provides the medium and A6 comparisons. The viewer uses an illustrative 430 mm shoulder span. It does not estimate individual comfort.

The standalone preview offers three namesake palettes and a one-spool view. The dark swatch hides both optional trim parts. The name field customizes the paper only. The drawn screen illustrates the existing demo. The metallic appearance is simulated. The source includes [Ember](prototype/Ember.svg), [Lagoon](prototype/Lagoon.svg) and [Eclipse](prototype/Eclipse.svg). Print at actual size and check the 50 mm scale bar. The pocket is for flexible paper. Its maximum nominal channel gap is 1 mm. A thick credential may not slide into place.

## A1 files

| Plate | What it contains |
| --- | --- |
| [01 · Top fit](prototype/01-Top-fit.3mf) | A short shell and cover for testing the board, strap bridges, keys, speaker and right-angle plug. Includes all three keys. |
| [02 · Orbit](prototype/02-Orbit.3mf) | The front, back and three keys. |
| [03 · Card deck](prototype/03-Card-deck.3mf) | The removable crest and card pocket. Separate parts allow use of one spool or another color. |

These are unsliced geometry-only plates. No commands are sent to a printer. Individual STLs are oriented for printing. The screen faces the bed in the shell print. The crest and name pocket also print with their visible faces down. The assembled design is saved in the STEP file. The two illustrated strap ends belong to a single separately sourced breakaway lanyard. Hardware, strap and paper are outside the plastic part count.

## What is verified

[Geometry checks](prototype/checks.txt) cover solid validity, STEP and STL readback, part count, plate separation and the intended taper interference of the cover and trim pins. The CAD checks test representative positions of the three controls. The post fits, end stops and speaker cradle all need a real print. The [Sunday check record](checks.json) contains estimated static cases for the back, key tip, peg, load distribution, strap bridge and cable. The estimates use hypothetical loads and material properties. They cannot establish printed-part strength, breakaway behavior, cable compatibility, seal, drop resistance or battery safety.

**This is an unpowered fit prototype.** The top gauge and a weighted inert dummy are for bench tests. Check retention, fit, temperature, cable routing and the two lanyard bridges off the body before any wearable use. No live-cell charging, firmware changes or suspension proof test was performed.

| Interface | Basis and remaining check |
| --- | --- |
| Board | Waveshare ESP32-S3-LCD-1.54 non-touch. The [Waveshare drawing](https://www.waveshare.com/img/devkit/ESP32-S3-LCD-1.54/ESP32-S3-LCD-1.54-details-size.jpg) shows a finished touch enclosure. No corresponding bare-board STEP was found in the [manufacturer resources](https://docs.waveshare.com/ESP32-S3-Touch-LCD-1.54/Resources-And-Documents). Confirm all board and screen datums, back stops, microphone vents and switch travel. |
| Power controls | The three tracks are independent. The 0.35 mm rest gap and 0.85 mm stroke limit are design assumptions. The existing [firmware](../../firmware/edith/src/main.c) handles the battery latch. The device can stay powered on USB. |
| Speaker | The user's approximate 40 × 27 × 10 mm speaker is represented by a 42 × 28.4 mm seat with a relieved grille. Measure the rim, magnet, leads, cone excursion and terminal depth. Similar models do not establish this speaker's electrical rating. |
| Battery | The user's earlier Robotronik listing associates 4000 mAh with 606090. The 94 × 64 × 9 mm dummy is a reservation only. Confirm the protected end, cable exit and manufacturer's clearance and insulation requirements without squeezing the cell. No retaining pressure on the pouch is intended. See [Waveshare insulation notes](https://docs.waveshare.com/ESP32-S3-Touch-LCD-1.54/Instructions-For-Use) and [pouch protection guidance](https://www.batteryuniversity.com/article/pouch-cell-small-but-not-trouble-free). |
| USB | A very short, separately sourced, right-angle data extension is required. The 18 × 14 × 7.4 mm end and 16 × 10.2 × 7 mm elbow are assumed gauges. Verify facing direction, the short run between ends, bend radius, strain relief and overmold. |
| Strap and materials | Slot openings are 14 × 3.6 mm. The bridges belong to the main shell. No exact strap or spool data sheet was available. The A1 and packaged Waveshare sheet records are unreviewed. |

## Rebuild

[fit.json](fit.json) contains the design inputs for [case.py](case.py). Source X is right as viewed from the front, Y points to the buttons, and Z increases into the body. [export.py](export.py) reflects X at export to preserve handedness with the visible face on the bed. The full CAD build uses Python 3.12 with the pinned [requirements](requirements.txt).

```powershell
uv run --no-project --python 3.12 --with-requirements requirements.txt python export.py --visual
npm install --prefix .
npm run viewer
```

The design preview rebuilds from exported geometry and local JavaScript. The illustrated hardware, illustration scale, guide, and static mechanical checks belong to R3. Revisit these when changing dimensions. Offline viewer and guide use [Three.js](THREE-LICENSE.txt).
