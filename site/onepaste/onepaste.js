"use strict";
// OnePaste: turns ticked apps into install commands. Pure functions, used by index.html and tests/test_onepaste.js.
(function (root) {
  var OS = {
    windows: {name: "Windows", managers: ["winget", "scoop", "choco"]},
    mac: {name: "macOS", managers: ["brew"]},
    linux: {name: "Linux", managers: ["apt", "dnf", "pacman", "zypper", "flatpak"]}
  };
  // then: where to look when an app isn't in this manager, best first
  var MANAGERS = {
    winget: {name: "winget", os: "windows", then: ["scoop", "choco"], hint: "Built into Windows 11 and up-to-date Windows 10. Paste into Terminal or PowerShell."},
    scoop: {name: "Scoop", os: "windows", then: ["winget", "choco"], hint: "Paste into PowerShell, not as admin.", setup: "https://scoop.sh"},
    choco: {name: "Chocolatey", os: "windows", then: ["winget", "scoop"], hint: "Paste into PowerShell opened as admin.", setup: "https://chocolatey.org/install"},
    brew: {name: "Homebrew", os: "mac", then: [], hint: "Paste into Terminal.", setup: "https://brew.sh"},
    apt: {name: "apt", os: "linux", then: ["flatpak"], hint: "Debian, Ubuntu, Mint, Pop!_OS and friends."},
    dnf: {name: "dnf", os: "linux", then: ["flatpak"], hint: "Fedora."},
    pacman: {name: "pacman", os: "linux", then: ["flatpak", "aur"], hint: "Arch, CachyOS, EndeavourOS and Manjaro. Updates your system too, because Arch doesn’t support partial upgrades."},
    zypper: {name: "zypper", os: "linux", then: ["flatpak"], hint: "openSUSE Tumbleweed."},
    flatpak: {name: "Flatpak", os: "linux", then: [], hint: "Any distro, including Steam Deck. Apps come from Flathub.", setup: "https://flathub.org/setup"},
    aur: {name: "AUR", os: "linux", then: [], hint: "Uses yay (swap in paru if that’s yours). AUR packages are made by users, so give them a quick look first.", tool: "yay", setup: "https://github.com/Jguer/yay#installation"}
  };

  // where an app comes from for this manager: {via, direct} or {why} when it can't be installed
  function resolve(app, m) {
    if (app.pkg[m]) return {via: m, direct: true};
    var M = MANAGERS[m], alt = M.then.filter(function (x) { return app.pkg[x]; })[0];
    if (alt) return {via: alt, direct: false};
    var onOS = Object.keys(app.pkg).some(function (x) { return MANAGERS[x].os === M.os; });
    return {why: onOS ? "Not in " + M.name : "Not on " + OS[M.os].name};
  }

  function command(m, names) {
    if (m === "winget") return "winget install -e " + names.join(" ");
    if (m === "scoop") {
      var buckets = names.map(function (n) { return n.split("/")[0]; }).filter(function (b, i, a) { return b !== "main" && a.indexOf(b) === i; });
      return buckets.map(function (b) { return "scoop bucket add " + b + "; "; }).join("") + "scoop install " + names.join(" ");
    }
    if (m === "choco") return "choco install " + names.join(" ");
    if (m === "brew") {
      var casks = names.filter(function (n) { return n.indexOf("cask:") === 0; }).map(function (n) { return n.slice(5); });
      var formulae = names.filter(function (n) { return n.indexOf("cask:") !== 0; });
      return [formulae.length && "brew install " + formulae.join(" "), casks.length && "brew install --cask " + casks.join(" ")].filter(Boolean).join(" && ");
    }
    if (m === "apt") return "sudo apt update && sudo apt install " + names.join(" ");
    if (m === "dnf") return "sudo dnf install " + names.join(" ");
    if (m === "pacman") return "sudo pacman -Syu --needed " + names.join(" ");
    if (m === "zypper") return "sudo zypper install " + names.join(" ");
    if (m === "flatpak") return "flatpak install flathub " + names.join(" ");
    if (m === "aur") return "yay -S --needed " + names.join(" ");
  }

  // ticked apps -> {blocks: [{manager, apps, command}] (your manager first), skipped: [{app, why}]}
  function build(apps, m) {
    var by = {}, skipped = [];
    apps.forEach(function (a) {
      var r = resolve(a, m);
      if (r.via) (by[r.via] = by[r.via] || []).push(a); else skipped.push({app: a, why: r.why});
    });
    var blocks = [m].concat(MANAGERS[m].then).filter(function (x) { return by[x]; }).map(function (x) {
      return {manager: x, apps: by[x], command: command(x, by[x].map(function (a) { return a.pkg[x]; }))};
    });
    return {blocks: blocks, skipped: skipped};
  }

  var api = {OS: OS, MANAGERS: MANAGERS, resolve: resolve, command: command, build: build};
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.OnePaste = api;
})(this);
