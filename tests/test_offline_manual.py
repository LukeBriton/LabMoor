"""The offline manual follows the selected guides without following their file references."""

import base64
import hashlib
import re
import runpy
from collections.abc import Callable
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
render: Callable[[list[Path], list[Path]], bytes] = runpy.run_path(
    str(ROOT / "tools" / "offline-manual.py")
)["render"]
CHAPTERS = range(27, 55)
GUIDES = [next((ROOT / "docs").glob(f"{n}-*.md")) for n in CHAPTERS]
SAMPLES = [
    ROOT / "examples" / name
    for name in (
        "metrics.synthetic.csv",
        "metrics.candidate.synthetic.csv",
        "trainer.synthetic.json",
        "lightning.synthetic.csv",
    )
]


class Inventory(HTMLParser):
    def __init__(self, text: str) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.links: list[str] = []
        self.tags: list[str] = []
        self.policy = ""
        self.feed(text)
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tags.append(tag)
        assert tag not in {"base", "link", "script", "iframe", "img", "svg", "object", "form"}
        values = {k: v or "" for k, v in attrs}
        assert not any(k.startswith("on") for k in values)
        assert {"src", "style", "srcset", "action", "ping"}.isdisjoint(values)
        if "id" in values:
            self.ids.append(values["id"])
        if "href" in values:
            assert tag == "a"
            self.links.append(values["href"])
        if "http-equiv" in values:
            assert not self.policy and values["http-equiv"] == "Content-Security-Policy"
            self.policy = values["content"]

    def verify(self, text: str, samples: list[Path]) -> None:
        assert len(set(self.ids)) == len(self.ids)
        assert {target[1:] for target in self.links if target.startswith("#")} <= set(self.ids)
        files = {target for target in self.links if not target.startswith("#")}
        assert files == {"START-HERE.html", *(p.name for p in samples)}
        assert self.tags.count("style") == 1
        style = text.split("<style>")[1].split("</style>")[0]
        assert "@import" not in style and "url(" not in style
        digest = base64.b64encode(hashlib.sha256(style.encode()).digest()).decode()
        assert self.policy == (
            f"default-src 'none'; style-src 'sha256-{digest}'; base-uri 'none'; form-action 'none'"
        )


def _snippets(text: str) -> list[str]:
    return [unescape(item) for item in re.findall(r"<pre [^>]+><code>(.*?)</code>", text, re.S)]


def test_real_chapters_cross_references_samples_and_exact_code() -> None:
    text = render(GUIDES, SAMPLES).decode()
    page = Inventory(text)
    page.verify(text, SAMPLES)
    assert page.tags.count("article") == len(CHAPTERS)
    assert page.tags.count("table") >= 15
    assert page.tags.count("blockquote") >= 1
    assert {f"chapter-{i}" for i in CHAPTERS} <= set(page.ids)
    assert "chapter-47-处理缺项" in page.ids
    assert "chapter-48-复核旧报告" in page.ids
    assert "chapter-49-一次配对与返回" in page.ids
    assert "chapter-50-从历史行转换" in page.ids
    assert "chapter-51-启动后台" in page.ids
    assert "chapter-52-先启动再记住" in page.ids
    assert "chapter-53-核对冻结入口" in page.ids
    assert "chapter-54-增加已登记目录" in page.ids
    assert "chapter-41-命令行复核" in page.ids
    assert "chapter-42-离线核对一个对象" in page.ids
    assert "chapter-43-核对搜索引用" in page.ids
    assert "chapter-44-从曲线查回原件" in page.ids
    assert "chapter-45-回查矩阵和处理缺项" in page.ids
    assert "chapter-46-从曲线回查事件帧" in page.ids
    assert 'href="#chapter-32-查看来源曲线与导出">原行摘要</a>' in text
    assert 'href="#chapter-39-如何阅读">核对预留</a>' in text
    assert 'href="#chapter-32-查看来源曲线与导出">逐行记录</a>' in text
    assert 'href="lightning.synthetic.csv" download>合成宽表</a>' in text
    assert 'href="#chapter-41-在工作台运行">分轮搜索示例</a>' in text
    assert 'href="#chapter-28-操作员配置">本机 MCP 配置</a>' in text
    assert 'href="#chapter-36">共同种子筛选与复验</a>' in text
    assert 'href="#chapter-30">停机备份和新根恢复流程</a>' in text
    assert 'href="#chapter-27-独立-cli">独立 CLI</a>' in text
    assert 'href="#chapter-31-命令行复核">报告命令行示例</a>' in text
    assert 'href="trainer.synthetic.json" download>合成文件</a>' in text
    assert "docs/adr/0055-local-controller.md" in text
    assert "src/labmoor/controller/training.py" in text
    assert "docs/26-version-coexistence.md#回退到旧版本" in text
    assert '<ol start="4">' in text and '<td class="number">+0.06</td>' in text
    for file in SAMPLES:
        data = file.read_bytes()
        assert hashlib.sha256(data).hexdigest() in text and f"{len(data)} B" in text

    expected = []
    for source in GUIDES:
        code = source.read_text(encoding="utf-8")
        fences = re.finditer(r"^( *)```[^\n]*\n(.*?)^\1```[ \t]*$", code, re.S | re.M)
        for m in fences:
            expected.append("".join(row.removeprefix(m[1]) for row in m[2].splitlines(True)))
    assert len(expected) >= 52
    assert _snippets(text) == expected
    assert not any("仅在原服务" in heading for heading in page.ids)


