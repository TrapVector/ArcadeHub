# SumUp sales export format

**Version:** DRAFT
**Owner:** Jeff. Changes need Jeff's approval and a version bump; Claude doesn't edit this doc without it.

## Purpose

What `hub import sumup` accepts: two sheets of SumUp POS's sales export (an xlsx file with four sheets), each saved as CSV by Jeff. **Sales** has one row per sale; **Sales Items** has one row per line of a sale. The import endpoint (`POST /import`, spec §5.5) reads them into `fact_takings` and `fact_takings_item` (source `sumup`, platform `till`). The other two sheets, Sales Payments and Sales Refunds, aren't used. Written from the real export's header rows on 2026-11-30 (M1 task 6); no real rows are kept.

## Where it lives

On Jeff's machine, or uploaded to a Claude session, never in the repo (spec R5.9). Synthetic examples are in `tests/fixtures/sumup/`.

To make the two files, open the export in Excel, and for each of the two sheets: **File → Save As → CSV UTF-8 (Comma delimited)**. Excel saves only the sheet you're on.

```
hub import sumup --sales <sales.csv> --items <items.csv> --from <YYYY-MM-DD> --to <YYYY-MM-DD> [--trim]
```

`--from` and `--to` are the dates the export was made for (spec R5.8). Both files are sent together and import together or not at all.

## Terms and coordinates

- **Sale:** one till transaction, identified by `Sale ID`. A **refund** is a sale with a negative `Total`. A **voided** sale (`Order Status` `VOIDED`) isn't takings and isn't imported.
- **Line:** one row of Sales Items, joined to its sale by `Sale ID`. Lines are numbered 1, 2, … in file order within their sale.
- **UK time:** `Sale Date` and `Sale Time` are Europe/London local time. A sale's `business_date` is its `Sale Date` (spec R2.5).
- **Range:** from 00:00 UK time on `--from` up to midnight at the end of `--to`.

## Layout

Both files: rows 1 to 4 are SumUp's preamble and are skipped. Row 5 is the header. Data starts at row 6. Every column listed must be in the header, once, in any order, and no others. Values are plain text: no `£` signs, no thousands separators.

- **Money:** a decimal with at most 2 places, at most 10 digits before the point and an optional leading minus, for example `0.5`, `-13.00`. An empty optional money field is null.
- **Date:** `YYYY-MM-DD`, or `DD/MM/YYYY` (how Excel in the UK may save it).
- **Time:** `HH:MM:SS` or `HH:MM`, 24-hour.
- **Count:** a whole number, optionally negative, of at most 2,147,483,647 either way.
- **Rate:** a percentage under 1000 with at most 2 decimal places, for example `20` or `5.5`.

## Fields: Sales

| Field | Type | Required | Stored as |
| :- | :- | :- | :- |
| `Sale ID` | text | yes, unique | `transaction_id` |
| `Sale Date` | date | yes | with `Sale Time`: `sold_at` (UTC) and `business_date` |
| `Sale Time` | time | yes | see `Sale Date` |
| `Order Status` | `COMPLETED` or `VOIDED` | yes | `COMPLETED` is imported; `VOIDED` is skipped and counted |
| `Net` | money | yes | `amount_net_gbp` (ex-VAT) |
| `Total` | money | yes | `amount_gross_gbp` (inc-VAT); a negative `Total` makes `kind` `refund` |
| `Quantity` | count | no | `quantity` |
| `VAT` | money | no | `extra_json` |
| `Customer Name`, `Customer Email` | text | no | **Personal**: dropped before anything is stored |
| `Staff`, `Table Opened By`, `Table Billed By` | text | no | **Personal** (staff names): dropped before anything is stored |
| `Order Notes` | text | no | **Free text, may be personal**: dropped. In its place, `order_note_mentions_refund`: true when it contains "refund" in any case |
| `Sale Type`, `Outlet`, `Outlet Tag`, `Receipt No`, `Order No`, `Goodeats Order Reference`, `Register`, `Coupon Amount`, `Promotion Amount`, `Line Discount`, `Sale Discount`, `Service Charge`, `Delivery Charge`, `Tips`, `Goodeats Transaction fee`, `Goodeats Refund`, `Goodeats Refunded AT`, `Covers`, `Split By`, `Split For`, `Eat-in/Takeaway`, `Table No`, `Table Opened At`, `Table Opened At Register`, `Table Billed At`, `Booking Provider`, `Booking Reference`, `Fulfilment Type`, `Collection/Dropoff point`, `Goodeats Accepted At`, `Goodeats Finished At`, `Customer Group`, `Donations` | text | no | `extra_json`, when not empty |

