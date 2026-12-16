"""Feed fetching and tagging for Daily Headlines (shared logic from the desktop app, without its local server)."""
import html
import random
import re
import socket
import time
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qs, urlsplit

PER_SOURCE = 12          # headlines per publication
ARCHIVE_PER_SOURCE = 5   # random archive articles per publication
ARCHIVE_YEARS = 5
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0 Safari/537.36")
GOOGLE = "https://news.google.com/rss/search?q=site:{}+{}&hl=en-US&gl=US&ceid=US:en"

# name -> (site domain for archive search, list of live feed URLs)
SOURCES = {
    "Wall Street Journal": ("wsj.com", [
        "https://feeds.content.dowjones.io/public/rss/RSSWorldNews",
        "https://feeds.content.dowjones.io/public/rss/WSJcomUSBusiness",
        "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain",
    ]),
    "Financial Times": ("ft.com", ["https://www.ft.com/rss/home"]),
    "Bloomberg": ("bloomberg.com", [
        "https://feeds.bloomberg.com/markets/news.rss",
        "https://feeds.bloomberg.com/business/news.rss",
    ]),
    "The Economist": ("economist.com", ["https://www.economist.com/latest/rss.xml"]),
    "Washington Post": ("washingtonpost.com", [
        "https://feeds.washingtonpost.com/rss/national",
        "https://feeds.washingtonpost.com/rss/world",
        "https://feeds.washingtonpost.com/rss/politics",
        "https://feeds.washingtonpost.com/rss/business",
    ]),
    "The New Yorker": ("newyorker.com", ["https://www.newyorker.com/feed/news"]),
    "The Atlantic": ("theatlantic.com", ["https://www.theatlantic.com/feed/all/"]),
    "Business Insider": ("businessinsider.com", ["https://feeds.businessinsider.com/custom/all"]),
    # Barron's blocks its own RSS; Bing News carries its headlines with the real article address.
    "Barron's": ("barrons.com", ["https://www.bing.com/news/search?q=site%3Abarrons.com&format=rss"]),
    "Harvard Business Review": ("hbr.org", ["http://feeds.hbr.org/harvardbusiness"]),
    "MIT Sloan Management Review": ("sloanreview.mit.edu", ["https://sloanreview.mit.edu/feed/"]),
}


MAX_TAGS = 5
# URL path segments that aren't real sections
NOT_SECTIONS = {"rss", "news", "articles", "article", "content", "audio", "videos", "newsletters", "magazine"}
# Companies tagged by name when they appear in a headline
COMPANIES = re.compile(r"\b(" + "|".join([
    "Ford", "Toyota", "Tesla", "GM", "Volkswagen", "BYD", "Honda", "Nissan", "Stellantis", "Hyundai",
    "Nvidia", "Apple", "Google", "Alphabet", "Microsoft", "Amazon", "Meta", "OpenAI", "Anthropic",
    "Intel", "AMD", "Broadcom", "TSMC", "Samsung", "Sony", "Oracle", "IBM", "Salesforce", "Palantir",
    "Netflix", "Disney", "Uber", "Airbnb", "SpaceX", "Boeing", "Airbus", "Lockheed",
    "Walmart", "Costco", "Nike", "Starbucks", "McDonald's",
    "JPMorgan", "Goldman Sachs", "Morgan Stanley", "BlackRock", "Berkshire", "Citigroup", "UBS", "HSBC",
    "Barclays", "Deutsche Bank", "Visa", "Mastercard", "PayPal",
    "Shell", "Exxon", "BP", "Pfizer", "Lilly", "Novo Nordisk", "Alibaba", "Tencent", "Huawei",
]) + r")\b")
# Topic tags inferred from headline wording
TOPICS = {
    "AI": r"\bA\.?I\b|(?i:\b(artificial intelligence|chatgpt|openai|anthropic|chatbots?)\b)",
    "Finance": r"\b(bonds?|Bonds)\b|(?i:\b(stocks?|shares|banks?|banking|investors?|wall street|ipos?|hedge funds?|private equity|treasur(y|ies)|markets?|funds?)\b)",
    "Economy": r"\bFed\b|(?i:\b(inflation|economy|economic|recession|gdp|tariffs?|interest rates?|unemployment)\b)",
    "Politics": r"(?i:\b(trump|congress|senate|elections?|white house|democrats?|republicans?|parliament|supreme court)\b)",
    "Geopolitics": r"(?i:\b(war|wars|sanctions|military|nato|ukraine|russian?|iran|israel|gaza|summit)\b)",
    "Tech": r"(?i:\b(tech|software|chips?|semiconductors?|silicon valley|startups?)\b)",
    "Autos": r"\bEVs?\b|(?i:\b(electric vehicles?|automakers?|carmakers?|cars)\b)",
    "Energy": r"(?i:\b(oil|opec|energy|solar|natural gas)\b)",
    "Crypto": r"(?i:\b(bitcoin|crypto\w*|ethereum|stablecoins?)\b)",
    "Health": r"(?i:\b(health|healthcare|drugs?|pharma\w*|covid|vaccines?)\b)",
    "Leadership": r"(?i:\b(ceos?|leaders?|leadership|managers?)\b)",
}
TOPICS = {tag: re.compile(p) for tag, p in TOPICS.items()}


