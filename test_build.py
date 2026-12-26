import datetime, gzip, json, os, tempfile, unittest
import build as B

XML = '''<?xml version="1.0" encoding="utf-8"?><Root><Items>
<Item><ItemCode>7290004131074</ItemCode><ItemPrice>7.35</ItemPrice><bIsWeighted>0</bIsWeighted></Item>
<Item><ItemCode>036000291452</ItemCode><ItemPrice>5.00</ItemPrice></Item>
<Item><ItemCode>7290004131075</ItemCode><ItemPrice>5</ItemPrice></Item>
<Item><ItemCode>96385074</ItemCode><ItemPrice>0</ItemPrice></Item>
<Item><ItemCode>4006381333931</ItemCode><ItemPrice>9</ItemPrice><bIsWeighted>1</bIsWeighted></Item>
<Item><ItemCode>123</ItemCode><ItemPrice>x</ItemPrice></Item></Items></Root>'''.encode()


class T(unittest.TestCase):
    def test_file(self):
        want = {'7290004131074': 7.35, '0036000291452': 5.0}
        self.assertEqual(B.prices_in(XML), want)
        self.assertEqual(B.prices_in(gzip.compress(XML)), want)

    def test_newest(self):
        self.assertEqual(sorted(B.newest_by_store(['PriceFull729-001-014-202612250500.gz', 'PriceFull729-001-014-202612260500.gz', 'PriceFull729-001-015-20261226-030000.gz', 'Price729-001-014-202612260900.gz', 'PriceFull729-001-016-202611010500.gz', 'PriceFull729-001-017.gz'], datetime.date(2026, 12, 27))),
                         ['PriceFull729-001-014-202612260500.gz', 'PriceFull729-001-015-20261226-030000.gz'])

    def test_day(self):
        self.assertEqual(B.file_day('PriceFull7290027600007-001-001-20261226-030000.gz'), datetime.date(2026, 12, 26))
        self.assertEqual(B.file_day('PriceFull7290058140886-001-014-202612250500.gz'), datetime.date(2026, 12, 25))
        self.assertIsNone(B.file_day('PriceFull729-001-20269999.gz'))

    def test_table(self):
        t = B.table([{'7290004131074': 7.0, '96385074': 5}, {'7290004131074': 7.5, '96385074': 50}, {'7290004131074': 42.0}])
        self.assertEqual(t, {'107': {'7290004131074': [[0, 7.0], [1, 7.5]]}})  # a six-pack is out; two far prices are both out
        self.assertEqual(B.chain_prices([{'a': 1}, {'a': 3}, {'a': 2}]), {'a': 2})

    def test_weighed_and_names(self):
        x = XML.replace(b'<ItemCode>4006381333931</ItemCode>', b'<ItemCode>4006381333931</ItemCode><ItemName> Lemon   fresh </ItemName>')
        x = x.replace(b'<ItemCode>7290004131074</ItemCode>', b'<ItemCode>7290004131074</ItemCode><ItemNm>Milk 1L</ItemNm>')
        self.assertEqual(B.read_file(x)[1:], ({'Lemon fresh': 9.0}, {'7290004131074': 'Milk 1L'}))

    def test_basket(self):
        chains = [{'p': {'a': 7.0, 'b': 6.0}, 'w': {'lemon': 8}}, {'p': {'a': 7.5}, 'w': {'lemon': 9}}, {'p': {'a': 30.0, 'b': 7.0}, 'w': {'lemon': 20}},
                  {'p': {'b': 6.5}}]  # the last: a chain kept from before this table, without weighed goods
        got = B.basket(chains, [{'t': 'milk', 'n': ['m'], 'c': ['a', 'b']}, {'t': 'lemon', 'n': ['l'], 'w': ['lemon'], 'r': 3}, {'t': 'rare', 'c': ['zz']}, {'t': 'two', 'c': ['b'], 'r': 1.01}])
        self.assertEqual(got[0], {'t': 'milk', 'n': ['m'], 'p': [6.0, 7.5, 7.0, 6.5]})  # the cheapest of the same thing
        self.assertEqual(got[1], {'t': 'lemon', 'n': ['l'], 'p': [8, 9, 20, 0]})
        self.assertEqual([r['t'] for r in got], ['milk', 'lemon'])  # none found, or too few after the far prices went
        far = B.basket([{'p': {'a': 5}}, {'p': {'a': 5}}, {'p': {'a': 5}}, {'p': {'a': 9}}], [{'t': 'x', 'c': ['a']}])
        self.assertEqual(far[0]['p'], [5, 5, 5, 0])

    def test_catalog(self):
        chains = [{'p': {'a': 5.0, 'b': 1.0}, 'n': {'a': 'Milk', 'b': 'x'}} for _ in range(4)] + [{'p': {'a': 50.0}}, {'p': {'a': 6.0}, 'n': {'a': 'Milk 3% 1L'}}]
        self.assertEqual(B.catalog(chains), [['a', 'Milk 3% 1L', 5.0, 5.0, 5.0, 5.0, 0, 6.0]])

    def test_hebrew_name(self):
        chains = [{'p': {}, 'n': {'a': 'Milk 3% one litre', 'b': 'Only English'}}, {'p': {}, 'n': {'a': 'חלב'}}, {'p': {}, 'n': {'a': 'חלב טרי 3%'}}, {'p': {}}]
        self.assertEqual([B.hebrew_name(chains, c) for c in 'abc'], ['חלב טרי 3%', '', ''])

    def test_warnings(self):
        rows = [{'p': [1, 1, 1, 1, 1, 0]} for _ in range(4)]
        self.assertEqual(B.basket_warnings(rows, rows, list('abcdef')), ['f has only 0 of 4 basics'])
        self.assertIn('4 of 4 basics', B.basket_warnings([{'p': [1, 1, 1, 0]}] * 4, rows, [])[0])

    def test_basics_file(self):
        rows = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'basics.json'), encoding='utf8'))
        self.assertGreaterEqual(len(rows), 250)
        names = [n for r in rows for n in r['n']]
        self.assertEqual(len(names), len(set(names)))
        for r in rows:
            self.assertTrue(r['t'] and r['s'] and ('c' in r) != ('w' in r), r)
            for code in r.get('c', []): self.assertEqual(B.barcode(code), code, r['t'])

    def test_main(self):
        items = ''.join(f'<Item><ItemCode>{c}</ItemCode><ItemPrice>5</ItemPrice><ItemName>n</ItemName></Item>' for c in ['7290004131074'])
        with tempfile.TemporaryDirectory() as d:
            old = B.load, B.MIN_PRODUCTS
            B.load = lambda c, base, today: {'d': today, 'name': c[0], 'slug': c[2] or c[1], 'p': B.prices_in(f'<r>{items}</r>'.encode())}
            B.MIN_PRODUCTS = 1
            try: B.main(d)
            finally: B.load, B.MIN_PRODUCTS = old
            got = json.load(open(os.path.join(d, 'basket.json'), encoding='utf8'))
            self.assertEqual(len(got['c']), len(B.CHAINS))
            self.assertIn('חלב 3% בקרטון', [r['t'] for r in got['b']])
            self.assertTrue(os.path.exists(os.path.join(d, 'catalog.json')))


unittest.main()
