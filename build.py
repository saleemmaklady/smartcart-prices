"""Builds a small table of supermarket prices by barcode, from the price files that Israeli chains must publish by law.

python build.py <output folder> [address of the last published table]
Output: p/<3 digits>.json, the digits before the check digit of the barcode:
  {"d": "2026-12-26", "c": ["chain", ...], "i": {"<barcode>": [[chain number, price], ...]},
   "n": {"<barcode>": "the product's name in Hebrew, when a chain gives one"}}
  basket.json: the everyday products of basics.json with their price in each chain (0 = none).
  catalog.json: products of CATALOG_CHAINS chains or more, [barcode, name, price per chain], to search by name.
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
RATIO, WEIGHED_RATIO = 1.6, 2.2   # a basic's price further than this from the middle of the chains is another thing
BASIC_CHAINS = 3      # a basic priced in fewer chains is left out
CATALOG_CHAINS = 5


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


def clean(name):
    return ' '.join(name.split())[:60]


def read_file(blob):
    """One file (gz, zip or plain XML) -> ({barcode: price}, {name: price} of weighed goods, {barcode: name}).
    Weighed goods have no common barcode, so they are known by their name; their price is per kilogram."""
    if blob[:2] == b'\x1f\x8b': src = gzip.GzipFile(fileobj=io.BytesIO(blob))
    elif blob[:2] == b'PK': z = zipfile.ZipFile(io.BytesIO(blob)); src = z.open(z.namelist()[0])
    else: src = io.BytesIO(blob)
    xml = src.read(MAX_XML + 1)
    if len(xml) > MAX_XML: raise ValueError('file too large')
    out, weighed, names = {}, {}, {}
    for _, e in ET.iterparse(io.BytesIO(xml)):
        if e.tag.lower() not in ('item', 'product'): continue
        f = {c.tag.lower(): (c.text or '').strip() for c in e}
        e.clear()
        try: price = round(float(f.get('itemprice') or 0), 2)
        except ValueError: continue
        if not 0 < price <= 10000: continue
        name = clean(f.get('itemname') or f.get('itemnm') or '')
        if f.get('bisweighted', '0') == '1':
            if name: weighed[name] = price
            continue
        code = barcode(f.get('itemcode', ''))
        if code:
            out[code] = price
            if name: names[code] = name
    return out, weighed, names


def prices_in(blob):
    return read_file(blob)[0]


def barcode(code):
    """EAN-13, EAN-8 or UPC-A with a right check digit, written as 8 or 13 digits. Otherwise ''."""
    if not re.fullmatch(r'\d{8}|\d{12,13}', code): return ''
    if sum(int(d) * (3 if i % 2 else 1) for i, d in enumerate(reversed(code))) % 10: return ''
    code = code.zfill(13) if len(code) == 12 else code
    return '' if len(code) == 13 and code[0] == '2' else code


def chain_prices(files):
    seen = collections.defaultdict(list)
    for p in files:
        for code, price in p.items(): seen[code].append(price)
    return {code: statistics.median_low(v) for code, v in seen.items()}


def basket(chains, basics):
    """chains: [{'p': {barcode: price}, 'w': {name: price}}] -> rows of basics.json with 'p', a price for each chain (0 = none).
    Among several barcodes or names of the same thing, the price of a chain is the cheapest one."""
    out = []
    for b in basics:
        weighed = 'w' in b
        keys = [clean(k) for k in b['w']] if weighed else b['c']
        prices = []
        for c in chains:
            table_ = c.get('w' if weighed else 'p') or {}
            prices.append(min((table_[k] for k in keys if k in table_), default=0))
        found = [p for p in prices if p]
        if not found: continue
        mid, ratio = statistics.median(found), b.get('r', WEIGHED_RATIO if weighed else RATIO)
        prices = [p if p and mid / ratio <= p <= mid * ratio else 0 for p in prices]
        if sum(1 for p in prices if p) < BASIC_CHAINS: continue
        out.append({**{k: v for k, v in b.items() if k not in ('c', 'w', 'r')}, 'p': prices})
    return out


def catalog(chains):
    """[[barcode, name, price of each chain (0 = none)]] for products of CATALOG_CHAINS chains or more."""
    rows = collections.defaultdict(dict)
    for n, c in enumerate(chains):
        for code, price in c['p'].items(): rows[code][n] = price
    out = []
    for code in sorted(rows):
        row = without_odd(list(rows[code].items()))
        if len(row) < CATALOG_CHAINS: continue
        names = [c.get('n', {}).get(code) for c in chains]
        names = [x for x in names if x]
        if not names: continue
        prices = dict(row)
        # the fullest of the chains' names; a tie goes to the first chain
        out.append([code, max(names, key=len), *[prices.get(n, 0) for n in range(len(chains))]])
    return out


def basket_warnings(rows, basics, names):
    """What to say when the table of basics got poor."""
    out, thin = [], len(basics) - sum(1 for r in rows if sum(1 for p in r['p'] if p) >= 5)
    if thin > len(basics) // 5: out.append(f'{thin} of {len(basics)} basics are priced in fewer than 5 chains')
    for n, name in enumerate(names):
        have = sum(1 for r in rows if r['p'][n])
        if have < len(rows) * 0.6: out.append(f'{name} has only {have} of {len(rows)} basics')
    return out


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


def hebrew_name(chains, code):
    """The fullest Hebrew name the chains give this barcode, or ''. A tie goes to the first chain."""
    names = [c.get('n', {}).get(code, '') for c in chains]
    return max((x for x in names if re.search('[א-ת]', x)), key=len, default='')


def load(chain, base, today):
    name, kind, user = chain
    slug = user or kind
    for wait in (0, 20, 60):
        time.sleep(wait)
        try:
            files = (from_hub if kind == 'hub' else from_shufersal)(user)
            read = [read_file(b) for _, b in files]
            prices = chain_prices([r[0] for r in read])
            if len(prices) < 1000: raise ValueError(f'only {len(prices)} products')
            day = min(d for d, _ in files).isoformat()
            print(f'{name}: {len(prices)} products of {day}', flush=True)
            names = {}
            for r in read: names.update(r[2])
            return {'d': day, 'name': name, 'slug': slug, 'p': prices, 'w': chain_prices([r[1] for r in read]), 'n': names}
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
        rows = shards.get(f'{n:03}', {})
        called = {code: name for code in rows if (name := hebrew_name(got, code))}
        write(folder, f'p/{n:03}.json', {'d': min(c['d'] for c in got), 'c': names, 'i': rows, 'n': called})
    for c in got: write(folder, f'chain/{c["slug"]}.json', c)
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'basics.json'), encoding='utf8') as f: basics = json.load(f)
    rows = basket(got, basics)
    for line in basket_warnings(rows, basics, names): print(f'::warning::{line}', flush=True)
    day = min(c['d'] for c in got)
    write(folder, 'basket.json', {'d': day, 'c': names, 'b': rows})
    write(folder, 'catalog.json', {'d': day, 'c': names, 'i': catalog(got)})
    print(f'{len(rows)} of {len(basics)} basics')
    write(folder, 'index.json', {'d': today, 'products': products, 'chains': {c['name']: {'d': c['d'], 'products': len(c['p'])} for c in got}})


if __name__ == '__main__': main(*sys.argv[1:])
