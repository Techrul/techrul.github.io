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
  for (const [m, n] of Object.entries(a.pkg)) {
    assert(P.MANAGERS[m], `${a.id}: unknown manager ${m}`);
    assert(/^[A-Za-z0-9@._+:\/-]+$/.test(n), `${a.id}: ${n} isn't safe to put in a command`);  // pasted into a shell
  }
  if (a.like) assert(by[a.like], `${a.id}: like → ${a.like} doesn't exist`);
}
// your manager, then the fallback, then greyed out
assert.deepStrictEqual(P.resolve(by.firefox, "winget"), {via: "winget", direct: true});
assert.deepStrictEqual(P.resolve(by.dolphin, "winget"), {via: "scoop", direct: false});
assert.deepStrictEqual(P.resolve(by.discord, "apt"), {via: "flatpak", direct: false});
assert.deepStrictEqual(P.resolve(by.powertoys, "apt"), {why: "Not on Linux"});
assert.deepStrictEqual(P.resolve(by.git, "flatpak"), {why: "Not in Flatpak"});
// commands
const cmd = (m, ...ids) => P.build(pick(...ids), m).blocks.map(b => b.command);
assert.deepStrictEqual(cmd("winget", "firefox", "vlc"), ["winget install -e Mozilla.Firefox VideoLAN.VLC"]);
assert.deepStrictEqual(cmd("scoop", "git", "vlc", "java21", "obs"),
  ["scoop bucket add extras; scoop bucket add java; scoop install main/git extras/vlc java/temurin21-jdk extras/obs-studio"]);
assert.deepStrictEqual(cmd("brew", "vlc", "git"), ["brew install git && brew install --cask vlc"]);
assert.deepStrictEqual(cmd("apt", "discord", "git"), ["sudo apt update && sudo apt install git", "flatpak install flathub com.discordapp.Discord"]);
assert.deepStrictEqual(cmd("pacman", "ventoy"), ["yay -S --needed ventoy-bin"]);
const mixed = P.build(pick("rufus", "vlc"), "dnf");
assert.strictEqual(mixed.blocks.length, 1); assert.strictEqual(mixed.skipped[0].why, "Not on Linux");
console.log(`onepaste: ${apps.length} apps ok`);
