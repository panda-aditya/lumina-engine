/**
 * scripts/smoke.mjs
 *
 * Browser smoke test of the static site (the GitHub Pages build): serves
 * ./out under the given base path, loads the page in Chromium and checks
 * that a valuation renders, the market-signal toggle works, the company
 * buttons and ?ticker= links switch companies, and nothing throws. Build first with NEXT_PUBLIC_STATIC_SNAPSHOTS=1 and snapshots in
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
  await page.getByRole("heading", { level: 1, name: /is worth/ }).waitFor({ timeout: 20000 });
  await page.getByRole("heading", { level: 2, name: /Market signals/ }).waitFor();
  // the distribution field: 3D pins where WebGL works, the flat SVG field where it does not
  await page.locator("canvas.pin-canvas, svg.field rect").first().waitFor();
  await page.getByText("Static snapshot").waitFor();
  await page.getByRole("radio", { name: "Inform only" }).click();
  await page.getByRole("radio", { name: "Inform only", checked: true }).waitFor();

  const index = JSON.parse(await readFile(join(root, "snapshots", "index.json"), "utf-8"));
  if (index.tickers.length > 1) {
    const [first, second] = index.tickers;
    await page.getByRole("button", { name: second, exact: true }).click();
    await page.getByRole("button", { name: second, pressed: true }).waitFor();
    await page.getByText(`· ${second} ·`, { exact: false }).first().waitFor();
    if (!page.url().includes(`ticker=${second}`)) throw new Error(`address not updated: ${page.url()}`);

    await page.goto(`${origin}${basePath}/?ticker=${first}`, { waitUntil: "networkidle" });
    await page.getByRole("button", { name: first, pressed: true }).waitFor();
  }
  if (errors.length) throw new Error(`page errors: ${errors.join("; ")}`);
  console.log("smoke test passed");
} finally {
  await browser.close();
  server.close();
}
