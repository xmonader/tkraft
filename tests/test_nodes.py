"""NodeEditor: the graph and its rules, the automatic layout, what is drawn, the mouse, the keys, undo, the clipboard,
the states and the three styles."""

from __future__ import annotations

import dataclasses
import gc
import itertools
import json
import time
import tkinter as tk
import weakref
from typing import Any

import pytest

from tkraft import look, paint, theme
from tkraft import nodes as nodes_module
from tkraft import undo as undo_module
from tkraft.nodes import GraphChange, Link, LinkError, Node, NodeEditor, NodeGraph, Port, layered, node_size, port_place

STYLES = ("win95", "beos")


def sample(**options: Any) -> NodeGraph:
    """photo -> blur -> mix -> save, with a number that goes into blur."""
    return NodeGraph(
        [Node("photo", "Photo", outputs=[Port("image", "image")], rows=["beach.png"]),
         Node("size", "Size", outputs=[Port("value", "number")], y=160),
         Node("blur", "Blur", inputs=[Port("image", "image"), Port("size", "number")], outputs=[Port("image", "image")], x=240),
         Node("mix", "Mix", inputs=[Port("layers", "image", many=True)], outputs=[Port("image", "image")], x=480),
         Node("save", "Save", inputs=[Port("image", "image")], x=720)],
        [Link("photo", "image", "blur", "image"), Link("size", "value", "blur", "size"), Link("blur", "image", "mix", "layers"),
         Link("mix", "image", "save", "image")], **options)


# -- the graph, without Tk ---------------------------------------------------------------------------


def test_a_graph_holds_nodes_and_links() -> None:
    graph = sample()
    assert [node.id for node in graph.nodes] == ["photo", "size", "blur", "mix", "save"] and len(graph) == 5
    assert "blur" in graph and "x" not in graph
    assert graph.node("blur").inputs[1] == Port("size", "number")
    assert graph.incoming("blur") == [Link("photo", "image", "blur", "image"), Link("size", "value", "blur", "size")]
    assert graph.outgoing("blur") == [Link("blur", "image", "mix", "layers")]
    assert Node("n", inputs=["a"]).inputs == (Port("a"),) and Node("n").title == "n", "short forms"
    with pytest.raises(ValueError, match="no node 'x'"):
        graph.node("x")


@pytest.mark.parametrize(("link", "reason"), [
    (Link("photo", "sound", "save", "image"), "Photo has no output 'sound'"),
    (Link("photo", "image", "save", "sound"), "Save has no input 'sound'"),
    (Link("ghost", "image", "save", "image"), "there is no node 'ghost'"),
    (Link("photo", "image", "ghost", "image"), "there is no node 'ghost'"),
    (Link("size", "value", "mix", "layers"), "number does not fit image"),
    (Link("photo", "image", "save", "image"), "Save takes only one link at 'image'"),
    (Link("blur", "image", "mix", "layers"), "already linked"),
    (Link("mix", "image", "mix", "layers"), "would make a loop"),
    (Link("mix", "image", "blur", "image"), "one link"),
])
def test_a_link_that_breaks_a_rule_is_refused_with_the_reason(link: Link, reason: str) -> None:
    graph = sample()
    before = graph.to_dict()
    assert reason in graph.why_not(link)
    with pytest.raises(LinkError, match=reason.replace("'", ".")):
        graph.connect(link.source, link.output, link.target, link.input)
    assert graph.to_dict() == before and issubclass(LinkError, ValueError)


def test_an_input_for_many_takes_a_second_link_and_a_moved_link_does_not_stand_in_its_own_way() -> None:
    graph = sample()
    assert graph.connect("photo", "image", "mix", "layers") == Link("photo", "image", "mix", "layers")
    assert len(graph.incoming("mix")) == 2
    moved = Link("photo", "image", "save", "image")
    assert graph.why_not(moved) and graph.why_not(moved, without=Link("mix", "image", "save", "image")) == ""


def test_loops_are_refused_unless_the_graph_allows_them() -> None:
    back = Link("mix", "image", "blur", "image")
    first = Link("photo", "image", "blur", "image")
    assert "loop" in sample().why_not(back, without=first)
    graph = sample(cycles=True)
    graph.disconnect(first)
    graph.connect("mix", "image", "blur", "image")
    with pytest.raises(ValueError, match="loop.*(blur|mix)"):
        graph.order()


def test_upstream_and_downstream() -> None:
    graph = sample()
    assert graph.upstream("mix") == {"mix", "blur", "photo", "size"} and graph.downstream("blur") == {"blur", "mix", "save"}
    assert graph.upstream("mix", Link("blur", "image", "mix", "layers")) == {"mix"}


def test_casts_let_one_type_into_another_and_any_fits_everything() -> None:
    nodes = [Node("a", outputs=[Port("whole", "int"), Port("raw")]), Node("b", inputs=[Port("real", "float", many=True), Port("any")])]
    graph = NodeGraph(nodes, casts=[("int", "float")])
    graph.connect("a", "whole", "b", "real")
    graph.connect("a", "raw", "b", "real")
    graph.connect("a", "whole", "b", "any")
    assert NodeGraph(nodes).why_not(Link("a", "whole", "b", "real")) == "int does not fit float"
    with pytest.raises(ValueError, match="casts"):
        NodeGraph(casts=["int"])


def test_the_order_puts_every_node_after_those_it_needs() -> None:
    graph = sample()
    for shuffled in itertools.permutations(graph.nodes):
        order = [node.id for node in NodeGraph(shuffled, graph.links).order()]
        assert all(order.index(link.source) < order.index(link.target) for link in graph.links)
    assert [node.id for node in graph.order()] == ["photo", "size", "blur", "mix", "save"], "ties keep the order of the graph"
    assert NodeGraph().order() == []


def test_a_long_chain_needs_no_recursion() -> None:
    chain = [Node(f"n{i}", inputs=["in"], outputs=["out"]) for i in range(3000)]
    graph = NodeGraph(chain, [Link(f"n{i}", "out", f"n{i + 1}", "in") for i in range(2999)])
    assert [node.id for node in graph.order()] == [node.id for node in chain]
    assert "loop" in graph.why_not(Link("n2999", "out", "n0", "in"))
    places = layered(graph)
    assert places["n2999"][0] > places["n0"][0]


def test_removing_replacing_and_moving() -> None:
    graph = sample()
    graph.remove("blur")
    assert graph.links == [Link("mix", "image", "save", "image")]
    graph.move({"save": (5, 6.5)})
    assert (graph.node("save").x, graph.node("save").y) == (5, 6.5)
    graph.replace(dataclasses.replace(graph.node("mix"), outputs=()))
    assert graph.links == [] and [node.id for node in graph.nodes] == ["photo", "size", "mix", "save"], "it keeps its place"
    for call in (lambda: graph.remove("x"), lambda: graph.replace(Node("x")), lambda: graph.move({"x": (0, 0)}), lambda: graph.add(Node("mix")),
                 lambda: graph.disconnect(Link("mix", "image", "save", "image")), lambda: graph.add("mix"), lambda: graph.move({"mix": (0, float("nan"))})):
        before = graph.to_dict()
        with pytest.raises(ValueError):
            call()
        assert graph.to_dict() == before


def test_replacing_a_node_drops_the_links_whose_type_no_longer_fits() -> None:
    graph = sample()
    graph.replace(dataclasses.replace(graph.node("photo"), outputs=[Port("image", "sound")]))
    assert Link("photo", "image", "blur", "image") not in graph.links and len(graph.links) == 3
    many = NodeGraph([Node("a", outputs=["o"]), Node("b", outputs=["o"]), Node("c", inputs=[Port("i", many=True)])],
                     [Link("a", "o", "c", "i"), Link("b", "o", "c", "i")])
    many.replace(Node("c", inputs=["i"]))
    assert many.links == [Link("a", "o", "c", "i")], "an input for one keeps the first"


@pytest.mark.parametrize("make", [
    lambda: Node(""), lambda: Node(3), lambda: Node("a", x=float("inf")), lambda: Node("a", x="1"), lambda: Node("a", y=1e9), lambda: Node("a", x=10**400),
    lambda: Node("a", inputs=["p", "p"]), lambda: Node("a", inputs="port"), lambda: Node("a", inputs=[3]), lambda: Node("a", rows="text"), lambda: Node("a", rows=[1]),
    lambda: Node("a", title=None), lambda: Node("a", title="\ud800"), lambda: Node("a", title="x" * 5000), lambda: Node("a", rows=["x"] * 500),
    lambda: Node("a", width=5), lambda: Node("a", width=True), lambda: Node("a", data=[1]), lambda: Node("a", data={"k": object()}), lambda: Node("a", data={1: 1}),
    lambda: Node("a", data={"k": float("nan")}), lambda: Node("a", inputs=[f"p{i}" for i in range(500)]),
    lambda: Port(""), lambda: Port("a", ""), lambda: Port("a", many=1), lambda: Port("a", label=3), lambda: Link("a", "b", "c", 4),
])
def test_wrong_values_are_refused(make: Any) -> None:
    with pytest.raises(ValueError):
        make()


