#!/usr/bin/env python3
"""Check that every package name in site/onepaste/apps.json still exists in its package manager.

    python3 scripts/check_packages.py            # everything (needs Docker for apt, dnf, pacman and zypper)
    python3 scripts/check_packages.py winget brew  # just these

apps.json lists, per app, its package name in each manager: Scoop as bucket/name, Homebrew as name or cask:name.
For apt and pacman the name is either one string (every distro has it) or an object listing just the distros that do:
{"ubuntu": "firefox", "debian": "firefox-esr"}. Each distro is checked in its own container (Ubuntu in both 24.04 and
the newest LTS). Disabled Homebrew packages and discontinued Flatpaks count as missing. Exits 1 if anything is missing, so the weekly workflow run fails and GitHub emails.
--hints also looks for apps we don't list yet for a manager, under the names they have elsewhere.
"""
import functools
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UA = "techrul.github.io package-name check (github.com/Techrul/techrul.github.io)"
BUCKETS = {"main": "ScoopInstaller/Main", "extras": "ScoopInstaller/Extras", "versions": "ScoopInstaller/Versions",
           "java": "ScoopInstaller/Java", "games": "Calinou/scoop-games"}


def get(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=90) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            err = e
        except OSError as e:
            err = e
        time.sleep(5 * (i + 1))
    raise err


def repo_files(repo, path):
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout",
                        f"https://github.com/{repo}.git", d], check=True)
        return subprocess.run(["git", "-C", d, "ls-tree", "-r", "--name-only", "HEAD", path], check=True,
                              capture_output=True, text=True).stdout.splitlines()


def docker(image, script, names):
    r = subprocess.run(["docker", "run", "--rm", "-i", image, "sh", "-c", script], input="\n".join(names) + "\n",
                       capture_output=True, text=True, timeout=900)
    found = {ln[3:].strip() for ln in r.stdout.splitlines() if ln.startswith("OK ")}
    if not found:
        raise RuntimeError(f"{image}: found nothing at all, so the check itself broke: {r.stderr[-600:]}")
    return found


def winget(names):
    ids = {f.rsplit("/", 1)[-1][:-len(".installer.yaml")] for f in repo_files("microsoft/winget-pkgs", "manifests")
           if f.endswith(".installer.yaml")}
    return {n for n in names if n in ids}


def scoop(names):
    have = set()
    for bucket in {n.split("/")[0] for n in names if "/" in n}:
        have |= {f"{bucket}/{f[7:-5]}" for f in repo_files(BUCKETS[bucket], "bucket") if f.endswith(".json")}
    return {n for n in names if n in have}


def choco(names):
    ok = set()
    for n in names:
        q = urllib.parse.quote(f"tolower(Id) eq '{n.lower()}' and IsLatestVersion")
        if b"<entry" in (get(f"https://community.chocolatey.org/api/v2/Packages()?$filter={q}&$top=1") or b""):
            ok.add(n)
        time.sleep(0.4)
    return ok


def brew(names):
    have = {"cask:" + c["token"] for c in json.loads(get("https://formulae.brew.sh/api/cask.json")) if not c.get("disabled")}
    for f in json.loads(get("https://formulae.brew.sh/api/formula.json")):
        if not f.get("disabled"):
            have |= {f["name"], *f.get("aliases", [])}
    return {n for n in names if n in have}


APT = ("apt-get update -qq >/dev/null 2>&1; while read p; do apt-cache policy \"$p\" 2>/dev/null | "
       "grep -q 'Candidate: [0-9]' && echo \"OK $p\"; done")
PACMAN = "pacman -Sy >/dev/null 2>&1; pacman -Ssq | sed 's/^/OK /'"
# managers whose package names depend on the distro: {manager: (script, {distro: [images that must all have it]})}
DISTROS = {
    "apt": (APT, {"ubuntu": ["ubuntu:24.04", "ubuntu:latest"], "debian": ["debian:stable"], "mint": ["linuxmintd/mint22-amd64"]}),
    "pacman": (PACMAN, {"arch": ["archlinux:latest"], "cachyos": ["cachyos/cachyos:latest"], "manjaro": ["manjarolinux/base:latest"]}),
}


def in_distro(m, distro, names):
    script, images = DISTROS[m][0], DISTROS[m][1][distro]
    ok = set(names)
    for image in images:
        ok &= docker(image, script, names)
    return ok


def dnf(names):
    return docker("fedora:latest", "xargs dnf -q repoquery --qf 'OK %{name}\\n'", names) & set(names)


