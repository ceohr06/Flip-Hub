import json, os, unittest
from unittest import mock
import bot

FEED = b"""<rss xmlns:pepper="http://www.pepper.com/rss"><channel>
<item><title>LEGO Star Wars 75331 Razor Crest - \xc2\xa3300 @ Argos</title><link>https://x/1</link><guid>1</guid>
<pepper:merchant name="Argos" price="\xc2\xa3300.00"/></item>
<item><title>Free crisps at Tesco</title><link>https://x/2</link><guid>2</guid></item></channel></rss>"""


class Tests(unittest.TestCase):
    def test_parse_and_query(self):
        d = bot.parse_feed(FEED)[0]
        self.assertEqual((d["price"], d["shop"]), (300.0, "Argos"))
        self.assertEqual(bot.search_terms(d["title"]), "LEGO Star Wars 75331 Razor Crest -".rstrip(" -"))

    def test_match(self):
        q = "LEGO Star Wars 75331 Razor Crest"
        self.assertTrue(bot.is_match(q, "LEGO 75331 Star Wars The Razor Crest BNIB", ["case"]))
        self.assertFalse(bot.is_match(q, "Display case for LEGO Star Wars 75331 Razor Crest", ["case"]))
        self.assertFalse(bot.is_match(q, "LEGO Star Wars 75292 Razor Crest", ["case"]))

    def test_end_to_end(self):
        sent = []
        def fake(url, headers=None, data=None):
            if "rss" in url: return FEED
            if "oauth2" in url: return b'{"access_token":"t"}'
            if "browse" in url:
                return json.dumps({"itemSummaries": [{"title": "LEGO Star Wars 75331 Razor Crest new",
                    "price": {"value": str(v), "currency": "GBP"}} for v in (550, 560, 570, 580, 590)]}).encode()
            sent.append(json.loads(data)); return b""
        env = {"EBAY_CLIENT_ID": "a", "EBAY_CLIENT_SECRET": "b", "DISCORD_WEBHOOK_URL": "hook", "DISCORD_USER_ID": "42"}
        seen = bot.HERE / "seen.json"
        backup = seen.read_text() if seen.exists() else None
        seen.unlink(missing_ok=True)
        try:
            with mock.patch.object(bot, "http", fake), mock.patch.dict(os.environ, env):
                bot.main(); bot.main()
        finally:
            seen.write_text(backup) if backup is not None else seen.unlink(missing_ok=True)
        self.assertEqual(len(sent), 1)            # second run doesn't repeat
        self.assertTrue(sent[0]["content"].startswith("<@42>"))


if __name__ == "__main__":
    unittest.main()
