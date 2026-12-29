"""What `console_on_fixtures` reads in the console's pages, scripts and stylesheets.

The crawl is not a browser. Its contract, after three rounds of review (#49):

- It reads the text as written. A reference in a comment or a string is a reference: the file it names must exist.
- It reads plain forms only. Every other place that could name a file is reported as unread, and the check is red.
- So a file it cannot account for is never skipped. An unusual page that works reads red and says why.

Each case below gives the references the crawl must find and how many places it must report as unread.
"""

from __future__ import annotations

import pytest

from kit_cli import doctor

pytestmark = pytest.mark.doctor

PAGE = "http://127.0.0.1:9/"
BT = "`"


@pytest.mark.parametrize(
    ("html", "want"),
    [
        pytest.param('<img srcset="/a.svg 1x, /b.svg 2x">', {"/a.svg", "/b.svg"}, id="srcset"),
        pytest.param('<picture><source srcset="/c.webp"></picture>', {"/c.webp"}, id="source-srcset"),
        pytest.param('<script src = "/spaced.js"></script>', {"/spaced.js"}, id="spaces-around-equals"),
        pytest.param("<script src=/unquoted.js></script>", {"/unquoted.js"}, id="unquoted"),
        pytest.param('<link rel="stylesheet" href="/s.css">', {"/s.css"}, id="stylesheet"),
        pytest.param('<video src="/v.mp4" poster="/p.png"></video>', {"/v.mp4", "/p.png"}, id="video-poster"),
        pytest.param('<base href="/static/"><script src="entry.js"></script>', {"/static/entry.js"}, id="base-href"),
        pytest.param('<base href="/static/js/"><link href="../css/x.css" rel="stylesheet">', {"/static/css/x.css"}, id="base-href-relative"),
        pytest.param('<script type="module">import "/inline.js";</script>', {"/inline.js"}, id="inline-module-script"),
        pytest.param("<script>import('/lazy.js')</script>", {"/lazy.js"}, id="inline-classic-script"),
        pytest.param("<style>.x { background: url(/bg.svg) }</style>", {"/bg.svg"}, id="inline-style"),
        pytest.param('<div style="background: url(/attr.svg)"></div>', {"/attr.svg"}, id="style-attribute"),
        pytest.param('<base href="/static/"><style>@import "c.css";</style>', {"/static/c.css"}, id="inline-style-resolves-against-base"),
        pytest.param('<script src="/a.js">import "/ignored-by-browsers.js"</script>', {"/a.js"}, id="script-with-src-has-no-inline-body"),
        pytest.param('<script type="application/json">{"import": "import(\'/data.js\')"}</script>', set(), id="json-script-is-data"),
    ],
)
def test_what_a_page_names_is_found(html: str, want: set[str]) -> None:
    read = doctor.html_read(html, PAGE)
    assert {doctor.urlpath(u) for u in read.refs} == want
    assert read.unread == []


@pytest.mark.parametrize(
    "html",
    [
        pytest.param('<!-- <script src="/unused.js"></script> -->', id="commented-out-script"),
        pytest.param('<a href="/elsewhere.html">link</a>', id="a-link-is-not-loaded"),
        pytest.param('<img srcset="data:image/png;base64,AAAA 1x">', id="data-url"),
    ],
)
def test_what_a_page_does_not_load_is_not_fetched(html: str) -> None:
    read = doctor.html_read(html, PAGE)
    assert read.refs == [] and read.unread == []


@pytest.mark.parametrize(
    "html",
    [
        pytest.param('<script type="importmap">{"imports": {"x": "/y.js"}}</script>', id="import-map"),
        pytest.param("<script>import(name)</script>", id="inline-script-with-a-computed-import"),
        pytest.param("<div style=\"background: image-set('/a.png' 1x)\"></div>", id="style-attribute-with-image-set"),
    ],
)
def test_a_page_the_crawl_cannot_read_says_so(html: str) -> None:
    assert len(doctor.html_read(html, PAGE).unread) == 1


