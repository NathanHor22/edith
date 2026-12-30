import { mkdir, writeFile } from "node:fs/promises";
import { build } from "esbuild";

const outdir = "dist/desktop";
await mkdir(outdir, { recursive: true });
await build({
  entryPoints: { host: "src/desktop.tsx", fleet: "src/fleet/fleet.css" },
  bundle: true, minify: true, legalComments: "eof", target: "es2022", outdir,
});
await writeFile(outdir + "/index.html", `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>EDITH Q&amp;A</title><link rel="stylesheet" href="fleet.css"></head>
<body><div id="root"></div><script src="host.js"></script></body></html>`);
