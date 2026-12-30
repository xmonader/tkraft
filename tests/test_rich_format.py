"""rich_format: the document model and its Markdown and HTML, without a display."""

from __future__ import annotations

import json
import random
import subprocess
import sys

import pytest

from tkraft import markdown
from tkraft import rich_format as rf

PARTS = ["a", "word", " ", "  ", "\n", "\t", "*", "**", "_", "~~", "`", "``", "[", "]", "(", ")", "<b>", "</p>", "&", "&amp;", "&nbsp;", "\u00a0",
         "\\", "!", "# ", "- ", "1. ", "> ", "|", "|--|", "---", "===", "\U0001f600", "\u00e9", ".", '"', "'", "+ ", "[x] ", "```"]
LINKS = ["https://a.b/c?x=1&copy=2", "https://a.b/(x) y", "mailto:a@b", "page.html", "https://a/\\<>"]


def para(*runs: dict, **more: object) -> dict:
    return {"type": "paragraph", "level": 0, "align": "left", "runs": list(runs), **more}


def random_document(seed: int, everything: bool) -> list[dict]:
    rand = random.Random(seed)
    text = lambda: "".join(rand.choice(PARTS) for _ in range(rand.randint(1, 6)))  # noqa: E731
    document = []
    for _ in range(rand.randint(1, 5)):
        kind = rand.choice(rf.TYPES)
        block: dict = {"type": kind}
        if kind == "heading":
            block["level"] = rand.randint(1, 3)
        elif kind in rf.LISTS:
            block["level"] = rand.randint(0, 3)
        if kind == "check":
            block["checked"] = rand.random() < 0.5
        elif kind == "code":
            block["language"] = rand.choice(["", "python", "c++"])
        elif kind == "image":
            block.update(src=rand.choice(["a b.png", "data:image/png;base64,AAAA", "x(1).gif"]), alt=text())
        if everything:
            block["align"] = rand.choice(rf.ALIGNS)
        runs = []
        for _ in range(rand.randint(0, 4)):
            run: dict = {"text": text(), **{name: True for name in rf.FLAGS if rand.random() < 0.3}}
            if rand.random() < 0.2:
                run["link"] = rand.choice(LINKS)
            if everything:
                run.update({name: value for name, value in (("color", "#123456"), ("highlight", "#ffff00"), ("size", 14), ("family", "DejaVu Sans"))
                            if rand.random() < 0.2})
            runs.append(run)
        document.append({**block, "runs": runs})
    return rf.clean(document)


def for_markdown(document: list[dict]) -> list[dict]:
    """The document without what Markdown cannot say: formats on spaces, and list levels without a parent."""
    found, open_levels = [], []
    for block in document:
        block = dict(block)
        if block["type"] in rf.LISTS:
            while open_levels and open_levels[-1] >= block["level"]:
                open_levels.pop()
            open_levels.append(block["level"])
            block["level"] = len(open_levels) - 1
        else:
            open_levels = []
        if block["type"] != "code":
            runs = []
            for run in block["runs"]:
                for char in run["text"]:
                    bare = char == "\n" or (char.isspace() and "code" not in run)
                    runs.append({"text": char} if bare else {**run, "text": char})
            block["runs"] = rf.join_runs(runs)
        found.append(block)
    return found


