import gzip, unittest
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
        self.assertEqual(sorted(B.newest_by_store(['PriceFull729-001-014-202612250500.gz', 'PriceFull729-001-014-202612260500.gz', 'PriceFull729-001-015-20261226-030000.gz', 'Price729-001-014-202612260900.gz'])),
                         ['PriceFull729-001-014-202612260500.gz', 'PriceFull729-001-015-20261226-030000.gz'])

    def test_table(self):
        t = B.table([{'7290004131074': 7.0, '96385074': 5}, {'7290004131074': 7.5, '96385074': 50}, {'7290004131074': 42.0}])
        self.assertEqual(t, {'107': {'7290004131074': [[0, 7.0], [1, 7.5]]}})  # a six-pack is out; two far prices are both out
        self.assertEqual(B.chain_prices([{'a': 1}, {'a': 3}, {'a': 2}]), {'a': 2})


unittest.main()
