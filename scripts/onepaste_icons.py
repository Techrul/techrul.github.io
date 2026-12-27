"""Draw OnePaste's app icons (site/onepaste/icons/*.webp) from the places listed in onepaste_icons.json.

    pip install pillow playwright && playwright install chromium
    python3 scripts/onepaste_icons.py            # only the ones that don't exist yet
    python3 scripts/onepaste_icons.py vlc obs    # these again

onepaste_icons.json says where each icon comes from, as [GitHub repo, file]: the app's own repo where possible, otherwise
an icon collection, or [null, file] for one saved in this repo. The icons are only cropped and resized. Logos that are a single dark colour would vanish on the dark
themes, so those are shapes in site/onepaste/icons.json (from Simple Icons) instead. Apps in neither show a letter.
"""
import base64
import io
import json
import pathlib
import subprocess
import sys
import tempfile

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "site/onepaste/icons"
SIZE = 84  # shown at 30 px, so this stays sharp on phones


def fetch(repo, path, tmp):
    if repo is None:
        return (ROOT / path).read_bytes()
    d = pathlib.Path(tmp) / repo.replace("/", "__")
    if not d.exists():  # file names only; the icon itself is downloaded by "git show"
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--no-checkout", f"https://github.com/{repo}.git", str(d)], check=True)
    return subprocess.run(["git", "-C", str(d), "show", f"HEAD:{path}"], check=True, capture_output=True).stdout


def draw(data, path, page):
    if path.endswith(".svg"):
        src = "data:image/svg+xml;base64," + base64.b64encode(data).decode()
        page.set_content(f'<style>*{{margin:0}}img{{width:336px;height:336px;object-fit:contain;display:block}}</style><img src="{src}">')
        page.wait_for_function("document.images[0].complete")
        data = page.screenshot(omit_background=True)
    im = Image.open(io.BytesIO(data)).convert("RGBA")
    im = im.crop(im.getchannel("A").point(lambda v: 255 if v > 8 else 0).getbbox())
    side = max(im.size)
    square = Image.new("RGBA", (side, side))
    square.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
    return square.resize((SIZE, SIZE), Image.LANCZOS)


def main():
    icons = json.loads((ROOT / "scripts/onepaste_icons.json").read_text())
    todo = [i for i in icons if (i in sys.argv[1:] if sys.argv[1:] else not (OUT / f"{i}.webp").exists())]
    OUT.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 336, "height": 336})
        for i in todo:
            repo, path = icons[i]
            draw(fetch(repo, path, tmp), path, page).save(OUT / f"{i}.webp", quality=90, method=6)
            print(i)
        browser.close()
    # tell the page which apps have a picture: icons.json is {id: 1 for a picture, or [colour, shape]}
    f = ROOT / "site/onepaste/icons.json"
    shapes = {k: v for k, v in json.loads(f.read_text()).items() if v != 1 and k not in icons}
    f.write_text(json.dumps({**{i: 1 for i in icons}, **shapes}, separators=(",", ":")))


if __name__ == "__main__":
    main()
