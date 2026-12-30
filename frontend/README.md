# Edith frontend

One React and TypeScript application serves Q&A, the fleet monitor and the
battery calculator. FastAPI serves one JavaScript bundle with a separate
stylesheet for each view. Node.js is only used to build the application.

From the repository root, with Node.js 22, npm, Python 3.11+ and uv installed, run

```powershell
npm --prefix frontend ci
npm --prefix frontend start
```

| View | Local address | Purpose |
| --- | --- | --- |
| [Rehearsal](src/dashboard/live.tsx) | [Open rehearsal](http://127.0.0.1:8783/rehearsal) | Replay seven questions on one board. |
| [Battery](src/analytics/Battery.tsx) | [Open calculator](http://127.0.0.1:8783/battery) | Estimate use from measured currents. The 1,000 mAh capacity is editable. |
| [Host board](src/fleet/HostBoard.tsx) | [Open host dashboard](http://127.0.0.1:8781/fleet) | Start Q&A in place. Drag question cards, select one to read it in full, or open the complete list. Open **Badges** to manage participation. |
| [Live Q&A](src/dashboard/Board.tsx) | [Open Q&A](http://127.0.0.1:8781/voice/live) | Open the room once. Each finished transcript appears automatically. |

The [pilot](../pilot/README.md) also serves the calculator at
`/voice/battery`. The rehearsal process has no access to the operational
fleet. See [local replay and deployment](../voice/README.md#try-the-react-dashboard)
for local model settings and the [Compose file](../infrastructure/compose.yaml).
The [USB dashboard](../pilot/README.md#usb-dashboard) uses the same host controls with
connected ESP32 badges and a local speech model. It opens its own disposable room.

Run `npm --prefix frontend run build` before starting the pilot, running
browser tests or packaging the Python wheel. The build writes generated assets
to `voice/edith_voice/web/dist/`. Use `npm --prefix frontend run watch` during
development. Reload the page after changes.

The HTML viewers in [mechanical](../mechanical/) belong to the CAD and assembly
studies. They are independent offline exports and stay outside the application
bundle and the Docker build context.
