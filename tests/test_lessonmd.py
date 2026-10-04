"""站内课程的极简 Markdown 渲染：支持的写法，以及“绝不放行原始 HTML”。"""
from stockmonitor import lessonmd


def test_blocks_lists_callouts_and_code():
    html = lessonmd.render("## 标题\n第一行\n第二行\n\n- 甲\n- 乙\n  续行\n\n1. 一\n2. 二\n\n> **提示** 注意\n\n```\nx = 1\n```")
    assert "<h3>标题</h3>" in html and "<p>第一行 第二行</p>" in html
    assert "<ul><li>甲</li><li>乙 续行</li></ul>" in html and "<ol><li>一</li><li>二</li></ol>" in html
    assert '<blockquote class="callout"><strong>提示</strong> 注意</blockquote>' in html
    assert "<pre><code>x = 1</code></pre>" in html


def test_inline_formatting_and_math_symbols_survive():
    html = lessonmd.render("价值 = CF₁ ÷ (r − g)，**加粗** 与 `代码`，0.99¹⁰ ≈ 90.4%")
    assert "CF₁ ÷ (r − g)" in html and "<strong>加粗</strong>" in html and "<code>代码</code>" in html and "0.99¹⁰" in html


def test_raw_html_is_always_escaped():
    evil = "<script>alert(1)</script> <img src=x onerror=alert(2)>"
    for md in (evil, "- " + evil, "> " + evil, "## " + evil, "**" + evil + "**", "`" + evil + "`", "```\n" + evil + "\n```", "1. " + evil):
        html = lessonmd.render(md)
        assert "<script" not in html and "<img" not in html, md
        assert "&lt;script&gt;" in html or "&lt;" in html


def test_unclosed_code_block_and_empty_input_are_safe():
    assert lessonmd.render("```\nabc") == "<pre><code>abc</code></pre>"
    assert lessonmd.render("") == "" and lessonmd.render("\n\n") == ""
    assert "<a " not in lessonmd.render("[链接](javascript:alert(1))")   # 不支持链接，原样当文本
