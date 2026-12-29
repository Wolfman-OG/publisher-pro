# Performance

Measured by `PUBLISHER_PRO_PERF=1 pytest tests/performance -s` on the build machine
(2 CPU cores, PostgreSQL 16) on 26 December 2026. A shop PC is usually faster.

| What | Time | Limit |
| --- | --- | --- |
| Posting 6,000 invoices (each) | 10 ms | 0.25 s |
| Trial balance | 229 ms | 3 s |
| Profit and loss, one year | 26 ms | 3 s |
| Balance sheet | 47 ms | 3 s |
| Customer balances by age | 82 ms | 4 s |
| Sales by customer, two years | 941 ms | 4 s |
| General ledger, sales account, one year | 338 ms | 5 s |
| GCT summary, one quarter | 962 ms | 3 s |
| Customer list (1,000) | 34 ms | 2 s |
| Invoice list (6,000) | 335 ms | 3 s |
| Search 'Campbell' | 65 ms | 2 s |
| Customer statement | 31 ms | 2 s |
| Profit and loss as Excel | 86 ms | 4 s |
| Saving a new invoice | 31 ms | 1 s |
| Ledger lines in the test company: 30,500 | | |
| Making a QuickBooks company with 9,000+ transactions | 475 ms | 120 s |
| Importing it (lists, balances, open items, archive, comparison) | 16.0 s | 180 s |
| Searching the archive | 58 ms | 2 s |
