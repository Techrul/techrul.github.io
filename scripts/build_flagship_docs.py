#!/usr/bin/env python3
"""Render Flagship's docs (Markdown in the Flagship repo's docs/ folder) into pages under /flagship/docs/.

    python3 scripts/build_flagship_docs.py --src /tmp/flagship/docs --out docs/flagship/docs --branch beta

The docs are written in the Flagship repo, not here: the site build clones Flagship (main for the live site, beta
for previews) and runs this. The content is rendered as written, never rewritten. If --src has no docs (e.g. main
before the docs are released) it prints a notice and exits quietly, so the build carries on without docs pages.

What it handles: CommonMark plus tables; fenced code with a copy button; headings with anchor links (GitHub-style
ids, so links like settings.md#quick-fixes keep working); GitHub callouts (> [!NOTE] and friends); <kbd> as the only
raw HTML (everything else is escaped); links to other docs pages, to the Flagship README and to other repo files.
Everything is built ahead of time: the pages load nothing from other sites and fetch nothing.
"""
import argparse
import datetime
import hashlib
import html
import os
import posixpath
import re
import subprocess
import sys
import time
import urllib.parse

from markdown_it import MarkdownIt

REPO = "https://github.com/Techrul/flagship"
CALLOUTS = {"NOTE": "Note", "TIP": "Tip", "IMPORTANT": "Important", "WARNING": "Warning", "CAUTION": "Caution"}
KBD = re.compile(r"^</?kbd>$", re.I)


def slugify(text, seen):
    """GitHub's heading ids: lower case, punctuation dropped, spaces to hyphens, repeats numbered."""
    s = re.sub(r"[^\w\- ]", "", text.strip().lower()).replace(" ", "-")
    n, base = seen.get(s, 0), s
    seen[s] = n + 1
    return base if n == 0 else f"{base}-{n}"


def page_slug(filename):
    """docs/README.md is the index; docs/settings.md becomes settings/."""
    stem = filename[:-3]
    return "" if stem.lower() == "readme" else stem


def rewrite_link(href, from_slug, pages):
    """Link targets as written in the Markdown -> where they go on the site."""
    if not href or href.startswith("#"):
        return href, False
    parts = urllib.parse.urlsplit(href)
    if parts.scheme or href.startswith("//"):
        return href, parts.scheme in ("http", "https") or href.startswith("//")
    path, frag = parts.path, ("#" + parts.fragment if parts.fragment else "")
    target = posixpath.normpath(posixpath.join("docs", path)) if path else ""
    up = "../" if from_slug else ""  # pages live one folder below the index
    if target.startswith("docs/") and target.endswith(".md") and target[5:] in pages:
        slug = page_slug(target[5:])
        return (up + (slug + "/" if slug else "") or "./") + frag, False
    if target.lower() == "readme.md":
        return REPO + frag, True
    if target and not target.startswith(".."):
        kind = "tree" if path.endswith("/") else "blob"
        return f"{REPO}/{kind}/main/{target}{frag}", True
    return href, False


