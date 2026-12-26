"""Builds a small table of supermarket prices by barcode, from the price files that Israeli chains must publish by law.

python build.py <output folder> [address of the last published table]
Output: p/<3 digits>.json, the digits before the check digit of the barcode:
  {"d": "2026-12-26", "c": ["chain", ...], "i": {"<barcode>": [[chain number, price], ...]}}
Only the standard library is used. Shelf prices, without promotions.
"""
import collections, concurrent.futures as cf, datetime, gzip, html, http.cookiejar, io, json, os, re, ssl, statistics, sys, time
import urllib.parse, urllib.request, zipfile
import xml.etree.ElementTree as ET

HUB = 'https://url.publishedprices.co.il'
# The user names are the public ones the chains give for this purpose. They have no password.
CHAINS = [('שופרסל', 'shufersal', ''), ('רמי לוי', 'hub', 'RamiLevi'), ('אושר עד', 'hub', 'osherad'), ('יוחננוף', 'hub', 'yohananof'),
          ('טיב טעם', 'hub', 'TivTaam'), ('קשת טעמים', 'hub', 'Keshet'), ('פרש מרקט', 'hub', 'freshmarket')]
STORES = 4            # files (branches) per chain; the price of a chain is the median
MAX_AGE = 7           # days that a chain's last good prices are kept when its site is down
MIN_CHAINS, MIN_PRODUCTS = 4, 10000
MAX_XML = 300 * 1024 * 1024


def opener(hub=False):
    ctx = ssl.create_default_context()
    # Only the hub: its certificate chain is incomplete on some systems. Nothing secret is sent and the answer is treated as untrusted.
    if hub: ctx.check_hostname = False; ctx.verify_mode = ssl.CERT_NONE
    o = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()), urllib.request.HTTPSHandler(context=ctx))
    o.addheaders = [('User-Agent', 'Mozilla/5.0 (price table)')]
    return o


def file_day(name):
    """The day a file was made, from its name: PriceFull<chain>-<branch>-<YYYYMMDD>..."""
    m = re.search(r'-(20\d{2})(\d{2})(\d{2})', name)
    try: return datetime.date(*map(int, m.groups())) if m else None
    except ValueError: return None


def newest_by_store(names, today=None):
    """File names -> the newest full file of each branch. Files older than MAX_AGE days (a closed branch, a dead feed) are left out."""
    today, last = today or datetime.date.today(), {}
    names = [n for n in names if file_day(n) and (today - file_day(n)).days <= MAX_AGE]
    for n in sorted(names):
        m = re.match(r'pricefull(\d+(?:-\d+)*?)-(\d{8}.*)$', n, re.I)
        if m: last[m.group(1)] = n
    return list(last.values())


def from_hub(user):
    o = opener(hub=True)
    def page(path, data=None): return o.open(HUB + path, urllib.parse.urlencode(data).encode() if data else None, timeout=40).read()
    token = lambda t: re.search(r'name="csrftoken" content="([^"]+)"', t.decode('utf8', 'replace')).group(1)
    page('/login/user', {'username': user, 'password': '', 'r': '', 'csrftoken': token(page('/login'))})
    rows = json.loads(page('/file/json/dir', {'csrftoken': token(page('/file')), 'sSearch': 'PriceFull', 'iDisplayStart': '0', 'iDisplayLength': '5000', 'cd': '/'}))['aaData']
    size = {r['fname']: int(r.get('size') or 0) for r in rows}
    pick = sorted(newest_by_store(size), key=lambda n: -size[n])[:STORES]
    return [(file_day(n), page('/file/d/' + urllib.parse.quote(n))) for n in pick]


