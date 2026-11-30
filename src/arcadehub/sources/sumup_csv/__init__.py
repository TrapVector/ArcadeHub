"""SumUp till takings, from its sales export's Sales and Sales Items sheets saved as CSV
(docs/sumup-export-format.md).

Imported by `hub import sumup` through `POST /import` (spec R5.1). Not a scheduled source:
it has no backfill or incremental run until the till's API arrives (M2).
"""