@pytest.mark.parametrize(
    ("js", "want"),
    [
        pytest.param('import { h } from "./dom.js";', ["./dom.js"], id="static-import"),
        pytest.param('import{h}from"./tight.js"', ["./tight.js"], id="static-import-with-no-spaces"),
        pytest.param('import d, { h } from "./both.js";', ["./both.js"], id="default-and-named"),
        pytest.param('import * as ns from "./ns.js";', ["./ns.js"], id="namespace-import"),
        pytest.param('import {\n  a,\n  b,\n} from "./lines.js";', ["./lines.js"], id="import-over-several-lines"),
        pytest.param('import "./side.js";', ["./side.js"], id="side-effect-import"),
        pytest.param('export { x } from "./re.js";', ["./re.js"], id="re-export"),
        pytest.param('export * from "./all.js";', ["./all.js"], id="re-export-all"),
        pytest.param('export * as ns from "./as.js";', ["./as.js"], id="re-export-namespace"),
        pytest.param('import defer * as x from "./deferred.js"', ["./deferred.js"], id="deferred-import"),
        pytest.param("export { a, b };", [], id="local-export-names-no-file"),
        pytest.param('export { a }\nimport { b } from "./b.js"', ["./b.js"], id="local-export-then-import-without-semicolons"),
        pytest.param('import("./lazy.js")', ["./lazy.js"], id="dynamic-quoted"),
        pytest.param("import('./single.js')", ["./single.js"], id="dynamic-single-quoted"),
        pytest.param(f"import({BT}./lazy-template.js{BT})", ["./lazy-template.js"], id="dynamic-template-literal"),
        pytest.param(f"import({BT}./price$.js{BT})", ["./price$.js"], id="template-literal-with-a-plain-dollar"),
        pytest.param(f"import({BT}./a$b$$.js{BT})", ["./a$b$$.js"], id="template-literal-with-several-dollars"),
        pytest.param('import ("./spaced.js")', ["./spaced.js"], id="dynamic-with-a-space-before-the-paren"),
        pytest.param('import("./data.json", { with: { type: "json" } })', ["./data.json"], id="dynamic-with-import-options"),
        pytest.param("const here = import.meta.url;", [], id="import-meta-names-no-file"),
        pytest.param("const o = { import: 1 }; o.import; this.#import;", [], id="a-property-called-import"),
        pytest.param("o.import('./method-call.js')", [], id="a-method-called-import"),
        pytest.param("// how to import the data, and when to import it", [], id="the-word-in-prose"),
        pytest.param("const importMap = 1, reimport = 2, $import = 3;", [], id="longer-identifiers"),
        # The text is read as written: these name a file, so the file must exist.
        pytest.param('// import "./in-a-comment.js";', ["./in-a-comment.js"], id="an-import-in-a-comment-is-read"),
        pytest.param("const s = 'import(\"./in-a-string.js\")';", ["./in-a-string.js"], id="an-import-in-a-string-is-read"),
    ],
)
def test_the_modules_a_script_names_are_found(js: str, want: list[str]) -> None:
    read = doctor.js_read(js)
    assert read.refs == want
    assert read.unread == []


@pytest.mark.parametrize(
    "js",
    [
        pytest.param("import(`./${name}.js`)".replace("`", BT), id="interpolated-template"),
        pytest.param("import(`./$${name}.js`)".replace("`", BT), id="interpolated-after-a-dollar"),
        pytest.param('import("./a" + name)', id="concatenated"),
        pytest.param("import(name)", id="a-variable"),
        pytest.param('import(/* webpackChunkName: "late" */ "./missing.js")', id="comment-inside-the-call"),
        pytest.param('import /* note */ "./missing.js"', id="comment-after-the-keyword"),
        pytest.param('import("./\\u006dissing.js")', id="escape-in-a-quoted-specifier"),
        pytest.param("import(`./pric\\u0065.js`)".replace("`", BT), id="escape-in-a-template-specifier"),
        pytest.param('import x from /* note */ "./missing.js"', id="comment-before-the-specifier"),
        pytest.param('import { "a-b" as x } from "./missing.js"', id="string-named-import"),
        pytest.param('export { a } /* note */ from "./missing.js"', id="comment-inside-a-re-export"),
        pytest.param("import.source('./missing.wasm')", id="source-phase-call"),
        pytest.param("({ import(x) { return x } })", id="a-method-defined-as-import"),
    ],
)
def test_an_import_the_crawl_cannot_read_is_reported_not_skipped(js: str) -> None:
    read = doctor.js_read(js)
    assert len(read.unread) == 1, read
    assert read.refs == []


