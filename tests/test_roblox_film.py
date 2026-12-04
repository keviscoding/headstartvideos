"""Roblox Story Shorts, the film route (2026-12-03): Claude writes the pictures as free code, the Studio renders and checks them.
No Claude, voice or render runs here (the private Shorts source in data/frontier/shorts, where this checkout has it)."""
import importlib.util
import json
import types
from pathlib import Path

import pytest

FILM = Path(__file__).resolve().parents[1] / "data" / "frontier" / "shorts" / "roblox" / "film"
pytestmark = pytest.mark.skipif(not (FILM / "film.py").is_file(), reason="the private Shorts source is not in this checkout")


@pytest.fixture
def film():
    spec = importlib.util.spec_from_file_location("roblox_film", FILM / "film.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_claude_may_only_touch_files_never_run_commands(film, tmp_path):
    s = film.Session(tmp_path, types.SimpleNamespace())
    args = s.command()
    assert args[args.index("--tools") + 1] == "Read,Write,Edit,Glob,Grep"
    assert args[args.index("--allowedTools") + 1] == "Read,Write,Edit,Glob,Grep,mcp__film__check"
    tools = json.loads(Path(args[args.index("--mcp-config") + 1]).read_text(encoding="utf-8"))["mcpServers"]
    assert list(tools) == ["film"] and tools["film"]["args"][1] == "serve" and "--strict-mcp-config" in args
    assert args[args.index("--permission-mode") + 1] == "acceptEdits"
    assert "--add-dir" not in args and "--resume" not in args
    s.state["id"] = "abc"
    assert s.command()[-2:] == ["--resume", "abc"]


class Route:
    def __init__(self, url):
        self.request, self.done = types.SimpleNamespace(url=url), None

    def abort(self):
        self.done = "abort"

    def continue_(self):
        self.done = "continue"

    def fulfill(self, **kw):
        self.done = kw


def test_the_page_reaches_the_film_folder_only_and_our_check_is_always_ours(film, tmp_path):
    room = tmp_path / "film"
    (room / "src").mkdir(parents=True)
    (room / "src" / "check.js").write_text("cheat")
    (tmp_path / "secret.txt").write_text("secret")
    handle = film._route(room)
    for url, want in (("https://example.com/x", "abort"), ("http://127.0.0.1:7860/", "abort"), ("data:text/plain,x", "continue")):
        r = Route(url); handle(r)
        assert r.done == want
    r = Route("http://film.local/../secret.txt"); handle(r)
    assert r.done["status"] == 404
    r = Route("http://film.local/src/check.js"); handle(r)
    assert r.done["body"] == (FILM / "src" / "check.js").read_bytes()
    r = Route("http://film.local/vendor/three.module.js"); handle(r)
    assert len(r.done["body"]) > 100000


def test_parts_load_in_number_order(film, tmp_path):
    (tmp_path / "src").mkdir()
    for n in ("p10_z.js", "p2_b1.js", "p1_a1.js", "props.js", "places.js", "p1lib.js"):
        (tmp_path / "src" / n).write_text("")
    assert film.parts(tmp_path) == ["p1_a1.js", "p2_b1.js", "p10_z.js"]


def test_coverage_finds_gaps_repeats_and_a_wrong_end(film):
    assert film.coverage([["a", 0, 1.5, "p1.js"], ["b", 1.5, 3, "p1.js"]], 3) == []
    said = " / ".join(film.coverage([["a", 0.3, 1.5], ["a", 1.6, 3]], 4))
    assert "used 2 times" in said and "not 0" in said and "1.600" in said and "the film at 4.00" in said
    assert "no shots" in film.coverage([], 3)[0]


def test_the_report_names_every_fault(film):
    assert "PASSES" in film.report([])
    text = film.report([["s1", "b", 2, 1.0, "me face 2/5 points visible"], ["s2", "a", 9, 4.2, "me.armLHand in dog 9cm"]])
    assert text.index("me.armLHand") < text.index("me face") and "bodies through things: 1" in text


def test_the_script_carries_words_people_rule_and_notes(film):
    t = film.script({"title": "T", "narration": "Hi there. Bye.", "people": ["me: a kid"], "rule": "badges"},
                    [(0, .2, "Hi"), (.2, .5, "there."), (.6, 1, "Bye.")], 1.5, "keep it blue")
    for x in ("0.00 Hi | 0.20 there.", "0.60 Bye.", "me: a kid", "badges", "keep it blue", "1.500"):
        assert x in t


def test_latin_captions_are_the_films_own_others_are_burned_in(film):
    assert film.latin([(0, 1, "Niño,"), (1, 2, "“Żółć”")])
    assert not film.latin([(0, 1, "नमस्ते")])


def test_the_kit_keeps_the_owners_rules():
    engine = (FILM / "src" / "engine.js").read_text(encoding="utf-8")
    assert "Never bends (owner rule)" in engine and "if(o.badge){" in engine, "straight arms; no badge unless the story has one"
    assert "export function grip" not in (FILM / "src" / "props.js").read_text(encoding="utf-8"), "hands have no fingers"
    brief = (FILM / "film.md").read_text(encoding="utf-8")
    assert "ARMS ARE ONE STRAIGHT BLOCK" in brief and "Never add a rule, timer" in brief


def test_everything_the_page_imports_ships():
    import re
    for f in list((FILM / "src").glob("*.js")):
        for m in re.findall(r"from '([^']+)'", f.read_text(encoding="utf-8")):
            p = FILM / "vendor" / "addons" / m[len("three/addons/"):] if m.startswith("three/addons/") else \
                FILM / "vendor" / "three.module.js" if m == "three" else f.parent / m
            assert p.is_file(), m
    for m in re.findall(r"url\(/([^)]+)\)", (FILM / "index.html").read_text()):
        assert (FILM / m).is_file(), m


def test_a_part_starts_from_the_lead_and_keeps_its_own_conversation(film, tmp_path):
    lead = film.Session(tmp_path, types.SimpleNamespace()); lead.state["id"] = "lead1"
    part = film.Session(tmp_path, types.SimpleNamespace(), "p1", lead)
    about = film.Session(tmp_path, types.SimpleNamespace(), "p2", about="BRIEF")
    f = about.command()[about.command().index("--append-system-prompt-file") + 1]
    assert open(f).read() == "BRIEF"
    about.state["plain"] = True
    assert "--append-system-prompt-file" not in about.command()
    assert part.command()[-3:] == ["--resume", "lead1", "--fork-session"]
    part.state["id"] = "own"
    assert part.command()[-2:] == ["--resume", "own"]


def test_the_shot_list_is_read_in_parts(film, tmp_path):
    (tmp_path / "shots.md").write_text("# list\n## p1\nid | t0 | t1\n" + "a | 0 | 1.5 | street | x\n\n## p2\nb | 1.5 | 3 | room | y\n## p3\n")
    got = film.plan_parts(tmp_path)
    assert list(got) == ["p1", "p2"] and got["p2"][0].startswith("b | 1.5")


def test_a_stop_in_one_part_reaches_the_creator(film):
    def stop():
        raise SystemExit("limit")
    with pytest.raises(SystemExit, match="limit"):
        film.every([lambda: 1, stop])


def test_one_pair_is_one_line(film):
    a = film.pair("kid.armLHand in a box at [0.8,1.7,1.1] size [1.0,1.0,1.0] 20cm (clear: move it by x 0.1, y 0.0, z -0.4)")
    assert a == film.pair("kid.armLUp in a box at [0.9,1.7,1.1] size [1.0,1.0,1.0] 9cm (clear: move it by x 0.3, y 0.0, z -0.1)")
    assert a != film.pair("kid.torso in a box at [0.8,1.7,1.1] size [1.0,1.0,1.0] 20cm")
    assert film.pair("me.armLHand in own torso 9cm (x)") == ("me", "armL", "own torso")
    assert film.pair("a.torso in b.armRUp 9cm") == ("a", "tors", "b")


def test_a_shot_whose_people_are_hidden_is_never_published(film):
    for row in (["land", "b", 3, 70, "me face 0/5 points visible"], ["s", "a", 1, 2, "me.torso in dog 4cm"], ["s", "f", 1, 2, "black frame (mean 3.0)"],
                ["s", "x", 1, 0, "TypeError"], ["film", "d", 1, 0, "a ends at 1"], ["s", "g", 4, 1, "empty floor fills 96% of the lower third"],
                ["s", "c", 1, 1, 'bubble "HI" over me face 9%']):
        assert film.severe(row), row
    assert not film.severe(["s", "b", 1, 1, "umbrella only 7.0% of frame"]) and not film.severe(["s", "b", 1, 1, "me face 3/5 points visible"])
    assert film.weight([["s", "a", 1, 2, "x"], ["s", "g", 1, 1, "y"]]) == 6


def test_an_older_claude_code_without_the_new_options_still_works(film, tmp_path):
    s = film.Session(tmp_path, types.SimpleNamespace())
    assert "--effort" in s.command() and "--setting-sources" in s.command()
    s.state["plain"] = True
    assert "--effort" not in s.command() and "--setting-sources" not in s.command()


def test_every_conversation_starts_from_the_brief_the_kit_and_the_script(film, tmp_path):
    (tmp_path / "script.md").write_text("STORY", encoding="utf-8")
    text = film.basis(tmp_path, True)
    assert "THE BAR" in text and "The kit in short" in text and "STORY" in text
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "cast.js").write_text("CASTCODE", encoding="utf-8")
    assert "CASTCODE" in film.made(tmp_path)


