"""Build a standalone reading copy of the local guides. No HTML or URL passthrough."""

import base64
import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass
from html import escape
from pathlib import Path
from urllib.parse import unquote

_GUIDE = re.compile(r"([1-9][0-9]{1,3})-[a-z0-9]+(?:-[a-z0-9]+)*\.md")
_SAMPLE = re.compile(r"(?:[a-z][a-z0-9_-]*\.)+synthetic\.(?:csv|jsonl?)")
_HEADING = re.compile(r"(#{1,5})[ \t]+(.+)")
_FENCE = re.compile(r"( {0,3})```(.*)")
_ITEM = re.compile(r"(?:(\d{1,4})\.|[-*+])[ \t]+(.+)")
_INLINE = re.compile(r"`([^`\n]+)`|\*\*([^*\n]+)\*\*|(?<!!)\[([^\[\]\n]+)\]\(([^()\s]+)\)")
_SOURCE = re.compile(r"(?:\.\./)?(?:[\w-]+/)*[\w.-]+\.(?:md|py|js|mjs|toml|csv|jsonl?)(?:#[\w-]+)?")
_LANGUAGES = {
    "powershell": "PowerShell",
    "sh": "Shell",
    "bash": "Bash",
    "python": "Python",
    "toml": "TOML",
    "csv": "CSV",
    "json": "JSON",
    "jsonl": "JSONL",
}


@dataclass
class Block:
    kind: str
    text: str
    info: str = ""


@dataclass
class Chapter:
    name: str
    key: str
    title: str
    blocks: list[Block]
    anchors: dict[str, str]


def _blocks(source: str) -> Iterator[Block]:
    """Read the guide subset in order. Fenced content is never parsed as Markdown."""
    lines = source.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if not line.strip():
            continue
        if fence := _FENCE.fullmatch(line):
            indent, language = fence.groups()
            code = []
            while i < len(lines) and lines[i].strip() != "```":
                code.append(lines[i].removeprefix(indent) + "\n")
                i += 1
            if i == len(lines):
                raise ValueError("Unclosed code example")
            i += 1
            label = _LANGUAGES.get(language.strip().lower(), "示例")
            yield Block("nested" if indent else "pre", "".join(code), label)
            continue
        if heading := _HEADING.fullmatch(line):
            level = len(heading[1]) + 1
            # Heading text also appears inside navigation links. Keep it plain.
            title = _INLINE.sub(lambda m: m[1] or m[2] or m[3], heading[2].strip())
            if not title:
                raise ValueError("Empty heading")
            yield Block(f"h{level}", title)
            continue
        if line.startswith(("|", "> ")):
            marker = "|" if line.startswith("|") else "> "
            start = i - 1
            while i < len(lines) and lines[i].startswith(marker):
                i += 1
            group = lines[start:i]
            if marker == "|":
                yield Block("table", "\n".join(group))
            else:
                yield Block("blockquote", "\n".join(row[2:] for row in group))
            continue

        item = _ITEM.fullmatch(line)
        content = [item[2] if item else line]
        while i < len(lines) and lines[i].strip():
            row = lines[i]
            if (
                _FENCE.fullmatch(row)
                or _ITEM.fullmatch(row)
                or _HEADING.fullmatch(row)
                or row.startswith(("|", "> "))
            ):
                break
            content.append(row.strip())
            i += 1
        if item:
            yield Block("ol" if item[1] else "ul", "\n".join(content), item[1] or "")
        else:
            yield Block("p", "\n".join(content))


def _chapter(path: Path) -> Chapter:
    match = _GUIDE.fullmatch(path.name)
    if not match or path.is_symlink() or not path.is_file():
        raise ValueError("Expected a numbered Markdown guide")
    source = path.read_text(encoding="utf-8-sig")
    if "\0" in source:
        raise ValueError("Unexpected NUL in guide")
    blocks = list(_blocks(source))
    key = "chapter-" + match[1]
    if not blocks or blocks[0].kind != "h2" or any(b.kind == "h2" for b in blocks[1:]):
        raise ValueError("Each chapter needs one leading title")
    anchors = {"": key}
    for block in blocks:
        if not block.kind.startswith("h"):
            continue
        base = re.sub(r"[^\w -]", "", block.text.lower()).replace(" ", "-") or "section"
        slug = base
        suffix = 0
        while slug in anchors:
            suffix += 1
            slug = f"{base}-{suffix}"
        block.info = key if block.kind == "h2" else key + "-" + slug
        anchors[slug] = block.info
    return Chapter(path.name, key, blocks[0].text, blocks[1:], anchors)