def test_a_batch_is_one_change_and_an_error_in_it_takes_everything_back() -> None:
    graph, seen = sample(), []
    graph.watch(seen.append)
    with graph.batch("Tidy"):
        graph.remove("save")
        graph.add(Node("end", inputs=[Port("image", "image")]))
        graph.connect("mix", "image", "end", "image")
        graph.move({"photo": (1, 1)})
    assert [(change.kind, change.name) for change in seen] == [("batch", "Tidy")]
    assert [node.id for node in seen[0].added] == ["end"] and [node.id for node in seen[0].removed] == ["save"]
    assert seen[0].linked == (Link("mix", "image", "end", "image"),) and seen[0].unlinked == (Link("mix", "image", "save", "image"),)
    assert [(old.x, new.x) for old, new in seen[0].changed] == [(0, 1)]
    before = graph.to_dict()
    with pytest.raises(LinkError), graph.batch("Bad"):
        graph.remove("photo")
        graph.connect("size", "value", "end", "image")
    assert graph.to_dict() == before and len(seen) == 1
    graph.unwatch(seen.append)
    seen_twice: list[GraphChange] = []
    graph.watch(seen_twice.append)
    graph.unwatch(seen_twice.append)
    graph.remove("photo")
    assert seen_twice == []


def test_a_snapshot_brings_everything_back_in_its_old_order() -> None:
    graph, seen = sample(), []
    before, kept = graph.to_dict(), graph.snapshot()
    graph.watch(seen.append)
    graph.remove("blur")
    graph.move({"photo": (9, 9)})
    graph.restore(kept, "undo", "Delete")
    assert graph.to_dict() == before and seen[-1].kind == "undo" and [node.id for node in seen[-1].added] == ["blur"]
    count = len(seen)
    graph.restore(kept)
    assert len(seen) == count, "nothing changed, nothing is told"


def test_to_dict_and_back_through_json() -> None:
    graph = sample()
    graph.replace(dataclasses.replace(graph.node("mix"), kind="mixer", data={"mode": "screen", "amount": 0.5, "on": True, "none": None}, width=200))
    text = json.dumps(graph.to_dict())
    again = NodeGraph.from_dict(json.loads(text))
    assert again.to_dict() == graph.to_dict() and again.nodes == graph.nodes and again.links == graph.links
    assert again.node("mix").data["amount"] == 0.5 and again.node("mix").inputs[0].many
    with pytest.raises(TypeError):
        again.node("mix").data["amount"] = 1  # type: ignore[index]


def hostile() -> list[tuple[Any, str]]:
    good = sample().to_dict()

    def with_(path: list[Any], value: Any) -> Any:
        data = json.loads(json.dumps(good))
        place = data
        for step in path[:-1]:
            place = place[step]
        place[path[-1]] = value
        return data

    loop = with_(["links", 0], {"source": "mix", "output": "image", "target": "blur", "input": "image"})
    return [
        (None, "graph"), ([], "graph"), ({}, "version"), (with_(["version"], 99), "version"), (with_(["version"], True), "version"),
        (with_(["nodes"], {}), "nodes"), (with_(["nodes"], "abc"), "nodes"), (with_(["nodes", 2], 7), r"nodes\[2\]"),
        (with_(["nodes", 1, "id"], "photo"), "photo"), (with_(["nodes", 0, "x"], "0"), r"nodes\[0\].*x"), (with_(["nodes", 0, "x"], float("nan")), r"nodes\[0\]"),
        (with_(["nodes", 0, "outputs"], "image"), r"nodes\[0\]"), (with_(["nodes", 0, "outputs", 0], []), r"nodes\[0\]"),
        (with_(["nodes", 0, "outputs", 0, "many"], "yes"), r"nodes\[0\]"), (with_(["nodes", 0, "data"], {"a": {"b": 1}}), r"nodes\[0\]"),
        (with_(["nodes", 0, "id"], None), r"nodes\[0\]"), (with_(["links", 1], None), r"links\[1\]"), (with_(["links", 1, "input"], "none"), r"links\[1\].*none"),
        (with_(["links", 1, "input"], []), r"links\[1\]"), (with_(["links", 1, "target"], "ghost"), r"links\[1\].*ghost"), (loop, r"links\[\d\].*loop"),
        (with_(["links"], [{}] * 300_000), "links"), (with_(["nodes"], [{}] * 100_000), "nodes"),
    ]


@pytest.mark.parametrize(("data", "says"), hostile())
def test_hostile_data_is_refused_with_the_place(data: Any, says: str) -> None:
    with pytest.raises(ValueError, match=says):
        NodeGraph.from_dict(data)


def test_new_ids_do_not_clash() -> None:
    graph = NodeGraph([Node("blur"), Node("blur-2")])
    assert graph.new_id("mix") == "mix" and graph.new_id("blur") == "blur-3" and graph.new_id("blur-2") == "blur-3"
    assert len(graph.new_id("x" * 200)) <= 200


def test_the_layout_goes_from_left_to_right_without_overlaps() -> None:
    graph = sample()
    graph.add(Node("lone", rows=["1", "2", "3"]))
    graph.add(Node("lone-2"))
    places = layered(graph)
    assert set(places) == {node.id for node in graph.nodes}
    for link in graph.links:
        assert places[link.source][0] + node_size(graph.node(link.source))[0] < places[link.target][0]
    boxes = [(x, y, x + node_size(graph.node(key))[0], y + node_size(graph.node(key))[1]) for key, (x, y) in places.items()]
    for one, other in itertools.combinations(boxes, 2):
        assert one[2] <= other[0] or other[2] <= one[0] or one[3] <= other[1] or other[3] <= one[1]
    assert layered(NodeGraph()) == {}


def test_the_layout_untangles_crossed_links_and_survives_a_loop() -> None:
    tops = [Node(name, outputs=["o"]) for name in "abc"]
    ends = [Node(name, inputs=["i"], outputs=["o"]) for name in "xyz"]
    joined = Node("j", inputs=[Port("i", many=True)])
    links = [Link("a", "o", "z", "i"), Link("b", "o", "y", "i"), Link("c", "o", "x", "i"), *(Link(name, "o", "j", "i") for name in "xyz")]
    places = layered(NodeGraph([*tops, *ends, joined], links))
    left, right = sorted("abc", key=lambda name: places[name][1]), sorted("zyx", key=lambda name: places[name][1])
    assert [dict(zip("abc", "zyx"))[name] for name in left] == right
    ring = NodeGraph([Node("a", inputs=["i"], outputs=["o"]), Node("b", inputs=["i"], outputs=["o"])],
                     [Link("a", "o", "b", "i"), Link("b", "o", "a", "i")], cycles=True)
    assert layered(ring)["a"][0] < layered(ring)["b"][0]


def test_ports_lie_on_the_edges_of_the_node() -> None:
    node = sample().node("blur")
    wide, high = node_size(node)
    assert port_place(node, "in", "image")[0] == node.x and port_place(node, "out", "image")[0] == node.x + wide
    assert port_place(node, "in", "size")[1] > port_place(node, "in", "image")[1]
    assert node.y < port_place(node, "in", "size")[1] < node.y + high
    with pytest.raises(ValueError):
        port_place(node, "in", "sound")
    assert node_size(dataclasses.replace(node, rows=["a", "b"]))[1] > high


# -- the editor: helpers ---------------------------------------------------------------------------------


def show(root: tk.Tk, graph: NodeGraph | None = None, style: str | None = None, width: int = 1000, height: int = 560, **options: Any) -> NodeEditor:
    if style:
        theme.attach(root, {"style": style})
    root.deiconify()
    root.geometry(f"{width}x{height}+0+0")
    made = NodeEditor(root, sample() if graph is None else graph, **options)
    made.pack(fill="both", expand=True)
    root.update()
    made.focus_set()
    made.board.focus_force()
    root.update()
    return made


def send(editor: NodeEditor, sequence: str, place: tuple[float, float] = (0, 0), **more: Any) -> None:
    editor.board.event_generate(sequence, x=round(place[0]), y=round(place[1]), **more)
    if look.alive(editor):
        editor.update()


def key(editor: NodeEditor, *names: str) -> None:
    for name in names:
        editor.board.event_generate(f"<{name}>")
        editor.update()


def title(editor: NodeEditor, node: str) -> tuple[float, float]:
    """A place on the title of a node."""
    left, top, right, _bottom = editor.node_area(node)
    return (left + right) / 2, top + 10