def make_md():
    md = MarkdownIt("commonmark", {"html": True}).enable("table").enable("strikethrough")
    md.core.ruler.push("callouts", _callouts)
    rules = md.renderer.rules

    def html_inline(tokens, i, options, env):
        c = tokens[i].content
        return c.lower() if KBD.match(c.strip()) else html.escape(c)

    def html_block(tokens, i, options, env):
        return "<p>" + html.escape(tokens[i].content.strip()).replace("\n", "<br>") + "</p>\n"

    def heading_open(tokens, i, options, env):
        tok, text = tokens[i], tokens[i + 1].content
        hid = slugify(re.sub(r"<[^>]+>", "", text), env.setdefault("seen", {}))
        if tok.tag == "h2":
            env.setdefault("toc", []).append((hid, re.sub(r"[`*_]", "", text)))
        return f'<{tok.tag} id="{hid}">'

    def heading_close(tokens, i, options, env):
        tok = tokens[i]
        if tok.tag == "h1":
            return "</h1>\n"
        last = env.get("_last_id")  # set by heading_open
        return f'<a class="anchor" href="#{last}" aria-label="Link to this section">#</a></{tok.tag}>\n'

    def heading_open_wrap(tokens, i, options, env):
        out = heading_open(tokens, i, options, env)
        env["_last_id"] = out.split('id="', 1)[1].split('"', 1)[0]
        return out

    def link_open(tokens, i, options, env):
        tok = tokens[i]
        href, external = rewrite_link(tok.attrGet("href"), env["slug"], env["pages"])
        tok.attrSet("href", href)
        if external:
            tok.attrSet("rel", "noopener")
        return md.renderer.renderToken(tokens, i, options, env)

    def fence(tokens, i, options, env):
        tok = tokens[i]
        lang = tok.info.strip().split(" ")[0] if tok.info else ""
        cls = f' class="language-{html.escape(lang)}"' if lang else ""
        label = f'<span class="code-lang">{html.escape(lang)}</span>' if lang else ""
        return (f'<div class="code">{label}<button class="copy" type="button">{COPY_ICON}<span>Copy</span></button>'
                f"<pre><code{cls}>{html.escape(tok.content)}</code></pre></div>\n")

    def table_open(tokens, i, options, env):
        return '<div class="tablewrap"><table>\n'

    def table_close(tokens, i, options, env):
        return "</table></div>\n"

    def blockquote_open(tokens, i, options, env):
        kind = tokens[i].meta.get("callout") if tokens[i].meta else None
        if not kind:
            return "<blockquote>\n"
        return (f'<div class="callout callout-{kind.lower()}" role="note"><p class="callout-title">'
                f'{CALLOUT_ICONS[kind]}{CALLOUTS[kind]}</p>\n')

    def blockquote_close(tokens, i, options, env):
        return "</div>\n" if tokens[i].meta and tokens[i].meta.get("callout") else "</blockquote>\n"

    rules.update({"html_inline": html_inline, "html_block": html_block, "heading_open": heading_open_wrap,
                  "heading_close": heading_close, "link_open": link_open, "fence": fence, "code_block": fence,
                  "table_open": table_open, "table_close": table_close,
                  "blockquote_open": blockquote_open, "blockquote_close": blockquote_close})
    return md


def _callouts(state):
    """> [!NOTE] at the start of a blockquote turns it into a callout (the marker itself is dropped)."""
    toks = state.tokens
    for i, tok in enumerate(toks):
        if tok.type != "blockquote_open" or i + 2 >= len(toks) or toks[i + 1].type != "paragraph_open":
            continue
        inline = toks[i + 2]
        m = re.match(r"\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]", inline.content)
        if not m or not inline.children or inline.children[0].type != "text":
            continue
        kind = m.group(1)
        first = inline.children[0]
        first.content = first.content[m.end():].lstrip()
        if not first.content:
            inline.children.pop(0)
            if inline.children and inline.children[0].type in ("softbreak", "hardbreak"):
                inline.children.pop(0)
        inline.content = inline.content[m.end():].lstrip()
        tok.meta = {**(tok.meta or {}), "callout": kind}
        depth = 0
        for j in range(i, len(toks)):  # the matching close
            if toks[j].type == "blockquote_open":
                depth += 1
            elif toks[j].type == "blockquote_close":
                depth -= 1
                if depth == 0:
                    toks[j].meta = {**(toks[j].meta or {}), "callout": kind}
                    break
        if not inline.children:  # the marker was alone in its paragraph
            toks[i + 1].hidden = toks[i + 3].hidden = True
            inline.children = []


COPY_ICON = ('<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><rect x="5" y="5" width="9" height="9" rx="2" '
             'fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M11 3.5V3a1 1 0 0 0-1-1H3a1 1 0 0 0-1 1v7a1 1 0 0 0 '
             '1 1h.5" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>')