def _ref(label: str, target: str) -> str:
    """Retain readable repository references without linking outside the kit."""
    if not _SOURCE.fullmatch(target):
        return label
    path = target[3:] if target.startswith("../") else "docs/" + target
    return f'{label}<span class="source">（仓库 <code>{escape(path)}</code>）</span>'


@dataclass
class Manual:
    guides: dict[str, Chapter]
    samples: list[str]

    def link(self, current: Chapter, text: str, target: str) -> str:
        label = escape(text)
        target = target.removeprefix("./")
        path, sep, fragment = target.partition("#")
        if path in self.guides or (not path and sep):
            guide = self.guides[path] if path else current
            anchor = guide.anchors.get(unquote(fragment).lower())
            if not anchor:
                raise ValueError(f"Missing manual section in {guide.name}")
            return f'<a href="#{anchor}">{label}</a>'
        filename = path.removeprefix("../examples/")
        if not sep and filename in self.samples:
            return f'<a href="{filename}" download>{label}</a>'
        return _ref(label, target)

    def inline(self, guide: Chapter, text: str) -> str:
        parts = []
        offset = 0
        for m in _INLINE.finditer(text):
            parts.append(escape(text[offset : m.start()]))
            if m[1] is not None:
                parts.append(f"<code>{escape(m[1])}</code>")
            elif m[2] is not None:
                parts.append(f"<strong>{escape(m[2])}</strong>")
            else:
                parts.append(self.link(guide, m[3], m[4]))
            offset = m.end()
        parts.append(escape(text[offset:]))
        return "".join(parts)

    def table(self, guide: Chapter, text: str) -> str:
        rows = []
        for line in text.split("\n"):
            if not line.endswith("|"):
                raise ValueError("Incomplete table row")
            cells = [cell.strip() for cell in line[1:-1].split("|")]
            rows.append(cells)
        if (
            len(rows) < 2
            or any(len(row) != len(rows[0]) for row in rows)
            or any(not re.fullmatch(r":?-{3,}:?", mark) for mark in rows[1])
        ):
            raise ValueError("Invalid guide table")
        title = escape("、".join(rows[0]))
        out = []
        if len(rows[0]) >= 3:
            out.append('<p class="scroll-hint">可横向滑动表格，或聚焦后按左右方向键。</p>')
        out.append(f'<div class="table" tabindex="0" role="region" aria-label="{title}"><table>')
        for i, row in enumerate(rows):
            if i == 1:
                out.append("</thead><tbody>")
                continue
            out.append("<thead><tr>" if i == 0 else "<tr>")
            for j, value in enumerate(row):
                tag = "td" if i and j else "th"
                scope = "" if tag == "td" else (' scope="row"' if i else ' scope="col"')
                mark = rows[1][j]
                align = ""
                if mark.endswith(":"):
                    align = ' class="center"' if mark.startswith(":") else ' class="number"'
                out.append(f"<{tag}{scope}{align}>{self.inline(guide, value)}</{tag}>")
            out.append("</tr>")
        out.append("</tbody></table></div>")
        return "".join(out)

    def body(self, guide: Chapter) -> Iterator[str]:
        listing = ""
        for block in guide.blocks:
            tag, text, info = block.kind, block.text, block.info
            if listing and tag not in (listing, "nested"):
                yield f"</li></{listing}>"
                listing = ""
            if tag in ("ol", "ul"):
                if listing:
                    yield "</li>"
                else:
                    listing = tag
                    start = f' start="{info}"' if info and info != "1" else ""
                    yield f"<{tag}{start}>"
                value = f' value="{info}"' if info else ""
                yield f"<li{value}>{self.inline(guide, text)}"
            elif tag in ("pre", "nested"):
                # Keep the final LF selectable even at Chromium's last rendered line.
                yield (
                    f"<figure><figcaption>{info}</figcaption>"
                    f'<pre tabindex="0" aria-label="{info}"><code>{escape(text)}</code>'
                    '<br aria-hidden="true"></pre></figure>'
                )
            elif tag == "table":
                yield self.table(guide, text)
            elif tag.startswith("h"):
                yield (
                    f'<{tag} id="{info}" tabindex="-1"><a href="#{info}">{escape(text)}</a></{tag}>'
                )
            else:
                yield f"<{tag}>{self.inline(guide, text)}</{tag}>"
        if listing:
            yield f"</li></{listing}>"

    def chapter(self, guide: Chapter) -> Iterator[str]:
        number = guide.key.removeprefix("chapter-")
        yield f'<article id="{guide.key}" tabindex="-1" aria-labelledby="title-{number}">'
        yield f'<div class="eyebrow">第 {number} 章</div>'
        yield f'<h2 id="title-{number}"><a href="#{guide.key}">{escape(guide.title)}</a></h2>'
        topics = [b for b in guide.blocks if b.kind == "h3"]
        if topics:
            yield f'<nav class="topics" aria-label="第 {number} 章小节">'
            for topic in topics:
                yield f'<a href="#{topic.info}">{escape(topic.text)}</a>'
            yield "</nav>"
        yield from self.body(guide)
        yield '<footer><a href="#contents">返回目录 ↑</a></footer></article>'

    def contents(self) -> Iterator[str]:
        yield '<nav id="contents" aria-label="手册目录" tabindex="-1"><h2>章节目录</h2><ol>'
        for g in self.guides.values():
            number = g.key.removeprefix("chapter-")
            yield f'<li><a href="#{g.key}"><span>{number}</span>{escape(g.title)}</a></li>'
        yield "</ol></nav>"


