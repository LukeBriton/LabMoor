"""Static local curve report. Draw only allowlisted labels and bounded numeric fields."""

from __future__ import annotations

from html import escape
from pathlib import Path

from ..private import Record, require
from ..snapshot import policy

PALETTE = ("#08665f", "#bd4d13", "#5246ab", "#2a68a7")
STYLE = """
*{box-sizing:border-box}body{margin:0 auto;padding:clamp(12px,4vw,60px);max-width:1080px;
background:#f3f6f5;color:#172f39;font:16px/1.55 system-ui,sans-serif
;font-variant-numeric:tabular-nums}
header{color:#08665f;font-size:14px;font-weight:700;letter-spacing:.12em}
h1{font-size:clamp(24px,4vw,37px);margin:9px 0;overflow-wrap:anywhere}
h2{font-size:18px}p{color:#405564;margin:7px 0}
figure,article{background:#fff;border:1px solid #ccd9d9;border-radius:16px;
margin:16px 0;padding:18px}
section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(260px,100%),1fr));gap:14px}
article{margin:0;border-top:4px solid var(--color)}b{color:var(--color);font-size:24px}
div{overflow:auto}svg{display:block;width:100%;min-width:570px}
text{font:14px system-ui,sans-serif;fill:#415665}
figcaption,footer{color:#405564;font-size:14px;margin-top:12px}
@media print{body{background:white}article,figure{break-inside:avoid}}
"""


def render(result: Record, option: str) -> bytes:
    series = result["series"]
    points = [point for row in series for point in row["points"]]
    lo, hi = min(p["value"] for p in points), max(p["value"] for p in points)
    left, right = min(p["step"] for p in points), max(p["step"] for p in points)
    margin = (hi - lo) * 0.08 if hi > lo else max(abs(hi) * 0.05, 0.01)
    lo, hi = lo - margin, hi + margin
    svg = []
    for n in range(6):
        y = 28 + n * 60
        svg.append(
            f'<path d="M116 {y}H854" stroke="#dbe4e4"/>'
            f'<text x="105" y="{y + 5}" text-anchor="end">{hi - n * (hi - lo) / 5:.4g}</text>'
        )

    def x(value: int) -> float:
        return 485 if right == left else 116 + 738 * (value - left) / (right - left)

    for step in sorted({round(left + (right - left) * n / 5) for n in range(6)}):
        svg.append(f'<text x="{x(step):.2f}" y="357" text-anchor="middle">{step}</text>')
    cards = []
    for row in series:
        i = row["trial"]
        color = PALETTE[i - 1]
        coords = [(x(p["step"]), 28 + 300 * (hi - p["value"]) / (hi - lo)) for p in row["points"]]
        line = " ".join(f"{a:.2f},{b:.2f}" for a, b in coords)
        # A shorter trace often overlaps the longer trace exactly.
        svg.append(
            f'<polyline points="{line}" fill="none" stroke="{color}" '
            f'stroke-width="{6 - i}" stroke-linejoin="round" '
            f'stroke-dasharray="{("none", "7 5", "3 4", "12 3")[i - 1]}"/>'
        )
        a, b = coords[-1]
        svg.append(
            f'<circle cx="{a:.2f}" cy="{b:.2f}" r="6" fill="{color}" '
            'stroke="white" stroke-width="2"/>'
            f'<text x="{a - 4:.2f}" y="{b - 11:.2f}" text-anchor="end">#{i}</text>'
        )
        best = row["best"]
        delta = row["difference"]
        comparison = f"相对首条记录的差值 {delta:+.6g}" if delta is not None else "不计算跨实验差值"
        samples = f"验证样本 {row['samples']}" if row["samples"] is not None else "未核实样本数"
        note = " · 曲线已抽样或截取" if row["limited"] else ""
        cards.append(
            f'<article style="--color:{color}">'
            f"<strong>#{i}　{escape(option)} {row['value']:.15g}</strong>"
            f"<p>末值　<b>{row['score']:.7g}</b></p>"
            f"<p>可见最佳 {best['value']:.7g}（第 {best['step']} 步）</p>"
            f"<p>{comparison}</p><p>{samples}{note}</p></article>"
        )
    metric = escape(result["metric"])
    direction = "越低越好" if result["goal"] == "MIN" else "越高越好"
    message = (
        "已识别同源的合成示例和一致的样本摘要。只比较本次末值。"
        if result["comparison"] == "SYNTHETIC_ONLY"
        else "数据集与划分缺少可比证据。仅并列显示，不排名。"
    )
    best_id = result["strongest"]
    lead = f"　已报告的末值中，#{best_id} 最优。" if best_id else ""
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy"
content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>LabMoor · {metric} 实验对照</title><style>{STYLE}</style>
<main><header>LABMOOR　 /　 实验对照　 {len(series)} / {result["planned"]}</header>
<h1>{metric}　{direction}</h1><p>{message}{lead}</p>
<figure><div tabindex="0" role="region" aria-label="可横向滚动的指标图">
<svg role="img" aria-label="横轴为训练步数，纵轴为 {metric}，各终点标有试验编号"
viewBox="0 0 892 370">
{"".join(svg)}</svg></div>
<figcaption>横轴为训练步数，纵轴为 {metric}。末点标示试验编号。相同轨迹可能重叠。</figcaption>
</figure>
<section>{"".join(cards)}</section>
<footer>只使用已核验文件中的可见记录。未检验统计显著性，不据此推断其他种子或真实数据集的表现。</footer></main></html>""".encode()


def publish(home: Path, result: Record, option: str) -> str:
    raw = render(result, option)
    key = policy.hash_bytes(raw)
    path = policy.folder(home.absolute(), "research", "study-reports") / (key + ".html")
    policy.publish(path, raw)
    require(policy.stable(path, 65536) == raw, "INVALID_PLOT", 5)
    return key
