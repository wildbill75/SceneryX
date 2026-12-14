"""Every UI text key that exists in English must exist in French, German and Spanish.

The test reads web/locales.js without a JavaScript engine: inside the
``const LOCALES = {`` object, each language is a block opened by
``    xx: {`` and every entry starts a line with ``"key":``.
"""
import os
import re
import unittest

LOCALES_JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "locales.js")
LANG_OPEN = re.compile(r"^    ([a-z]{2}): \{\s*$")
KEY_LINE = re.compile(r'^\s+"([^"\\]+)"\s*:')


def read_locale_keys(path=LOCALES_JS):
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    start = text.index("const LOCALES = {")
    end = text.index("\n};", start)
    keys, lang = {}, None
    for line in text[start:end].splitlines():
        opened = LANG_OPEN.match(line)
        if opened:
            lang = opened.group(1)
            keys[lang] = set()
            continue
        found = KEY_LINE.match(line)
        if lang and found:
            keys[lang].add(found.group(1))
    return keys


class LocalesCompleteTest(unittest.TestCase):
    def test_all_languages_have_every_english_key(self):
        keys = read_locale_keys()
        self.assertGreater(len(keys.get("en", ())), 500)
        for lang in ("fr", "de", "es"):
            missing = sorted(keys["en"] - keys.get(lang, set()))
            self.assertEqual(missing, [], f"{lang}: {len(missing)} missing keys, e.g. {missing[:5]}")


if __name__ == "__main__":
    unittest.main()
