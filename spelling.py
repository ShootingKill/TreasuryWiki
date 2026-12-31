"""Offline English spell checking. Added words are kept on this computer, not in the wiki."""

from functools import lru_cache
import re

from PyQt6.QtCore import QSettings

# Whole words in plain Latin letters; accented and code-like words are left alone.
WORD = re.compile(r"(?<!\w)[A-Za-z]+(?:['’][A-Za-z]+)*(?!\w)")
# The dictionary is American, so also try the American form of a British spelling.
_BRITISH = ((r"our(?=$|s$|ed$|ing$|ite|abl|er|al|hood|ful|less)", "or"),
            (r"is(?=e$|es$|ed$|ing$|er$|ers$|ation)", "iz"), (r"ys(?=e$|es$|ed$|ing$)", "yz"),
            (r"([tb])re(?=$|s$|d$)", r"\1er"), (r"ence(?=$|s$)", "ense"), (r"mme(?=$|s$)", "m"))
_EXTRA = frozenset("arxiv backlink backlinks bibtex dataset datasets doi infobox infoboxes markdown preprint "
                   "preprints wiki wikis".split())


def preferences():
    return QSettings("PersonalWiki", "Spelling")


class Speller:
    def __init__(self):
        try:
            from spellchecker import SpellChecker
            self.checker = SpellChecker()
        except ImportError:
            self.checker = None  # The wiki still works without the optional dictionary.
        stored = preferences().value("words", [], type=list)
        self.personal = {str(word) for word in stored}
        self.ignored = set()

    def misspelled(self, word):
        # Acronyms and names such as iPhone are never flagged.
        if self.checker is None or len(word) < 2 or any(letter.isupper() for letter in word[1:]):
            return False
        lower = word.replace("’", "'").lower()
        if lower in self.personal or lower in self.ignored:
            return False
        lower = lower.removesuffix("'s")
        if lower in _EXTRA or lower in self.personal or lower in self.checker:
            return False
        american = lower
        for british, form in _BRITISH:
            american = re.sub(british, form, american)
        return american == lower or american not in self.checker

    def suggest(self, word):
        if self.checker is None:
            return []
        self.checker.distance = 2 if len(word) <= 9 else 1  # Two edits is slow for long words.
        found = self.checker.candidates(word.lower()) or set()
        found.discard(word.lower())
        best = sorted(found, key=lambda item: (-self.checker.word_usage_frequency(item), item))[:6]
        return [item.capitalize() for item in best] if word[0].isupper() else best

    def add(self, word):
        self.personal.add(word.replace("’", "'").lower())
        preferences().setValue("words", sorted(self.personal))

    def ignore(self, word):
        self.ignored.add(word.replace("’", "'").lower())


@lru_cache(maxsize=1)
def speller():
    return Speller()