@pytest.mark.parametrize(
    ("css", "want"),
    [
        pytest.param('@import "cards.css";', ["cards.css"], id="import-string"),
        pytest.param('@import url("cards.css");', ["cards.css"], id="import-url"),
        pytest.param("@import url(cards.css) screen;", ["cards.css"], id="import-bare-url-with-media"),
        pytest.param("background: url(a.svg)", ["a.svg"], id="url-unquoted"),
        pytest.param('background: url( "b.svg" )', ["b.svg"], id="url-quoted-spaces"),
        pytest.param('background: url("a(b).svg")', ["a(b).svg"], id="url-quoted-parens"),
        pytest.param("background: url('c(d).svg')", ["c(d).svg"], id="url-single-quoted-parens"),
        pytest.param('background: url("data:image/png;base64,AAAA")', [], id="data-url"),
        pytest.param("background: url(\"data:image/svg+xml,<svg fill='url(#g)'/>\")", [], id="url-inside-a-data-url"),
        pytest.param("fill: url(#gradient)", [], id="fragment-only"),
        pytest.param("background: url()", [], id="empty-url"),
        pytest.param('.x::before { content: "/*"; background: url("live.svg"); --end: "*/"; }', ["live.svg"], id="comment-markers-inside-strings"),
        pytest.param('@IMPORT URL("cards.css"); .x { background: URL(a.svg) }', ["cards.css", "a.svg"], id="keywords-in-capitals"),
        pytest.param(".x { content: 'curl(1)'; -my-url: 1; background: myurl(x) }", [], id="longer-names-are-not-url"),
        # The text is read as written: these name a file, so the file must exist.
        pytest.param('/* background: url("in-a-comment.svg") */ color: red', ["in-a-comment.svg"], id="a-url-in-a-comment-is-read"),
        pytest.param('.x { content: "url(in-a-string.svg)"; }', ["in-a-string.svg"], id="a-url-in-a-string-is-read"),
        pytest.param(
            '@supports (background: url("in-a-condition.svg")) { .x { color: green } }', ["in-a-condition.svg"], id="a-url-in-a-supports-condition-is-read"
        ),
    ],
)
def test_what_a_stylesheet_names_is_found(css: str, want: list[str]) -> None:
    read = doctor.css_read(css)
    assert read.refs == want
    assert read.unread == []


@pytest.mark.parametrize(
    "css",
    [
        pytest.param('@import /* note */ "missing.css";', id="comment-between-import-and-its-string"),
        pytest.param('.x { background: url("missing.svg" /* note */); }', id="comment-inside-url"),
        pytest.param('.x { background: url("\\6dissing.svg"); }', id="hex-escape-in-a-quoted-url"),
        pytest.param('.x { background: url("a\\"b.svg"); }', id="escaped-quote-in-a-url"),
        pytest.param(".x { background: url(missing\\).svg); }", id="escape-in-a-bare-url"),
        pytest.param(".x { background: url(two words.svg); }", id="space-in-a-bare-url"),
        pytest.param('.x { background: url("unterminated.svg); }', id="unterminated-string-in-url"),
        pytest.param(".x { background: image-set('a.png' 1x, 'b.png' 2x); }", id="image-set-with-strings"),
        pytest.param("@import layer(base);", id="import-with-no-file-form"),
    ],
)
def test_a_reference_the_crawl_cannot_read_is_reported_not_skipped(css: str) -> None:
    read = doctor.css_read(css)
    assert len(read.unread) == 1, read
    assert read.refs == []


def test_an_unread_place_gives_its_line_and_text() -> None:
    read = doctor.js_read('const a = 1;\nconst b = 2;\nimport("./x" + b);\n')
    assert read.unread == ['line 3: `import("./x" + b);`']


def test_the_real_console_files_are_read_in_full() -> None:
    """Every script and stylesheet the console ships uses only forms the crawl reads."""
    web = doctor.ROOT / "apps/demo-console/web"
    files = [*web.rglob("*.js"), *web.rglob("*.css")]
    assert files
    for f in files:
        read = doctor.js_read(f.read_text()) if f.suffix == ".js" else doctor.css_read(f.read_text())
        assert read.unread == [], f"{f.relative_to(doctor.ROOT)}: {read.unread}"
    for page in web.glob("*.html"):
        assert doctor.html_read(page.read_text(), PAGE).unread == [], page.name
