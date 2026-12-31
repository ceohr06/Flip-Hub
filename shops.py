"""Neat Discord cards, shop product feeds, deal keywords and pre-order news."""
import json, os, re, time
from datetime import datetime
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo

import bot
from analyse import analyse, price_in


def config():
    return json.loads((bot.HERE / "config.json").read_text())


def was_price(text):
    """The earlier or recommended price, if the post states one."""
    m = re.search(r"\b(?:was|rrp|reduced from|down from)\b[\s:]*(?:of\s*)?£\s?(\d[\d,]*(?:\.\d{1,2})?)", text or "", re.I)
    return float(m[1].replace(",", "")) if m else None


def rough_profit(price, was=None):
    """Returns (profit, explanation), worked from stated prices, not sales data."""
    cfg = config()
    keep, post = 1 - cfg["seller_fee_percent"] / 100, cfg["outbound_postage"]
    even = (price + post) / keep
    if was and was > price:
        sell = was * 0.9
        profit = sell * keep - post - price
        return profit, (f"**£{profit:,.2f}** if it sells for £{sell:,.2f} (10% under the earlier price)\n"
                        f"Break-even: sell for £{even:,.2f}\n_Not sales data. Check sold prices._")
    target = (price + post + cfg["min_profit"]) / keep
    return None, (f"To make £{cfg['min_profit']} you'd need to sell for **£{target:,.2f}** "
                  f"({target / price * 100 - 100:.0f}% over this price)\n"
                  f"Break-even: sell for £{even:,.2f}\n_Check sold prices to see if that's realistic._")


def worth_it(price):
    """False if making the minimum profit would need too big a markup."""
    cfg = config()
    if not price:
        return False
    target = (price + cfg["outbound_postage"] + cfg["min_profit"]) / (1 - cfg["seller_fee_percent"] / 100)
    return target <= price * (1 + cfg["max_markup_needed_percent"] / 100)


def card(heading, title, link, text, info=(), price=None, symbol="£", image="", category="", released=False, was=None):
    """Send one card. Only fields that are actually known are shown."""
    lines = analyse(text, config(), price, symbol, released=released, category=category, brief=True)
    fields = []
    if price:
        fields.append(("💰 Price", f"{symbol}{price:,.2f}"))
    fields += [(k, v) for k, v in info if v]
    if price and symbol == "£":
        if was and was > price:
            fields.append(("🏷️ Discount", f"Was £{was:,.2f}, {100 - price / was * 100:.0f}% off"))
        fields.append(("💵 Rough profit", rough_profit(price, was)[1]))
    else:
        fields.append(("💵 Rough profit", "No UK price yet, so it can't be worked out."))
    for line in lines:
        if line.startswith("**Risk:**"):
            fields.append(("⚠️ Risk", line.split("** ", 1)[1]))
        elif line.startswith("\n**"):
            name, body = line.strip().split("**\n", 1)
            fields.append(("📈 " + name[2:] if "resell" in name else name[2:], body))
    sold = "https://www.ebay.co.uk/sch/i.html?" + urlencode(
        {"_nkw": bot.search_terms(title), "LH_Sold": 1, "LH_Complete": 1})
    links = f"[Check eBay sold prices]({sold})"
    if link.startswith("http"):
        links = f"[View product]({link}) • " + links
    fields.append(("🔗 Links", links))
    stamp = datetime.now(ZoneInfo("Europe/London")).strftime("%d/%m/%Y, %H:%M")
    embed = {"title": f"🇬🇧 {title}"[:250], "color": 0x1DA1F2,
             "fields": [{"name": k, "value": str(v)[:1020]} for k, v in fields],
             "footer": {"text": f"Flip Hub | {stamp}"}}
    if link.startswith("http"):
        embed["url"] = link
    if image:
        embed["thumbnail"] = {"url": "https:" + image if image.startswith("//") else image}
    user = os.environ.get("DISCORD_USER_ID", "").strip()
    payload = {"content": (f"<@{user}> " if user else "") + heading, "embeds": [embed],
               "allowed_mentions": {"parse": [], "users": [user] if user else []}}
    bot.http(os.environ["DISCORD_WEBHOOK_URL"], {"Content-Type": "application/json"},
             json.dumps(payload).encode())
    time.sleep(1.2)          # stay under Discord's rate limit


