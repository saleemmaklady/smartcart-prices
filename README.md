# smartcart-prices

A small table of supermarket prices by barcode, built every night from the price files that Israeli chains must publish by law.

- `p/<3 digits>.json`: the products whose barcode has these 3 digits before the check digit.
- Shelf prices, without promotions or club discounts. The price of a chain is the median of a few branches, so a branch can differ.
- Chains that block access from outside Israel are missing.
- No personal data is collected or stored here.
