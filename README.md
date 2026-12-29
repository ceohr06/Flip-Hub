# flipbot

Checks HotUKDeals about every 20 minutes, compares each price with eBay UK listings,
and pings you on Discord when the gap looks profitable.

## Setup

1. **Discord webhook.** In your server: channel settings > Integrations > Webhooks > New Webhook > Copy URL.
2. **Your user ID** (so it pings you). Settings > Advanced > turn on Developer Mode,
   then right-click your name > Copy User ID.
3. **eBay keys.** Join at https://developer.ebay.com and create a **Production** keyset.
   eBay asks you to deal with "marketplace account deletion" notifications before the keys work;
   this bot stores no eBay user data, so apply for the exemption. You need the App ID (client ID)
   and Cert ID (client secret).
4. **GitHub.** Create a **public** repository and upload these files, keeping the folders.
   The `.github` folder is hidden on some computers. If it doesn't upload, use
   Add file > Create new file, type `.github/workflows/flipbot.yml` and paste the contents in.
5. **Secrets.** Repository Settings > Secrets and variables > Actions. Add
   `EBAY_CLIENT_ID`, `EBAY_CLIENT_SECRET`, `DISCORD_WEBHOOK_URL`, `DISCORD_USER_ID`.
   Never paste these into a file: the repository is public.
6. Actions tab > flipbot > **Run workflow**. Open the run log: it should say how many
   deals it read and how many had a price.

## Drop alerts (new releases)

`drops.py` pings you up to 30 days ahead, the day before and on the day.
These need only the two Discord secrets, not eBay keys.

- **Your own list:** edit `mydrops.json` on GitHub. This is the reliable way:

      [
        {"name": "Item name", "date": "2027-01-15", "time": "8am", "price": "£49.99", "link": "https://..."}
      ]

  Only `name` and `date` (year-month-day) are required.
- **Automatic:** it reads news from Hypebeast (trainers), Brick Fanatics (LEGO) and
  Nintendo Life, and picks stories with a release date and words like "limited" or "collab".
  It can miss drops or misread dates, so check the story. Dates are often for the US.
- **Category news:** LEGO, Pokemon, Topps, Warhammer, video games, toys, Clickeez,
  Slime Mart and trending items are searched on Google News. Add or remove searches under
  `drops` > `searches` in `config.json`. News pings are leads, not confirmed drops.
- A drop alert is not a profit estimate. Plenty of limited items resell at or below retail.

## Tuning (config.json)

- Too few pings: lower `min_profit`, `min_roi_percent` or `min_comparables`.
- Bad matches: add words to `junk_listing_words` or `skip_words`.
- `seller_fee_percent` is a rough business-seller allowance. Set your real rate.

## Limits

- Resale figures come from what sellers are **asking**, not what items sold for.
  Always open the "Check SOLD prices" link first.
- Matching is by title, so variants (size, colour, storage) can be confused. This is worst for clothes.
- Delivery cost on the deal and on eBay listings is not counted.
- GitHub can run scheduled jobs late, and can switch them off in inactive repositories.
  If pings stop, check the Actions tab.
- In-game items are not covered.
