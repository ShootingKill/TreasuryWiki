import os
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from wiki import QApplication, UserGuide, Wiki


class HelpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_search_from_welcome_and_resume_topic(self):
        window = Wiki()
        self.addCleanup(window.close)
        window.actions_by_name["User guide"].trigger()
        guide = window.user_guide
        self.assertFalse(guide.isModal())
        guide.search.setText("DELETE table")
        self.assertIn("Delete table", guide.body.toPlainText())
        guide.close()
        window.guide()
        self.assertEqual(window.user_guide.search.text(), "DELETE table")
        guide.search.setText("chat previous questions")
        self.assertIn("previous questions", guide.body.toPlainText())
        guide.search.setText("no-such-help-topic")
        self.assertFalse(guide.topics.topLevelItemCount())
        self.assertNotIn("previous questions", guide.body.toPlainText())
        guide.search.clear()
        self.assertEqual(guide.topics.topLevelItemCount(), 4)

    def test_missing_guide_does_not_hide_other_topics(self):
        read = Path.read_text

        def missing(path, **kwargs):
            if path.name == "editor.rst":
                raise FileNotFoundError("Missing help file")
            return read(path, **kwargs)

        with patch.object(Path, "read_text", missing):
            guide = UserGuide(None)
        self.addCleanup(guide.close)
        guide.search.setText("editor.rst")
        self.assertIn("Missing help file", guide.body.toPlainText())
        guide.search.setText("sync conflict")
        self.assertIn("whole wikis", guide.body.toPlainText())
