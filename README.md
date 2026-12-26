# smartcart-prices

A small table of supermarket prices by barcode, built every night from the price files that Israeli chains must publish by law.

- `p/<3 digits>.json`: the products whose barcode has these 3 digits before the check digit.
- `basket.json`: the everyday products of `basics.json` and their price in each chain (0 = none). Where several barcodes are the same thing in the same size, the cheapest of them. Weighed goods are matched by their exact name, per kilogram.
- `catalog.json`: products found in 5 chains or more, to search by name.
- A wrong match is worse than a missing one: add to `basics.json` only the same product in the same size.
- Shelf prices, without promotions or club discounts. The price of a chain is the median of a few branches, so a branch can differ.
- Chains that block access from outside Israel are missing.
- No personal data is collected or stored here.