def click(editor: NodeEditor, place: tuple[float, float], state: int = 0) -> None:
    send(editor, "<ButtonPress-1>", place, state=state)
    send(editor, "<ButtonRelease-1>", place, state=state | 0x100)


def drag(editor: NodeEditor, start: tuple[float, float], end: tuple[float, float], drop: bool = True, button: int = 1, state: int = 0) -> None:
    held = state | 0x80 << button
    send(editor, f"<ButtonPress-{button}>", start, state=state)
    send(editor, f"<B{button}-Motion>", ((start[0] + end[0]) / 2, (start[1] + end[1]) / 2), state=held)
    send(editor, f"<B{button}-Motion>", end, state=held)
    if drop:
        send(editor, f"<ButtonRelease-{button}>", end, state=held)


def by(place: tuple[float, float], across: float, down: float) -> tuple[float, float]:
    return place[0] + across, place[1] + down


def at(editor: NodeEditor, node: str) -> tuple[float, float]:
    found = editor.graph.node(node)
    return found.x, found.y


def tagged(editor: NodeEditor, tag: str) -> int:
    return len(editor.board.find_withtag(tag))


def texts(editor: NodeEditor, tag: str) -> list[str]:
    return [editor.board.itemcget(item, "text") for item in editor.board.find_withtag(tag) if editor.board.type(item) == "text"]


def boxes(root: tk.Tk, editor: NodeEditor) -> set[tuple[str, str, str]]:
    """Fill, outline and relief of every box that is drawn now."""
    editor.update()
    root.__dict__.setdefault("_tkrad_paint", {}).clear()
    root.__dict__["_tkrad_paint_pixels"] = 0
    editor.board.redraw()
    return {(k[4], k[5], k[-3]) for k in root.__dict__["_tkrad_paint"] if k[0] == "box"}


def settle(editor: NodeEditor) -> None:
    """Until no link is drawn the quick way any more."""
    for _again in range(400):
        editor.update()
        if not editor.board._rough:
            return
        editor.after(10)
    raise AssertionError("the links never became smooth")