def shop_products(source):
    """Products from a Shopify shop's public .oembed feed."""
    parts = urlsplit(source["url"])
    found = []
    for page in range(1, source.get("pages", 2) + 1):
        data = json.loads(bot.http(f"{source['url']}?page={page}"))
        products = data.get("products") or []
        for p in products:
            offers = p.get("offers") or []
            if not offers or offers[0].get("currency_code") != "GBP":
                continue
            offer = next((o for o in offers if o.get("in_stock")), offers[0])
            found.append({"id": p["product_id"], "title": p["title"], "price": float(offer["price"]),
                          "sku": offer.get("sku") or "", "stock": bool(offer.get("in_stock")),
                          "image": p.get("thumbnail_url") or "",
                          "link": f"{parts.scheme}://{parts.netloc}/products/{p['product_id']}"})
        if not products:
            break
    return found


def run_shops(cfg, state):
    shops = state.setdefault("shops", {})
    sent = 0
    for source in cfg["shops"]:
        try:
            products = shop_products(source)
        except Exception as e:
            print(f"SHOP FAILED {source['name']}: {e}")
            continue
        print(f"{source['name']}: {len(products)} products read")
        first_time = source["url"] not in shops
        known = shops.setdefault(source["url"], {})
        here = 0
        for p in products:
            old = known.get(p["id"])
            before, old_price = old if old else (None, None)
            cheaper = bool(p["stock"] and old_price and p["price"] <= old_price * 0.85
                           and rough_profit(p["price"], old_price)[0] >= cfg["min_profit"])
            wanted = not source.get("keywords") or bot.has_word(p["title"], source["keywords"])
            news = wanted and p["stock"] and (cheaper or worth_it(p["price"])) and (before is not True or cheaper) and not bot.has_word(p["title"], cfg["shop_skip_words"])
            limit = 3 if first_time else cfg["max_per_shop"]
            if news and here < limit and sent < cfg["max_shop_pings"]:
                heading = "Price drop" if cheaper else "Restock" if before is False else "New listing"
                try:
                    card(f"{heading}: {source['name']}", p["title"], p["link"], p["title"],
                         [("📊 Stock", "In stock or open to order (when checked)"),
                          ("🏬 Retailer", source["name"]), ("🏷️ SKU", p["sku"])],
                         price=p["price"], image=p["image"], category=source.get("category", ""),
                         released=True, was=old_price if cheaper else None)
                except Exception as e:
                    print(f"Ping failed: {e}")
                    continue
                here += 1
                sent += 1
            elif news and not first_time:
                continue          # over the limit: leave it for the next run
            known[p["id"]] = [p["stock"], p["price"]]


def run_deals(cfg, state):
    """HotUKDeals posts about collectables, whichever shop they're at."""
    seen = state.setdefault("deals", [])
    sent = 0
    for url in cfg["feeds"]:
        try:
            deals = bot.parse_feed(bot.http(url))
        except Exception as e:
            print(f"DEAL FEED FAILED {url}: {e}")
            continue
        print(f"{url}: {len(deals)} deals read")
        for d in deals:
            if d["id"] in seen or sent >= cfg["max_deal_pings"]:
                continue
            price, was = d["price"], was_price(d["text"])
            profit = rough_profit(price, was)[0] if price and was and was > price else 0
            discounted = profit >= cfg["min_profit"] and profit / price >= cfg["min_roi_percent"] / 100
            wanted = bot.has_word(d["title"], cfg["deal_words"]) or (
                bot.has_word(d["shop"], cfg["watch_retailers"])
                and bot.has_word(d["title"], cfg["retailer_words"]))
            if (discounted or (wanted and worth_it(price))) and not bot.has_word(d["title"], cfg["deal_skip_words"]):
                try:
                    card("Discount flip" if discounted else "Deal or pre-order spotted", d["title"], d["link"],
                         d["title"], [("🏬 Retailer", d["shop"])], price=price, released=True,
                         was=was if discounted else None)
                except Exception as e:
                    print(f"Ping failed: {e}")
                    continue
                sent += 1
            seen.append(d["id"])
    del seen[:-2000]