def sections(url):
    """Section names from a URL path, e.g. /world/china/some-story -> ["World", "China"]."""
    out = []
    for seg in urlsplit(url).path.strip("/").split("/")[:-1]:
        if any(ch.isdigit() for ch in seg):
            break
        if seg not in NOT_SECTIONS:
            words = [w.upper() if w in ("us", "uk", "eu", "ai") else w.capitalize() for w in seg.split("-")]
            out.append(" ".join(words))
    return out[:2]


def tags_for(el, title, link, feed_url):
    """Tags from the article's section, the feed's own categories, then headline keywords."""
    tags = sections(feed_url if "feeds.bloomberg.com" in feed_url else link)
    cats = [(c.text or c.get("term") or "").strip().split(" / ")[-1]
            for c in el if local(c.tag) in ("category", "subject")]
    # skip numeric ids and lowercase slugs; keep editorial labels like "Tech"
    tags += [c for c in cats if c and not c.islower() and not c.isdigit() and len(c) <= 30][:2]
    tags += [m.group(1) for m in COMPANIES.finditer(title)]
    tags += [tag for tag, pattern in TOPICS.items() if pattern.search(title)]
    seen, out = set(), []
    for t in tags:
        if t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[:MAX_TAGS]


def local(tag):
    return tag.rsplit("}", 1)[-1]


def child_text(el, *names):
    for c in el:
        if local(c.tag) in names and c.text and c.text.strip():
            return c.text.strip()
    return ""


def parse_date(s):
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s)
        except ValueError:
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def fetch(url):
    """Return [{title, link, date}] from an RSS or Atom feed, retrying transient failures."""
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=15) as r:
                root = ET.fromstring(r.read())
            break
        except Exception:
            if attempt == 2:
                raise
            time.sleep(6)  # longer than Windows caches a failed DNS lookup
    from_google = "news.google.com" in url
    items = []
    for el in root.iter():
        if local(el.tag) not in ("item", "entry"):
            continue
        title = html.unescape(re.sub(r"<[^>]+>", "", child_text(el, "title")))
        if from_google:  # Google appends " - Publisher"
            title = title.rsplit(" - ", 1)[0]
        link = child_text(el, "link")
        if not link:  # Atom: <link href="...">
            links = [c for c in el if local(c.tag) == "link" and c.get("href")]
            alt = [c for c in links if c.get("rel", "alternate") == "alternate"]
            link = (alt or links)[0].get("href", "") if links else ""
        if "bing.com/news/apiclick" in link:  # Bing wraps the real address in a url= parameter
            link = parse_qs(urlsplit(link).query).get("url", [""])[0]
        if link.startswith("/"):  # HBR's feed uses site-relative links
            link = "https://hbr.org" + link
        d = parse_date(child_text(el, "pubDate", "published", "updated", "date"))
        if title and link.startswith("http"):
            items.append({"title": title, "link": link, "date": d,
                          "tags": tags_for(el, title, link, url)})
    return items


def as_json(item, source):
    return {"source": source, "title": item["title"], "link": item["link"], "tags": item["tags"],
            "date": item["date"].isoformat() if item["date"] else None}


