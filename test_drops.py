import json, os, shutil, tempfile, unittest
from datetime import date
from pathlib import Path
from unittest import mock
import bot, drops

NEWS = b"""<rss><channel><item><title>Limited collab trainer</title><link>https://x/a</link>
<pubDate>Tue, 29 Dec 2026 10:00:00 +0000</pubDate>
<description>&lt;p&gt;The pair releases on January 2.&lt;/p&gt;</description></item></channel></rss>"""


class Drops(unittest.TestCase):
    def test_dates(self):
        p = date(2026, 12, 29)
        self.assertEqual(drops.find_date("Launching 3rd Jan", p), date(2027, 1, 3))
        self.assertEqual(drops.find_date("out, available December 30, 2026", p), date(2026, 12, 30))
        self.assertIsNone(drops.find_date("We visited on 3 January", p))
        self.assertIsNone(drops.find_date("releases 2 marvellous sets", p))

    def test_pings(self):
        tmp = Path(tempfile.mkdtemp())
        shutil.copy(bot.HERE / "config.json", tmp)
        (tmp / "mydrops.json").write_text(json.dumps([{"name": "My thing", "date": "2026-12-30"}]))
        sent = []
        def fake(url, headers=None, data=None):
            if data: sent.append(json.loads(data)["content"]); return b""
            return b"<rss><channel/></rss>" if "news.google" in url else NEWS
        with mock.patch.object(bot, "HERE", tmp), mock.patch.object(bot, "http", fake), \
             mock.patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": "h", "DISCORD_USER_ID": ""}):
            drops.main(date(2026, 12, 29))
            drops.main(date(2026, 12, 29))
            self.assertEqual(sent, ["Dropping TOMORROW", "Coming up"])
            drops.main(date(2027, 1, 1))
        self.assertEqual(sent[2:], ["Dropping TOMORROW"])


    def test_category_news(self):
        tmp = Path(tempfile.mkdtemp())
        shutil.copy(bot.HERE / "config.json", tmp)
        (tmp / "mydrops.json").write_text("[]")
        feed = b"""<rss><channel>
<item><title>PS5 limited edition pre-orders open - Site A</title><link>https://x/1</link><pubDate>Tue, 29 Dec 2026 09:00:00 GMT</pubDate></item>
<item><title>PS5 limited edition pre-orders now open - Site B</title><link>https://x/2</link><pubDate>Tue, 29 Dec 2026 09:00:00 GMT</pubDate></item>
<item><title>Old limited thing - Site C</title><link>https://x/3</link><pubDate>Tue, 01 Dec 2026 09:00:00 GMT</pubDate></item></channel></rss>"""
        sent = []
        def fake(url, headers=None, data=None):
            if data: sent.append(json.loads(data)["embeds"][0]["title"]); return b""
            return feed if "news.google" in url else b"<rss><channel/></rss>"
        with mock.patch.object(bot, "HERE", tmp), mock.patch.object(bot, "http", fake), \
             mock.patch.dict(os.environ, {"DISCORD_WEBHOOK_URL": "h", "DISCORD_USER_ID": ""}):
            drops.main(date(2026, 12, 29))
            drops.main(date(2026, 12, 29))
        self.assertEqual(sent, ["PS5 limited edition pre-orders open"])


if __name__ == "__main__":
    unittest.main()
