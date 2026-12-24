"""
Generates reports with the compare50 command and uses their pages in headless Chrome.

This runs the installed command, not the code in this checkout, so run `pip install .` first.
"""

import html
import json
import os
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

CHROME = os.environ.get("CHROME_BIN", "google-chrome")

# GitHub Actions sets CI. There, a missing command fails these tests instead of skipping them.
CI = "CI" in os.environ

# Has a misspelling and text that is not ASCII, and is long enough for both sides of a match to scroll
SOURCE = "# A speling mistake, café, 你好\n" + "\n".join(f"def f{i}(x):\n    return x * {i} + {i}" for i in range(40))

# Added to the head of a page. Uses the page as a person would, then replaces its content with what happened.
PROBE = """
<script>
(() => {
    const seen = {errors: [], opened: []};
    window.addEventListener("error", event => seen.errors.push(event.message));
    window.open = url => seen.opened.push(url);

    const all = selector => [...document.querySelectorAll(selector)];
    const fire = (target, type) => target.dispatchEvent(new MouseEvent(type, {bubbles: true, view: window}));

    function use_index() {
        seen.names = all("#results .sub_name").map(cell => cell.textContent.trim()).sort();
        fire(all("#results tbody tr")[0], "click");

        const node = all("#cluster_graph rect")[0];
        fire(node, "mouseover");
        seen.outline_on_hover = node.getAttribute("stroke");
        fire(node, "mouseout");

        fire(node, "mousedown");
        fire(window, "mousemove");
        seen.dragging = DRAG_TARGET !== null;
        fire(window, "mouseup");

        // One step of the simulation, then what the page does after every step
        SIMULATION.tick();
        SIMULATION.on("tick")();
        const is_placed = node => ["x", "y"].every(axis => isFinite(parseFloat(node.getAttribute(axis))));
        seen.nodes_are_placed = all("#cluster_graph rect").every(is_placed);

        seen.slider_handle = all("#slider .parameter-value")[0].getAttribute("transform");
        const links = LINK_DATA;
        SLIDER.value(9.5);
        seen.slider_sets_cutoff = LINK_DATA !== links;

        // Remove every node. Safari then drops their data, and a step of the simulation must still work.
        cutoff(11);
        all("#cluster_graph rect").forEach(node => delete node.__data__);
        SIMULATION.on("tick")();
    }

    function use_match() {
        const right = () => document.getElementById(CURRENT_VIEW + "right");
        const [first, second] = all(".view_selector");
        seen.panes_are_split = all(".view").every(view => view.querySelector(".gutter"));

        right().scrollTop = 50;
        second.click();
        seen.right_scroll_on_first_visit = right().scrollTop;

        first.click();
        right().scrollTop = 50;
        second.click();
        seen.right_scroll_on_second_visit = right().scrollTop;
    }

    window.addEventListener("load", () => {
        try {
            window.GRAPH ? use_index() : use_match();
        } catch (error) {
            seen.errors.push(error.message);
        }
        document.body.textContent = JSON.stringify(seen);
    });
})();
</script>
"""


@unittest.skipUnless(CI or shutil.which("compare50"), "compare50 is not installed")
class ReportTestCase(unittest.TestCase):
    files = []
    arguments = []

    @classmethod
    def setUpClass(cls):
        """Create identical files, so that every match has the same score, and compare them."""
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        root = pathlib.Path(directory.name).resolve()
        for name in cls.files:
            file = root / name
            file.parent.mkdir(exist_ok=True)
            file.write_text(SOURCE, encoding="utf-8")

        # In an ASCII terminal, so that opening a file without giving its encoding fails
        result = subprocess.run(["compare50", "--debug", "--verbose", "--output", "report", *cls.arguments],
                                cwd=root, env={**os.environ, "LC_ALL": "C", "PYTHONUTF8": "0"},
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if result.returncode != 0:
            raise AssertionError(f"compare50 failed:\n{result.stdout}")
        cls.report = root / "report"

    def read(self, page):
        return (self.report / page).read_text(encoding="utf-8")

    def node_names(self):
        graph = json.loads(re.search(r"var GRAPH = (.*);", self.read("index.html"))[1])
        return sorted(node["id"] for node in graph["nodes"])


class TestSingleFiles(ReportTestCase):
    files = arguments = ["foo.py", "bar.py"]

    def test_index(self):
        self.assertEqual(self.node_names(), ["bar.py", "foo.py"])

    def test_match(self):
        match = self.read("match_1.html")
        self.assertIn("<h5>foo.py (100%)</h5>", match)
        self.assertIn("<h5>bar.py (100%)</h5>", match)
        self.assertIn("café, 你好", match)


class TestFileAndItsFolder(ReportTestCase):
    files = ["alice/main.py", "bob/main.py"]
    arguments = ["alice/main.py", "--archive", "alice", "bob", "--passes", "misspellings"]

    def test_index(self):
        """Both names are in the graph, although they are the same submission."""
        self.assertEqual(self.node_names(), ["alice", "alice/main.py", "bob"])


@unittest.skipUnless(CI or shutil.which(CHROME), "Chrome was not found, set CHROME_BIN to its path")
class TestPages(ReportTestCase):
    files = ["alice/main.py", "<b>bob/main.py", "constructor/main.py"]
    arguments = ["alice", "<b>bob", "constructor"]

    def use(self, page):
        """Open a page of the report with the probe in it, and return what the probe saw."""
        charset = '<meta charset="utf-8">'
        probed = self.report / f"probed_{page}"
        probed.write_text(self.read(page).replace(charset, charset + PROBE, 1), encoding="utf-8")
        chrome = subprocess.run([CHROME, "--headless", "--dump-dom", probed.as_uri()],
                                capture_output=True, encoding="utf-8", timeout=60)
        body = re.search(r"<body[^>]*>(.*)</body>", chrome.stdout, re.DOTALL)
        self.assertIsNotNone(body, f"Chrome printed no page:\n{chrome.stderr}")
        return json.loads(html.unescape(body[1]))

    def test_index(self):
        self.assertEqual(self.use("index.html"), {
            "errors": [],
            "names": ["<b>bob", "<b>bob", "alice", "alice", "constructor", "constructor"],
            "opened": ["match_1.html"],
            "outline_on_hover": "black",
            "dragging": True,
            "nodes_are_placed": True,
            "slider_handle": "translate(0,0)",
            "slider_sets_cutoff": True,
        })

    def test_match(self):
        self.assertEqual(self.use("match_1.html"), {
            "errors": [],
            "opened": [],
            "panes_are_split": True,
            "right_scroll_on_first_visit": 0,
            "right_scroll_on_second_visit": 50,
        })
