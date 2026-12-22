"use strict";
//   node tests/test_onepaste.js
const assert = require("assert"), fs = require("fs"), path = require("path");
const P = require("../site/onepaste/onepaste.js");
const apps = JSON.parse(fs.readFileSync(path.join(__dirname, "../site/onepaste/apps.json"), "utf8")).apps;
const by = Object.fromEntries(apps.map(a => [a.id, a])), pick = (...ids) => ids.map(i => by[i]);

// the list itself
assert.strictEqual(new Set(apps.map(a => a.id)).size, apps.length, "duplicate id");
for (const a of apps) {
  assert(Object.keys(a.pkg).length, a.id + " has no packages");
  for (const [l, v] of Object.entries(a.pkg)) {
    assert(P.LISTS[l], `${a.id}: unknown list ${l}`);
    if (typeof v === "object") for (const d of Object.keys(v)) assert(P.SYSTEMS[d] && P.SYSTEMS[d].tools.includes(l), `${a.id}: ${l} on ${d}?`);
    for (const n of typeof v === "object" ? Object.values(v) : [v])
      assert(/^[A-Za-z0-9@._+:\/-]+$/.test(n), `${a.id}: ${n} isn't safe to put in a command`);  // pasted into a shell
  }
  if (a.like) assert(by[a.like], `${a.id}: like → ${a.like} doesn't exist`);
}
// every system and tool works for every app
for (const [s, S] of Object.entries(P.SYSTEMS)) for (const t of S.tools) {
  const r = P.build(apps, s, t);
  assert.strictEqual(r.blocks.reduce((n, b) => n + b.apps.length, 0) + r.skipped.length, apps.length);
  for (const b of r.blocks) assert(b.command && !/undefined|object/.test(b.command), `${s} ${t}: ${b.command}`);
}
// your tool, then a fallback, then greyed out
assert.deepStrictEqual(P.resolve(by.firefox, "windows", "winget"), {list: "winget", direct: true});
assert.deepStrictEqual(P.resolve(by.dolphin, "windows", "winget"), {list: "scoop", direct: false});
assert.deepStrictEqual(P.resolve(by.discord, "ubuntu", "apt"), {list: "flatpak", direct: false});
assert.deepStrictEqual(P.resolve(by.powertoys, "debian", "apt"), {why: "Not on Linux"});
assert.deepStrictEqual(P.resolve(by.git, "other", "flatpak"), {why: "Not in Flatpak"});
assert.deepStrictEqual(P.resolve(by.docker, "arch", "pacman"), {why: "Only in the AUR"});
// commands
const cmd = (s, t, ...ids) => P.build(pick(...ids), s, t).blocks.map(b => b.command);
assert.deepStrictEqual(cmd("windows", "winget", "firefox", "vlc"), ["winget install -e Mozilla.Firefox VideoLAN.VLC"]);
assert.deepStrictEqual(cmd("windows", "scoop", "git", "vlc", "java21", "obs"),
  ["scoop bucket add extras; scoop bucket add java; scoop install main/git extras/vlc java/temurin21-jdk extras/obs-studio"]);
assert.deepStrictEqual(cmd("mac", "brew", "vlc", "git"), ["brew install git && brew install --cask vlc"]);
assert.deepStrictEqual(cmd("ubuntu", "apt", "firefox", "discord"), ["sudo apt update && sudo apt install firefox", "flatpak install flathub com.discordapp.Discord"]);
assert.deepStrictEqual(cmd("debian", "apt", "firefox"), ["sudo apt update && sudo apt install firefox-esr"]);
assert.deepStrictEqual(cmd("arch", "paru", "firefox", "zen"), ["paru -Syu --needed firefox zen-browser-bin"]);
assert.deepStrictEqual(cmd("arch", "pacman", "firefox", "zen"), ["sudo pacman -Syu --needed firefox", "flatpak install flathub app.zen_browser.zen"]);
assert.deepStrictEqual(cmd("cachyos", "pacman", "firefox", "zen"), ["sudo pacman -Syu --needed firefox zen-browser-bin"]);
console.log(`onepaste: ${apps.length} apps ok`);