def zypper(names):
    return docker("opensuse/tumbleweed", "zypper -q ref >/dev/null 2>&1; while read p; do zypper -q -n info \"$p\" "
                  "</dev/null 2>/dev/null | grep -q '^Name *: ' && echo \"OK $p\"; done", names)


def flatpak(names):
    ok = set()
    for n in names:
        # discontinued apps stay listed; their repo's flathub.json says so
        meta = get(f"https://raw.githubusercontent.com/flathub/{n}/HEAD/flathub.json") or b""
        if b'"end-of-life"' not in meta and get(f"https://flathub.org/api/v2/summary/{n}"):
            ok.add(n)
        time.sleep(0.2)
    return ok


def aur(names):
    q = "&".join("arg[]=" + urllib.parse.quote(n) for n in names)
    return {p["Name"] for p in json.loads(get("https://aur.archlinux.org/rpc/v5/info?" + q))["results"]}


EXTRA = "firefox-esr steam-installer steam steam-launcher signal-desktop-beta telegram-desktop telegram-desktop-bin yay paru brave-bin brave-browser google-chrome visual-studio-code-bin vscode code vscodium vscodium-bin codium heroic-games-launcher heroic-games-launcher-bin localsend localsend-bin protonup-qt zen-browser zen-browser-bin librewolf librewolf-bin zoom slack-desktop spotify spotify-launcher onlyoffice-bin joplin-desktop joplin joplin-appimage blockbench blockbench-bin losslesscut-bin ventoy ventoy-bin balena-etcher etcher-bin modrinth-app modrinth-app-bin bottles anki anki-bin intellij-idea-community-edition intellij-idea-community-edition-bin intellij-idea-ultimate-edition jetbrains-toolbox github-desktop github-desktop-bin turbowarp-desktop-bin jellyfin-desktop jellyfin-media-player powershell powershell-bin bitwarden bitwarden-bin obsidian dolphin-emu lutris retroarch prismlauncher rpi-imager protonvpn-app proton-vpn-gtk-app tor-browser torbrowser-launcher tor-browser-bin docker-desktop notion-app-electron fastfetch starship zed ghostty openjdk-21-jdk openjdk-25-jdk java-21-openjdk java-25-openjdk-devel chromium mint-meta-codecs tailscale veracrypt handbrake HandBrake-gui handbrake-gtk element-desktop vivaldi discord 7zip".strip()

CHECKS = {f.__name__: f for f in (winget, scoop, choco, brew, dnf, zypper, flatpak, aur)}
for _m, (_s, _d) in DISTROS.items():
    for _x in _d:
        CHECKS[f"{_m}/{_x}"] = functools.partial(in_distro, _m, _x)


def name_in(app, check):
    """The app's package name for a check ("winget", or "apt/ubuntu"), or None."""
    m, _, distro = check.partition("/")
    n = app["pkg"].get(m)
    return n.get(distro) if isinstance(n, dict) else n


def main():
    hints = "--hints" in sys.argv
    only = [c for c in CHECKS if c in sys.argv or c.split("/")[0] in sys.argv] or list(CHECKS)
    with open(os.path.join(HERE, "..", "site", "onepaste", "apps.json"), encoding="utf-8") as fh:
        apps = json.load(fh)["apps"]
    bad = 0
    for m in only:
        want = {name_in(a, m): a["id"] for a in apps if name_in(a, m)}
        guess = {}
        if hints and m not in ("winget", "scoop", "flatpak"):
            for a in apps:
                if not name_in(a, m):
                    for k in ("choco", "apt", "dnf", "pacman", "zypper", "aur"):
                        v = a["pkg"].get(k, a["id"])
                        for n in v.values() if isinstance(v, dict) else [v]:
                            guess[n] = guess[n.removesuffix("-bin")] = a["id"]
        if hints and "/" in m or m in ("dnf", "zypper", "aur"):
            for n in EXTRA.split():
                guess.setdefault(n, "extra")
        try:
            ok = CHECKS[m](sorted(set(want) | set(guess)))
        except Exception as e:  # a site being down isn't a wrong name, but it does mean nothing was checked
            print(f"::error::{m}: couldn't check ({e})")
            bad += 1
            continue
        missing = sorted(set(want) - ok)
        bad += len(missing)
        print(f"{m}: {len(want) - len(missing)}/{len(want)} found")
        for n in missing:
            print(f"::error::{m}: no package called {n} (app: {want[n]})")
        for n in sorted((set(guess) & ok) - set(want)):
            print(f"  hint {m}: {n} exists (app: {guess[n]})")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
