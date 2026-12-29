"""Pings Discord about upcoming releases that might resell."""
import html, json, os, re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus, urlencode
from zoneinfo import ZoneInfo

import bot
from analyse import analyse, price_in

MONTHS = ["january", "february", "march", "april", "may", "june", "july",
          "august", "september", "october", "november", "december"]
MONTH = "(?:" + "|".join(f"{m[:3]}(?:{m[3:]})?" if len(m) > 3 else m for m in MONTHS) + r")\.?"
DATE = re.compile(rf"\b(?:({MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?|(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({MONTH}))(?!\w)(?:,?\s+(20\d\d))?", re.I)
# A date only counts if release wording appears shortly before it.
CUE = re.compile(r"\b(release[sd]?|releasing|launch(?:es|ing)?|drop(?:s|ping)?|arriv(?:es|ing)|available|on sale|pre-?orders?)\b", re.I)


def find_date(text, published):
    for m in DATE.finditer(text):
        if not CUE.search(text[max(0, m.start() - 80):m.start()]):
            continue
        month = (m[1] or m[4])[:3].lower()
        month = next(i for i, name in enumerate(MONTHS, 1) if name.startswith(month))
        try:
            d = date(int(m[5] or published.year), month, int(m[2] or m[3]))
            if not m[5] and d < published - timedelta(days=60):
                d = d.replace(year=d.year + 1)
        except ValueError:
            continue
        return d
    return None


def parse_news(xml, today, cfg, match_all=False, need_date=True):
    found = []
    for item in ET.fromstring(xml).iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        body = html.unescape(re.sub(r"<[^>]+>", " ", item.findtext("description") or ""))
        text = f"{title}. {body}"
        try:
            published = parsedate_to_datetime(item.findtext("pubDate")).date()
        except (TypeError, ValueError):
            published = today
        d = find_date(text, published)
        if title and link and (d or not need_date) and (match_all or bot.has_word(text, cfg["hype_words"])):
            found.append({"name": title, "link": link, "date": d.isoformat() if d else None,
                          "published": published.isoformat(), "text": text[:600]})
    return found


def search_news(today, cfg):
    """Releases with a date, from the category searches."""
    dated = {}
    for label, query in cfg["searches"].items():
        url = ("https://news.google.com/rss/search?q=" + quote_plus(query + " when:7d")
               + "&hl=en-GB&gl=GB&ceid=GB:en")
        try:
            found = parse_news(bot.http(url), today, cfg, label in cfg["always_match"], need_date=False)
        except Exception as e:
            print(f"Search failed for {label}: {e}")
            continue
        print(f"{label}: {len(found)} matching stories")
        for item in found:
            # Drop the " - Publisher" ending that Google News adds.
            item["name"] = item["name"].rsplit(" - ", 1)[0]
            item["category"] = label
            if bot.has_word(item["name"], cfg["news_skip_words"]):
                continue
            if item["date"] and 0 <= (date.fromisoformat(item["date"]) - today).days <= cfg["days_ahead"]:
                dated[item["link"]] = item
    return dated


def details(item):
    cfg = json.loads((bot.HERE / "config.json").read_text())
    text = item.get("text") or item["name"]
    amount, symbol = price_in(item.get("price") or text)
    if amount is None and item.get("price"):
        amount, symbol = price_in("£" + item["price"])
    return analyse(text, cfg, amount, symbol, category=item.get("category", ""), brief=True)


def send(content, drop, lines):
    user = os.environ.get("DISCORD_USER_ID", "").strip()
    embed = {"title": drop["name"][:250], "description": "\n".join(lines)}
    if drop.get("link", "").startswith("http"):
        embed["url"] = drop["link"]
    payload = {"content": (f"<@{user}> " if user else "") + content, "embeds": [embed],
               "allowed_mentions": {"parse": [], "users": [user] if user else []}}
    bot.http(os.environ["DISCORD_WEBHOOK_URL"], {"Content-Type": "application/json"},
             json.dumps(payload).encode())


def due(drop, pinged, today, days_ahead):
    """Which ping, if any, this drop needs now."""
    left = (date.fromisoformat(drop["date"]) - today).days
    if left < 0 or left > days_ahead:
        return None
    stage = "today" if left == 0 else "tomorrow" if left == 1 else "heads-up"
    return None if stage in pinged else stage


def ping(drop, stage):
    d = date.fromisoformat(drop["date"])
    when = {"today": "Dropping TODAY", "tomorrow": "Dropping TOMORROW", "heads-up": "Coming up"}[stage]
    query = bot.search_terms(drop["name"])
    listings = "https://www.ebay.co.uk/sch/i.html?" + urlencode({"_nkw": query})
    lines = [f"Date: **{d:%a %d %B %Y}** {drop.get('time', '')}"]
    lines += details(drop)
    lines.append(f"\n[See what people are already asking on eBay]({listings})")
    send(f"{when}: {drop['category']}" if drop.get("category") else when, drop, lines)


def main(today=None):
    today = today or datetime.now(ZoneInfo("Europe/London")).date()
    cfg = json.loads((bot.HERE / "config.json").read_text())["drops"]
    state_file = bot.HERE / "drops_state.json"
    state = json.loads(state_file.read_text()) if state_file.exists() else {}

    drops = {}
    for url in cfg["feeds"]:
        try:
            found = parse_news(bot.http(url), today, cfg)
            print(f"{url}: {len(found)} dated releases")
            drops.update({d["link"]: d for d in found})
        except Exception as e:
            print(f"Feed failed {url}: {e}")
    drops.update(search_news(today, cfg))
    # Your own list is added last and is not subject to the alert cap.
    mine = {}
    for d in json.loads((bot.HERE / "mydrops.json").read_text()):
        try:
            date.fromisoformat(d["date"])
            mine[f"mine:{d['name']}"] = d
        except (KeyError, ValueError):
            print(f"Ignored bad entry in mydrops.json: {d}")

    sent = 0
    for key, drop in [*mine.items(), *drops.items()]:
        record = state.get(key, {"pinged": []})
        stage = due(drop, record["pinged"], today, cfg["days_ahead"])
        if not stage or (key not in mine and sent >= cfg["max_alerts_per_run"]):
            continue
        try:
            ping(drop, stage)
        except Exception as e:
            print(f"Ping failed for {drop['name']}: {e}")
            continue
        state[key] = {"pinged": record["pinged"] + [stage], "drop": drop}
        sent += key not in mine

    # Reminders still fire after a story has dropped out of its feed.
    for key, record in state.items():
        if key in drops or key.startswith("mine:"):
            continue
        stage = due(record["drop"], record["pinged"], today, 1)
        if stage:
            try:
                ping(record["drop"], stage)
                record["pinged"].append(stage)
            except Exception as e:
                print(f"Ping failed: {e}")

    state = {k: v for k, v in state.items() if v["drop"]["date"] >= today.isoformat()}
    state_file.write_text(json.dumps(state, indent=1, sort_keys=True))


if __name__ == "__main__":
    main()