@pytest.fixture
def errors(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> list[BaseException]:
    found: list[BaseException] = []
    monkeypatch.setattr(tk_root, "report_callback_exception", lambda _kind, error, _trace: found.append(error))
    return found


# -- what is drawn ---------------------------------------------------------------------------------------


def test_the_nodes_their_ports_and_the_links_are_drawn(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    assert texts(editor, "title") == ["Photo", "Size", "Blur", "Mix", "Save"] and texts(editor, "row") == ["beach.png"]
    assert sorted(texts(editor, "label")) == ["image"] * 5 + ["layers", "size", "value"] and tagged(editor, "port") == 8
    assert editor.zoom == 1 and editor.selection == [] and editor.current is None and editor.state == "normal"
    settle(editor)
    assert {editor.board.type(item) for item in editor.board.find_withtag("link")} == {"image"}, "smooth edges"
    left, top, right, bottom = editor.node_area("blur")
    wide, high = node_size(editor.graph.node("blur"))
    assert (right - left) / wide == pytest.approx((bottom - top) / high, rel=0.02) and right - left >= wide


def test_only_what_is_in_view_is_drawn(tk_root: tk.Tk) -> None:
    count = 3000
    graph = NodeGraph([Node(f"n{i}", inputs=["in"], outputs=["out"], x=i % 60 * 250, y=i // 60 * 120) for i in range(count)],
                      [Link(f"n{i}", "out", f"n{i + 1}", "in") for i in range(count - 1)])
    editor = show(tk_root, graph)
    assert 0 < tagged(editor, "title") <= 40 and len(editor.board.find_all()) < 700
    assert tagged(editor, "map") <= 4, "the map of all nodes is one picture"
    editor.see("n2999")
    editor.update()
    assert "n2999" in texts(editor, "title") and "n0" not in texts(editor, "title")


def test_a_link_across_the_view_is_drawn_although_its_nodes_are_not(tk_root: tk.Tk) -> None:
    graph = NodeGraph([Node("a", outputs=["o"], x=-1_000_000, y=100), Node("b", inputs=["i"], x=1_000_000, y=100), Node("c")], [Link("a", "o", "b", "i")])
    editor = show(tk_root, graph)
    editor.zoom = 3
    editor.see("c")
    settle(editor)
    assert texts(editor, "title") == ["c"] and 0 < tagged(editor, "link") < 40
    for item in editor.board.find_withtag("link"):
        assert all(abs(value) < 5000 for value in editor.board.coords(item)), "X11 wraps far places round"


def test_an_empty_graph_and_a_tiny_window(tk_root: tk.Tk, errors: list[BaseException]) -> None:
    editor = show(tk_root, NodeGraph(), width=60, height=40)
    key(editor, "Left", "Home", "End", "Delete", "Control-c", "Control-x", "Control-d", "Control-a", "f", "l", "Return", "plus", "Control-Right", "Control-z")
    editor.arrange()
    editor.fit()
    editor.update()
    assert errors == [] and len(editor.graph) == 0 and editor.map_area() is None


# -- the mouse -------------------------------------------------------------------------------------------


def test_a_click_chooses_and_control_or_shift_adds(tk_root: tk.Tk) -> None:
    editor, seen, events = show(tk_root), [], []
    editor.on_select = lambda nodes: seen.append([node.id for node in nodes])
    editor.bind("<<NodeSelected>>", lambda _event: events.append(list(editor.selection)))
    click(editor, title(editor, "blur"))
    assert editor.selection == ["blur"] and editor.current == "blur"
    click(editor, title(editor, "photo"), state=0x4)
    click(editor, title(editor, "mix"), state=0x1)
    assert editor.selection == ["photo", "blur", "mix"] and editor.current == "mix"
    click(editor, title(editor, "blur"), state=0x4)
    assert editor.selection == ["photo", "mix"]
    click(editor, title(editor, "photo"))
    assert editor.selection == ["photo"], "a plain click on a chosen node leaves only that one"
    click(editor, (300, 500))
    assert editor.selection == [] and editor.current is None
    assert seen == events == [["blur"], ["photo", "blur"], ["photo", "blur", "mix"], ["photo", "mix"], ["photo"], []]


def test_the_frame_chooses_what_it_touches(tk_root: tk.Tk) -> None:
    editor = show(tk_root, overview=False)
    photo, size = editor.node_area("photo"), editor.node_area("size")
    drag(editor, (photo[2] + 15, size[3] + 20), (photo[2] - 10, photo[3] - 5), drop=False)
    assert tagged(editor, "band") and editor.selection == []
    key(editor, "Escape")
    assert not tagged(editor, "band") and editor.board.grab is None
    drag(editor, (photo[2] + 15, size[3] + 20), (photo[2] - 10, photo[3] - 5))
    assert editor.selection == ["photo", "size"]
    drag(editor, by(title(editor, "save"), 0, 200), by(title(editor, "save"), 20, 0), state=0x1)
    assert editor.selection == ["photo", "size", "save"]


def test_dragging_a_node_moves_the_selection_and_snaps_to_the_grid(tk_root: tk.Tk) -> None:
    editor, told = show(tk_root), []
    editor.bind("<<GraphChanged>>", lambda _event: told.append(editor.last_change))
    click(editor, title(editor, "blur"))
    click(editor, title(editor, "mix"), state=0x4)
    unit = editor.board.scale_now
    drag(editor, title(editor, "blur"), by(title(editor, "blur"), 47 * unit, 33 * unit))
    assert at(editor, "blur") == (280, 40) and at(editor, "mix") == (520, 40) and at(editor, "photo") == (0, 0)
    assert len(told) == 1 and told[0].kind == "move" and [new.id for _old, new in told[0].changed] == ["blur", "mix"]
    editor.snap = False
    drag(editor, title(editor, "photo"), by(title(editor, "photo"), 7 * unit, 0))
    assert at(editor, "photo")[0] == pytest.approx(7, abs=1.2) and editor.selection == ["photo"]
    before = editor.graph.to_dict()
    drag(editor, title(editor, "photo"), by(title(editor, "photo"), 60, 60), drop=False)
    assert editor.graph.to_dict() == before, "nothing changes before the drop"
    key(editor, "Escape")
    send(editor, "<ButtonRelease-1>", (400, 400))
    assert editor.graph.to_dict() == before
    drag(editor, title(editor, "photo"), by(title(editor, "photo"), 2, 1))
    assert editor.graph.to_dict() == before, "a hand that shakes moves nothing"


def test_dragging_from_a_port_makes_a_link_and_marks_what_it_may_go_to(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    editor.graph.disconnect(Link("mix", "image", "save", "image"))
    start, end = editor.port_point(("photo", "out", "image")), editor.port_point(("save", "in", "image"))
    drag(editor, start, end, drop=False)
    assert tagged(editor, "loose") and editor.board.allowed_spots() == {("mix", "in", "layers"), ("save", "in", "image")}
    assert tagged(editor, "allowed") == 2 and not texts(editor, "reason")
    send(editor, "<ButtonRelease-1>", end)
    assert Link("photo", "image", "save", "image") in editor.graph.links and editor.last_change.kind == "link"
    drag(editor, editor.port_point(("mix", "in", "layers")), start)
    assert Link("photo", "image", "mix", "layers") in editor.graph.links, "backwards, from an input for many"


def test_a_refused_port_shows_the_reason(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    before = editor.graph.to_dict()
    end = editor.port_point(("mix", "in", "layers"))
    drag(editor, editor.port_point(("size", "out", "value")), end, drop=False)
    assert texts(editor, "reason") == ["number does not fit image"]
    send(editor, "<ButtonRelease-1>", end)
    assert editor.graph.to_dict() == before and editor.notice == "number does not fit image" and texts(editor, "notice") == [editor.notice]


def test_a_link_from_an_input_does_not_offer_what_would_make_a_loop(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    drag(editor, editor.port_point(("mix", "in", "layers")), (400, 450), drop=False)
    assert editor.board.allowed_spots() == {("photo", "out", "image")}, "blur is linked already, and mix is itself"


def test_the_end_of_a_link_goes_elsewhere_or_away(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    old = Link("mix", "image", "save", "image")
    drag(editor, editor.port_point(old.end), (editor.port_point(old.end)[0] - 30, 450))
    assert old not in editor.graph.links and editor.last_change.kind == "unlink"
    editor.undo()
    editor.graph.add(Node("save-2", "Save 2", inputs=[Port("image", "image")], x=720, y=160))
    editor.update()
    drag(editor, editor.port_point(old.end), editor.port_point(("save-2", "in", "image")))
    assert Link("mix", "image", "save-2", "image") in editor.graph.links and old not in editor.graph.links and editor.last_change.kind == "relink"
    editor.undo()
    assert old in editor.graph.links
    drag(editor, editor.link_point(old, 0.3), editor.port_point(("photo", "out", "image")))
    assert Link("photo", "image", "save", "image") in editor.graph.links, "its other end can be moved as well"
    click(editor, editor.port_point(("save", "in", "image")))
    assert len(editor.graph.links) == 4 and editor.selection == ["save"], "a click on a port removes nothing"


def test_a_link_can_be_chosen_and_deleted(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    link = Link("photo", "image", "blur", "image")
    click(editor, editor.link_point(link))
    assert editor.selected_links == [link] and editor.selection == []
    key(editor, "Delete")
    assert link not in editor.graph.links and len(editor.graph) == 5 and editor.selected_links == []


def test_the_wheel_zooms_at_the_pointer_and_the_middle_button_moves_the_view(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    spot = tuple(round(value) for value in title(editor, "mix"))
    before = editor.board.to_graph(*spot)
    send(editor, "<Button-4>", spot)
    assert editor.zoom == pytest.approx(1.25) and editor.board.to_graph(*spot) == pytest.approx(before)
    send(editor, "<Button-5>", spot)
    send(editor, "<Button-5>", spot)
    assert editor.zoom == pytest.approx(0.8) and editor.board.to_graph(*spot) == pytest.approx(before)
    for _again in range(30):
        send(editor, "<Button-5>", spot)
    assert editor.zoom == nodes_module.SMALLEST
    editor.zoom = 1
    origin, scale = editor.origin, editor.board.scale_now
    drag(editor, (500, 400), (440, 420), button=2)
    assert editor.origin == pytest.approx((origin[0] + 60 / scale, origin[1] - 20 / scale))
    send(editor, "<Shift-Button-5>", spot)
    assert editor.origin[0] > origin[0] + 60 / scale
    with pytest.raises(ValueError):
        editor.zoom = 0


def test_the_view_cannot_lose_the_nodes(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    for _again in range(30):
        drag(editor, (900, 500), (10, 10), button=2)
    left, top, right, bottom = editor.board.visible()
    save, size = editor.graph.node("save"), editor.graph.node("size")
    assert left < save.x + save.width and top < size.y + node_size(size)[1], "a corner of what the nodes cover stays"


def test_fit_shows_everything_and_the_map_moves_the_view(tk_root: tk.Tk) -> None:
    graph = sample()
    graph.move({"save": (4000, 2500)})
    editor = show(tk_root, graph)
    assert "Save" not in texts(editor, "title")
    left, top, right, bottom = editor.map_area()
    send(editor, "<ButtonPress-1>", (right - 12, bottom - 12))
    send(editor, "<ButtonRelease-1>", (right - 12, bottom - 12))
    assert "Save" in texts(editor, "title") and editor.selection == []
    drag(editor, (right - 12, bottom - 12), (left + 12, top + 12))
    assert "Photo" in texts(editor, "title")
    key(editor, "f")
    width, height = editor.board.winfo_width(), editor.board.winfo_height()
    for node in graph.nodes:
        area = editor.node_area(node.id)
        assert area[0] >= 0 and area[1] >= 0 and area[2] <= width and area[3] <= height
    assert editor.zoom < 1
    editor.overview = False
    editor.update()
    assert editor.map_area() is None and not tagged(editor, "map")


def test_fit_before_the_window_shows_waits_for_the_size(tk_root: tk.Tk) -> None:
    editor = NodeEditor(tk_root, sample(), width=300, height=200)
    draws = []
    draw = editor.board.draw
    editor.board.draw = lambda *size: (draws.append(size), draw(*size))  # type: ignore[method-assign]
    editor.fit()
    tk_root.update()
    assert editor.board.fitting and len(draws) <= 2, "it does not draw again and again while it waits"
    editor.pack()
    tk_root.deiconify()
    tk_root.update()
    assert not editor.board.fitting and editor.zoom < 0.5 and editor.board.winfo_width() == 300


def test_giving_up_a_drag_beyond_the_edge_brings_the_nodes_back(tk_root: tk.Tk) -> None:
    editor = show(tk_root, NodeGraph([Node("a")]), overview=False)
    drag(editor, title(editor, "a"), (editor.board.winfo_width() - 3, 300), drop=False)
    for _again in range(200):
        editor.board._edge()
    assert editor.origin[0] > 1000
    key(editor, "Escape")
    assert texts(editor, "title") == ["a"]


def test_a_drag_at_the_edge_of_a_slow_display_leaves_time_for_other_work(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    editor = show(tk_root, overview=False)
    board, draw, drawn = editor.board, editor.board.draw, []

    def slow(*arguments: Any) -> None:
        time.sleep(0.05)  # longer than the time between two steps
        drawn.append(1)
        if len(drawn) >= 60:
            board.grab = None  # ends an update that would never return
        draw(*arguments)

    monkeypatch.setattr(board, "draw", slow)
    drag(editor, title(editor, "save"), (board.winfo_width() - 3, 300), drop=False)
    assert board.grab is not None and len(drawn) < 60
    send(editor, "<ButtonRelease-1>", (board.winfo_width() - 3, 300))


def test_a_drag_at_the_edge_moves_the_view_on(tk_root: tk.Tk) -> None:
    editor = show(tk_root, overview=False)
    origin = editor.origin
    drag(editor, title(editor, "save"), (editor.board.winfo_width() - 3, 300), drop=False)
    for _again in range(100):
        editor.update()
        if editor.origin[0] > origin[0] + 30:
            break
        editor.after(20)
    assert editor.origin[0] > origin[0] + 30
    send(editor, "<ButtonRelease-1>", (editor.board.winfo_width() - 3, 300))
    stopped = editor.origin
    editor.after(100)
    editor.update()
    assert editor.origin == stopped and at(editor, "save")[0] > 720


def test_a_double_click_opens_a_node(tk_root: tk.Tk) -> None:
    editor, opened = show(tk_root), []
    editor.on_open = lambda node: opened.append(node.id)
    for place in (title(editor, "mix"), (400, 500)):
        click(editor, place)
        click(editor, place)
    assert editor.selection == []
    click(editor, title(editor, "mix"))
    key(editor, "Return")
    assert opened == ["mix", "mix"], "the second one by the Enter key"


# -- the keys --------------------------------------------------------------------------------------------


def test_the_arrows_go_from_node_to_node(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    key(editor, "Home")
    assert editor.current == "photo"
    key(editor, "Right")
    assert editor.current == "blur" and editor.selection == ["blur"]
    key(editor, "Shift-Right")
    assert editor.current == "mix" and editor.selection == ["blur", "mix"]
    key(editor, "End")
    assert editor.current == "save"
    key(editor, "Right")
    assert editor.current == "save", "there is nothing further"
    key(editor, "Home", "Down")
    assert editor.current == "size"
    key(editor, "Up")
    assert editor.current == "photo"


def test_control_and_the_arrows_move_nodes_as_one_step(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    editor.graph.move({"blur": (243, 7)})
    click(editor, title(editor, "blur"))
    key(editor, "Control-Right", "Control-Right", "Control-Down")
    assert at(editor, "blur") == (280, 20)
    key(editor, "Control-z")
    assert at(editor, "blur") == (243, 7)
    key(editor, "Control-Shift-Left")
    assert at(editor, "blur")[0] == 160


def test_a_link_can_be_made_without_a_mouse(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    editor.graph.disconnect(Link("mix", "image", "save", "image"))
    click(editor, title(editor, "blur"))
    key(editor, "l")
    assert editor.board.grab is not None and "Enter" in editor.notice and tagged(editor, "aim")
    key(editor, "Down", "Up", "Return")  # the outputs come first: blur has one
    assert tagged(editor, "loose"), "the link reaches for the first port that may take it"
    key(editor, "Return")
    assert Link("blur", "image", "save", "image") in editor.graph.links and editor.board.grab is None
    key(editor, "l", "Escape")
    assert len(editor.graph.links) == 4 and editor.board.grab is None and editor.selection == ["blur"] and editor.notice == ""
    key(editor, "l", "Down", "Delete")
    assert Link("photo", "image", "blur", "image") not in editor.graph.links, "Delete at a port takes its links away"
    editor.selection = ["size"]
    key(editor, "l", "Return")
    assert editor.board.grab is None or editor.board.allowed_spots() == set()
    assert "No port" in editor.notice


def test_keys_with_alt_are_left_to_the_program(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    click(editor, title(editor, "blur"))
    send(editor, "<Key-f>", state=0x8)
    editor.board.event_generate("<Key-Delete>", state=0x8)
    editor.update()
    assert "blur" in editor.graph and editor.zoom == 1


def test_delete_copy_paste_and_duplicate(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    editor.selection = ["blur", "mix"]
    key(editor, "Control-c", "Control-v")
    new = editor.selection
    assert new == ["blur-2", "mix-2"] and editor.graph.links[-1] == Link("blur-2", "image", "mix-2", "layers") and len(editor.graph.links) == 5
    assert at(editor, "blur-2") == (260, 20)
    key(editor, "Control-v")
    assert at(editor, "blur-3") == (280, 40), "one more step for each time"
    key(editor, "Control-d")
    assert editor.selection == ["blur-4", "mix-4"] and at(editor, "blur-4") == (300, 60)
    key(editor, "Delete")
    assert "blur-4" not in editor.graph and len(editor.graph) == 9 and editor.selection == []
    editor.selection = ["blur"]
    key(editor, "Control-x")
    assert "blur" not in editor.graph and len(editor.graph.links) == 3
    key(editor, "Control-v")
    assert editor.selection == ["blur"] and editor.graph.incoming("blur") == []
    key(editor, "Control-a")
    assert len(editor.selection) == 9


@pytest.mark.parametrize("text", ["", "hello", "[1]", "{}", '{"tkraft-nodes": 5}', "[" * 100_000, '{"tkraft-nodes": {"version": 1, "nodes": [{"id": 5}]}}',
                                  '{"tkraft-nodes": {"version": 1, "nodes": [{"id": "a", "x": 1e999}]}}', "9" * 10_000])
def test_a_clipboard_with_something_else_pastes_nothing(tk_root: tk.Tk, errors: list[BaseException], text: str) -> None:
    editor = show(tk_root)
    before = editor.graph.to_dict()
    editor.clipboard_clear()
    if text:
        editor.clipboard_append(text)
    key(editor, "Control-v")
    assert editor.graph.to_dict() == before and errors == [] and "clipboard" in editor.notice


def test_escape_chooses_nothing_and_then_control_and_the_arrows_move_the_view(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    editor.selection = ["blur"]
    key(editor, "Escape")
    before, places = editor.origin, editor.graph.to_dict()
    key(editor, "Control-Right")
    assert editor.selection == [] and editor.origin[0] > before[0] and editor.graph.to_dict() == places


# -- undo, and what the program says ---------------------------------------------------------------------


def test_every_change_can_be_undone_and_done_again(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    states = [editor.graph.to_dict()]

    def step() -> None:
        states.append(editor.graph.to_dict())
        assert states[-1] != states[-2]

    drag(editor, title(editor, "photo"), by(title(editor, "photo"), 0, 60))
    step()
    drag(editor, editor.port_point(("photo", "out", "image")), editor.port_point(("mix", "in", "layers")))
    step()
    editor.selection = ["blur"]
    key(editor, "Delete")
    step()
    key(editor, "Control-a", "Control-d")
    step()
    editor.insert(Node("new", "New"), 100, 300)
    step()
    editor.arrange()
    step()
    editor.graph.remove("save")  # by the program
    step()
    with editor.graph.batch("Two"):
        editor.graph.remove("photo")
        editor.graph.remove("size")
    step()
    for state in states[-2::-1]:
        key(editor, "Control-z")
        assert editor.graph.to_dict() == state
    assert not editor.history.can_undo
    for state in states[1:]:
        key(editor, "Control-y")
        assert editor.graph.to_dict() == state
    key(editor, "Control-z", "Control-Z")
    assert editor.graph.to_dict() == states[-1] and editor.last_change.kind == "redo"


def test_undoing_a_deletion_chooses_what_came_back(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    editor.selection = ["blur", "mix"]
    key(editor, "Delete")
    editor.undo()
    editor.update()
    assert editor.selection == ["blur", "mix"]


def test_the_program_can_refuse_a_change(tk_root: tk.Tk) -> None:
    editor, asked = show(tk_root), []

    def answer(change: GraphChange) -> Any:
        asked.append((change.kind, len(editor.graph)))
        return False

    editor.on_change = answer
    before = editor.graph.to_dict()
    editor.selection = ["blur"]
    drag(editor, title(editor, "photo"), by(title(editor, "photo"), 0, 60))
    drag(editor, editor.port_point(("photo", "out", "image")), editor.port_point(("mix", "in", "layers")))
    drag(editor, editor.port_point(("save", "in", "image")), (600, 450))
    key(editor, "Control-d", "Control-Right", "Delete")
    editor.insert(Node("new"))
    editor.arrange()
    assert editor.graph.to_dict() == before and not editor.history.can_undo
    assert [kind for kind, _count in asked] == ["move", "link", "unlink", "duplicate", "move", "remove", "add", "arrange"]
    assert {count for _kind, count in asked} == {5}, "asked before the graph changes"
    editor.on_change = lambda change: "the plan is closed"
    editor.selection = ["blur"]
    key(editor, "Delete")
    assert "blur" in editor.graph and editor.notice == "the plan is closed"
    editor.on_change = lambda change: None
    key(editor, "Delete")
    assert "blur" not in editor.graph


def test_the_steps_can_go_to_the_undo_manager_of_the_program(tk_root: tk.Tk) -> None:
    history = undo_module.UndoManager(tk_root)
    editor = show(tk_root, history=history)
    editor.selection = ["blur"]
    key(editor, "Delete")
    assert history.undo_name == "Delete Blur"
    editor.destroy()
    assert history.undo(), "a step does not need the editor"


def test_changes_by_the_program_show_and_keep_the_selection(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    editor.selection = ["blur", "mix"]
    editor.graph.remove("mix")
    editor.graph.add(Node("extra", "Extra", x=100, y=300))
    editor.update()
    assert "Extra" in texts(editor, "title") and editor.selection == ["blur"]
    other = NodeGraph([Node("solo", "Solo")])
    editor.graph = other
    editor.update()
    assert texts(editor, "title") == ["Solo"] and editor.selection == [] and not editor.history.can_undo
    with pytest.raises(ValueError):
        editor.graph = "graph"


def test_a_change_during_a_drag_ends_the_drag(tk_root: tk.Tk, errors: list[BaseException]) -> None:
    editor = show(tk_root)
    drag(editor, title(editor, "photo"), by(title(editor, "photo"), 50, 50), drop=False)
    editor.graph.remove("photo")
    send(editor, "<B1-Motion>", (300, 300), state=0x100)
    send(editor, "<ButtonRelease-1>", (300, 300))
    drag(editor, editor.port_point(("blur", "out", "image")), (300, 400), drop=False)
    editor.graph.remove("blur")
    send(editor, "<ButtonRelease-1>", (300, 300))
    assert errors == [] and [node.id for node in editor.graph.nodes] == ["size", "mix", "save"]


def test_a_node_that_goes_when_it_is_chosen_is_not_dragged(tk_root: tk.Tk, errors: list[BaseException]) -> None:
    editor = show(tk_root)
    editor.on_select = lambda nodes: editor.graph.remove(nodes[0].id) if nodes else None
    drag(editor, title(editor, "photo"), by(title(editor, "photo"), 50, 50))
    assert errors == [] and "photo" not in editor.graph and editor.board.grab is None


def test_a_lost_release_does_not_leave_a_node_at_the_pointer(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    drag(editor, title(editor, "photo"), by(title(editor, "photo"), 50, 50), drop=False)
    send(editor, "<Motion>", (300, 300))
    assert editor.board.grab is None and at(editor, "photo") == (0, 0)


def test_the_variable_holds_the_current_node(tk_root: tk.Tk) -> None:
    chosen = tk.StringVar(tk_root, value="mix")
    editor = show(tk_root, variable=chosen)
    assert editor.current == "mix" and editor.selection == ["mix"]
    click(editor, title(editor, "blur"))
    assert chosen.get() == "blur"
    chosen.set("save")
    assert editor.current == "save"
    chosen.set("ghost")
    assert editor.current is None and editor.selection == []
    editor.current = "photo"
    assert chosen.get() == "photo"
    editor.destroy()
    chosen.set("mix")
    with pytest.raises(ValueError):
        NodeEditor(tk_root, variable="mix")  # type: ignore[arg-type]


def test_the_menu_shows_the_items_of_the_program_for_the_place(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    editor.menu = lambda x, y: [("Blur", lambda: editor.insert(Node("blur", "Blur"), x, y))]
    place = (300, 420)
    send(editor, "<Button-3>", place)
    items = [item.text if item else "-" for item in editor.popup.items]
    assert editor.popup.is_open and items[:2] == ["Blur", "-"] and "Paste" in items and "Delete" not in items
    editor.popup.items[0].command()
    editor.popup.close()
    assert editor.selection == ["blur-2"]
    where = editor.board.to_graph(*place)
    assert abs(at(editor, "blur-2")[0] - where[0]) <= 10 and at(editor, "blur-2")[0] % 20 == 0
    send(editor, "<Button-3>", title(editor, "mix"))
    assert "Delete" in [item.text for item in editor.popup.items if item] and editor.selection == ["mix"]
    editor.popup.close()
    key(editor, "Insert")
    assert editor.popup.is_open and editor.popup.items[0].text == "Blur"
    editor.popup.close()
    editor.menu = [("Plain", None)]
    key(editor, "Insert")
    assert editor.popup.items[0].text == "Plain"
    editor.popup.close()


def test_the_layout_goes_through_undo_and_keeps_to_the_grid(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    editor.graph.move({"photo": (900, 7), "save": (0, 13)})
    editor.arrange()
    for link in editor.graph.links:
        assert at(editor, link.source)[0] < at(editor, link.target)[0]
    assert all(value % 20 == 0 for node in editor.graph.nodes for value in (node.x, node.y))
    editor.undo()
    assert at(editor, "photo") == (900, 7)


# -- states, options and the end ----------------------------------------------------------------------------


def use_all(editor: NodeEditor) -> None:
    drag(editor, title(editor, "photo"), by(title(editor, "photo"), 0, 60))
    drag(editor, editor.port_point(("photo", "out", "image")), editor.port_point(("mix", "in", "layers")))
    key(editor, "Control-a", "Control-d", "Control-x", "Control-v", "Delete", "Control-Right", "Control-z", "l", "Return")
    editor.insert(Node("new"))
    editor.arrange()


def test_readonly_looks_and_copies_but_changes_nothing(tk_root: tk.Tk) -> None:
    editor = show(tk_root, state="readonly")
    before = editor.graph.to_dict()
    use_all(editor)
    assert editor.graph.to_dict() == before and len(editor.selection) == 5
    key(editor, "Control-c")
    assert "tkraft-nodes" in editor.clipboard_get()
    send(editor, "<Button-4>", (200, 200))
    assert editor.zoom > 1
    send(editor, "<Button-3>", title(editor, "mix"))
    assert not next(item for item in editor.popup.items if item and item.text == "Delete").enabled
    editor.popup.close()


def test_disabled_does_nothing_and_is_out_of_the_tab_order(tk_root: tk.Tk) -> None:
    editor = show(tk_root, state="disabled")
    before = editor.graph.to_dict()
    use_all(editor)
    send(editor, "<Button-4>", (200, 200))
    send(editor, "<Button-3>", title(editor, "mix"))
    assert editor.graph.to_dict() == before and editor.selection == [] and editor.zoom == 1 and not editor.popup.is_open
    assert str(editor.board.cget("takefocus")) == "0"
    palette = look.colours(editor)
    assert {editor.board.itemcget(item, "fill") for item in editor.board.find_withtag("title")} == {palette["text_disabled"]}
    editor.configure(state="normal")
    drag(editor, title(editor, "photo"), by(title(editor, "photo"), 0, 60), drop=False)
    editor.configure(state="disabled")
    send(editor, "<ButtonRelease-1>", (300, 300))
    assert editor.graph.to_dict() == before


@pytest.mark.parametrize("options", [
    {"graph": 5}, {"zoom": 0}, {"zoom": "big"}, {"grid": 0}, {"grid": 2.5}, {"snap": 1}, {"menu": 3}, {"on_change": 3}, {"state": "off"},
    {"colours": {"image": "nocolour"}}, {"colours": ["image"]}, {"history": 3}, {"overview": "no"},
])
def test_wrong_options_are_refused(tk_root: tk.Tk, options: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        NodeEditor(tk_root, **options)


def test_wrong_calls_are_refused(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    for call in (lambda: setattr(editor, "selection", ["ghost"]), lambda: setattr(editor, "current", "ghost"), lambda: editor.see("ghost"),
                 lambda: editor.insert("node"), lambda: editor.insert(Node("n"), float("nan"), 0), lambda: setattr(editor, "grid_size", -1),
                 lambda: setattr(editor, "selection", "blur")):
        with pytest.raises(ValueError):
            call()


@pytest.mark.parametrize("style", STYLES)
def test_in_a_classic_style_a_node_is_a_raised_grey_box_and_nothing_lights_up(tk_root: tk.Tk, style: str) -> None:
    editor = show(tk_root, style=style)
    p = look.colours(editor)
    assert editor.board.cget("background") == p["surface"], "a white field"
    drawn = boxes(tk_root, editor)
    assert (p["window"], "", "raised") in drawn and (p["surface"], "", "sunken") in drawn
    assert not {fill for fill, _edge, _relief in drawn} & {p["accent"], p["accent_soft"]}
    send(editor, "<Motion>", editor.port_point(("photo", "out", "image")))
    assert boxes(tk_root, editor) == drawn, "nothing under the pointer changes"
    click(editor, title(editor, "blur"))
    fill, ink = look.chosen(editor, p, True)
    head = {editor.board.itemcget(item, "fill") for item in editor.board.find_withtag("head")}
    assert fill in head and ink in {editor.board.itemcget(item, "fill") for item in editor.board.find_withtag("title")}
    assert any(edge == look.style_colour(editor, "focus", p["accent"]) for _fill, edge, _relief in boxes(tk_root, editor)), "the focus line"


def test_the_modern_style_tints_what_is_chosen_and_lights_the_port_under_the_pointer(tk_root: tk.Tk) -> None:
    editor = show(tk_root, style="modern")
    p = look.colours(editor)
    before = boxes(tk_root, editor)
    send(editor, "<Motion>", editor.port_point(("photo", "out", "image")))
    assert boxes(tk_root, editor) != before
    click(editor, title(editor, "blur"))
    assert p["accent_soft"] in {fill for fill, _edge, _relief in boxes(tk_root, editor)}


def test_a_type_has_the_colour_the_program_gives_it(tk_root: tk.Tk) -> None:
    editor = show(tk_root, style="modern", colours={"image": "success", "number": "#123456"})
    p = look.colours(editor)
    edges = {edge for _fill, edge, _relief in boxes(tk_root, editor)}
    assert {p["success"], "#123456"} <= edges


def test_the_style_can_change_during_a_drag_and_with_the_menu_open(tk_root: tk.Tk, errors: list[BaseException]) -> None:
    editor = show(tk_root, style="modern")
    drag(editor, editor.port_point(("photo", "out", "image")), (500, 400), drop=False)
    for style in ("win95", "beos", "modern", "win95"):
        theme.get(tk_root).set_style(style)
        tk_root.update()
    assert tagged(editor, "loose") and editor.board.cget("background") == look.colours(editor)["surface"]
    key(editor, "Escape")
    key(editor, "Insert")
    theme.get(tk_root).set_style("beos")
    tk_root.update()
    assert editor.popup.is_open and errors == []
    editor.popup.close()


@pytest.mark.parametrize("moment", ["drag", "link", "menu", "rough", "notice", "edge", "keys"])
def test_it_can_be_destroyed_at_any_moment(tk_root: tk.Tk, errors: list[BaseException], moment: str) -> None:
    graph = sample()
    editor = show(tk_root, graph)
    if moment == "drag":
        drag(editor, title(editor, "photo"), (300, 300), drop=False)
    elif moment == "link":
        drag(editor, editor.port_point(("photo", "out", "image")), (500, 400), drop=False)
    elif moment == "menu":
        key(editor, "Insert")
    elif moment == "rough":
        editor.board._tiles.clear()
        editor.board.redraw()
    elif moment == "notice":
        editor.say("Hello")
    elif moment == "edge":
        drag(editor, title(editor, "photo"), (2, 300), drop=False)
    else:
        click(editor, title(editor, "blur"))
        key(editor, "l", "Return")
    editor.destroy()
    tk_root.after(200)
    tk_root.update()
    assert errors == [] and graph._watchers == []
    graph.remove("photo")


def test_a_callback_may_destroy_the_editor(tk_root: tk.Tk, errors: list[BaseException]) -> None:
    for name in ("on_select", "on_change", "on_open", "variable", "event"):
        chosen = tk.StringVar(tk_root)
        editor = show(tk_root, variable=chosen)
        spot = title(editor, "photo")
        if name == "variable":
            chosen.trace_add("write", lambda *_args, editor=editor: editor.destroy())
        elif name == "event":
            editor.bind("<<GraphChanged>>", lambda _event, editor=editor: editor.destroy())
        else:
            setattr(editor, name, lambda _what, editor=editor: editor.destroy())
        board = editor.board
        there = spot if name == "on_open" else by(spot, 60, 60)  # two clicks, or a drag
        for sequence, place in (("<ButtonPress-1>", spot), ("<B1-Motion>", there), ("<ButtonRelease-1>", there), ("<ButtonPress-1>", there)):
            if look.alive(board):
                board.event_generate(sequence, x=round(place[0]), y=round(place[1]))
        tk_root.update()
        assert errors == [] and not look.alive(board), name


def test_a_destroyed_editor_is_let_go(tk_root: tk.Tk) -> None:
    graph = sample()
    editor = show(tk_root, graph)
    drag(editor, title(editor, "photo"), by(title(editor, "photo"), 0, 60))
    gone = weakref.ref(editor)
    editor.destroy()
    del editor
    tk_root.after(150)
    tk_root.update()
    gc.collect()
    assert gone() is None


# -- defects that a review found -----------------------------------------------------------------------------


def two_editors(root: tk.Tk, graph: NodeGraph) -> tuple[NodeEditor, NodeEditor]:
    one = show(root, graph, height=260)
    other = NodeEditor(root, graph, height=240)
    other.pack(fill="both", expand=True)
    root.update()
    return one, other


def test_a_fault_in_one_watcher_does_not_keep_the_change_from_the_others() -> None:
    graph, seen = NodeGraph(), []

    def bad(change: GraphChange) -> None:
        raise RuntimeError(f"first {change.name}")

    def worse(change: GraphChange) -> None:
        raise KeyError("second")

    for watcher in (bad, worse, seen.append):
        graph.watch(watcher)
    with pytest.raises(RuntimeError, match="first Add a") as caught:
        graph.add(Node("a"))
    assert [change.name for change in seen] == ["Add a"] and "a" in graph
    assert "second" in "".join(caught.value.__notes__), "the other fault is not lost"
    graph.unwatch(bad)
    graph.unwatch(worse)
    graph.add(Node("b"))
    assert [change.name for change in seen] == ["Add a", "Add b"], "nothing old is told again"


def test_a_fault_in_on_select_leaves_the_second_editor_in_order(tk_root: tk.Tk, errors: list[BaseException]) -> None:
    graph = NodeGraph([Node("a"), Node("b", x=300)])
    one, other = two_editors(tk_root, graph)
    one.selection = other.selection = ["a"]

    def bad(_nodes: list[Node]) -> None:
        raise RuntimeError("boom")

    one.on_select = bad
    key(one, "Delete")
    assert [str(error) for error in errors] == ["boom"]
    assert other.selection == [] and other.chosen == frozenset() and other.current is None
    assert len(one.history) == len(other.history) == 1
    other.go(1, 0)
    assert other.current == "b"


def test_a_watcher_that_changes_the_graph_does_not_turn_the_changes_round(tk_root: tk.Tk) -> None:
    graph, seen = NodeGraph(), []

    def to_a_column(change: GraphChange) -> None:
        for node in change.added:
            if node.x == 0:
                graph.move({node.id: (100, 0)})
                assert [each.kind for each in seen] == ["add", "move"], "all is told when the call returns"

    graph.watch(to_a_column)
    editor = show(tk_root, graph)
    graph.watch(seen.append)
    graph.add(Node("a"))
    assert [change.kind for change in seen] == ["add", "move"] and editor.last_change is seen[-1]
    assert len(editor.history) == 1 and editor.history.undo_name == "Add a"
    assert editor.undo() and len(graph) == 0, "the first undo does something"
    assert editor.redo() and at(editor, "a") == (100, 0)


def test_a_watcher_that_is_taken_away_during_a_change_is_not_called_any_more() -> None:
    graph, seen = NodeGraph(), []
    late = seen.append
    graph.watch(lambda _change: graph.unwatch(late))
    graph.watch(late)
    graph.add(Node("a"))
    assert seen == []


@pytest.mark.parametrize("what", ["editor", "parent", "window"])
def test_hiding_the_editor_ends_a_drag(tk_root: tk.Tk, what: str) -> None:
    frame = tk.Frame(tk_root)
    frame.pack(fill="both", expand=True)
    tk_root.deiconify()
    tk_root.geometry("800x500+0+0")
    editor = NodeEditor(frame, sample(), overview=False)
    editor.pack(fill="both", expand=True)
    tk_root.update()
    drag(editor, title(editor, "photo"), (editor.board.winfo_width() - 3, 300), drop=False)
    assert editor.board.grab is not None and editor.board._job_edge is not None
    if what == "window":
        tk_root.withdraw()
    else:
        (editor if what == "editor" else frame).pack_forget()
    for _again in range(5):
        tk_root.after(40)
        tk_root.update()
    assert editor.board.grab is None and editor.board._job_edge is None
    origin = editor.origin
    tk_root.after(100)
    tk_root.update()
    assert editor.origin == origin and at(editor, "photo") == (0, 0)


def test_nodes_inserted_without_a_place_do_not_cover_each_other(tk_root: tk.Tk) -> None:
    editor = show(tk_root, NodeGraph([Node("a"), Node("b", x=300)]))
    for _again in range(3):
        editor.insert(Node("n"))
    first = at(editor, "n")
    assert at(editor, "n-2") == by(first, 20, 20) and at(editor, "n-3") == by(first, 40, 40)
    editor.insert(Node("n"), *first)
    assert at(editor, "n-4") == first, "a place that is asked for is taken"
    far = NodeGraph([Node("end", x=nodes_module.FAR, y=nodes_module.FAR)])
    editor.graph = far
    editor.see("end")
    for _again in range(40):
        editor.insert(Node("n"))
    assert len(far) == 41, "at the end of the graph there is no further place, and the search for one stops"


def test_the_arrows_reach_nodes_that_lie_on_top_of_each_other(tk_root: tk.Tk) -> None:
    editor = show(tk_root, NodeGraph([Node("left"), Node("one", x=300), Node("two", x=300), Node("three", x=300), Node("right", x=600)]))
    editor.current = "left"
    for way, names in (("Right", ["one", "two", "three", "right", "right"]), ("Left", ["three", "two", "one", "left", "left"])):
        for name in names:
            key(editor, way)
            assert editor.current == name


BIG = {"rows": ["x"] * 64, "inputs": [f"i{index}" for index in range(64)], "width": 2000}


@pytest.mark.parametrize("style", ["modern", *STYLES])
def test_a_large_node_costs_no_more_pictures_than_the_view_is_large(tk_root: tk.Tk, style: str) -> None:
    editor = show(tk_root, NodeGraph([Node("a", "A", **BIG)]), style=style, width=800, height=600, overview=False)
    editor.zoom = 3
    editor.selection = ["a"]
    board = editor.board
    width, height = board.view_size()
    for place in ((-10, -10), (900, 900), (1900, 2400)):
        editor.origin = place
        editor.update()
        pixels = sum(image.width() * image.height() for image in board._pictures)
        assert tagged(editor, "node") and pixels < 8 * width * height, (place, pixels)


@pytest.mark.parametrize("style", ["modern", *STYLES])
def test_the_edges_of_a_large_node_are_where_the_node_ends(tk_root: tk.Tk, style: str) -> None:
    editor = show(tk_root, NodeGraph([Node("a", "A", **BIG)]), style=style, width=800, height=600, overview=False)
    editor.zoom = 3
    wide, high = node_size(editor.graph.node("a"))
    board = editor.board
    size = board.view_size()
    for place in ((-10, -10), (700, 700), (wide - 100, high - 100), (wide - 100, -10), (-10, high - 100)):
        editor.origin = place
        editor.update()
        box, area = board.bbox("node"), editor.node_area("a")
        for side in range(4):
            if 0 <= area[side] <= size[side % 2]:
                assert abs(box[side] - area[side]) <= 1, (place, side)  # places and sizes are rounded
            elif side < 2:
                assert box[side] <= 0, (place, side)
            else:
                assert box[side] >= size[side - 2], (place, side)


def test_the_shade_of_a_large_node_does_not_change_while_the_view_moves(tk_root: tk.Tk) -> None:
    editor = show(tk_root, NodeGraph([Node("a", "A", **BIG)]), style="beos", width=800, height=600, overview=False)
    editor.zoom = 3
    board, grey = editor.board, paint.rgb(tk_root, look.colours(editor)["window"])
    for top in (600, 900, 1500):
        editor.origin = 300, top
        editor.update()
        area = editor.node_area("a")
        for y in (5, 200, 400):
            found = [item for item in board.find_overlapping(300, y, 300, y) if "node" in board.gettags(item) and board.type(item) == "rectangle"]
            share = (y - area[1]) / (area[3] - area[1] - 1)
            assert paint.rgb(tk_root, board.itemcget(found[-1], "fill")) == pytest.approx(paint.tint(grey, 0.6 + 0.41 * share), abs=1)


def test_another_graph_leaves_the_steps_of_the_program_alone(tk_root: tk.Tk) -> None:
    done: list[str] = []
    history = undo_module.UndoManager(tk_root)
    history.record("Elsewhere", lambda: done.append("undone"), lambda: None)
    editor = show(tk_root, history=history)
    editor.graph = NodeGraph()
    assert len(history) == 1 and history.undo() and done == ["undone"]


@pytest.mark.parametrize("name", ["none", "photo"])
def test_a_link_dropped_on_a_node_that_cannot_take_it_stays(tk_root: tk.Tk, name: str) -> None:
    graph = NodeGraph([Node("photo", "Photo", outputs=["o"]), Node("blur", "Blur", inputs=["i"], x=300), Node("none", "None", outputs=["z"], x=300, y=200)],
                      [Link("photo", "o", "blur", "i")])
    editor = show(tk_root, graph)
    drag(editor, editor.port_point(("blur", "in", "i")), title(editor, name), drop=False)
    says = {"none": "None has no input", "photo": "the link already begins at Photo"}[name]
    assert texts(editor, "reason") == [says]
    send(editor, "<ButtonRelease-1>", title(editor, name))
    assert len(graph.links) == 1 and editor.notice == says and not editor.history.can_undo
    if name == "none":  # the other end, over a node without outputs
        graph.add(Node("end", "End", inputs=["i"], y=200))
        editor.update()
        drag(editor, editor.link_point(graph.links[0], 0.05), title(editor, "end"))
        assert len(graph.links) == 1 and editor.notice == "End has no output"


def test_readonly_draws_a_dragged_node_where_it_is(tk_root: tk.Tk) -> None:
    editor = show(tk_root, state="readonly")

    def places() -> dict[str, list[float]]:
        return {editor.board.itemcget(item, "text"): editor.board.coords(item) for item in editor.board.find_withtag("title")}

    before = places()
    drag(editor, title(editor, "photo"), by(title(editor, "photo"), 100, 40), drop=False)
    editor.board.redraw()
    assert places() == before and editor.board.grab is not None


def test_a_change_of_data_from_1_to_true_is_a_change(tk_root: tk.Tk) -> None:
    editor = show(tk_root, NodeGraph([Node("a", data={"on": 1})]))
    graph = editor.graph
    graph.replace(Node("a", data={"on": True}))
    assert json.dumps(graph.to_dict()["nodes"][0]["data"]) == '{"on": true}'
    assert editor.undo() and graph.node("a").data["on"] is not True
    assert editor.redo() and graph.node("a").data["on"] is True
    revision = graph.revision
    graph.replace(Node("a", data={"on": True}))
    assert graph.revision == revision, "the same again is no change"


def test_a_batch_that_fails_leaves_no_node_chosen_that_is_not_there(tk_root: tk.Tk, errors: list[BaseException]) -> None:
    graph = NodeGraph([Node("a", outputs=["o"]), Node("b", inputs=["i"], x=300)])
    editor, seen = show(tk_root, graph), []
    graph.watch(seen.append)
    with pytest.raises(RuntimeError, match="stop"), graph.batch("Load"):
        graph.add(Node("c", x=600))
        link = graph.connect("a", "o", "b", "i")
        editor.selection = ["a", "c"]
        editor.selected_links = [link]
        editor.update()
        assert "c" in texts(editor, "title")
        raise RuntimeError("stop")
    assert editor.chosen == {"a"} and editor.current == "a" and editor.selected_links == [] and editor.chosen_links == frozenset()
    editor.update()
    assert texts(editor, "title") == ["b", "a"] and seen == [] and len(editor.history) == 0

    def bad(_nodes: list[Node]) -> None:
        raise KeyError("select")

    with pytest.raises(RuntimeError, match="stop"), graph.batch("Load"):
        graph.add(Node("c", x=600))
        editor.selection = ["c"]
        editor.on_select = bad
        raise RuntimeError("stop")
    assert [type(error) for error in errors] == [KeyError] and editor.chosen == frozenset()


@pytest.mark.parametrize("kind", [tk.IntVar, tk.DoubleVar, tk.BooleanVar])
def test_a_variable_that_cannot_hold_text_is_refused(tk_root: tk.Tk, kind: type[tk.Variable]) -> None:
    with pytest.raises(ValueError, match="variable"):
        NodeEditor(tk_root, sample(), variable=kind(tk_root))


def test_a_graph_holds_no_more_than_can_be_read_back(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(nodes_module, "MAX_NODES", 3)
    monkeypatch.setattr(nodes_module, "MAX_LINKS", 2)
    graph = NodeGraph([Node("a", outputs=["o"]), Node("b", inputs=["i", "j"]), Node("c", inputs=["i", "j"])],
                      [Link("a", "o", "b", "i"), Link("a", "o", "b", "j")])
    with pytest.raises(ValueError, match="at most 3 nodes"):
        graph.add(Node("d"))
    with pytest.raises(LinkError, match="at most 2 links"):
        graph.connect("a", "o", "c", "i")
    assert graph.why_not(Link("a", "o", "c", "i"), without=Link("a", "o", "b", "i")) == "", "a link may still be moved"
    graph.replace(dataclasses.replace(graph.node("b"), title="B"))
    assert len(graph.links) == 2 and NodeGraph.from_dict(graph.to_dict()).to_dict() == graph.to_dict()


# -- what no test looked at before ---------------------------------------------------------------------------


def test_the_graph_that_was_shown_before_is_let_go(tk_root: tk.Tk) -> None:
    old = sample()
    editor = show(tk_root, old)
    editor.graph = NodeGraph([Node("solo")])
    old.remove("photo")
    assert old._watchers == [] and editor.last_change is None and not editor.history.can_undo


def test_a_change_is_dropped_when_on_change_changes_the_graph_itself(tk_root: tk.Tk) -> None:
    editor = show(tk_root)

    def answer(_change: GraphChange) -> None:
        if "extra" not in editor.graph:
            editor.graph.add(Node("extra"))

    editor.on_change = answer
    editor.selection = ["blur"]
    assert not editor.delete_selection()
    assert "blur" in editor.graph and "extra" in editor.graph, "what the callback did stays"


def test_a_key_that_does_something_ends_a_drag(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    drag(editor, title(editor, "photo"), by(title(editor, "photo"), 60, 60), drop=False)
    key(editor, "plus")
    assert editor.board.grab is not None, "the view may change during a drag"
    key(editor, "Control-a")
    assert editor.board.grab is None and len(editor.selection) == 5
    send(editor, "<ButtonRelease-1>", (400, 400))
    assert at(editor, "photo") == (0, 0)


def test_a_link_by_the_keys_ends_when_the_keyboard_goes_elsewhere(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    entry = tk.Entry(tk_root)
    entry.pack()
    editor.selection = ["blur"]
    key(editor, "l")
    assert editor.board.grab is not None
    entry.focus_force()
    tk_root.update()
    assert editor.board.grab is None and editor.notice == ""


def test_control_and_a_letter_still_work_while_a_link_is_made_by_the_keys(tk_root: tk.Tk) -> None:
    editor = show(tk_root)
    editor.graph.move({"blur": (300, 40)})
    editor.selection = ["blur"]
    key(editor, "l", "Control-z")
    assert at(editor, "blur") == (240, 0) and editor.board.grab is None