_I = '<svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"><g fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">{}</g></svg>'
CALLOUT_ICONS = {
    "NOTE": _I.format('<circle cx="8" cy="8" r="6.2"/><path d="M8 7.3v3.9M8 4.9v.1"/>'),
    "TIP": _I.format('<path d="M6 12.5h4M6.5 14.5h3M8 1.8a4.4 4.4 0 0 0-2.6 8c.4.3.6.8.6 1.2h4c0-.4.2-.9.6-1.2A4.4 4.4 0 0 0 8 1.8Z"/>'),
    "IMPORTANT": _I.format('<path d="M2.5 3.5h11v7.5H8L5 13.5V11H2.5z"/><path d="M8 5.5v2.5M8 9.6v.1"/>'),
    "WARNING": _I.format('<path d="M8 2 14.5 13.5h-13z"/><path d="M8 6.5v3M8 11.4v.1"/>'),
    "CAUTION": _I.format('<path d="M5.4 1.8h5.2l3.6 3.6v5.2l-3.6 3.6H5.4l-3.6-3.6V5.4z"/><path d="M8 5v3.6M8 10.8v.1"/>'),
}

# Penny, Flagship's mascot (still, small), from Flagship's src/renderer/shared/mascot.ts (MIT, Techrul)
PENNY = ('<svg class="penny" viewBox="0 0 80 92" aria-hidden="true" focusable="false"><rect class="p-pole" x="12" y="7" width="6" height="79" rx="3"/>'
         '<circle class="p-knob" cx="15" cy="6.5" r="4.2"/><path class="p-flag" d="M18 11 C30 5 44 17 68 10 Q71 9.3 71 12.5 L71 43 Q71 45.8 68 46.5 C44 53 30 41 18 47 Z"/>'
         '<ellipse class="p-cheek" cx="33.5" cy="31.5" rx="2.6" ry="1.6"/><ellipse class="p-cheek" cx="56.5" cy="30" rx="2.6" ry="1.6"/>'
         '<ellipse class="p-eye" cx="37.5" cy="25.5" rx="2.7" ry="3.7"/><ellipse class="p-eye" cx="51.5" cy="24.5" rx="2.7" ry="3.7"/>'
         '<path class="p-line" d="M40.5 31 Q45 35.5 49.5 30.3"/></svg>')


def plain(md_text):
    """A short plain-text excerpt (the page's first paragraph) for the meta description."""
    for block in re.split(r"\n\s*\n", md_text):
        b = block.strip()
        if b and not b.startswith(("#", "|", ">", "```", "-", "*")):
            t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", b)
            t = re.sub(r"<[^>]+>|[`*_]", "", t)
            t = " ".join(t.split())
            return t if len(t) <= 160 else t[:157].rsplit(" ", 1)[0] + "…"
    return ""


def order_from_index(index_md, files):
    """Pages in the order the index links them; any others after, alphabetically."""
    seen = []
    for m in re.finditer(r"\]\(([^)#\s]+\.md)(?:#[^)]*)?\)", index_md):
        f = posixpath.normpath(m.group(1))
        if f in files and f not in seen and f.lower() != "readme.md":
            seen.append(f)
    return seen + sorted(f for f in files if f not in seen and f.lower() != "readme.md")


def title_of(md_text, fallback):
    m = re.search(r"^#\s+(.+?)\s*#*\s*$", md_text, re.M)
    return m.group(1).strip() if m else fallback


