import { build, context } from "esbuild";

const watch = process.argv.includes("--watch");
const options = {
  entryPoints: {
    live: "src/App.tsx",
    fleet: "src/fleet/fleet.css",
    battery: "src/analytics/battery.css",
  },
  bundle: true,
  target: "es2022",
  minify: !watch,
  legalComments: "eof",
  outdir: "../voice/edith_voice/web/dist",
  logLevel: "info",
};

if (watch) await (await context(options)).watch();
else await build(options);
