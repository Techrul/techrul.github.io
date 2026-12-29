"use strict";
// OnePaste: turns ticked apps into install commands. Pure functions, used by index.html and tests/test_onepaste.js.
(function (root) {
  // systems: Windows and macOS are one each, Linux is one per distro. tools: what you can install with, default first
  var AUR = ["pacman", "yay", "paru", "flatpak"];
  var SYSTEMS = {
    windows: {name: "Windows", os: "windows", tools: ["winget", "scoop", "choco"]},
    mac: {name: "macOS", os: "mac", tools: ["brew"]},
    ubuntu: {name: "Ubuntu", os: "linux", tools: ["apt", "flatpak"], hint: "For 24.04 and newer. Pop!_OS and Zorin should work with this too."},
    debian: {name: "Debian", os: "linux", tools: ["apt", "flatpak"], hint: "For Debian 13."},
    mint: {name: "Mint", os: "linux", tools: ["apt", "flatpak"]},
    fedora: {name: "Fedora", os: "linux", tools: ["dnf", "flatpak"]},
    arch: {name: "Arch", os: "linux", tools: AUR, hint: "EndeavourOS works with this too."},
    cachyos: {name: "CachyOS", os: "linux", tools: AUR},
    manjaro: {name: "Manjaro", os: "linux", tools: AUR},
    opensuse: {name: "openSUSE", os: "linux", tools: ["zypper", "flatpak"], hint: "For Tumbleweed."},
    other: {name: "Steam Deck / other", os: "linux", tools: ["flatpak"]}
  };
  // from: the package lists a tool can use, best first. The first one is the tool's own; the rest are fallbacks
  var TOOLS = {
    winget: {name: "winget", from: ["winget", "scoop", "choco", "pipx"], hint: "Built into Windows 11 and up-to-date Windows 10. Paste into Terminal or PowerShell."},
    scoop: {name: "Scoop", from: ["scoop", "winget", "choco", "pipx"], hint: "Paste into PowerShell, not as admin.", setup: "https://scoop.sh"},
    choco: {name: "Chocolatey", from: ["choco", "winget", "scoop", "pipx"], hint: "Paste into PowerShell opened as admin.", setup: "https://chocolatey.org/install"},
    brew: {name: "Homebrew", from: ["brew", "pipx"], hint: "Paste into Terminal.", setup: "https://brew.sh"},
    apt: {name: "apt", from: ["apt", "flatpak", "aptnew", "pipx"], hint: ""},
    aptnew: {name: "apt on Ubuntu 26.04+", from: ["aptnew"], needs: "Ubuntu 26.04 or newer", hint: ""},
    dnf: {name: "dnf", from: ["dnf", "flatpak", "pipx"], hint: ""},
    zypper: {name: "zypper", from: ["zypper", "flatpak", "pipx"], hint: ""},
    pacman: {name: "pacman", stale: "sudo pacman -Syu", from: ["pacman", "flatpak", "pipx"], hint: "Official packages only, unless an app needs something else. Pick yay or paru to use the AUR for everything."},
    yay: {name: "yay", stale: "yay -Syu", from: ["pacman", "aur", "flatpak", "pipx"], hint: "Official packages and the AUR in one command. AUR packages are made by users, so give them a quick look first.", also: "It installs from the AUR. Packages there can be made by anyone, so give them a quick look first.", setup: "https://github.com/Jguer/yay#installation"},
    paru: {name: "paru", stale: "paru -Syu", from: ["pacman", "aur", "flatpak", "pipx"], hint: "Official packages and the AUR in one command. AUR packages are made by users, so give them a quick look first.", also: "It installs from the AUR. Packages there can be made by anyone, so give them a quick look first.", setup: "https://github.com/Morganamilo/paru#installation"},
    flatpak: {name: "Flatpak", from: ["flatpak", "pipx"], hint: "Apps come from Flathub.", setup: "https://flathub.org/setup"},
    pipx: {name: "pipx", from: ["pipx"], hint: "It installs Python tools.", setup: "https://pipx.pypa.io/"}
  };
  var LISTS = {winget: "windows", scoop: "windows", choco: "windows", brew: "mac", apt: "linux", aptnew: "linux", dnf: "linux", pacman: "linux", zypper: "linux", flatpak: "linux", aur: "linux", pipx: "any"};

  // a package name is one string for every distro, or an object listing only the distros that have it
  function pkg(app, list, sys) { var v = app.pkg[list]; return v && typeof v === "object" ? v[sys] : v; }

  // every package list that has this app on this system
  function ways(app, sys) {
    var all = [];
    SYSTEMS[sys].tools.forEach(function (t) { TOOLS[t].from.forEach(function (l) { if (all.indexOf(l) < 0 && pkg(app, l, sys)) all.push(l); }); });
    return all;
  }

  // where to read about a package before installing it, or nothing if that list has no such page
  var BUCKETS = {main: "ScoopInstaller/Main", extras: "ScoopInstaller/Extras", java: "ScoopInstaller/Java", versions: "ScoopInstaller/Versions"};
  function page(app, list, sys) {
    var n = pkg(app, list, sys), b;
    if (list === "winget") return "https://github.com/microsoft/winget-pkgs/tree/master/manifests/" + n.charAt(0).toLowerCase() + "/" + n.split(".").join("/");
    if (list === "scoop") { b = n.split("/"); return BUCKETS[b[0]] && "https://github.com/" + BUCKETS[b[0]] + "/blob/master/bucket/" + b[1] + ".json"; }
    if (list === "choco") return "https://community.chocolatey.org/packages/" + n;
    if (list === "brew") return "https://formulae.brew.sh/" + (n.indexOf("cask:") ? "formula/" + n : "cask/" + n.slice(5));
    if (list === "flatpak") return "https://flathub.org/apps/" + n;
    if (list === "aur") return "https://aur.archlinux.org/packages/" + n;
    if (list === "pipx") return "https://pypi.org/project/" + n + "/";
    if (list === "dnf") return "https://packages.fedoraproject.org/search?query=" + encodeURIComponent(n);
    if (list === "zypper") return "https://software.opensuse.org/package/" + n;
    if (list === "apt" && sys === "debian") return "https://packages.debian.org/stable/" + n;
    if ((list === "apt" || list === "aptnew") && sys === "ubuntu") return "https://packages.ubuntu.com/search?searchon=names&exact=1&suite=all&keywords=" + encodeURIComponent(n);
    if (list === "pacman" && typeof app.pkg.pacman === "string") return "https://archlinux.org/packages/?name=" + encodeURIComponent(n);  // not for packages only CachyOS or Manjaro have
  }

  // where an app comes from on this system with this tool: {list, direct} or {why} when it can't be installed.
  // want: a list picked for this app by hand. app.prefer: a list to use before the fallbacks, for when the app's own
  // makers publish it there (Blip in the AUR) and you haven't asked for Flatpak
  function resolve(app, sys, tool, want) {
    var T = TOOLS[tool], can = ways(app, sys), hit = T.from.filter(function (l) { return pkg(app, l, sys); })[0];
    if (hit !== T.from[0] && tool !== "flatpak" && can.indexOf(app.prefer) >= 0) hit = app.prefer;
    if (can.indexOf(want) >= 0) hit = want;
    if (hit) return {list: hit, direct: hit === T.from[0]};
    if (SYSTEMS[sys].tools.indexOf("yay") >= 0 && app.pkg.aur && tool === "pacman") return {why: "Only in the AUR"};
    var os = SYSTEMS[sys].os;
    if (app.why && app.why[os]) return {why: app.why[os]};  // it exists there, just not as a (stable) package
    var there = Object.keys(app.pkg).some(function (l) { return LISTS[l] === os; });
    return {why: there ? "Not in " + T.name : "Not on " + (os === "linux" ? "Linux" : SYSTEMS[sys].name)};
  }

  function command(tool, names) {
    if (tool === "winget") return "winget install -e " + names.join(" ");
    if (tool === "scoop") {
      var buckets = names.map(function (n) { return n.split("/")[0]; }).filter(function (b, i, a) { return b !== "main" && a.indexOf(b) === i; });
      return buckets.map(function (b) { return "scoop bucket add " + b + "; "; }).join("") + "scoop install " + names.join(" ");
    }
    if (tool === "choco") return "choco install " + names.join(" ");
    if (tool === "brew") {
      var casks = names.filter(function (n) { return n.indexOf("cask:") === 0; }).map(function (n) { return n.slice(5); });
      var formulae = names.filter(function (n) { return n.indexOf("cask:") !== 0; });
      return [formulae.length && "brew install " + formulae.join(" "), casks.length && "brew install --cask " + casks.join(" ")].filter(Boolean).join(" && ");
    }
    if (tool === "apt" || tool === "aptnew") return "sudo apt update && sudo apt install " + names.join(" ");
    if (tool === "dnf") return "sudo dnf install " + names.join(" ");
    if (tool === "zypper") return "sudo zypper install " + names.join(" ");
    // no -u, so nothing else gets updated. Never -Sy alone: Arch doesn't support that, it can break other packages
    if (tool === "pacman") return "sudo pacman -S --needed " + names.join(" ");
    if (tool === "yay" || tool === "paru") return tool + " -S --needed " + names.join(" ");
    if (tool === "pipx") return names.map(function (n) { return "pipx install " + n; }).join(" && ");
    if (tool === "flatpak") return "flatpak install flathub " + names.join(" ");
  }

  // ticked apps -> {blocks: [{tool, apps, command, after, missing}], skipped: [{app, why}]}. Your tool's block comes first.
  // after: steps to do once it's installed. missing: your tool has none of these apps (so they weren't moved by choice).
  // want: {app id: list} picked by hand. helper: what installs from the AUR when your tool can't
  function build(apps, sys, tool, want, helper) {
    var by = {}, order = [], skipped = [];
    TOOLS[tool].from.concat(Object.keys(LISTS)).forEach(function (l) { var t = runs(l, tool, helper); if (order.indexOf(t) < 0) order.push(t); });
    apps.forEach(function (a) {
      var r = resolve(a, sys, tool, want && want[a.id]);
      if (!r.list) return skipped.push({app: a, why: r.why});
      var t = runs(r.list, tool, helper);
      (by[t] = by[t] || []).push({app: a, name: pkg(a, r.list, sys), after: a.after && (a.after[r.list] || a.after[SYSTEMS[sys].os])});
    });
    return {skipped: skipped, blocks: order.filter(function (t) { return by[t]; }).map(function (t) {
      return {tool: t, apps: by[t].map(function (x) { return x.app; }), command: command(t, by[t].map(function (x) { return x.name; })), after: by[t].map(function (x) { return x.after; }).filter(Boolean),
        missing: by[t].every(function (x) { return !ways(x.app, sys).some(function (l) { return runs(l, tool, helper) === tool; }); })};
    })};
  }
  // which tool installs from a list: yay and paru handle both pacman's packages and the AUR
  function runs(list, tool, helper) {
    var h = tool === "yay" || tool === "paru";
    return list === "aur" ? (h ? tool : helper || "yay") : list === "pacman" && h ? tool : list;
  }

  var api = {SYSTEMS: SYSTEMS, TOOLS: TOOLS, LISTS: LISTS, pkg: pkg, ways: ways, page: page, runs: runs, resolve: resolve, command: command, build: build};
  if (typeof module !== "undefined" && module.exports) module.exports = api; else root.OnePaste = api;
})(this);
