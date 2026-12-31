"""Neat Discord cards, shop product feeds, deal keywords and pre-order news."""
import json, os, re, time
from datetime import datetime
from urllib.parse import urlencode, urlsplit
from zoneinfo import ZoneInfo

import bot
from analyse import BACKGROUND, SIGNALS, category_of, price_in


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


TAGS = {"New listing": "🆕 JUST LISTED", "Restock": "🔁 RESTOCK", "Price drop": "⬇️ PRICE DROP",
        "Discount flip": "⬇️ DISCOUNT", "Deal or pre-order spotted": "🔎 SPOTTED",
        "Dropping TODAY": "🔥 DROPPING TODAY", "Dropping TOMORROW": "⏰ DROPPING TOMORROW",
        "Coming up": "📢 DROP SOON"}


def resale_range(price, was=None, resale=""):
    """(low, high, confidence), or None when there is nothing to base a figure on."""
    given = [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", resale or "")]
    if given:
        return min(given), max(given), "From your list"
    if was and price and was > price:
        return was * 0.8, was * 0.9, "Low (from earlier price)"
    return None


def pounds(n):
    text = f"{abs(n):,.0f}" if abs(n - round(n)) < 0.005 else f"{abs(n):,.2f}"
    return f"{'-' if n < -0.5 else ''}£{text}"


def risk_score(text, price, symbol, category, profit):
    """1 (safer) to 10 (riskier). A rule of thumb, not a measurement."""
    score = 6
    score -= any(bot.has_word(text, [w]) for w in ("limited", "numbered", "exclusive", "raffle"))
    score += bool(price and price > 150) + (not price) + (symbol != "£")
    score += category in ("Toys", "Clickeez", "Slime Mart")
    if profit:
        score += -2 if profit[0] >= config()["min_profit"] else 2 if profit[1] < 0 else 0
    return max(1, min(10, score))


def card(heading, title, link, text, info=(), price=None, symbol="£", image="", category="",
         released=False, was=None, resale="",
         when="", basis="", estimate=False):
    """Send one card."""
    cfg = config()
    info = {k.split(" ", 1)[-1]: str(v).strip() for k, v in info if v}
    tag, _, source = heading.partition(": ")
    source = info.get("Retailer") or source or category or "Flip Hub"
    kind = category_of(text, category)
    keep, post = 1 - cfg["seller_fee_percent"] / 100, cfg["outbound_postage"]
    sterling = bool(price) and symbol == "£"
    found = resale_range(price, was, resale) if sterling else None
    profit = None
    if found:
        profit = (found[0] * keep - post - price, found[1] * keep - post - price)

    retail = (f"~{pounds(price)}" if estimate else f"{symbol}{price:,.2f}") if price else "Not stated"
    if was and price and was > price:
        retail += f" (was £{was:,.2f})"
    if found:
        low, high, confidence = found
        if basis:
            confidence = "Low (rough guess)"
        sell = pounds(low) if low == high else f"{pounds(low)} to {pounds(high)}"
        gain = (pounds(profit[0]) if low == high else f"{pounds(profit[0])} to {pounds(profit[1])}") + " each"
        verdict = ("🟡 Could be good, check prices first" if confidence.startswith("Low") and profit[0] >= cfg["min_profit"]
                   else "🟢 Good margin if it sells" if profit[0] >= cfg["min_profit"]
                   else "🟠 Small profit or risky" if profit[1] >= 0 else "🔴 Likely a loss")
    else:
        sell, confidence, verdict = "Unknown", "None (no sales data)", "⚪ Check sold prices first"
        gain = "Unknown"
        if sterling:
            target = (price + post + cfg["min_profit"]) / keep
            gain = f"Sell for {pounds(target)}+ to make £{cfg['min_profit']}"

    made = re.search(r"(?:limited to|only|edition of)\s+(\d[\d,]*)", text or "", re.I)
    stock = f"{made[1]} made" if made else info.get("Stock", "")

    fields = [("⏰ When", when, False)] if when else []
    fields += [("💷 Est. retail" if estimate or not released else "💷 Retail", retail, True), ("📈 Est. resell", sell, True), ("💰 Est. profit", gain, True),
              ("⚠️ Risk", f"{risk_score(text, price, symbol, category, profit)}/10", True),
              ("🎯 Price confidence", confidence, True)]
    if stock:
        fields.append(("🔢 Stock / limit", stock, True))

    background = BACKGROUND.get(kind)
    notes = [next((why for word, why in SIGNALS.items() if bot.has_word(text, [word])), ""),
             background[1] if background else "", info.get("Note", "")]
    if basis:
        notes = [info.get("Note", ""), basis]
    if sterling:
        notes.append(f"Profit is after {cfg['seller_fee_percent']}% fees and £{post} postage.")
    fields.append(("🏷️ Verdict", verdict, False))
    fields.append(("📝 Notes", " ".join(n.rstrip(".") + "." for n in notes if n) or "Check demand before buying.", False))

    q = {"q": bot.search_terms(title)}
    links = [("eBay live", "https://www.ebay.co.uk/sch/i.html?" + urlencode({"_nkw": q["q"]})),
             ("eBay sold", "https://www.ebay.co.uk/sch/i.html?" + urlencode({"_nkw": q["q"], "LH_Sold": 1, "LH_Complete": 1})),
             ("Vinted", "https://www.vinted.co.uk/catalog?" + urlencode({"search_text": q["q"]})),
             ("Google", "https://www.google.com/search?" + urlencode(q))]
    if link.startswith("http"):
        links.insert(0, ("Buy / view", link))
    fields.append(("🔗 Links", " | ".join(f"[{n}]({u})" for n, u in links), False))

    colour = {"🟢": 0x2ECC71, "🟠": 0xE67E22, "🟡": 0xF1C40F, "🔴": 0xE74C3C}.get(verdict[0], 0x95A5A6)
    embed = {"author": {"name": source[:250]}, "title": f"{TAGS.get(tag, tag)}: {title}"[:250], "color": colour,
             "fields": [{"name": k, "value": str(v)[:1020], "inline": i} for k, v, i in fields],
             "footer": {"text": "Flip Hub"}, "timestamp": datetime.now(ZoneInfo("Europe/London")).isoformat()}
    if link.startswith("http"):
        embed["url"] = link
    if image:        # bottom of the card: a corner thumbnail would squash the three columns
        embed["image"] = {"url": "https:" + image if image.startswith("//") else image}
    user = os.environ.get("DISCORD_USER_ID", "").strip()
    payload = {"content": f"<@{user}>" if user else "", "embeds": [embed],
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
            news = wanted and p["stock"] and (cheaper or source.get("any_price") or worth_it(p["price"])) and (before is not True or cheaper) and not bot.has_word(p["title"], cfg["shop_skip_words"])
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
    for url in cfg.get("deal_feeds", []):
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


def run_finds(state):
    """Finds saved to finds.json by the Claude shop check."""
    path = bot.HERE / "finds.json"
    try:
        finds = json.loads(path.read_text()) if path.exists() else []
    except ValueError as e:
        print(f"finds.json could not be read: {e}")
        return
    seen = state.setdefault("finds", [])
    sent = 0
    for f in finds:
        try:
            link, title, shop = str(f["link"]), str(f["title"]), str(f["shop"])
            price = float(f["price"]) if f.get("price") else None
        except (KeyError, TypeError, ValueError):
            print(f"Ignored bad entry in finds.json: {f}")
            continue
        key = f"{link}|{title.lower()}"
        if key in seen or not link.startswith("https://") or sent >= 5:
            continue
        note, evidence = str(f.get("note", "")), str(f.get("evidence", ""))
        try:
            card(f"Deal or pre-order spotted: {shop}", title, link, title, [("📝 Note", note)],
                 price=price, released=True, resale=str(f.get("resale", "")), basis=evidence)
        except Exception as e:
            print(f"Ping failed: {e}")
            continue
        seen.append(key)
        sent += 1
    print(f"finds.json: {len(finds)} listed, {sent} sent")
    del seen[:-1000]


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
        run_finds(state)
        summary(cfg, state, today, datetime.now(ZoneInfo("Europe/London")).hour)
    finally:
        path.write_text(json.dumps(state, indent=0))
