"use strict";
//   node tests/test_onepaste.js
const assert = require("assert"), fs = require("fs"), path = require("path");
const P = require("../site/onepaste/onepaste.js");
const apps = JSON.parse(fs.readFileSync(path.join(__dirname, "../site/onepaste/apps.json"), "utf8")).apps;
const by = Object.fromEntries(apps.map(a => [a.id, a])), pick = (...ids) => ids.map(i => by[i]);

// the list itself
assert.strictEqual(new Set(apps.map(a => a.id)).size, apps.length, "duplicate id");
for (const a of apps) {
  assert(Object.keys(a.pkg).length || a.site, a.id + " has no packages");
  if (a.site) assert(a.web && a.why, a.id + ": site needs a website and a reason");
  assert(a.web || a.src, a.id + " has no website or source");
  for (const u of [a.web, a.src]) assert(!u || /^https:\/\/[^\s"<>]+$/.test(u), `${a.id}: ${u}`);
  for (const [l, v] of Object.entries(a.pkg)) {
    assert(P.LISTS[l], `${a.id}: unknown list ${l}`);
    if (typeof v === "object") for (const d of Object.keys(v)) assert(P.SYSTEMS[d] && P.SYSTEMS[d].tools.some(t => P.TOOLS[t].from.includes(l)), `${a.id}: ${l} on ${d}?`);
    for (const n of typeof v === "object" ? Object.values(v) : [v])
      assert(/^[A-Za-z0-9@._+:\/-]+$/.test(n), `${a.id}: ${n} isn't safe to put in a command`);  // pasted into a shell
  }
  if (a.prefer) assert(a.pkg[a.prefer], a.id + ": prefers a list it isn't in");
  if (a.like) assert(by[a.like], `${a.id}: like → ${a.like} doesn't exist`);
}
// every icon belongs to an app, and every picture the page asks for exists
const icons = JSON.parse(fs.readFileSync(path.join(__dirname, "../site/onepaste/icons.json"), "utf8")), from = JSON.parse(fs.readFileSync(path.join(__dirname, "../scripts/onepaste_icons.json"), "utf8"));
for (const [id, v] of Object.entries(icons)) {
  assert(by[id], "icon for an app that isn't listed: " + id);
  assert(v !== 1 || fs.existsSync(path.join(__dirname, `../site/onepaste/icons/${id}.webp`)), "missing icon: " + id);
}
assert.deepStrictEqual(Object.keys(from).filter(i => icons[i] !== 1), [], "run scripts/onepaste_icons.py");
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
// package pages
for (const a of apps) for (const s of Object.keys(P.SYSTEMS)) for (const l of P.ways(a, s)) { const u = P.page(a, l, s); assert(u === undefined || /^https:\/\/[^\s"<>]+$/.test(u) && !/undefined|object/.test(u), `${a.id} ${l}: ${u}`); }
assert.strictEqual(P.page(by.vlc, "winget", "windows"), "https://github.com/microsoft/winget-pkgs/tree/master/manifests/v/VideoLAN/VLC");
assert.strictEqual(P.page(by.vlc, "brew", "mac"), "https://formulae.brew.sh/cask/vlc");
assert.strictEqual(P.page(by.resolve, "pacman", "cachyos"), undefined);
// commands
const cmd = (s, t, ...ids) => P.build(pick(...ids), s, t).blocks.map(b => b.command);
assert.deepStrictEqual(cmd("windows", "winget", "firefox", "vlc"), ["winget install -e Mozilla.Firefox VideoLAN.VLC"]);
assert.deepStrictEqual(cmd("windows", "scoop", "git", "vlc", "java21", "obs"),
  ["scoop bucket add extras; scoop bucket add java; scoop install main/git extras/vlc java/temurin21-jdk extras/obs-studio"]);
assert.deepStrictEqual(cmd("mac", "brew", "vlc", "git"), ["brew install git && brew install --cask vlc"]);
assert.deepStrictEqual(cmd("ubuntu", "apt", "firefox", "discord"), ["sudo apt update && sudo apt install firefox", "flatpak install flathub com.discordapp.Discord"]);
assert.deepStrictEqual(cmd("debian", "apt", "firefox"), ["sudo apt update && sudo apt install firefox-esr"]);
assert.deepStrictEqual(cmd("arch", "paru", "firefox", "zen"), ["paru -S --needed firefox zen-browser-bin"]);
assert.deepStrictEqual(cmd("arch", "pacman", "firefox", "zen"), ["sudo pacman -S --needed firefox", "flatpak install flathub app.zen_browser.zen"]);
assert.deepStrictEqual(cmd("cachyos", "pacman", "firefox", "zen"), ["sudo pacman -S --needed firefox zen-browser-bin"]);
// in Ubuntu 26.04's apt but not 24.04's: its own command, so it can't break the main one, and Flatpak comes first
assert.deepStrictEqual(cmd("ubuntu", "apt", "starship", "git"), ["sudo apt update && sudo apt install git", "sudo apt update && sudo apt install starship"]);
assert.deepStrictEqual(cmd("debian", "apt", "starship", "git"), ["sudo apt update && sudo apt install starship git"].map(c => c.replace("starship git", pick("starship", "git").map(a => P.pkg(a, "apt", "debian")).join(" "))));
assert.deepStrictEqual(P.resolve(by.prism, "ubuntu", "apt"), {list: "flatpak", direct: false});
assert.deepStrictEqual(P.resolve(by.starship, "mint", "apt"), {why: "Not in apt"});
for (const a of apps) assert(!(P.pkg(a, "aptnew", "ubuntu") && P.pkg(a, "apt", "ubuntu")), a.id + ": in both apt and aptnew");
// installing never updates everything else, and never does a partial upgrade
for (const [s, S] of Object.entries(P.SYSTEMS)) for (const t of S.tools) for (const b of P.build(apps, s, t).blocks) assert(!/ -Sy|upgrade/.test(b.command), b.command);
// pipx is the last fallback everywhere, and some apps need a step afterwards or have their own reason for being left out
assert.deepStrictEqual(cmd("windows", "winget", "sherlock"), ["pipx install sherlock-project"]);
assert.deepStrictEqual(cmd("arch", "yay", "kitty", "sherlock"), ["yay -S --needed kitty", "pipx install sherlock-project"]);
const steps = (s, t, id) => P.build(pick(id), s, t).blocks[0].after.join();
assert(/`rustup-init`/.test(steps("fedora", "dnf", "rust")) && /`rustup default stable`/.test(steps("arch", "paru", "rust")) && /Build Tools/.test(steps("windows", "scoop", "rust")));
assert.strictEqual(steps("arch", "pacman", "kitty"), "");
assert.deepStrictEqual(P.resolve(by.konsole, "windows", "winget"), {why: "Only test builds on Windows"});
assert.deepStrictEqual(P.resolve(by.warp, "ubuntu", "apt"), {why: "Needs its own repo on Linux"});
// only on its own site, except where a distro packages it
assert.deepStrictEqual(P.resolve(by.resolve, "windows", "winget"), {why: "Only on Blackmagic’s site"});
assert.deepStrictEqual(P.resolve(by.resolve, "arch", "paru"), {why: "Only on Blackmagic’s site"});
assert.deepStrictEqual(cmd("cachyos", "pacman", "resolve", "godot"), ["sudo pacman -S --needed davinci-resolve godot"]);
// Blip's makers publish it in the AUR, so Arch uses that even with pacman picked; other distros and Flatpak users don't
assert.deepStrictEqual(cmd("arch", "pacman", "blip", "git"), ["sudo pacman -S --needed git", "yay -S --needed blipnet"]);
assert.deepStrictEqual(cmd("arch", "flatpak", "blip"), ["flatpak install flathub net.blip.Blip"]);
assert.deepStrictEqual(cmd("fedora", "dnf", "blip"), ["flatpak install flathub net.blip.Blip"]);
// picking a method for one app by hand
const by_hand = (s, t, want, helper, ...ids) => P.build(pick(...ids), s, t, want, helper).blocks;
assert.deepStrictEqual(by_hand("arch", "pacman", {blip: "flatpak"}, "", "blip").map(b => b.command), ["flatpak install flathub net.blip.Blip"]);
assert.deepStrictEqual(by_hand("arch", "pacman", {chrome: "aur"}, "paru", "chrome").map(b => b.command), ["paru -S --needed google-chrome"]);
assert.deepStrictEqual(by_hand("windows", "winget", {vlc: "scoop"}, "", "firefox", "vlc").map(b => [b.tool, b.missing]), [["winget", false], ["scoop", false]]);
assert.deepStrictEqual(by_hand("ubuntu", "flatpak", {git: "apt"}, "", "git").map(b => b.command), ["sudo apt update && sudo apt install git"]);
assert.deepStrictEqual(P.resolve(by.git, "ubuntu", "apt", "scoop"), {list: "apt", direct: true});  // a choice that isn't possible here
assert.deepStrictEqual(P.ways(by.blip, "arch"), ["flatpak", "aur"]);
assert.deepStrictEqual(cmd("arch", "yay", "blip", "git"), ["yay -S --needed blipnet git"]);
console.log(`onepaste: ${apps.length} apps ok`);