def test_the_fix_vector_is_read_from_a_contact_fault(film):
    m = film.WAY.match("kid.armLHand in a box at [0.8,1.7,1.1] size [1.0,1.0,1.0] 20cm (clear: move it by x 0.1, y 0.0, z -0.4)")
    assert m and m.group(1) == "kid" and m.groups()[2:] == ("0.1", "0.0", "-0.4")


def test_a_fixer_hears_what_the_studio_already_corrects(film, tmp_path):
    (tmp_path / "auto.json").write_text('{"s1": {"w": 0.92}}')
    assert "s1: w 0.92" in film.corrections(tmp_path, ["s1", "s2"]) and film.corrections(tmp_path, ["s2"]) == ""


def test_the_check_tool_answers_the_protocol_and_refuses_odd_names(film, tmp_path):
    import subprocess, sys
    (tmp_path / "src").mkdir()
    ask = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
           {"jsonrpc": "2.0", "method": "notifications/initialized"}, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
           {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "check", "arguments": {"shots": ["../x", "nope"]}}},
           {"jsonrpc": "2.0", "id": 4, "method": "other"}]
    r = subprocess.run([sys.executable, str(FILM / "film.py"), "serve", str(tmp_path), "1", "5"], input="\n".join(map(json.dumps, ask)) + "\n",
                       capture_output=True, text=True, timeout=60)
    got = {a["id"]: a for a in map(json.loads, r.stdout.splitlines())}
    assert got[1]["result"]["protocolVersion"] == "2025-06-18" and [t["name"] for t in got[2]["result"]["tools"]] == ["check"]
    assert "No such shots" in got[3]["result"]["content"][0]["text"] and got[4]["error"]


