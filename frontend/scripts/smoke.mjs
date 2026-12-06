/**
 * scripts/smoke.mjs
 *
 * Browser smoke test of the static site (the GitHub Pages build): serves
 * ./out under the given base path, loads the page in Chromium and checks
 * that a valuation renders, the market-signal toggle works and nothing
 * throws. Build first with NEXT_PUBLIC_STATIC_SNAPSHOTS=1 and snapshots in
 * public/snapshots (backend: python -m scripts.build_snapshots --demo).
 *
 * Usage: node scripts/smoke.mjs [basePath]   (default /lumina-engine)
 */

import { createServer } from "node:http";
import { readFile, stat } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { chromium } from "playwright";

const basePath = process.argv[2] ?? "/lumina-engine";
const root = join(process.cwd(), "out");
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".json": "application/json" };

const server = createServer(async (req, res) => {
  const url = new URL(req.url ?? "/", "http://localhost");
  if (!url.pathname.startsWith(basePath)) return void res.writeHead(404).end();
  let path = normalize(join(root, decodeURIComponent(url.pathname.slice(basePath.length))));
  if (!path.startsWith(root)) return void res.writeHead(403).end();
  try {
    if ((await stat(path)).isDirectory()) path = join(path, "index.html");
    res.writeHead(200, { "Content-Type": types[extname(path)] ?? "application/octet-stream" });
    res.end(await readFile(path));
  } catch {
    res.writeHead(404).end();
  }
});
await new Promise((resolve) => server.listen(0, resolve));
const origin = `http://localhost:${server.address().port}`;

const browser = await chromium.launch();
const errors = [];
try {
  const page = await browser.newPage();
  page.on("pageerror", (error) => errors.push(String(error)));
  await page.goto(`${origin}${basePath}/`, { waitUntil: "networkidle" });
  await page.getByText("Intrinsic value per share", { exact: false }).first().waitFor({ timeout: 20000 });
  await page.getByText("Market Signals").waitFor();
  await page.getByText("Static snapshot").waitFor();
  await page.getByRole("radio", { name: "Inform only" }).click();
  await page.getByRole("radio", { name: "Inform only", checked: true }).waitFor();
  if (errors.length) throw new Error(`page errors: ${errors.join("; ")}`);
  console.log("smoke test passed");
} finally {
  await browser.close();
  server.close();
}
