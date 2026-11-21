"""V11: the edit procedure is the default surface (apply_edits at levels 2/3, order in every receipt, number notes off)."""
import json
import subprocess
import sys
import unittest

from McUtils.Readouts.Reports import ReportDocument, report_toolset
from ReportContextLevelTests import make, ok


def schema_of(tools, name):
    return {t["name"]: t for t in tools.tools()}[name]["inputSchema"]["properties"]


class DefaultSurfaceTests(unittest.TestCase):
    def test_typed_numbers_are_stored_as_written_without_notes_or_coverage(self):
        for lvl in (1, 2, 3):
            doc, tools = make(lvl)
            ok(tools.call("apply_template", {"handle": "s0"}))
            v = ok(tools.call("add_text", {"text": "The bend is near 1650.5 cm-1 at 300 K.", "under": "h2"}))
            self.assertNotIn("notes", v, lvl)
            self.assertEqual(doc.get(v["block_id"]).text, "The bend is near 1650.5 cm-1 at 300 K.")
            c = ok(tools.call("compile"))
            self.assertNotIn("coverage", c, lvl)
            self.assertNotIn("grounding", c, lvl)

    def test_basis_and_autolink_are_not_in_the_schemas_by_default(self):
        _, tools = make(2)
        for name in ("add_text", "edit_text"):
            props = schema_of(tools, name)
            self.assertNotIn("basis", props)
            self.assertNotIn("autolink", props)
            self.assertIn("literals", props)
        self.assertNotIn("notes", {t["name"]: t["description"] for t in tools.tools()}["add_text"])

    def test_advice_brings_the_number_handling_back(self):
        doc, tools = make(2, advice=True)
        ok(tools.call("apply_template", {"handle": "s0"}))
        v = ok(tools.call("add_text", {"text": "Computed at 300 K.", "under": "h2"}))
        self.assertIn("notes", v)
        self.assertIn("coverage", ok(tools.call("compile")))
        self.assertIn("basis", schema_of(tools, "add_text"))
        self.assertIn("`notes`", tools.instructions)

    def test_instructions_stay_short(self):
        words = {lvl: len(make(lvl)[1].instructions.split()) for lvl in (1, 2, 3)}
        self.assertLess(words[1], 330, words)
        self.assertLess(words[2], 700, words)
        self.assertLess(words[3], 760, words)
        for lvl in (1, 2, 3):
            text = make(lvl)[1].instructions
            for word in ("ungrounded", "coverage", "basis", "autolink", "validate"):
                self.assertNotIn(word, text, (lvl, word))

    def test_the_cli_flags(self):
        out = subprocess.run([sys.executable, "-m", "McUtils.Readouts.Reports", "--help"], capture_output=True,
                             text=True).stdout
        for flag in ("--advice", "--apply-edits", "--no-apply-edits"):
            self.assertIn(flag, out)


class ReceiptTests(unittest.TestCase):
    def test_every_receipt_ends_with_the_order(self):
        for lvl in (1, 2, 3):
            doc, tools = make(lvl)
            v = ok(tools.call("apply_template", {"handle": "s0"}))
            self.assertEqual(v["order"], "h1 Structure: r1 | h2 Vibrations: r2", lvl)
            v = ok(tools.call("add_heading", {"text": "Notes"}))
            self.assertEqual(v["order"], "h1 Structure: r1 | h2 Vibrations: r2 | h3 Notes:", lvl)
            v = ok(tools.call("move_section", {"heading_id": "h3", "after": "start"}))
            self.assertTrue(v["order"].startswith("h3 Notes:"), lvl)
            v = ok(tools.call("remove", {"block_id": "h3"}))
            self.assertEqual(v["order"], "h1 Structure: r1 | h2 Vibrations: r2", lvl)


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.doc, self.tools = make(2, n_sources=2)          # the default policy: no number check
        ok(self.tools.call("apply_template", {"handle": "s0"}))
        ok(self.tools.call("apply_template", {"handle": "s1"}))
        self.order0 = [b.id for b in self.doc.blocks]

    def test_a_batch_builds_and_reorders_in_one_call_and_one_revision(self):
        rev = ok(self.tools.call("compile"))["revision"]
        v = ok(self.tools.call("apply_edits", {"edits": [
            {"tool": "add_heading", "args": {"text": "Summary", "after": "start"}},
            {"tool": "add_text", "args": {"text": "Two sources, both listed below.", "under": "$1"}},
            {"tool": "move_source", "args": {"handle": "s1", "after": "$1"}},
        ]}))
        self.assertEqual(v["revision"], rev + 1)
        self.assertEqual(len(v["steps"]), 3)
        self.assertTrue(v["order"].startswith("h5 Summary:"), v["order"])
        self.assertEqual(sorted(b.id for b in self.doc.blocks), sorted(self.order0 + ["h5", "p1"]))

    def test_a_locked_block_in_a_later_step_rolls_back_every_step(self):
        self.doc.lock(["r1"])
        before = self.doc.to_markdown()
        rev = ok(self.tools.call("compile"))["revision"]
        r = self.tools.call("apply_edits", {"edits": [
            {"tool": "add_heading", "args": {"text": "Summary"}},
            {"tool": "add_text", "args": {"text": "Fine.", "under": "$1"}},
            {"tool": "remove", "args": {"block_id": "r1"}},
        ]})
        self.assertEqual((r.error["code"], r.error["step"]), ("locked", 3))
        self.assertIn("Nothing was changed", r.error["detail"])
        self.assertEqual(self.doc.to_markdown(), before)
        self.assertEqual(ok(self.tools.call("compile"))["revision"], rev)

    def test_a_bad_reference_rolls_back(self):
        before = self.doc.to_markdown()
        r = self.tools.call("apply_edits", {"edits": [
            {"tool": "add_heading", "args": {"text": "A"}},
            {"tool": "add_heading", "args": {"text": "B", "after": "$7"}},
        ]})
        self.assertFalse(r.ok)
        self.assertEqual(self.doc.to_markdown(), before)

    def test_the_diff_after_a_batch_lists_the_changes(self):
        ok(self.tools.call("checkpoint", {"label": "mine"}))
        ok(self.tools.call("apply_edits", {"edits": [
            {"tool": "add_heading", "args": {"text": "Summary"}},
            {"tool": "move_source", "args": {"handle": "s1", "after": "start"}},
        ]}))
        d = ok(self.tools.call("diff", {"since": "mine"}))
        self.assertTrue(d)


class SizeTests(unittest.TestCase):
    def test_the_standard_surface_is_the_edit_core_plus_apply_edits(self):
        _, tools = make(2)
        self.assertEqual(len(tools.names()), 19)
        self.assertIn("apply_edits", tools.names())
        chars = sum(len(json.dumps(t)) for t in tools.tools()) + len(tools.instructions)
        self.assertLess(chars, 20000, chars)


if __name__ == "__main__":
    unittest.main()
