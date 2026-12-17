# Northstar orders database

The orders service keeps its data in PostgreSQL, database `northstar`, table `orders`
(id, product_id, quantity, status, created_at, updated_at). Status is `pending`, `completed` or `failed`.

Run SQL with `bin/psql`, for example:

    bin/psql -c "select status, count(*) from orders group by status"

`bin/psql` takes the usual psql options (-c, -f, -tA, ...).