def _file(parent: Path, name: str, body: str) -> Path:
    path = parent / name
    path.write_bytes(body.encode("utf-8"))
    return path


def test_reproducible_across_paths_order_and_os_newlines(tmp_path: Path) -> None:
    outputs = []
    for i, name in enumerate(["离线 & #1", "elsewhere"]):
        home = tmp_path / name
        home.mkdir()
        first = _file(home, "27-one.md", "# 一\n\n[第二章](38-two.md#foo-bar)")
        second = _file(
            home,
            "38-two.md",
            "# 二\n\n## Foo Bar\n\n[后文](#foo-bar-1)\n\n## Foo Bar\n\n"
            '1. 文本\n\n   ```json\n   {"x":"<tag>", "y":1}  \n   ```\n\n'
            "2. [回去](./27-one.md)".replace("\n", "\r\n" if i else "\n"),
        )
        samples = [
            _file(home, f"{s}.synthetic.csv", "only the digest is public") for s in ("a", "b")
        ]
        guides = [first, second]
        if i:
            guides.reverse()
            samples.reverse()
        data = render(guides, samples)
        outputs.append(data)
        text = data.decode()
        Inventory(text).verify(text, samples)
        assert name not in text and "only the digest is public" not in text
        assert 'href="#chapter-38-foo-bar-1">后文</a>' in text
        assert _snippets(text) == ['{"x":"<tag>", "y":1}  \n']
        assert re.search(r'<li value="1">文本\s*<figure>.*?</figure>\s*</li>', text, re.S)
    assert outputs[0] == outputs[1]


def test_untrusted_text_is_data_and_destinations_are_not_used_as_paths(tmp_path: Path) -> None:
    guide = _file(
        tmp_path,
        "42-adversarial.md",
        """# </title><script>untrusted</script> & 记录

## A"><style>injected</style>

**<iframe src=x>** `&amp;` [<svg onload="noop">](#astyleinjectedstyle)
[web](https://invalid.test/guide.md) [protocol](//invalid.test/trainer.synthetic.json)
[no](javascript:ignored) [absolute](file:///trainer.synthetic.json)
[no](data:text/html,ignored) [query](trainer.synthetic.json?ignored)
[unsupported](../examples/missing.synthetic.csv) [live](../examples/trainer.synthetic.json)
[traversal](../../private/trainer.synthetic.json) [encoded](%2e%2e%2ftrainer.synthetic.json)
[attribute](trainer.synthetic.json"onload="x) <img src="https://invalid.test/a">
[raw](./999-old.md) [local](42-adversarial.md) [section](#astyleinjectedstyle)

> </blockquote><img src=x>
> 仅按文本显示

| 参数 | 说明 |
|---|---|
| `<input>` | </table><a href="file:///ignored"> |

```shell"onclick="bad
# This comment is code.
</code><style>@import "nowhere";</style>
[next](99-broken.md)
```
""",
    )
    sample = _file(tmp_path, "trainer.synthetic.json", "{}")
    text = render([guide], [sample]).decode()
    page = Inventory(text)
    page.verify(text, [sample])
    assert page.links.count(sample.name) == 2
    assert page.tags.count("title") == 1
    assert "&lt;script&gt;untrusted&lt;/script&gt;" in text
    assert "<code>&amp;amp;</code>" in text
    assert "docs/999-old.md" in text
    assert not any("injected" in href and not href.startswith("#") for href in page.links)
    assert _snippets(text) == [
        '# This comment is code.\n</code><style>@import "nowhere";</style>\n[next](99-broken.md)\n'
    ]


@pytest.mark.parametrize(
    "body",
    [
        "## Untitled",
        "# Empty\n# Again",
        "# `Title`\n```python\nunterminated",
        "# 本机\n[typo](#absent)",
        "# 本机\n| one | two |\n|---|---|\n| invalid |\n",
        "# 本机\n| one | two |\n| incomplete |",
        "# 本机\ninvalid \0 bytes",
    ],
)
def test_invalid_structure_stops_packaging(tmp_path: Path, body: str) -> None:
    with pytest.raises(ValueError):
        render([_file(tmp_path, "42-broken.md", body)], [])


def test_ambiguous_names_and_unapproved_files_are_rejected(tmp_path: Path) -> None:
    a = _file(tmp_path, "27-one.md", "# 初次使用")
    b = _file(tmp_path, "27-two.md", "# 替代")
    sample = _file(tmp_path, "guide.synthetic.jsonl", "{}\n")
    for guides, samples in [
        ([], []),
        ([a, b], []),
        ([a], [sample, sample]),
        ([sample], []),
        ([a], [tmp_path / "missing.synthetic.csv"]),
    ]:
        with pytest.raises(ValueError):
            render(guides, samples)
    for name in ("report.html", "other.json", "data.synthetic.js", "bad#x.synthetic.csv"):
        with pytest.raises(ValueError):
            render([a], [_file(tmp_path, name, "unused")])
    text = render([a], []).decode()
    Inventory(text).verify(text, [])
    assert "#samples" not in Inventory(text).links