`item_name` is null for till sales: their lines are in `fact_takings_item`. `fees_gbp` and `original_business_date` are null (the Sales sheet doesn't link a refund to its sale). `Booking Provider` and `Booking Reference` are also stored as `booking_provider` and `booking_reference`, so a till payment can be matched to a booking (spec O19).

## Fields: Sales Items

| Field | Type | Required | Stored as |
| :- | :- | :- | :- |
| `Sale ID` | text | yes | `transaction_id`; must be a sale in the Sales file |
| `Product ID` | text | no | `product_id` |
| `Product Name` | text | no | `item_name` (untrusted text) |
| `Category` | text | no | `category` (untrusted text) |
| `Quantity` | count | no | `quantity` |
| `VAT Rate` | rate | no | `vat_rate`, for example `5` or `20` |
| `Net` | money | yes | `amount_net_gbp` (ex-VAT) |
| `VAT` | money | no | `vat_gbp` |
| `Total` | money | yes | `amount_gross_gbp` (inc-VAT) |
| `Staff` | text | no | **Personal**: dropped |
| `Item Notes` | text | no | **Free text, may be personal**: dropped. In its place, `item_note_mentions_party`: true when it contains "party" in any case (spec O4) |
| `Sale Date`, `Sale Time`, `Order Status` | | no | not stored: the sale's are used |
| `Register`, `Item Type`, `Unit Price`, `Line Discount`, `Sale Discount`, `VAT Description`, `Eat-in/Takeaway`, `Promotion`, `Account Code` | text | no | `extra_json`, when not empty |

`extra_json` holds the non-empty values by column name, plus the flag. The raw copy (`raw_payload`, one per file) holds every row as received, minus the personal columns, with the flag in place of the notes (spec R9.1).

## Validation rules

The import reads both files first. Any problem means nothing is imported, and the error lists each problem's file, row (the spreadsheet row number: the header is row 5) and column, never a value (spec R5.4). Each rule has a passing and a failing test in `tests/sources/test_sumup_parse.py`.

1. Each file is UTF-8 text (a byte-order mark is allowed) with no NUL characters, and at least 5 rows. Row 5 has every column for its sheet, once, and no others. Otherwise the file is rejected before any data row is read, naming the missing, unexpected or repeated columns.
2. The Sales file has at least one data row.
3. `Sale ID` isn't empty, and no two Sales rows share one.
4. `Sale Date` is a date and `Sale Time` a time, as above, and the time exists in UK time (not in the hour skipped when the clocks go forward). A time in the repeated hour when the clocks go back is taken as the first one.
5. `Order Status` is `COMPLETED` or `VOIDED`.
6. Sales: `Net` and `Total` are money, `VAT` money or empty, `Quantity` a count or empty.
7. Items: `Sale ID` is a sale in the Sales file. `Net` and `Total` are money, `VAT` money or empty, `Quantity` a count or empty, `VAT Rate` a rate or empty.
8. Every sale's `Sale Date` is within `--from` to `--to`. With `--trim`, sales outside are dropped and counted instead, with their lines, before any other rule is checked, so a long export can be imported a month at a time.

Lines of voided or trimmed sales are dropped with their sale.

## How an import changes the store

- The range replaces what's stored for it (spec R5.8). A stored SumUp sale whose `sold_at` falls in the range and isn't imported from the file (missing, or now voided) is removed with its lines, and counted.
- A sale whose `Sale ID` is already stored is updated if anything changed, else left alone (spec R5.2). Each imported sale's lines are replaced by the file's. The import reports new, unchanged, replaced and removed sales, skipped voided sales, trimmed sales if any, and the number of lines.
- Importing the same files twice changes nothing the second time.

## Example

A complete, valid pair (synthetic). Sales, with its preamble:

```
Sales
Synthetic Outlet
01/11/2026 - 02/11/2026

Sale ID,Sale Date,Sale Time,Sale Type,Order Status,Outlet,Outlet Tag,Customer Name,Customer Email,Receipt No,Order No,Goodeats Order Reference,Register,Staff,Coupon Amount,Promotion Amount,Line Discount,Sale Discount,Quantity,Net,VAT,Service Charge,Delivery Charge,Total,Tips,Goodeats Transaction fee,Goodeats Refund,Goodeats Refunded AT,Covers,Order Notes,Split By,Split For,Eat-in/Takeaway,Table No,Table Opened At,Table Opened By,Table Opened At Register,Table Billed At,Table Billed By,Booking Provider,Booking Reference,Fulfilment Type,Collection/Dropoff point,Goodeats Accepted At,Goodeats Finished At,Customer Group,Donations
s-0001,2026-11-01,14:30:00,INSTORE,COMPLETED,Synthetic Outlet,,,,1001,1,,Main Register,Sam,,,0,0,2,10.00,2.00,0,0,12.00,0,,,,,,,,,,,,,,,,,,,,,,
s-0002,2026-11-02,10:05:00,INSTORE,COMPLETED,Synthetic Outlet,,,,1002,2,,Main Register,Sam,,,0,0,-1,-5.00,-1.00,0,0,-6.00,0,,,,,Refund,,,,,,,,,,,,,,,,,
```

Sales Items:

```
Sales Items
Synthetic Outlet
01/11/2026 - 02/11/2026

Sale ID,Sale Date,Sale Time,Order Status,Register,Staff,Product ID,Product Name,Category,Item Type,Quantity,Unit Price,Line Discount,Sale Discount,VAT Description,VAT Rate,Net,VAT,Total,Eat-in/Takeaway,Item Notes,Promotion,Account Code
s-0001,2026-11-01,14:30:00,COMPLETED,Main Register,Sam,p-1,Synthetic ticket,Tickets,Product,1,6,0,0,20% VAT,20,5.00,1.00,6.00,,,,
s-0001,2026-11-01,14:30:00,COMPLETED,Main Register,Sam,p-2,MISC,Misc,Product,1,6,0,0,20% VAT,20,5.00,1.00,6.00,,Party,,
s-0002,2026-11-02,10:05:00,COMPLETED,Main Register,Sam,p-1,Synthetic ticket,Tickets,Product,-1,6,0,0,20% VAT,20,-5.00,-1.00,-6.00,,,,
```

## Versioning and migration

The version is this doc's: a file isn't marked. If SumUp changes its columns, imports fail at rule 1 until this doc and the import are updated together (a version bump, approved by Jeff). Stored rows keep their raw copy, so they can be rebuilt after a change.

## Changelog

- DRAFT — 2026-11-30 — first draft, from the real export's header rows (M1 task 6).
- DRAFT — 2026-12-01 — `Booking Provider` and `Booking Reference` also stored in their own columns (M1 task 6b).
