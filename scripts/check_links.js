"use strict";
// Check OnePaste's links: every app's website and source code, and a few package pages per package manager (the package
// names themselves are checked by check_packages.py). Only fails on links that are really gone, since plenty of sites
// turn scripts away.
//   node scripts/check_links.js
const fs = require("fs"), path = require("path"), P = require("../site/onepaste/onepaste.js");
const apps = JSON.parse(fs.readFileSync(path.join(__dirname, "../site/onepaste/apps.json"), "utf8")).apps;
const urls = new Map(), seen = {};
for (const a of apps) {
  for (const k of ["web", "src"]) if (a[k]) urls.set(a[k], `${a.id} ${k}`);
  for (const s of Object.keys(P.SYSTEMS)) for (const l of P.ways(a, s)) {
    const u = P.page(a, l, s), key = l + "/" + (l === "scoop" ? a.pkg.scoop.split("/")[0] : l === "apt" ? s : "");
    if (u && !urls.has(u) && (seen[key] = (seen[key] || 0) + 1) <= 3) urls.set(u, `${a.id} on ${key}`);
  }
}
async function status(u) {
  for (let i = 0; ; i++) {
    try {
      const r = await fetch(u, {signal: AbortSignal.timeout(25000), headers: {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0", Accept: "text/html,*/*"}});
      return [r.status, r.url];
    } catch (e) { if (i === 2) return [e.cause && e.cause.code || e.name, u]; await new Promise(f => setTimeout(f, 3000)); }
  }
}
(async () => {
  const todo = [...urls]; let bad = 0, unsure = 0;
  await Promise.all([...Array(12)].map(async () => {
    for (let x; (x = todo.shift());) {
      const [s, to] = await status(x[0]);
      if ([404, 410, "ENOTFOUND"].includes(s)) { bad++; console.log(`::error::${x[1]}: ${s} ${x[0]}`); }
      else if (s !== 200) { unsure++; console.log(`  can't tell (${s}): ${x[1]} ${x[0]}`); }
      else if (new URL(to).host.replace(/^www\./, "") !== new URL(x[0]).host.replace(/^www\./, "")) console.log(`  moved: ${x[1]} ${x[0]} -> ${to}`);
    }
  }));
  console.log(`${urls.size} links: ${bad} gone, ${unsure} can't tell`);
  process.exit(bad ? 1 : 0);
})();
