orders-api/requirements.txt:6  PyYAML 5.3.1 is a version with a known critical CVE; shipping.py loads with yaml.load
orders-api/src/routes.py:96  order search builds SQL with an f-string from the product parameter (SQL injection)
orders-api/src/config.py:4  a live service token for inventory-api is hard-coded in the code
orders-api/src/routes.py:126  the receipt page prints the note query parameter without escaping it (XSS)