def last_change(repo, path):
    """(commit sha, ISO time) of the last commit that changed this file, or None (no git history to ask)."""
    if not repo:
        return None
    try:
        out = subprocess.run(["git", "-C", repo, "log", "-1", "--format=%H%x09%cI", "--", path],
                             capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return tuple(out.split("\t", 1)) if "\t" in out else None


def when_html(iso):
    """A <time> shown in UTC, which the page's script switches to the visitor's own time zone."""
    utc = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(datetime.timezone.utc)
    return (f'<time datetime="{utc:%Y-%m-%dT%H:%M:%SZ}" data-local>'
            f'{utc.day} {utc:%b %Y, %H:%M} UTC</time>')


def css_version(site_dir):
    try:
        with open(os.path.join(site_dir, "rankings", "assets", "site.css"), "rb") as fh:
            return "?v=" + hashlib.sha256(fh.read()).hexdigest()[:10]
    except OSError:
        return ""


def render_page(fname, src, nav, md, branch, css_v, built, changed=None):
    slug = page_slug(fname)
    root = "../../" if not slug else "../../../"  # from the page's folder to the site root
    here = "" if not slug else "../"              # from the page's folder to /flagship/docs/
    env = {"slug": slug, "pages": {f for f, _ in nav} | {"README.md"}}
    body = md.render(src, env)
    if changed:  # "Last updated" under the page title, from the last commit that changed this file
        sha, iso = changed
        line = (f'<p class="updated">Last updated {when_html(iso)} · <a href="{REPO}/commit/{sha}" rel="noopener">'
                f'what changed</a> · <a href="{REPO}/commits/{html.escape(branch)}/docs/{html.escape(fname)}" rel="noopener">history</a></p>\n')
        body = body.replace("</h1>\n", "</h1>\n" + line, 1) if "</h1>" in body else line + body
    title = title_of(src, slug or "Flagship docs")
    toc = env.get("toc", [])
    items = []
    for f, label in nav:
        s = page_slug(f)
        href = here + (s + "/" if s else "") or "./"
        cur = f == fname
        sub = ""
        if cur and toc and s:
            sub = '<ul class="toc">' + "".join(f'<li><a href="#{h}">{html.escape(t)}</a></li>' for h, t in toc) + "</ul>"
        items.append(f'<li{" class=cur" if cur else ""}><a href="{href or "./"}"{" aria-current=page" if cur else ""}>{html.escape(label)}</a>{sub}</li>')
    desc = plain(src) or "Flagship's docs."
    page_title = f"{title} · Flagship docs" if slug else "Flagship docs"
    url = "https://techrul.github.io/flagship/docs/" + (slug + "/" if slug else "")
    edit = f"{REPO}/blob/main/docs/{fname}"
    preview = (f'<p class="pv-note">Preview: built from Flagship’s <code>{html.escape(branch)}</code> branch, so this can include '
               "docs that aren’t released yet.</p>") if branch != "main" else ""
    return TEMPLATE.format(
        title=html.escape(page_title), desc=html.escape(desc, quote=True), url=url, root=root, css_v=css_v,
        here=here or "./", nav="".join(items), body=body, edit=edit, fname=html.escape(fname), preview=preview,
        built=built, penny=PENNY, crumb=("" if not slug else f' / <a href="{here}">Docs</a>'),
        crumb_docs=("Docs" if not slug else ""))


TEMPLATE = """<!doctype html>
<html lang="en" data-theme="black">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="Techrul">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{url}">
<link rel="stylesheet" href="{root}rankings/assets/site.css{css_v}">
<script>
  // same theme choice as the rest of the site (stored per browser)
  (function () {{ var t; try {{ t = localStorage.getItem("theme"); }} catch (e) {{}}
    document.documentElement.setAttribute("data-theme", ["black", "light", "mocha"].indexOf(t) >= 0 ? t : "black"); }})();
</script>
<style>
:root{{--penny:#2ee6c8;--penny-ink:#001a16}}
:root[data-theme="light"]{{--penny-strong:#0f8c78}}
.dlayout{{display:grid;grid-template-columns:220px minmax(0,1fr);gap:34px;align-items:start;margin:8px 0 10px}}
.dnav{{position:sticky;top:16px;font-size:.93rem}}
.dnav .dhome{{display:flex;align-items:center;gap:8px;font-weight:700;text-decoration:none;color:var(--ink);margin:0 0 12px}}
.dnav .dhome .penny{{width:24px;height:auto}}
.dnav ul{{list-style:none;margin:0;padding:0}}
.dnav > ul > li > a{{display:block;padding:5px 10px;border-radius:8px;text-decoration:none;color:var(--muted)}}
.dnav > ul > li > a:hover{{color:var(--ink);background:var(--card)}}
.dnav li.cur > a{{color:var(--ink);background:var(--card);font-weight:600;box-shadow:inset 3px 0 0 var(--penny)}}
.dnav .toc{{margin:4px 0 8px 12px;border-left:1px solid var(--line)}}
.dnav .toc a{{display:block;padding:3px 10px;color:var(--muted);text-decoration:none;font-size:.86rem}}
.dnav .toc a:hover{{color:var(--ink)}}
.dnav .back{{display:block;margin:16px 0 0;padding:0 10px;font-size:.86rem;color:var(--muted)}}
.crumbs{{color:var(--muted);font-size:.9rem;margin:0 0 6px}}
.crumbs a{{color:var(--muted)}}
.doc{{min-width:0;max-width:78ch;line-height:1.6}}
.doc h1{{font-size:clamp(2rem,6vw,2.7rem);margin:0 0 14px;line-height:1.1}}
.doc h2{{margin:34px 0 10px;font-size:1.45rem;scroll-margin-top:16px}}
.doc h3{{margin:24px 0 8px;font-size:1.15rem;scroll-margin-top:16px}}
.doc h2 .anchor,.doc h3 .anchor,.doc h4 .anchor{{margin-left:8px;color:var(--muted);text-decoration:none;font-weight:500;opacity:0}}
.doc h2:hover .anchor,.doc h3:hover .anchor,.doc h4:hover .anchor,.doc .anchor:focus{{opacity:1}}
@media (hover:none){{.doc .anchor{{opacity:.5}}}}
.doc p,.doc ul,.doc ol{{margin:0 0 12px}}
.doc li{{margin:4px 0}}
.doc code{{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.86em;background:var(--paper);border:1px solid var(--line);border-radius:6px;padding:0 5px}}
.doc kbd{{display:inline-block;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.8em;line-height:1.5;min-width:1.6em;text-align:center;
  padding:0 6px;border-radius:6px;color:var(--ink);background:var(--card);border:1px solid var(--line);border-bottom-width:3px;white-space:nowrap}}
.tablewrap{{overflow-x:auto;margin:0 0 16px;border:1px solid var(--line);border-radius:12px;-webkit-overflow-scrolling:touch}}
.tablewrap table{{border-collapse:collapse;width:100%;font-size:.92rem}}
.tablewrap th,.tablewrap td{{text-align:left;vertical-align:top;padding:9px 12px;border-top:1px solid var(--line)}}
.tablewrap thead th{{border-top:0;background:var(--card);font-weight:600;white-space:nowrap}}
.tablewrap td:first-child{{min-width:9em}}
.code{{position:relative;margin:0 0 16px;border:1px solid var(--line);border-radius:12px;background:var(--paper)}}
.code pre{{margin:0;padding:40px 16px 14px;overflow-x:auto;-webkit-overflow-scrolling:touch}}
.code pre code{{background:none;border:0;padding:0;font-size:.85rem;line-height:1.55;white-space:pre}}
.code .code-lang{{position:absolute;left:14px;top:-9px;font-size:.7rem;font-weight:600;letter-spacing:.04em;text-transform:uppercase;color:var(--muted);background:var(--bg);padding:0 6px;border-radius:4px}}
.copy{{position:absolute;top:8px;right:8px;font:inherit;font-size:.78rem;display:inline-flex;align-items:center;gap:4px;border:1px solid var(--line);background:var(--card);color:var(--muted);border-radius:6px;padding:3px 8px;cursor:pointer}}
.copy:hover{{color:var(--ink);border-color:var(--muted)}}
.copy.done{{color:var(--up);border-color:var(--up)}}
.doc blockquote{{margin:0 0 14px;padding:4px 0 4px 14px;border-left:3px solid var(--line);color:var(--muted)}}
.callout{{--c:#3b82f6;margin:0 0 16px;padding:12px 16px;border-radius:12px;border:1px solid color-mix(in srgb,var(--c) 45%,var(--line));
  border-left:4px solid var(--c);background:color-mix(in srgb,var(--c) 9%,var(--card))}}
.callout > :last-child{{margin-bottom:0}}
.callout-title{{display:flex;align-items:center;gap:7px;font-weight:700;margin:0 0 4px!important;color:color-mix(in srgb,var(--c) 75%,var(--ink))}}
.callout-tip{{--c:#22c55e}} .callout-important{{--c:#a855f7}} .callout-warning{{--c:#f59e0b}} .callout-caution{{--c:#ef4444}}
.dfoot-links{{display:flex;flex-wrap:wrap;gap:8px 18px;margin:30px 0 0;padding-top:14px;border-top:1px solid var(--line);font-size:.92rem}}
.dfoot-links a{{font-weight:600}}
.updated{{color:var(--muted);font-size:.88rem;margin:-6px 0 18px!important}}
.updated a{{color:var(--muted)}}
.pv-note{{font-size:.84rem;color:var(--muted);border:1px dashed var(--line);border-radius:10px;padding:6px 10px;margin:0 0 16px}}
.penny .p-pole{{fill:var(--ink);opacity:.85}} .penny .p-knob,.penny .p-flag{{fill:var(--penny)}} .penny .p-flag{{stroke:var(--penny);stroke-width:2;stroke-linejoin:round}}
.penny .p-eye{{fill:var(--penny-ink)}} .penny .p-cheek{{fill:#ff6f91;opacity:.55}} .penny .p-line{{fill:none;stroke:var(--penny-ink);stroke-width:2.4;stroke-linecap:round}}
@media (max-width:820px){{
  .dlayout{{grid-template-columns:minmax(0,1fr);gap:14px}}
  .dnav{{position:static;min-width:0}}
  .dnav .dhome{{margin-bottom:8px}}
  .dnav > ul{{display:flex;gap:6px;overflow-x:auto;padding-bottom:6px;-webkit-overflow-scrolling:touch}}
  .dnav > ul > li > a{{white-space:nowrap;border:1px solid var(--line)}}
  .dnav li.cur > a{{box-shadow:none;border-color:var(--penny)}}
  .dnav .toc,.dnav .back{{display:none}}
}}
</style>
</head>
<body>
<div class="wrap">
  <header class="bar">
    <a class="brand" href="{root}">Techrul</a>
    <span class="spacer"></span>
    <div class="themes" role="group" aria-label="Theme">
      <button class="theme" type="button" data-theme="black">Black</button><button class="theme" type="button" data-theme="light">Light</button><button class="theme" type="button" data-theme="mocha">Mocha</button>
    </div>
  </header>
  <div class="dlayout">
    <nav class="dnav" aria-label="Flagship docs">
      <a class="dhome" href="{here}">{penny}Flagship docs</a>
      <ul>{nav}</ul>
      <a class="back" href="{root}flagship/">← About Flagship</a>
    </nav>
    <main class="doc">
      <p class="crumbs"><a href="{root}">Techrul</a> / <a href="{root}flagship/">Flagship</a>{crumb}</p>
      {preview}
      {body}
      <div class="dfoot-links"><a href="{edit}" rel="noopener">Edit this page on GitHub</a><a href="{root}flagship/">About Flagship</a></div>
    </main>
  </div>
  <footer class="foot"><p>These docs are written in the <a href="{REPO}/tree/main/docs" rel="noopener">Flagship repo</a> (<code>docs/{fname}</code>) and built into this page on {built}. Flagship and its docs are vibe-coded with Claude. Not affiliated with the Scratch Team or Scratch Foundation.</p>
    <p class="ai-note">Made with AI: the code is written with Claude (Anthropic’s AI) and checked by Techrul, who tests code changes on a preview before they go live (new match data publishes automatically). Spotted a mistake? <a href="https://github.com/Techrul/techrul.github.io/issues" rel="noopener">Report it on GitHub</a>.</p></footer>
</div>
<script>
(function () {{
  var root = document.documentElement;
  function set(t) {{
    root.setAttribute("data-theme", t);
    document.querySelectorAll(".theme").forEach(function (b) {{ b.setAttribute("aria-pressed", b.dataset.theme === t ? "true" : "false"); }});
  }}
  set(root.getAttribute("data-theme"));
  document.querySelectorAll(".theme").forEach(function (b) {{
    b.addEventListener("click", function () {{ set(b.dataset.theme); try {{ localStorage.setItem("theme", b.dataset.theme); }} catch (e) {{}} }});
  }});
  // dates and times in the visitor's own time zone (the page is built with UTC ones)
  document.querySelectorAll("time[data-local]").forEach(function (t) {{
    var d = new Date(t.getAttribute("datetime"));
    if (isNaN(d)) return;
    t.title = t.textContent;
    try {{ t.textContent = d.toLocaleString(undefined, {{ dateStyle: "medium", timeStyle: "short" }}); }} catch (e) {{}}
  }});
  // on phones the page list is a sideways-scrolling bar: start it at the current page
  var bar = document.querySelector(".dnav > ul"), cur = document.querySelector(".dnav li.cur");
  if (bar && cur && bar.scrollWidth > bar.clientWidth) bar.scrollLeft = cur.offsetLeft - bar.offsetLeft - 16;
  // copy buttons on code blocks (falls back to selecting the code where the clipboard API isn't allowed)
  document.querySelectorAll(".code .copy").forEach(function (btn) {{
    var code = btn.parentNode.querySelector("code"), label = btn.querySelector("span");
    btn.setAttribute("aria-label", "Copy code");
    btn.onclick = function () {{
      function done(ok) {{ label.textContent = ok ? "Copied" : "Press Ctrl+C"; btn.classList.toggle("done", ok); setTimeout(function () {{ label.textContent = "Copy"; btn.classList.remove("done"); }}, 1600); }}
      function select() {{ var r = document.createRange(); r.selectNodeContents(code); var sel = getSelection(); sel.removeAllRanges(); sel.addRange(r); done(false); }}
      if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(code.textContent).then(function () {{ done(true); }}, select); else select();
    }};
  }});
}})();
</script>
</body>
</html>
""".replace("{REPO}", REPO)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True, help="the Flagship repo's docs folder")
    ap.add_argument("--out", required=True, help="where /flagship/docs/ goes in the built site")
    ap.add_argument("--branch", default="main", help="which Flagship branch the docs came from")
    ap.add_argument("--site", default="site", help="the site source (for the stylesheet's version stamp)")
    ap.add_argument("--repo", default="", help="the Flagship checkout, for each page's last-updated time (git history)")
    args = ap.parse_args()
    index = os.path.join(args.src, "README.md")
    if not os.path.isfile(index):
        print(f"::notice::No Flagship docs on the {args.branch} branch yet; skipping the docs pages.")
        return 0
    files = sorted(f for f in os.listdir(args.src) if f.endswith(".md"))
    with open(index, encoding="utf-8") as fh:
        index_md = fh.read()
    order = order_from_index(index_md, set(files))
    labels = {}
    for m in re.finditer(r"\[([^\]]+)\]\(([^)#\s]+\.md)(?:#[^)]*)?\)", index_md):
        labels.setdefault(posixpath.normpath(m.group(2)), m.group(1))
    sources = {}
    for f in files:
        with open(os.path.join(args.src, f), encoding="utf-8") as fh:
            sources[f] = fh.read()
    nav = [("README.md", "Overview")] + [(f, labels.get(f) or title_of(sources[f], f[:-3])) for f in order]
    md, css_v = make_md(), css_version(args.site)
    built = when_html(datetime.datetime.now(datetime.timezone.utc).isoformat())
    for f, _ in nav:
        slug = page_slug(f)
        out_dir = os.path.join(args.out, slug) if slug else args.out
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8") as fh:
            changed = last_change(args.repo, "docs/" + f)
            fh.write(render_page(f, sources[f], nav, md, args.branch, css_v, built, changed))
    print(f"::notice::Flagship docs: {len(nav)} pages from the {args.branch} branch")
    return 0


if __name__ == "__main__":
    sys.exit(main())
