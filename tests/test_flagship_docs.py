import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import build_flagship_docs as fd  # noqa: E402

PAGES = {"README.md", "settings.md", "themes.md"}


def render(src, slug="settings"):
    env = {"slug": slug, "pages": PAGES}
    return fd.make_md().render(src, env), env


def test_only_kbd_html_survives():
    out, _ = render('Press <kbd>Esc</kbd>. <b>bold</b> <script>alert(1)</script> <img src=x onerror=1>\n\n<div onclick="x">block</div>\n')
    assert "<kbd>Esc</kbd>" in out
    assert "<b>" not in out and "<script>" not in out and "<img" not in out and "<div onclick" not in out
    assert "&lt;b&gt;" in out and "&lt;script&gt;" in out and "&lt;div onclick" in out


def test_kbd_inside_code_stays_literal():
    out, _ = render("Write `<kbd>` in code.\n")
    assert "<code>&lt;kbd&gt;</code>" in out


def test_callouts():
    out, _ = render("> [!WARNING]\n> Be careful.\n\n> [!TIP] Inline tip.\n\n> plain quote\n")
    assert 'class="callout callout-warning"' in out and "Be careful." in out and "[!WARNING]" not in out
    assert 'class="callout callout-tip"' in out and "Inline tip." in out
    assert "<blockquote>" in out and "plain quote" in out


def test_heading_ids_match_github():
    out, env = render("# Title\n\n## Speed & smoothness\n\n## Your data\n\n## Your data\n")
    assert 'id="speed--smoothness"' in out and 'id="your-data"' in out and 'id="your-data-1"' in out
    assert [h for h, _ in env["toc"]] == ["speed--smoothness", "your-data", "your-data-1"]
    assert 'href="#your-data"' in out


def test_links():
    rw = fd.rewrite_link
    assert rw("themes.md", "settings", PAGES) == ("../themes/", False)
    assert rw("themes.md#every-variable", "", PAGES) == ("themes/#every-variable", False)
    assert rw("README.md", "settings", PAGES) == ("../", False)
    assert rw("../README.md#windows", "settings", PAGES) == ("https://github.com/Techrul/flagship#windows", True)
    assert rw("../src/main.ts", "", PAGES) == ("https://github.com/Techrul/flagship/blob/main/src/main.ts", True)
    assert rw("https://example.com", "", PAGES) == ("https://example.com", True)
    assert rw("#here", "", PAGES) == ("#here", False)
    out, _ = render("[ext](https://example.com) [doc](themes.md)\n")
    assert 'href="https://example.com" rel="noopener"' in out and 'href="../themes/">' in out


def test_code_and_tables_wrapped():
    out, _ = render("```css\na < b\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n")
    assert '<div class="code">' in out and 'class="copy"' in out and "a &lt; b" in out and 'class="language-css"' in out
    assert '<div class="tablewrap"><table>' in out


def test_index_order_and_skip(tmp_path):
    idx = "[B](b.md) then [A](a.md) and [B again](b.md) and [up](../README.md)"
    assert fd.order_from_index(idx, {"README.md", "a.md", "b.md", "c.md"}) == ["b.md", "a.md", "c.md"]
    # no docs on this branch: quiet skip, nothing written
    sys.argv = ["x", "--src", str(tmp_path / "missing"), "--out", str(tmp_path / "out")]
    assert fd.main() == 0 and not (tmp_path / "out").exists()


def test_last_updated(tmp_path):
    assert fd.when_html("2026-12-19T04:22:47+02:00") == '<time datetime="2026-12-19T02:22:47Z" data-local>19 Dec 2026, 02:22 UTC</time>'
    assert fd.last_change("", "docs/x.md") is None and fd.last_change(str(tmp_path), "docs/x.md") is None
    nav = [("README.md", "Overview"), ("settings.md", "Settings")]
    page = fd.render_page("settings.md", "# Settings\n\nText.\n", nav, fd.make_md(), "main", "", "now", ("abc123", "2026-12-19T02:22:47Z"))
    assert '<h1 id="settings">Settings</h1>\n<p class="updated">Last updated <time datetime="2026-12-19T02:22:47Z"' in page
    assert "/commit/abc123" in page and "/commits/main/docs/settings.md" in page