def _examples(samples: list[Path]) -> str:
    items = []
    for path in samples:
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        items.append(
            f'<li><a href="{path.name}" download>{path.name}</a> · {len(data)} B'
            f"<br>SHA-256 <code>{sha}</code></li>"
        )
    return (
        '<section id="samples" tabindex="-1" aria-labelledby="sample-title">'
        '<h2 id="sample-title"><a href="#samples">随包示例</a></h2>'
        "<p>文件与手册位于同一目录。下列摘要用于核对文件内容，"
        "安装包来源仍需独立核验。</p><ul>"
        + "".join(items)
        + '</ul><footer><a href="#contents">返回目录 ↑</a></footer></section>'
    )


def render(guides: list[Path], samples: list[Path]) -> bytes:
    """Render only the explicit release inputs, independent of path, clock and locale."""
    chapters = sorted((_chapter(p) for p in guides), key=lambda g: int(g.key.split("-")[1]))
    if not chapters or len({g.key for g in chapters}) != len(chapters):
        raise ValueError("Missing or duplicate manual chapters")
    files = sorted(samples, key=lambda p: p.name)
    names = [p.name for p in files]
    if len(names) != len(set(names)) or any(
        not _SAMPLE.fullmatch(p.name) or p.is_symlink() or not p.is_file() for p in files
    ):
        raise ValueError("Invalid or duplicate manual samples")
    manual = Manual({g.name: g for g in chapters}, names)
    css = base64.b64encode(hashlib.sha256(_STYLE.encode()).digest()).decode("ascii")
    examples = '<a href="#samples">示例文件</a>' if files else ""
    first = chapters[0].key
    policy = f"default-src 'none'; style-src 'sha256-{css}'; base-uri 'none'; form-action 'none'"
    html = [
        f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{policy}">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>LabMoor · 本机实验操作手册</title>
<style>{_STYLE}</style>
</head>
<body>
<a class="skip" href="#{first}">跳到正文</a>
<header class="bar">
<div>
<strong>LabMoor</strong>
<nav aria-label="手册导航">
<a href="#contents">目录</a>{examples}<a href="START-HERE.html">安装指南</a>
</nav>
</div>
</header>
<main>
<header class="intro">
<h1>本机实验操作手册</h1>
<p>共 {len(chapters)} 章。按 <kbd>Ctrl</kbd> + <kbd>F</kbd> 查找命令或错误码。</p>
</header>"""
    ]
    html.extend(manual.contents())
    html.append('<div class="reader">')
    for guide in chapters:
        html.extend(manual.chapter(guide))
    if files:
        html.append(_examples(files))
    html.append("</div></main></body></html>\n")
    return "\n".join(html).encode("utf-8")


_STYLE = """
:root {
  color-scheme:light dark;
  --bg:#f6f8f9; --paper:#fff; --ink:#203444; --title:#112d3d;
  --muted:#4d6677; --line:#dce5e9; --accent:#00685d; --tint:#e5f4ef;
  --mark:#13816e; --focus:#205bc0; --code:#173343; --light:#eff8fb;
  --space:clamp(18px,4vw,52px); --width:78rem;
  font:16px/1.85 "Segoe UI","Microsoft YaHei","PingFang SC","Noto Sans CJK SC",sans-serif;
  color:var(--ink); background:var(--bg); font-variant-numeric:tabular-nums;
}
@media screen and (prefers-color-scheme:dark) {
  :root {
    --bg:#101c24; --paper:#172a34; --ink:#dae8ed; --title:#f1fbff;
    --muted:#acc3ce; --line:#354d59; --accent:#88e4d2; --tint:#1a3d3b;
    --mark:#69cbbb; --focus:#91bdff; --code:#0e1a22; --light:#e3f5fb;
  }
}
* { box-sizing:border-box }
body,h1,h2,h3,h4,h5,h6,pre,figure,p,ul,ol { margin:0 }
body { overflow-wrap:anywhere }
a { color:var(--accent); text-underline-offset:.23em; text-decoration-thickness:.07em }
a:hover { text-decoration-thickness:.12em }
:focus-visible { outline:3px solid var(--focus); outline-offset:3px; border-radius:3px }
[id],a,pre,.table { scroll-margin-top:5.25rem }
.skip { position:absolute; z-index:2; padding:.6rem 1rem; background:var(--paper) }
.skip:not(:focus) { clip-path:inset(50%) }
.bar {
  position:sticky; top:0; z-index:1; background:var(--paper); border-bottom:1px solid var(--line);
}
.bar div,main { max-width:var(--width); margin:auto; padding-inline:var(--space) }
.bar div,.bar nav { display:flex; justify-content:space-between; align-items:center; gap:1.5rem }
.bar div { min-height:4rem }
.bar strong { color:var(--accent); font-size:1.4rem; letter-spacing:-.04em }
.bar a,#contents a,.topics a,footer a { text-decoration:none; font-size:.9rem }
.bar a { padding:.5rem 0; font-weight:600 }
.bar a:hover,.topics a:hover,footer a:hover { text-decoration:underline }
main {
  display:grid; grid-template-columns:minmax(14rem,1fr) minmax(0,3fr);
  grid-template-areas:"toc intro" "toc body"; column-gap:clamp(24px,4vw,64px);
  margin-block:2.5rem 5rem;
}
.intro { grid-area:intro; padding:0 .25rem 1.75rem }
.intro p { color:var(--muted); font-size:.94rem; margin-top:.55rem }
kbd {
  border:1px solid var(--line); padding:.04em .35em; background:var(--paper); border-radius:4px;
}
#contents {
  grid-area:toc; position:sticky; top:5.4rem; align-self:start; max-height:calc(100vh - 6.5rem);
  overflow:auto; padding:.4rem;
}
#contents h2 { font-size:.94rem; color:var(--muted); padding-left:.7rem; margin-bottom:.8rem }
#contents ol { list-style:none; padding:0; margin:0 }
#contents li { margin:0 }
#contents a {
  display:grid; grid-template-columns:1.6rem minmax(0,1fr); align-items:baseline;
  padding:.6rem .7rem; gap:.45rem; color:var(--ink); border-radius:.5rem; line-height:1.6;
}
#contents a:hover,#contents a:focus-visible { color:var(--accent); background:var(--tint) }
#contents span { color:var(--accent); font-size:.82rem; font-weight:700 }
.reader { grid-area:body; min-width:0 }
article,#samples {
  padding:clamp(1.25rem,3.4vw,2.7rem); background:var(--paper);
  border:1px solid var(--line); border-radius:.8rem; margin-bottom:2rem;
}
.eyebrow { font-size:.84rem; font-weight:700; color:var(--accent); margin-bottom:.45rem }
h1,h2,h3,h4,h5,h6 { color:var(--title); font-weight:650; line-height:1.45 }
h1 { font-size:clamp(1.7rem,3.2vw,2.25rem); letter-spacing:-.025em }
h2 { font-size:clamp(1.4rem,2.4vw,1.75rem); letter-spacing:-.018em }
h3 {
  font-size:1.27rem; border-top:1px solid var(--line); padding-top:1.7rem; margin:2.1rem 0 .9rem;
}
h4,h5,h6 { font-size:1.07rem; margin-top:1.8rem }
h2 a,h3 a,h4 a,h5 a,h6 a { text-decoration:none; color:inherit }
:is(h2,h3,h4,h5,h6) a:hover,:is(h3,h4,h5,h6):target,:target > h2 { color:var(--accent) }
:is(h2,h3,h4,h5,h6) a:hover { text-decoration:underline }
.topics { display:flex; flex-wrap:wrap; gap:.25rem 1.3rem; margin:1rem 0 1.3rem }
p,ol,ul { margin:1em 0 }
ol,ul { padding-inline-start:1.55em }
li { margin:.58em 0; padding-left:.24em }
li::marker { color:var(--accent); font-weight:700 }
strong { color:var(--title); font-weight:700 }
blockquote {
  margin:1.3rem 0; padding:1rem 1.2rem; border-left:.25rem solid var(--mark);
  background:var(--tint); border-radius:0 .5rem .5rem 0;
}
.source { font-size:.86em; color:var(--muted) }
code,pre,kbd { font-family:"Cascadia Mono",Consolas,"Liberation Mono",monospace }
code {
  font-size:.89em; color:var(--title); background:var(--bg);
  border-radius:.25em; padding:.08em .25em;
}
figure { margin:1.25rem 0; color:var(--light); background:var(--code); border-radius:.6rem }
figcaption {
  font-size:.75rem; padding:.68rem 1.1rem; color:#a2ded6; border-bottom:1px solid #37535e;
}
pre {
  line-height:0; padding:1rem 1.1rem; white-space:pre-wrap; overflow-wrap:anywhere; tab-size:4;
}
pre code { color:inherit; background:none; padding:0; font-size:.87rem; line-height:1.68 }
pre:focus-visible { outline-color:#a2ded6; outline-offset:-3px }
.scroll-hint { display:none }
.table { margin:1.25rem 0; overflow:auto; border:1px solid var(--line); border-radius:.5rem }
table { border-collapse:collapse; width:100%; font-size:.91rem; line-height:1.65 }
th,td { padding:.66rem .85rem; text-align:left; vertical-align:top }
th { font-weight:600; color:var(--title) }
thead th { background:var(--bg) }
tbody :is(th,td) { border-top:1px solid var(--line) }
tbody th { min-width:7rem; max-width:19rem }
.number { text-align:right; white-space:nowrap }
tbody th.number { min-width:0 }
.center { text-align:center }
footer { border-top:1px solid var(--line); padding-top:1rem; margin-top:1.8rem; text-align:right }
@media screen and (max-width:850px) {
  main { display:block; margin-block:1.75rem 3rem }
  #contents { position:static; max-height:none; margin-bottom:1.1rem }
  #contents ol { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:.15rem 1rem }
  #contents h2 { padding:0; margin-bottom:.4rem }
  #contents a { padding:.38rem 0 }
  .intro { padding-bottom:.8rem }
}
@media screen and (max-width:620px) {
  :root { --space:14px; font-size:15px }
  .bar div,.bar nav { gap:.95rem }
  .bar strong { font-size:1.17rem }
  .bar a { font-size:.87rem }
  #contents ol { display:block }
  #contents a { font-size:1rem; padding:.46rem 0 }
  article,#samples { padding:1.1rem; border-radius:.65rem }
  .topics { gap:.42rem 1rem }
  pre { padding:.8rem }
  th,td { padding:.5rem }
  .scroll-hint { display:block; font-size:.83rem; color:var(--muted); margin:1rem 0 .35rem }
  .scroll-hint + .table { margin-top:0 }
  table:has(th:nth-child(3)) { min-width:33rem }
  h3 { margin-top:1.7rem; padding-top:1.35rem }
}
@page { size:A4; margin:17mm 16mm }
@media print {
  :root { color-scheme:light; font-size:10pt; line-height:1.55; background:white }
  .bar,.skip,.topics,footer,.intro p { display:none }
  main { display:block; padding:0; margin:0 }
  #contents { position:static; max-height:none; margin-top:2rem; overflow:visible }
  #contents a { font-size:11pt; padding:.4em }
  article,#samples { border:0; margin:0; padding:0; break-before:page }
  h1,h2,h3,h4,h5,h6,figcaption,.eyebrow { break-after:avoid }
  figure,tr,blockquote { break-inside:avoid }
  .table { overflow:visible; border-radius:0 }
  .number { white-space:normal }
  figure { color:var(--ink); background:white; border:1px solid var(--line); border-radius:0 }
  figcaption { color:var(--accent); border-color:var(--line) }
  pre { padding:.65rem 1rem }
  pre code { line-height:1.45 }
  p,li { orphans:2; widows:2 }
  code { background:none }
}
"""