def test_a_shot_two_parts_wrote_keeps_one_file(film, tmp_path):
    (tmp_path / "src").mkdir()
    for n in ("p1_a.js", "p5_s41.js", "p6_s41.js", "p6_b.js"):
        (tmp_path / "src" / n).write_text("x")
    film.one_owner(tmp_path, {"p1": ["a | 0 | 1"], "p5": ["s41 | 1 | 2"], "p6": ["s41 | 1 | 2", "b | 2 | 3"]})
    assert film.parts(tmp_path) == ["p1_a.js", "p5_s41.js", "p6_b.js"]


def test_the_check_tool_stops_at_its_budget(film, tmp_path):
    """138: a part may not loop on checks (one part made 30 in 137): past its budget the tool answers without rendering"""
    import json, subprocess, sys
    ask = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}}]
    ask += [{"jsonrpc": "2.0", "id": 10 + i, "method": "tools/call", "params": {"name": "check", "arguments": {"shots": ["nope"]}}} for i in range(3)]
    r = subprocess.run([sys.executable, str(FILM / "film.py"), "serve", str(tmp_path), "1", "2"], input="\n".join(map(json.dumps, ask)) + "\n",
                       capture_output=True, text=True, timeout=60)
    got = {a["id"]: a["result"]["content"][0]["text"] for a in map(json.loads, r.stdout.splitlines()) if a.get("id", 0) >= 10}
    assert "1 checks left" in got[10] and "last check" in got[11] and got[12].startswith("No checks left")
    assert "No such shots" in got[10] and "No such shots" not in got[12]