def headlines_for(name):
    def safe_fetch(url):
        try:
            return fetch(url)
        except Exception:
            return []  # one dead feed shouldn't sink the page

    urls = SOURCES[name][1]
    items, seen = [], set()
    with ThreadPoolExecutor(len(urls)) as pool:
        for feed in pool.map(safe_fetch, urls):
            for it in feed:
                key = it["title"].lower()
                if key not in seen:
                    seen.add(key)
                    items.append(it)
    if not items:  # every feed failed: fall back to Google News for this site
        items = safe_fetch(GOOGLE.format(SOURCES[name][0], "when:1d"))
    epoch = datetime.fromtimestamp(0, timezone.utc)
    items.sort(key=lambda i: i["date"] or epoch, reverse=True)
    return {"source": name, "items": [as_json(i, name) for i in items[:PER_SOURCE]]}


# Archive by age: unit -> (days per unit, numbers offered, half-width of the date window in days)
AGES = {"days": (1, range(1, 7), 0), "weeks": (7, range(1, 4), 2),
        "months": (30, range(1, 12), 4), "years": (365, range(1, 6), 8)}


def parse_age(unit, n):
    """("weeks", "2") -> ("weeks", 2) when it is one of the offered ages, else None."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return None
    return (unit, n) if unit in AGES and n in AGES[unit][1] else None


def dated_archive_for(name, unit, n):
    """Articles from about n units ago. Google's date filter is loose, so each article's own date is
    checked; publications that publish rarely get one wider window."""
    site = SOURCES[name][0]
    per, _, half = AGES[unit]
    centre = date.today() - timedelta(days=per * n)
    for width in (half, max(half * 4, 3)):
        start, end = centre - timedelta(days=width), centre + timedelta(days=width)
        query = f"after:{start - timedelta(days=1)}+before:{end + timedelta(days=1)}"
        try:
            items = fetch(GOOGLE.format(site, query))
        except Exception:
            items = []
        lo = datetime(start.year, start.month, start.day, tzinfo=timezone.utc)
        hi = datetime(end.year, end.month, end.day, tzinfo=timezone.utc) + timedelta(days=1)
        items = [i for i in items if i["date"] and lo <= i["date"] < hi and not i["title"].endswith(" summary")]
        if items:
            picks = random.sample(items, min(ARCHIVE_PER_SOURCE, len(items)))
            picks.sort(key=lambda i: i["date"], reverse=True)
            return [as_json(i, name) for i in picks]
    return []


def archive_for(name, age=None):
    """Random articles from random two-week windows in the last ARCHIVE_YEARS years,
    or, with age=(unit, n), from about that long ago."""
    if age:
        return dated_archive_for(name, *age)
    site = SOURCES[name][0]
    picks, seen = [], set()
    for _ in range(3):  # more windows while short of ARCHIVE_PER_SOURCE
        start = date.today() - timedelta(days=random.randint(30, ARCHIVE_YEARS * 365))
        query = f"after:{start}+before:{start + timedelta(days=14)}"
        try:
            items = fetch(GOOGLE.format(site, query))
        except Exception:
            continue
        cutoff = datetime.now(timezone.utc) - timedelta(days=ARCHIVE_YEARS * 365 + 15)
        # FT's index is full of fund-price pages titled "... summary"
        items = [i for i in items if i["date"] and i["date"] > cutoff
                 and not i["title"].endswith(" summary") and i["title"] not in seen]
        for i in random.sample(items, min(ARCHIVE_PER_SOURCE - len(picks), len(items))):
            seen.add(i["title"])
            picks.append(as_json(i, name))
        if len(picks) >= ARCHIVE_PER_SOURCE:
            break
    return picks


def get_headlines():
    # A burst of parallel DNS lookups intermittently fails on Windows, so resolve
    # each host one at a time first; the parallel fetches then hit the OS cache.
    for host in {urlsplit(u).hostname for _, urls in SOURCES.values() for u in urls}:
        try:
            socket.getaddrinfo(host, 443)
        except OSError:
            pass
    with ThreadPoolExecutor(len(SOURCES)) as pool:
        return list(pool.map(headlines_for, SOURCES))


def get_archive(age=None):
    with ThreadPoolExecutor(len(SOURCES)) as pool:
        groups = pool.map(lambda name: archive_for(name, age), SOURCES)
        return [{"source": name, "items": items} for name, items in zip(SOURCES, groups)]
