"""站内课程正文的“极简 Markdown”渲染器：只支持课程需要的几种写法，其余一律当普通文本，所有文字先转义。

支持：`## 小标题`、空行分段、`- ` 无序列表、`1. ` 有序列表、`> ` 提示块（可用 `> **提示**` 开头）、
``` 围栏代码块、行内 **加粗** 和 `代码`。不支持（也不会执行）原始 HTML、链接和图片。
"""
from __future__ import annotations

import re
from html import escape

_BOLD = re.compile(r"\*\*(.+?)\*\*")
_CODE = re.compile(r"`([^`]+)`")
_OL = re.compile(r"^\d+[.、]\s+(.*)$")


def _inline(text: str) -> str:
    s = escape(text, quote=True)
    s = _CODE.sub(lambda m: f"<code>{m.group(1)}</code>", s)
    return _BOLD.sub(lambda m: f"<strong>{m.group(1)}</strong>", s)


def render(md: str) -> str:
    out: list[str] = []
    para: list[str] = []
    items: list[str] = []
    quote: list[str] = []
    code: list[str] | None = None
    list_kind = ""

    def flush() -> None:
        nonlocal list_kind
        if para:
            out.append("<p>" + _inline(" ".join(para)) + "</p>")
            para.clear()
        if items:
            tag = "ol" if list_kind == "ol" else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{_inline(i)}</li>" for i in items) + f"</{tag}>")
            items.clear()
        list_kind = ""
        if quote:
            out.append('<blockquote class="callout">' + "<br>".join(_inline(q) for q in quote) + "</blockquote>")
            quote.clear()

    for raw in md.strip("\n").splitlines():
        line = raw.rstrip()
        if code is not None:
            if line.strip().startswith("```"):
                out.append("<pre><code>" + escape("\n".join(code)) + "</code></pre>")
                code = None
            else:
                code.append(raw)
            continue
        if line.strip().startswith("```"):
            flush()
            code = []
            continue
        if not line.strip():
            flush()
            continue
        if line.startswith("## "):
            flush()
            out.append("<h3>" + _inline(line[3:].strip()) + "</h3>")
            continue
        if line.startswith("> ") or line == ">":
            if para or items:
                flush()
            quote.append(line[2:].strip())
            continue
        if line.startswith("- "):
            if para or quote or list_kind == "ol":
                flush()
            list_kind = "ul"
            items.append(line[2:].strip())
            continue
        m = _OL.match(line)
        if m:
            if para or quote or list_kind == "ul":
                flush()
            list_kind = "ol"
            items.append(m.group(1).strip())
            continue
        if items and raw.startswith("  "):          # 列表项的续行
            items[-1] += " " + line.strip()
            continue
        if items or quote:
            flush()
        para.append(line.strip())
    if code is not None:                            # 忘了闭合的代码块也安全收尾
        out.append("<pre><code>" + escape("\n".join(code)) + "</code></pre>")
    flush()
    return "\n".join(out)
