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


# Longer explanations for drop pings.
MORE = {
    "limited": "It's described as limited. If fewer are made than people want, those who miss out may pay more than retail.",
    "numbered": "It's described as numbered, so the supply is fixed. Collectors often care about this.",
    "exclusive": "It's an exclusive, so fewer shops will stock it and some buyers won't be able to get it at retail.",
    "collab": "It's a collaboration, which can attract fans of both names and widen the pool of buyers.",
    "collaboration": "It's a collaboration, which can attract fans of both names and widen the pool of buyers.",
    "collector's": "It's a collector's edition. These appeal to fans who want extras and may search for one after it sells out.",
    "special edition": "It's a special edition, which may not be restocked once the first run has gone.",
    "anniversary": "It's tied to an anniversary, which tends to bring back older fans and collectors.",
    "gift with purchase": "It mentions a free gift with purchase. The gift itself can sometimes be sold separately.",
    "raffle": "It's being sold by raffle, which suggests the seller expects more demand than stock.",
    "sold out": "The story mentions selling out, a sign that demand has been ahead of supply.",
    "sells out": "The story mentions selling out, a sign that demand has been ahead of supply.",
    "retiring": "It's linked to retirement. Once shops stop restocking, the second-hand price can rise, often slowly.",
    "viral": "It's described as viral. Short bursts of demand can push resale up while shops are empty.",
}

BACKGROUND = {  # category -> (why people resell it, main thing to watch)
    "LEGO": ("LEGO has an active collector market, especially for sets that are hard to get or no longer made.", "Many sets are widely stocked for years, so a quick profit is far from certain."),
    "Pokemon": ("Pokemon cards have a large collector base, and popular sealed products can be hard to find at release.", "Reprints can bring prices back down."),
    "Topps": ("Sports and entertainment cards draw collectors, mainly for rare inserts and autographs.", "Value often depends on what is inside, which you can't know for a sealed box."),
    "Warhammer": ("Limited Warhammer boxes can be wanted by hobbyists who miss the first sale.", "Contents are sometimes sold separately later, which can cut demand for the box."),
    "Video games": ("Special edition consoles and games can be sought after when pre-orders close early.", "Extra pre-order waves can remove the premium."),
    "Trainers": ("Some trainer releases, especially collaborations, resell above retail.", "Many pairs sit at or below retail, and size makes a big difference."),
    "Vinyl": ("Numbered, signed and Record Store Day pressings can be sought after once they sell out.", "Most records resell for little, and represses can cut the price."),
    "Trading cards": ("Popular sealed card products can be hard to find at release.", "Reprints can bring prices back down."),
    "Toys": ("A toy that's in demand can sell above retail while shops are out of stock.", "Restocks and fading crazes can leave you with stock."),
}
TRAINER_WORDS = ["trainer", "trainers", "sneaker", "sneakers", "nike", "adidas", "puma", "jordan", "new balance", "asics", "mizuno", "reebok"]


NAMED = (("Pokemon", ["pokemon", "pokémon"]),
         ("Trading cards", ["magic: the gathering", "magic the gathering", "mtg", "lorcana",
                            "one piece card", "one piece tcg", "yu-gi-oh", "yugioh"]),
         ("LEGO", ["lego"]), ("Warhammer", ["warhammer"]))


def category_of(text, category):
    for name, words in NAMED:          # what the title says beats the shop's label
        if bot.has_word(text, words):
            return name
    if category in BACKGROUND:
        return category
    if category in ("Clickeez", "Slime Mart", "Trending"):
        return "Toys" if category != "Trending" else None
    for name, words in (("Trainers", TRAINER_WORDS), ("LEGO", ["lego"]), ("Pokemon", ["pokemon", "pokémon"]),
                        ("Warhammer", ["warhammer"]), ("Video games", ["ps5", "xbox", "nintendo", "switch 2"])):
        if bot.has_word(text, words):
            return name
    return None


def writeup(text, category, buy, risks):
    background = BACKGROUND.get(category_of(text, category))
    why = []
    for word, sentence in MORE.items():
        if bot.has_word(text, [word]) and sentence not in why:
            why.append(sentence)
    why = why[:3] or ["Nothing in the title suggests demand will beat supply, so treat this one with caution."]
    if background:
        why.append(background[0])
    wrong = ([background[1]] if background else []) + risks[:2]
    if not wrong:
        wrong = ["Resale demand is unproven until items actually sell."]
    check = ["Look at SOLD listings for similar past releases, not just asking prices.",
             "Check the UK retail price, release time and purchase limits."]
    if buy:
        check.append("Make sure the gap still covers postage, any fees and a price drop.")
    return ["\n**Why it might resell**\n" + " ".join(why),
            "\n**What could go wrong**\n" + " ".join(wrong),
            "\n**Before you buy**\n" + "\n".join(f"• {c}" for c in check)]


def price_in(text):
    """First price mentioned, as (amount, symbol)."""
    m = re.search(r"([£$€])\s?(\d[\d,]*(?:\.\d{1,2})?)", text or "")
    return (float(m[2].replace(",", "")), m[1]) if m else (None, "£")


def analyse(text, cfg, buy=None, symbol="£", prices=(), released=False, category="", brief=False):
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

    if brief:
        # Every drop is unreleased with no resale data, so don't count that against it.
        score -= (resale is None) + (not released)
        risks = [r for r in risks if not r.startswith(("No reliable", "Not confirmed"))]
    # "Low" is only possible when there is real price data behind it.
    rating = "🔴 High" if score >= 3 else "🟢 Low" if score <= -1 and resale and buy else "🟠 Medium"
    if brief:
        price = [lines[0]] if buy else []
        return price + [f"**Risk:** {rating}"] + writeup(text, category, buy, risks)
    lines.append(f"**Risk:** {rating}")
    lines.append("\n**Why it might work**\n" + "\n".join(f"• {w}" for w in why[:3] or
                 ["No strong sign of demand found. Research before buying."]))
    if risks:
        lines.append("\n**Watch out**\n" + "\n".join(f"• {r}" for r in risks[:3]))
    return lines
