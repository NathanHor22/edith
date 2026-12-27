# Edith Wide · R2

[Rotate the CAD model](fit-study/Edith-3D.html) · [Open the assembly guide](fit-study/Assembly.html) · [Fit pieces](fit-study/01-Fit-check.3mf) · [Full prototype](fit-study/02-Wide-prototype.3mf) · [Editable STEP](fit-study/Edith-wide.step)

Unpowered mechanical prototype for the non-touch Waveshare ESP32-S3-LCD-1.54. The housing target is **184 × 110 × 16 mm**. The power key extends another 1.75 mm beyond the top. The front-facing arrangement is battery on the left, center display and oval speaker on the right. Keeping the display upright and the original button row at the top requires a short right-angle USB-C data extension to reach the right edge. It is a separate part. No board, firmware, charger or wiring changes are included.

The two 3MFs contain individually selectable print-oriented solids in millimetres. They contain no printer commands or slicer settings. The fit plate has eight test pieces. The case plate has a front, back and three separate plungers. The small pieces are for checking the controls, cover fit, speaker and USB socket before committing to the larger print. This case has no hanging attachment, load rating or drop rating. The viewer colors are illustrative.

## Fit record

| Feature | Design input in mm | Evidence and decision |
| --- | --- | --- |
| Speaker | Approximately 40 × 27 × 10 | User measurements and two photos. Opening 42.5 × 29.5. Check the terminals, rim, free cone travel and fit under the rear stops. No driver model or power rating inferred. |
| Cell | 64 × 94 × 9 dummy envelope | User identified the 4000 mAh option. The earlier Robotronik listing calls it 606090. Neither the label nor that code measures the wrapped pack. Check the complete pack, protected end, lead bend, strain relief and manufacturer's expansion requirement. The model provides no live-cell retention qualification. |
| Display | 41.2 square seat, 33.6 square aperture | The [family drawing](https://www.waveshare.com/img/devkit/ESP32-S3-LCD-1.54/ESP32-S3-LCD-1.54-details-size.jpg) illustrates the packaged touch version. The [product table](https://www.waveshare.com/esp32-s3-lcd-1.54.htm) distinguishes the active area. Neither is a drawing of the bare non-touch assembly. |
| Board | 40 × 39 proxy, back at 8.6 from the outer front | Check the real glass, ribbon, board corners, underside parts, mic alignment and rear stops. The [manufacturer files](https://docs.waveshare.com/ESP32-S3-Touch-LCD-1.54/Resources-And-Documents) and [schematic](https://files.waveshare.com/wiki/ESP32-S3-Touch-LCD-1.54/ESP32-S3-LCD-1.54-Schematic.pdf) identify functions. No bare-board STEP was found. |
| Buttons | 10 pitch, 0.35 gap, 0.85 maximum inward movement from nominal | The shared case drawing is a starting reference. Check the actual switch axis, projection, actuation point and return. The center key must release without lid or hand pressure. The [Edith firmware](../../firmware/edith/src/main.c) controls the battery latch. USB power can keep the unit running. |
| Extension | Socket gauge 18 × 14 × 7.4, side opening 17 × 9.4 | No specific lead is verified. Confirm both ends, data transfer, insertion, cable bend, end restraint and the mating overmold. A separate extension is required. |
| Closure | Eight tapered printed pegs, nominal 4.2 bores | The press fit is intentional. Test in your Generic PETG. No peg pullout or creep strength is established. |

The [battery installation notes](https://docs.waveshare.com/ESP32-S3-Touch-LCD-1.54/Instructions-For-Use) describe the factory insulating barrier. This layout separates the cell and PCB. Check actual insulation, mechanical protection and clearance with the pack maker before use. The [pouch cell guidance](https://www.batteryuniversity.com/article/pouch-cell-small-but-not-trouble-free) explains why the pouch needs protection from pressure and sharp features. **The fit study uses an inert dummy. It does not establish safety for charging or wearing a live pack.**

## Reproduction

The local CAD sources are [case.py](case.py), [fit.json](fit.json) and [export.py](export.py). Source X increases to the right as viewed from the display, Y toward the controls and Z from the outer front toward the back. The exported solids reflect X to put the front on the bed. A positive Y remains the control edge. The editable values for hardware are clearance targets, not verified factory dimensions.

With Python 3.12 and uv, `uv run --no-project --python 3.12 --with-requirements requirements.txt python export.py` in this folder rebuilds the STEP, five STLs, both plates and [check report](fit-study/checks.txt). The interactive HTML files show this revision only. The component models are simplified envelopes for study. The STEP and print plates contain only the case parts.

## Mechanical checks

All Sunday results in [the check ledger](checks.json) are **ESTIMATED**. Generic PETG properties, applied loads and cable properties were hypothetical inputs. The first 1.6 mm rear strip missed the stiffness target. R2 adds a smooth 0.8 mm thickening and side supports within the same outside depth. The center-strip calculation at 1 N estimates 0.212 mm deflection against a 0.262 mm target. This is a simplified comparison, not a printed-part test. A key-tip bending model and a peg-section stress check cannot verify a switch or retention force. The spare cable calculation cannot certify a cable. The A1 and shared board records are unreviewed. No filament-brand rating has been substituted.

The offline viewer and assembly guide bundle Three.js under the [MIT license](THREE-LICENSE.txt).
