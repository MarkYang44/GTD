import json
import unittest
from pathlib import Path

from scripts.design_tokens import END, START, compile_css, sync


class DesignTokensTest(unittest.TestCase):
    def test_committed_styles_match_design_source(self):
        self.assertTrue(sync(), "Run python scripts/design_tokens.py --fix")

    def test_repair_preserves_custom_css_and_adjacent_breakpoints(self):
        tokens = json.loads(Path("design/tokens.json").read_text(encoding="utf-8"))
        tokens["breakpoints"]["web-stack"] = 790
        tokens["color"]["web"]["dark"]["accent"] = "#123456"
        custom = ".download-grid { gap: var(--grid-gutter); }"
        source = (f"/* author */\n{START}\nstale\n{END}\n"
                  "/* bp:web-stack */ @media (max-width: 820px) {}\n"
                  "/* bp:web-stack */ @media (min-width: 821px) {}\n" + custom)
        result = compile_css(source, tokens, "web")
        self.assertTrue(result.startswith("/* author */"))
        self.assertTrue(result.endswith(custom))
        self.assertIn("--accent: #123456;", result)
        self.assertNotIn("stale", result)
        self.assertIn("max-width: 790px", result)
        self.assertIn("min-width: 791px", result)
        self.assertEqual(result, compile_css(result, tokens, "web"))

    def test_rejects_ambiguous_blocks_and_unmanaged_queries(self):
        for section in ["", END + START, START + END + START]:
            with self.assertRaises(ValueError):
                compile_css(section, {}, "desktop")
        with self.assertRaises(ValueError):
            compile_css("@media (max-width: 500px) {}", {}, None)
