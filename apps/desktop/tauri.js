// Runs the Tauri CLI with a CSP that allows the API the web build will call.
// Both read NEXT_PUBLIC_API_URL, so they cannot disagree.
import { readFileSync } from "node:fs";
import cli from "@tauri-apps/cli";

const args = process.argv.slice(2);

if (args[0] === "dev" || args[0] === "build") {
  const config = JSON.parse(
    readFileSync(new URL("src-tauri/tauri.conf.json", import.meta.url), "utf8")
  );
  const api = new URL(process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").origin;
  const csp = config.tauri.security.csp.replace("connect-src 'self'", `connect-src 'self' ${api}`);
  args.splice(1, 0, "--config", JSON.stringify({ tauri: { security: { csp } } }));
}

cli.run(args, "pnpm tauri").catch((error) => {
  cli.logError(error.message);
  process.exit(1);
});
