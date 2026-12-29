"""Turns what is known about an item into price lines, reasons and a risk rating.
Rule based: it only uses the headline, story summary and eBay asking prices."""
import re
import statistics

import bot

SIGNALS = {  # word found -> why it can help resale
    "limited": "It's described as limited, so supply may run short.",
    "numbered": "Numbered items have a fixed supply.",
    "exclusive": "It's an exclusive, so fewer shops will have it.",
    "collab": "Collaborations can pull in fans of both names.",
    "collaboration": "Collaborations can pull in fans of both names.",
    "collector's": "Collector editions appeal to buyers who missed out.",
    "special edition": "Special editions are often made in smaller numbers.",
    "anniversary": "Anniversary releases tend to draw collectors.",
    "gift with purchase": "A time-limited free gift can have its own resale value.",
    "raffle": "Raffle entry suggests demand is expected to beat supply.",
    "sold out": "The story mentions it selling out.",
    "sells out": "The story mentions it selling out.",
    "retiring": "Retired products stop being restocked.",
    "viral": "It's getting attention right now.",
}


def price_in(text):
    """First price mentioned, as (amount, symbol)."""
    m = re.search(r"([£$€])\s?(\d[\d,]*(?:\.\d{1,2})?)", text or "")
    return (float(m[2].replace(",", "")), m[1]) if m else (None, "£")


def analyse(text, cfg, buy=None, symbol="£", prices=(), released=False, category=""):
    lines, why, risks, score = [], [], [], 0
    lines.append(f"**Estimated price:** {symbol}{buy:,.2f}" + ("" if released else " (from the story)")
                 if buy else "**Estimated price:** not stated")
    for word, reason in SIGNALS.items():
        if bot.has_word(text, [word]) and reason not in why:
            why.append(reason)

    resale = None
    if len(prices) >= cfg["min_comparables"]:
        lower = statistics.quantiles(prices, n=4)[0]
        resale = lower * (1 - cfg["asking_price_haircut_percent"] / 100)
        lines.append(f"**Estimated resale:** £{resale:,.2f} (from {len(prices)} asking prices)")
        if buy and symbol == "£":
            profit = resale * (1 - cfg["seller_fee_percent"] / 100) - cfg["outbound_postage"] - buy
            lines.append(f"**Estimated profit:** £{profit:,.2f} after fees and postage")
            if profit >= cfg["min_profit"] and profit / buy >= 0.4:
                why.append("Asking prices are well above the buy price.")
                score -= 2
            elif profit < cfg["min_profit"]:
                risks.append("The margin looks too small or negative.")
                score += 3
    else:
        lines.append("**Estimated resale:** not enough eBay data yet")
        risks.append("No reliable resale figure.")
        score += 1

    if not released:
        risks.append("Not confirmed as released; price, date and stock can change.")
        score += 1
    if not buy:
        risks.append("No price found, so profit can't be worked out.")
        score += 1
    elif buy > 150:
        risks.append("A lot of money tied up if it doesn't sell.")
        score += 1
    if symbol != "£" or bot.has_word(text, ["amazon.com", "us exclusive", "japan exclusive"]):
        risks.append("May be an overseas release or price; check you can buy it in the UK.")
        score += 1
    if category in ("Toys", "Clickeez", "Slime Mart", "Trending"):
        risks.append("Crazes can fade quickly.")
        score += 1
    if any(bot.has_word(text, [w]) for w in ("limited", "numbered", "exclusive", "raffle")):
        score -= 1

    # "Low" is only possible when there is real price data behind it.
    rating = "🔴 High" if score >= 3 else "🟢 Low" if score <= -1 and resale and buy else "🟠 Medium"
    lines.append(f"**Risk:** {rating}")
    lines.append("\n**Why it might work**\n" + "\n".join(f"• {w}" for w in why[:3] or
                 ["No strong sign of demand found. Research before buying."]))
    if risks:
        lines.append("\n**Watch out**\n" + "\n".join(f"• {r}" for r in risks[:3]))
    return lines
