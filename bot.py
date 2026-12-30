"""Pings Discord when a retail deal looks cheaper than eBay UK resale prices."""
import base64, json, os, re, statistics, sys, time
import urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).parent
UA = "flipbot/1.0 (personal deal alerts)"


def http(url, headers=None, data=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def money(text):
    m = re.search(r"£\s?(\d[\d,]*(?:\.\d{1,2})?)", text or "")
    return float(m.group(1).replace(",", "")) if m else None


def has_word(text, words):
    return any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text, re.I) for w in words)


def parse_feed(xml):
    deals = []
    for item in ET.fromstring(xml).iter("item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        price, shop = None, ""
        for child in item:
            if child.tag.split("}")[-1] == "merchant":
                price = money(child.get("price"))
                shop = child.get("name", "")
        if price is None:
            price = money(title)
        if title and link:
            deals.append({"id": item.findtext("guid") or link, "title": title,
                          "link": link, "price": price, "shop": shop,
                          "text": f"{title} {item.findtext('description') or ''}"})
    return deals


def search_terms(title):
    t = re.sub(r"^\s*\d+°\s*-?\s*", "", title)          # temperature prefix
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", t)          # bracketed notes
    t = re.split(r"\s@\s| - £| \+ | / |\bwith code\b|\bfree (?:c&c|delivery|collection)\b", t, flags=re.I)[0]
    t = re.sub(r"£\s?[\d,.]+", " ", t)
    t = re.sub(r"[^\w\s\-.']", " ", t)
    return " ".join(t.split()[:8])


def tokens(text):
    stop = {"the", "a", "an", "and", "for", "with", "of", "in", "new", "uk"}
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in stop}


def is_match(query, listing, junk):
    q, l = tokens(query), tokens(listing)
    numbers = {w for w in q if any(c.isdigit() for c in w)}   # model numbers, sizes
    if not q or not numbers <= l:
        return False
    if any(has_word(listing, [w]) and not has_word(query, [w]) for w in junk):
        return False
    return len(q & l) / len(q) >= 0.7


def ebay_token():
    pair = f"{os.environ['EBAY_CLIENT_ID']}:{os.environ['EBAY_CLIENT_SECRET']}"
    body = urllib.parse.urlencode({"grant_type": "client_credentials",
                                   "scope": "https://api.ebay.com/oauth/api_scope"}).encode()
    return json.loads(http("https://api.ebay.com/identity/v1/oauth2/token",
                           {"Authorization": "Basic " + base64.b64encode(pair.encode()).decode(),
                            "Content-Type": "application/x-www-form-urlencoded"}, body))["access_token"]


def ebay_prices(token, query, junk):
    params = urllib.parse.urlencode({"q": query, "limit": 50,
                                     "filter": "buyingOptions:{FIXED_PRICE},conditions:{NEW},itemLocationCountry:GB"})
    data = json.loads(http("https://api.ebay.com/buy/browse/v1/item_summary/search?" + params,
                           {"Authorization": f"Bearer {token}", "X-EBAY-C-MARKETPLACE-ID": "EBAY_GB"}))
    prices = []
    for item in data.get("itemSummaries", []):
        p = item.get("price", {})
        if p.get("currency") == "GBP" and is_match(query, item.get("title", ""), junk):
            prices.append(float(p["value"]))
    return sorted(prices)


def evaluate(buy, prices, cfg):
    """Returns a result dict, or None if it isn't worth a ping."""
    if len(prices) < cfg["min_comparables"]:
        return None
    lower_quartile = statistics.quantiles(prices, n=4)[0]
    sell = lower_quartile * (1 - cfg["asking_price_haircut_percent"] / 100)
    profit = sell * (1 - cfg["seller_fee_percent"] / 100) - cfg["outbound_postage"] - buy
    roi = profit / buy * 100
    if profit < cfg["min_profit"] or roi < cfg["min_roi_percent"]:
        return None
    return {"sell": sell, "profit": profit, "roi": roi, "count": len(prices)}


def ping(deal, query, res, details):
    sold = "https://www.ebay.co.uk/sch/i.html?" + urllib.parse.urlencode(
        {"_nkw": query, "LH_Sold": 1, "LH_Complete": 1})
    user = os.environ.get("DISCORD_USER_ID", "").strip()
    payload = {
        "content": (f"<@{user}> " if user else "") + f"Possible flip: about £{res['profit']:.0f} profit",
        "allowed_mentions": {"parse": [], "users": [user] if user else []},
        "embeds": [{
            "title": deal["title"][:250], "url": deal["link"],
            "description": "\n".join([f"Shop: {deal['shop'] or 'see deal'}", *details,
                                      f"\n[Check SOLD prices before buying]({sold})"])}]}
    http(os.environ["DISCORD_WEBHOOK_URL"], {"Content-Type": "application/json"},
         json.dumps(payload).encode())


def main():
    if not os.environ.get("EBAY_CLIENT_ID"):
        print("No eBay keys, so discount checking is off")
        return
    cfg = json.loads((HERE / "config.json").read_text())
    seen_file = HERE / "seen.json"
    seen = json.loads(seen_file.read_text()) if seen_file.exists() else []
    known, sent, errors = set(seen), 0, 0

    deals, feeds_ok = {}, 0
    for url in cfg["feeds"]:
        try:
            found = parse_feed(http(url))
            print(f"{url}: {len(found)} deals, {sum(d['price'] is not None for d in found)} with a price")
            feeds_ok += bool(found)
            deals.update({d["id"]: d for d in found})
        except Exception as e:
            print(f"Feed failed {url}: {e}")
    if not feeds_ok:
        sys.exit("No deals read from any feed")

    token = ebay_token()
    for deal in deals.values():
        if sent >= cfg["max_alerts_per_run"]:
            break
        if deal["id"] in known:
            continue
        query = search_terms(deal["title"])
        price = deal["price"]
        if price and 0 < price <= cfg["max_buy_price"] and not has_word(deal["title"], cfg["skip_words"]):
            try:
                prices = ebay_prices(token, query, cfg["junk_listing_words"])
                res = evaluate(price, prices, cfg)
                if res:
                    from analyse import analyse
                    ping(deal, query, res, analyse(deal["title"], cfg, price, "£", prices, released=True))
                    sent += 1
                    time.sleep(1)
            except Exception as e:
                print(f"Skipped for now '{query}': {e}")
                errors += 1
                continue          # not marked seen, so it is retried
        seen.append(deal["id"])

    seen_file.write_text(json.dumps(seen[-3000:]))
    print(f"Sent {sent} alerts, {errors} errors")
    if errors and not sent:
        sys.exit(1)


if __name__ == "__main__":
    main()