def from_shufersal(_):
    o = opener()
    get = lambda p: o.open(f'https://prices.shufersal.co.il/FileObject/UpdateCategory?catID=2&storeId=0&page={p}', timeout=40).read().decode('utf8', 'replace')
    first = get(1)
    pages = max([int(x) for x in re.findall(r'page=(\d+)', first)] + [1])
    out = []
    for i in range(STORES):  # branches spread over the whole list, from the chain's different formats
        links = [html.unescape(x) for x in re.findall(r'href="(https://[^"]+PriceFull[^"]+)"', get(1 + i * pages // STORES))]
        links = [(file_day(x), x) for x in links]
        links = [x for x in links if x[0] and (datetime.date.today() - x[0]).days <= MAX_AGE]
        if links: day, link = links[len(links) // 2]; out.append((day, o.open(link, timeout=90).read()))
    return out


def prices_in(blob):
    """One file (gz, zip or plain XML) -> {barcode: price}. Weighed products are left out: their barcode belongs to the shop."""
    if blob[:2] == b'\x1f\x8b': src = gzip.GzipFile(fileobj=io.BytesIO(blob))
    elif blob[:2] == b'PK': z = zipfile.ZipFile(io.BytesIO(blob)); src = z.open(z.namelist()[0])
    else: src = io.BytesIO(blob)
    xml = src.read(MAX_XML + 1)
    if len(xml) > MAX_XML: raise ValueError('file too large')
    out = {}
    for _, e in ET.iterparse(io.BytesIO(xml)):
        if e.tag.lower() not in ('item', 'product'): continue
        f = {c.tag.lower(): (c.text or '').strip() for c in e}
        e.clear()
        code = barcode(f.get('itemcode', ''))
        try: price = round(float(f.get('itemprice') or 0), 2)
        except ValueError: continue
        if code and 0 < price <= 10000 and f.get('bisweighted', '0') != '1': out[code] = price
    return out


def barcode(code):
    """EAN-13, EAN-8 or UPC-A with a right check digit, as the app writes it. Otherwise ''."""
    if not re.fullmatch(r'\d{8}|\d{12,13}', code): return ''
    if sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(reversed(code))) % 10: return ''
    code = code.zfill(13) if len(code) == 12 else code
    return '' if len(code) == 13 and code[0] == '2' else code


def chain_prices(files):
    seen = collections.defaultdict(list)
    for p in files:
        for code, price in p.items(): seen[code].append(price)
    return {code: statistics.median_low(v) for code, v in seen.items()}


def without_odd(row):
    """[[chain, price]]: a price 3 times away from the usual one is another package (a six-pack against a bottle)."""
    mid = statistics.median_low(p for _, p in row)
    if len(row) == 2 and max(p for _, p in row) > 3 * min(p for _, p in row): return []
    return [[c, p] for c, p in row if mid / 3 <= p <= mid * 3]


def table(chains):
    """[{barcode: price}] -> {shard: {barcode: [[chain, price]]}}"""
    rows = collections.defaultdict(list)
    for n, prices in enumerate(chains):
        for code, price in prices.items(): rows[code].append([n, price])
    out = collections.defaultdict(dict)
    for code in sorted(rows):
        row = without_odd(rows[code])
        if row: out[code[-4:-1]][code] = row
    return out


def load(chain, base, today):
    name, kind, user = chain
    slug = user or kind
    for wait in (0, 20, 60):
        time.sleep(wait)
        try:
            files = (from_hub if kind == 'hub' else from_shufersal)(user)
            prices = chain_prices([prices_in(b) for _, b in files])
            if len(prices) < 1000: raise ValueError(f'only {len(prices)} products')
            day = min(d for d, _ in files).isoformat()
            print(f'{name}: {len(prices)} products of {day}', flush=True)
            return {'d': day, 'name': name, 'slug': slug, 'p': prices}
        except Exception as e: print(f'{name}: {type(e).__name__} {str(e)[:150]}', flush=True)
    if base:
        try:
            old = json.loads(opener().open(f'{base}/chain/{slug}.json', timeout=40).read())
            age = (datetime.date.fromisoformat(today) - datetime.date.fromisoformat(old['d'])).days
            if age <= MAX_AGE:
                print(f'{name}: kept the prices of {old["d"]}', flush=True)
                return old
        except Exception as e: print(f'{name}: no earlier prices ({type(e).__name__})', flush=True)
    print(f'::warning::{name} is missing from the table', flush=True)
    return None


def write(folder, path, data):
    path = os.path.join(folder, path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf8') as f: json.dump(data, f, ensure_ascii=False, separators=(',', ':'))


def main(folder, base=''):
    today = datetime.date.today().isoformat()
    with cf.ThreadPoolExecutor(4) as ex: got = [c for c in ex.map(lambda c: load(c, base, today), CHAINS) if c]
    shards = table([c['p'] for c in got])
    products = sum(len(s) for s in shards.values())
    print(f'{len(got)} chains, {products} products')
    if len(got) < MIN_CHAINS or products < MIN_PRODUCTS: sys.exit('Too little data. Nothing is published; the last table stays.')
    names = [c['name'] for c in got]
    for n in range(1000):
        write(folder, f'p/{n:03}.json', {'d': min(c['d'] for c in got), 'c': names, 'i': shards.get(f'{n:03}', {})})
    for c in got: write(folder, f'chain/{c["slug"]}.json', c)
    write(folder, 'index.json', {'d': today, 'products': products, 'chains': {c['name']: {'d': c['d'], 'products': len(c['p'])} for c in got}})


if __name__ == '__main__': main(*sys.argv[1:])