def test_the_module_works_without_a_display() -> None:
    code = "from tkraft import rich_format as rf; print(rf.to_html(rf.from_markdown('**a**')).strip())"
    done = subprocess.run([sys.executable, "-c", code], env={"PYTHONPATH": ":".join(sys.path)}, capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "<p><strong>a</strong></p>", done.stderr


def test_blocks_completes_what_is_left_out_and_joins_equal_runs() -> None:
    found = list(rf.blocks([{"runs": [{"text": "a", "bold": True}, {"text": ""}, {"text": "b\r\nc", "bold": True, "italic": False}]}, {"type": "check"}]))
    assert found[0] == para({"text": "ab\nc", "bold": True})
    assert found[1] == {"type": "check", "level": 0, "align": "left", "runs": [], "checked": False}
    assert rf.clean(None) == rf.clean([{}]) == []
    assert rf.clean([{}, {}]) == [para(), para()]


def test_code_blocks_have_no_formats_and_text_no_control_characters() -> None:
    found = rf.clean([{"type": "code", "runs": [{"text": "a", "bold": True}, {"text": "\x00b\x1b\ud800"}]}])
    assert found[0]["runs"] == [{"text": "ab\ufffd"}]
    json.dumps(found, ensure_ascii=False).encode()


@pytest.mark.parametrize(("document", "words"), [
    ("text", "document"), ([1], "document"), ([{"type": "table"}], "type.*'table'"), ([{"type": "heading", "level": 4}], "level.*4"),
    ([{"type": "bullet", "level": 9}], "level.*9"), ([{"align": "top"}], "align.*'top'"), ([{"runs": "x"}], "runs"), ([{"runs": [{"text": 1}]}], "runs"),
    ([{"runs": [{"text": "x", "colour": "red"}]}], "colour"), ([{"runs": [{"text": "x", "color": "red"}]}], "color.*'red'"),
    ([{"runs": [{"text": "x", "size": 0}]}], "size.*0"), ([{"runs": [{"text": "x", "bold": 1}]}], "bold"), ([{"type": "image"}], "src"),
    ([{"runs": [{"text": "x", "family": "a';b"}]}], "family"), ([{"runs": [{"text": "x", "link": "a\nb"}]}], "link"), ([{"type": "check", "checked": 1}], "checked"),
])
def test_bad_documents_raise_an_error_that_names_the_part(document: object, words: str) -> None:
    with pytest.raises(ValueError, match=words):
        rf.clean(document)


def test_numbers_restart_after_other_blocks_and_go_on_after_a_deeper_level() -> None:
    kinds = [("number", 0), ("number", 0), ("number", 1), ("number", 1), ("number", 0), ("bullet", 0), ("number", 0), ("paragraph", 0), ("number", 2), ("number", 1)]
    assert rf.numbers([{"type": kind, "level": level} for kind, level in kinds]) == [1, 2, 1, 2, 3, 0, 1, 0, 1, 1]


def test_plain_text() -> None:
    document = rf.from_markdown("# T\n\n1. a\n   - b\n2. c\n\n- [x] d\n\n---\n")
    assert rf.plain_text(document) == "T\na\nb\nc\nd\n"
    assert rf.plain_text(document, markers=True) == "T\n1. a\n    - b\n2. c\n[x] d\n---"


@pytest.mark.parametrize("start", range(0, 1200, 300))
def test_html_round_trips_keep_everything(start: int) -> None:
    for seed in range(start, start + 300):
        document = random_document(seed, True)
        assert rf.from_html(rf.to_html(document)) == document, (seed, rf.to_html(document))


@pytest.mark.parametrize("start", range(0, 1200, 300))
def test_markdown_round_trips_keep_what_markdown_can_say(start: int) -> None:
    for seed in range(start, start + 300):
        document = random_document(seed, False)
        source = rf.to_markdown(document)
        assert for_markdown(rf.from_markdown(source)) == for_markdown(document), (seed, source)


def test_markdown_that_is_written_is_plain_to_read() -> None:
    document = [{"type": "heading", "level": 2, "runs": [{"text": "Plan"}]},
                para({"text": "Some "}, {"text": "bold ", "bold": True}, {"text": "and "}, {"text": "both", "bold": True, "italic": True}, {"text": "."}),
                {"type": "bullet", "runs": [{"text": "one"}]}, {"type": "number", "level": 1, "runs": [{"text": "in"}]},
                {"type": "check", "checked": True, "runs": [{"text": "done"}]}, {"type": "quote", "runs": [{"text": "said"}]},
                {"type": "code", "language": "sh", "runs": [{"text": "ls"}]}, {"type": "rule"}, {"type": "image", "src": "a.png", "alt": "A"}, para()]
    assert rf.to_markdown(document) == (
        "## Plan\n\nSome **bold** and **_both_**.\n\n- one\n  1. in\n- [x] done\n\n> said\n\n```sh\nls\n```\n\n---\n\n![A](a.png)\n\n&nbsp;\n")


def test_reading_markdown_of_others() -> None:
    found = rf.from_markdown("Title\n===\n\nOne\ntwo  \nthree\n\n* a\n* b\n    1. c\n\n***x*** a_b_c `` y`z ``\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n#### deep\n\n[bad](javascript:x) &copy;")
    assert [(block["type"], block["level"]) for block in found] == [
        ("heading", 1), ("paragraph", 0), ("bullet", 0), ("bullet", 0), ("number", 1), ("paragraph", 0), ("paragraph", 0), ("heading", 3), ("paragraph", 0)]
    assert found[1]["runs"] == [{"text": "One two\nthree"}]
    assert found[5]["runs"] == [{"text": "x", "bold": True, "italic": True}, {"text": " a_b_c "}, {"text": "y`z", "code": True}]
    assert found[6]["table"]["rows"] == [[[{"text": "a"}], [{"text": "b"}]], [[{"text": "1"}], [{"text": "2"}]]]
    assert found[8]["runs"] == [{"text": "bad \u00a9"}]


def test_html_output_escapes_text_and_leaves_out_dangerous_addresses() -> None:
    document = rf.clean([
        para({"text": "<script>alert(1)</script>&"}, {"text": "x", "link": "javascript:alert(1)"}, {"text": "y", "link": 'https://a/"onmouseover="x'}),
        {"type": "image", "src": "javascript:x", "alt": '"><b>'}, {"type": "code", "language": '"><i>', "runs": [{"text": "</code>"}]}])
    page = rf.to_html(document)
    assert "<script" not in page and "javascript" not in page and "<b>" not in page and "<i>" not in page and "</code></code>" not in page
    assert 'href="https://a/&quot;onmouseover=&quot;x"' in page


@pytest.mark.parametrize("address", ["javascript:x", "JAVASCRIPT:x", " java\nscript:x", "data:text/html,x", "vbscript:x", "file:///etc/passwd"])
def test_dangerous_links_keep_their_text_only(address: str) -> None:
    assert rf.from_html(f'<a href="{address}">t</a>') == [para({"text": "t"})]
    assert rf.safe_link(address) == ""


def test_reading_html_of_others() -> None:
    read = lambda text: [(block["type"], block["level"], "".join(run["text"] for run in block["runs"])) for block in rf.from_html(text)]  # noqa: E731
    assert read("<p>one<p>two") == [("paragraph", 0, "one"), ("paragraph", 0, "two")]
    assert read("<script>bad</script><style>p{}</style>a <foo>b</foo><title>c</title>") == [("paragraph", 0, "a b")]
    assert read("<ul><li>a<li>b<ol><li>c</ol></ul>d") == [("bullet", 0, "a"), ("bullet", 0, "b"), ("number", 1, "c"), ("paragraph", 0, "d")]
    assert read("<ul>\n <li><p>a</p>\n <p>b</p></li></ul>") == [("bullet", 0, "a\nb")]
    assert read("<p>\n  a\n  b </p>\n\n<div>c<div>d</div></div>") == [("paragraph", 0, "a b"), ("paragraph", 0, "c"), ("paragraph", 0, "d")]
    assert read("<table><tr><td>a<td>b<tr><td>c</table>") == [("paragraph", 0, "a\tb\nc\t")]
    assert read("<p><br></p><p></p>") == [("paragraph", 0, "")] * 2
    assert read("</b></div>x<b") == [("paragraph", 0, "x")]
    assert read("<h5>x</h5><pre>\na\n  b</pre>") == [("heading", 3, "x"), ("code", 0, "a\n  b")]


def test_overlapping_and_styled_html() -> None:
    assert rf.from_html("<b>a<i>b</b>c</i>")[0]["runs"] == [{"text": "a", "bold": True}, {"text": "b", "bold": True, "italic": True}, {"text": "c"}]
    styled = rf.from_html('<p style="text-align:right"><span style="color: rgb(255,0,0); font-weight:700; font-size:16px; font-family: Arial, serif">x</span>'
                          '<font color=blue>y</font><mark>z</mark></p>')
    assert styled == [para({"text": "x", "bold": True, "color": "#ff0000", "size": 12, "family": "Arial"}, {"text": "y", "color": "#0000ff"},
                           {"text": "z", "highlight": "#ffff00"}, align="right")]


def test_deep_and_broken_input_ends() -> None:
    for text in ("<div>" * 5000 + "a", "<ul><li>" * 3000 + "a", "<b>" * 5000 + "a", "<" * 5000, "<p>a" * 3000):
        assert rf.from_html(text)
    for text in ("> " * 3000 + "a", "*a " * 5000, "[" * 5000, "`a``" * 3000, "**a *b " * 3000, "- " * 3000 + "a", "![a](" * 3000):
        assert rf.from_markdown(text)
    assert rf.from_html("") == rf.from_markdown(" \n\n") == []
    with pytest.raises(ValueError, match="text"):
        rf.from_html(None)  # type: ignore[arg-type]


def cells(block: dict) -> list[list[str]]:
    return [["".join(run["text"] for run in cell) for cell in row] for row in block["table"]["rows"]]


def table(rows: list, header: bool = True, aligns: list | None = None) -> dict:
    return rf.clean([{"table": {"header": header, "aligns": aligns or [], "rows": rows}}])[0]


def test_a_table_is_completed_and_has_text_for_what_does_not_know_tables() -> None:
    block = table([["Item", "Price"], [[{"text": "Tea", "italic": True}]], ["a\nb\tc", None, "x"]], aligns=["center"])
    assert block["type"] == "paragraph" and block["table"]["aligns"] == ["center", "left", "left"]
    assert cells(block) == [["Item", "Price", ""], ["Tea", "", ""], ["a b c", "", "x"]]
    assert "".join(run["text"] for run in block["runs"]) == "Item\tPrice\t\nTea\t\t\na b c\t\tx"
    assert block["runs"][0]["bold"] is True
    assert rf.clean([block]) == [block], "cleaning twice changes nothing"
    assert rf.plain_text([block]).startswith("Item\tPrice")


@pytest.mark.parametrize(("bad", "words"), [
    ({"rows": []}, "at least one"), ({"rows": [[]]}, "needs a column"), ({"rows": "ab"}, "rows"), ({"rows": [5]}, "row"),
    ({"rows": [[5]]}, "cell"), ({"rows": [["a"]], "header": 1}, "header"), ({"rows": [["a"]], "aligns": ["middle"]}, "aligns"),
    ({"rows": [["a"] * 51]}, "at most"), ({"rows": [["a"] * 50] * 101}, "at most"), ([1], "dictionary"),
])
def test_a_bad_table_is_refused(bad: object, words: str) -> None:
    with pytest.raises(ValueError, match=words):
        rf.clean([{"table": bad}])


def test_a_table_goes_to_markdown_and_back() -> None:
    block = table([["Item", "Price | net"], [[{"text": "Tea", "bold": True}, {"text": " a|b", "code": True}], "  2 "], ["\\|", "_x_"]],
                  aligns=["left", "right"])
    written = rf.to_markdown([block])
    assert written.splitlines()[1] == "| --- | ---: |"
    assert rf.from_markdown(written) == [block], written
    assert markdown.parse_blocks(written)[0][0] == "table", "the Markdown view shows it as a table"


def test_a_table_without_a_header_goes_to_markdown_and_back() -> None:
    block = table([["a", "b"], ["c", "d"]], header=False, aligns=["center", "left"])
    written = rf.to_markdown([block])
    assert written.splitlines()[:2] == ["|  |  |", "| :---: | --- |"]
    assert rf.from_markdown(written) == [block]


def test_markdown_tables_of_others_are_read_and_too_large_ones_stay_text() -> None:
    found = rf.from_markdown("before\n\na | b\n:-|:-:\n1 | **2** | 3\n4\nafter")
    assert [block.get("table", {}).get("aligns") for block in found] == [None, ["left", "center"], None]
    assert cells(found[1]) == [["a", "b"], ["1", "2"]]
    assert found[2]["runs"] == [{"text": "4 after"}]
    wide = "|" + "a|" * 60 + "\n|" + "-|" * 60
    assert rf.from_markdown(wide)[0]["type"] == "code"


def test_a_table_goes_to_html_and_back() -> None:
    block = table([["Item", "Price"], [[{"text": "Tea <&>", "bold": True, "color": "#ff0000"}], ""], ["x", "  3"]], aligns=["center", "right"])
    written = rf.to_html([block])
    assert "<th" in written and "<thead>" in written and "&lt;&amp;&gt;" in written
    assert rf.from_html(written) == [block], written
    plain = table([["a", "b"]], header=False)
    assert rf.from_html(rf.to_html([plain])) == [plain]


def test_tables_of_other_programs() -> None:
    found = rf.from_html('<table><caption>Sales</caption><tr><th colspan="2">Head</th></tr>\n <tr><td rowspan="2"><p>a</p></td><td align="right">b<br>c</td></tr>'
                         "<tr><td>d</td></tr></table><p>after</p>")
    assert found[0]["runs"] == [{"text": "Sales"}]
    assert cells(found[1]) == [["Head", ""], ["a", "b c"], ["", "d"]]
    assert found[1]["table"]["header"] is True and found[1]["table"]["aligns"] == ["left", "right"]
    assert found[2]["runs"] == [{"text": "after"}]


def test_tables_that_lay_out_a_page_are_read_as_text() -> None:
    for page in ("<table><tr><td><h1>News</h1><p>text</p></td><td>side</td></tr></table>", "<table><tr><td>only</td></tr></table>",
                 "<table><tr><td><p>a</p><p>b</p></td><td>c</td></tr></table>"):
        assert all("table" not in block for block in rf.from_html(page)), page
    nested = rf.from_html("<table><tr><td><table><tr><td>a</td><td>b</td></tr></table></td><td>c</td></tr></table>")
    assert [cells(block) for block in nested if "table" in block] == [[["a", "b"]]]


def test_broken_and_huge_tables_end() -> None:
    for page in ("<table>" * 3000 + "a", "<table><tr><td>a<td>b", "<table><tr>" + "<td colspan=99999>a" * 100, "<table><tr><td>a<td rowspan=99999>b" + "<tr><td>c" * 9000,
                 "</table></td></tr>", "<table></table>"):
        rf.from_html(page)


@pytest.mark.parametrize("source", ["> |a|b|\n> |-|-|", "> > |a|b|\n> > |-|-|\n> > |1|2|", "> x\n>\n> |a|b|\n> |-|-|"])
def test_a_markdown_table_in_a_quote_is_read(source: str) -> None:
    found = rf.from_markdown(source)
    assert found[-1]["table"]["rows"][0] == [[{"text": "a"}], [{"text": "b"}]]
