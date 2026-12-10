"""Static layout contract for the shared terrain workspace."""
from html.parser import HTMLParser
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / "tools/unreal/terrain_viewer.html"


class LayoutParser(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input",
            "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.ids = {}
        self.stack = []
        self.buttons = {}
        self.duplicates = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        id_ = attrs.get("id")
        panel = next((a.get("id") for _, a in reversed(self.stack)
                      if (a.get("id") or "").startswith("panel-")), None)
        if id_:
            if id_ in self.ids:
                self.duplicates.append(id_)
            self.ids[id_] = (attrs, panel)
        if "data-world-panel" in attrs:
            self.buttons[attrs["data-world-panel"]] = attrs
        if tag not in self.VOID:
            self.stack.append((tag, attrs))

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return


class WorldMenuTests(unittest.TestCase):
    def setUp(self):
        self.layout = LayoutParser()
        self.layout.feed(HTML.read_text(encoding="utf-8"))

    def test_panels_start_closed_and_have_accessible_menu_buttons(self):
        self.assertEqual(set(self.layout.buttons),
                         {"view", "navigation", "camera", "streaming", "tools", "diagnostics"})
        for key, button in self.layout.buttons.items():
            self.assertEqual(button["aria-expanded"], "false")
            self.assertEqual(button["aria-controls"], "panel-"+key)
            self.assertIn("hidden", self.layout.ids["panel-"+key][0])
        self.assertEqual(self.layout.duplicates, [])

    def test_original_controls_are_grouped_without_hiding_viewport(self):
        groups = {
            "view": ["scope3d", "detail3d", "height3d", "visibility3d",
                     "environmentVisible", "full3d", "savePreview3d", "clipNear", "clipFar"],
            "navigation": ["poiFilter", "poiSelect", "poiGo", "facilitySelect", "facilityFocus"],
            "camera": ["reset3d", "world3d", "cameraLook", "jumpCamera", "walkStart",
                       "walkSurface", "walkStop", "walkRespawn"],
            "streaming": ["worldCell", "worldPage", "autoStream", "autoNested",
                          "streamCandidates", "streamLandscapes"],
            "tools": ["offset3d", "normalize3d", "probeLocal", "probeFloor", "probeSave"],
            "diagnostics": ["isolatePage", "probeText", "edgeplot", "grid", "detail", "stats"],
        }
        for key, controls in groups.items():
            for id_ in controls:
                self.assertEqual(self.layout.ids[id_][1], "panel-"+key, id_)
        for id_ in ("terrain3d", "status3d", "summary", "error"):
            self.assertIsNone(self.layout.ids[id_][1], id_)


if __name__ == "__main__":
    unittest.main()