def similar(a, b):
    a, b = bot.tokens(a), bot.tokens(b)
    return bool(a and b) and len(a & b) / min(len(a), len(b)) >= 0.6


def run_alerts(cfg, state, today):
    """Recent pre-order, restock and raffle stories, dated or not."""
    import drops
    seen = state.setdefault("news", [])
    seen[:] = [s for s in seen if (today - today.fromisoformat(s[1])).days <= 14]
    sent = 0
    for label, query in cfg["alerts"].items():
        url = ("https://news.google.com/rss/search?" +
               urlencode({"q": query + " when:2d", "hl": "en-GB", "gl": "GB", "ceid": "GB:en"}))
        try:
            found = drops.parse_news(bot.http(url), today, cfg["drops"], need_date=False)
        except Exception as e:
            print(f"ALERT SEARCH FAILED {label}: {e}")
            continue
        for item in found:
            name = item["name"].rsplit(" - ", 1)[0]
            if (sent >= cfg["max_alert_pings"]
                    or not bot.has_word(name, cfg["alert_words"])
                    or bot.has_word(name, cfg["drops"]["news_skip_words"])
                    or (today - today.fromisoformat(item["published"])).days > 2
                    or any(similar(name, s[0]) for s in seen)):
                continue
            amount, symbol = price_in(name)
            try:
                card(f"Heads-up: {label}", name, item["link"], name,
                     [("📰 Source", "News story. Check stock and dates before acting.")],
                     price=amount, symbol=symbol)
            except Exception as e:
                print(f"Ping failed: {e}")
                continue
            seen.append([name, today.isoformat()])
            sent += 1
            break                 # one per category per run


def upcoming(today, days):
    """Everything known to be dropping soon, from all the lists."""
    items = []
    for name in ("mydrops.json", "calendar.json"):
        path = bot.HERE / name
        items += json.loads(path.read_text()) if path.exists() else []
    path = bot.HERE / "drops_state.json"
    if path.exists():
        import drops
        rules = config()["drops"]
        news_on = rules["feeds"] or rules["searches"]
        items += [r["drop"] for key, r in json.loads(path.read_text()).items()
                  if key.startswith("mine:") or (news_on and drops.relevant(r["drop"], rules))]
    found = {}
    for d in items:
        try:
            left = (today.fromisoformat(d["date"]) - today).days
        except (KeyError, ValueError):
            continue
        if 0 <= left <= days:
            found[(d["date"], d["name"].lower())] = d
    return [found[k] for k in sorted(found)]


def summary(cfg, state, today, hour):
    """One message a day, on the first run after the chosen hour."""
    if hour < cfg["summary_hour"] or state.get("summary") == today.isoformat():
        return
    text, shown, items = "", 0, upcoming(today, cfg["summary_days"])
    for d in items:
        day = today.fromisoformat(d["date"])
        name = d["name"][:90].replace("[", "(").replace("]", ")")
        if d.get("link", "").startswith("http"):
            name = f"[{name}]({d['link']})"
        line = f"**{day:%a %d %b}** {d.get('time', '')} {name}\n"
        if len(text) + len(line) > 3800:
            break
        text, shown = text + line, shown + 1
    if shown < len(items):
        text += f"…and {len(items) - shown} more"
    payload = {"content": "☀️ Daily summary", "allowed_mentions": {"parse": []},
               "embeds": [{"title": f"Dropping in the next {cfg['summary_days']} days", "color": 0x1DA1F2,
                           "description": text or "Nothing on the lists yet."}]}
    bot.http(os.environ["DISCORD_WEBHOOK_URL"], {"Content-Type": "application/json"},
             json.dumps(payload).encode())
    state["summary"] = today.isoformat()


def run(today):
    cfg = config()
    path = bot.HERE / "news_state.json"      # the workflow already saves this file
    state = json.loads(path.read_text()) if path.exists() else {}
    if isinstance(state, list):
        state = {"news": state}
    try:
        run_shops(cfg, state)
        run_deals(cfg, state)
        run_alerts(cfg, state, today)
        summary(cfg, state, today, datetime.now(ZoneInfo("Europe/London")).hour)
    finally:
        path.write_text(json.dumps(state, indent=0))
