# Beyonk transactions export format

**Version:** DRAFT
**Owner:** Jeff. Changes need Jeff's approval and a version bump; Claude doesn't edit this doc without it.

## Purpose

What `hub import beyonk` accepts: Beyonk's transactions export, one row per charge or refund, as Jeff downloads it from Beyonk. The import endpoint (`POST /import`, spec §5.5) reads it into `fact_takings` (source `beyonk`, platform `bookings`). Written from the real export's header row on 2026-11-30 (M1 task 6); no real rows were seen or kept.

It holds sales only. Session dates, cancelled bookings and line items come from Beyonk's bookings export (`docs/beyonk-bookings-export-format.md`), linked by booking reference (spec O18).

## Where it lives

On Jeff's machine, or uploaded to a Claude session, never in the repo (spec R5.9). Synthetic examples are in `tests/fixtures/beyonk/`.

```
hub import beyonk <file.csv> --from <YYYY-MM-DD> --to <YYYY-MM-DD> [--trim]
```

`--from` and `--to` are the dates the export was made for (spec R5.8).

## Terms and coordinates

- **Charge:** a payment by a customer. **Refund:** money paid back, as its own row with a negative `amount`.
- **UK date:** a time's calendar date in Europe/London. A row's UK date is `created_utc`'s, with no late-night cut-off (spec R2.5).
- **Range:** from 00:00 UK time on `--from` up to midnight at the end of `--to`.

## Fields

The first line is the header. Every column below must be there, once, in any order, and no others. Values are plain text: no `£` signs, no thousands separators.

| Field | Type | Required | Meaning | Stored as |
| :- | :- | :- | :- | :- |
| `type` | `charge` or `refund` | yes | What the row is. | `kind`: `sale` or `refund` |
| `created_utc` | `YYYY-MM-DDTHH:MM:SSZ` (fractional seconds allowed) | yes | When it was paid or refunded, UTC. | `sold_at`; its UK date is `business_date` |
| `created_local` | text | no | The same time in local time. | not stored: `created_utc` is used |
| `transaction_id` | text | yes | Beyonk's ID for the row, unique in the file. | `transaction_id` |
| `source_transaction_id` | text | for a refund | The charge a refund pays back. | `extra_json`; the charge's `business_date` becomes the refund's `original_business_date`, whether the charge is imported before the refund, with it, or after it |
| `customer_name` | text | no | **Personal.** | dropped before anything is stored |
| `customer_email` | text | no | **Personal.** | dropped before anything is stored |
| `currency` | `gbp`, any case | yes | Anything else fails the import (spec R3.3). | not stored |
| `amount` | money | yes | What the customer paid, VAT included. Negative for a refund. | `amount_gross_gbp` |
| `payment_processor` | text | no | | `extra_json` |
| `net_processing_fee` | money | no | Card processing fee, ex-VAT. | `extra_json` |
| `net_beyonk_fee` | money | no | Beyonk's fee, ex-VAT. | `extra_json` |
| `beyonk_vat` | money | no | VAT on the fees (not on the ticket). | `extra_json` |
| `gross_fees` | money | no | All fees, VAT included. | `fees_gbp` |
| `net_revenue` | money | no | `amount` minus `gross_fees`: after fees, still inc-VAT. Not ex-VAT (spec R3.4). | `extra_json` |
| `description` | text | no | What was bought, as Beyonk names it, ending with the booking reference in brackets. Untrusted text. | `item_name`; the bracketed code at its end, if any, is `booking_reference` |
| `payout_id` | text | no | | `extra_json` |
| `payout_arrival` | text | no | | `extra_json` |

**Money** is a decimal with at most 2 places, at most 10 digits before the point and an optional leading minus, for example `62.3`, `-12.50`, `0`. An empty optional money field is stored as null.

**Not stored:** `amount_net_gbp` is null for bookings. The export has no ex-VAT amount, and one booking can mix VAT rates (spec R3.4). `quantity` is null. `session_at` and `session_date` come from the booking with the same reference, in `v_takings`, once the bookings export is imported.

`extra_json` holds the non-empty values of the columns marked so above, by column name. The raw copy (`raw_payload`) holds every row of the file as received, minus `customer_name` and `customer_email` (spec R9.1).

## Validation rules

The import reads the whole file first. Any problem means nothing is imported, and the error lists each problem's row (the spreadsheet row number: the header is row 1) and column, never a value (spec R5.4). Each rule has a passing and a failing test in `tests/sources/test_beyonk_parse.py`.

1. The file is UTF-8 text (a byte-order mark is allowed) with no NUL characters. Its header has every column above, once, and no others. Otherwise it's rejected before any row is read, naming the missing, unexpected or repeated columns.
2. The file has at least one row.
3. `type` is `charge` or `refund`.
4. `transaction_id` isn't empty, and no two rows share one.
5. `created_utc` is a UTC time as above.
6. `currency` is `gbp`, in any case (spec R3.3).
7. `amount` is money; the other money columns are money or empty.
8. A charge's `amount` is zero or more; a refund's is zero or less.
9. A refund has a `source_transaction_id`.
10. Every row's UK date is within `--from` to `--to`. With `--trim`, rows outside are dropped and counted instead, before any other rule is checked, so a long export can be imported a month at a time.

## How an import changes the store

- The range replaces what's stored for it (spec R5.8). A stored Beyonk row whose `created_utc` falls in the range and isn't in the file is removed, and counted. Rows outside the range aren't touched.
- A row whose `transaction_id` is already stored is updated if anything changed, else left alone (spec R5.2). The import reports new, unchanged, replaced and removed counts, and trimmed rows if any.
- Importing the same file twice changes nothing the second time.

## Example

A complete, valid file (synthetic):

```
"type","created_utc","created_local","transaction_id","source_transaction_id","customer_name","customer_email","currency","amount","payment_processor","net_processing_fee","net_beyonk_fee","beyonk_vat","gross_fees","net_revenue","description","payout_id","payout_arrival"
"charge","2026-11-02T10:15:00Z","2026-11-02 10:15:00","ch_SYNTHETIC0001",,"Test Person","test@example.com","gbp","25","beyonk","0.60","0.80","0.28","1.68","23.32","[Beyonk] Synthetic Ticket (abc123)",,
"refund","2026-11-03T09:00:00Z","2026-11-03 09:00:00","re_SYNTHETIC0002","ch_SYNTHETIC0001","Test Person","test@example.com","gbp","-25","beyonk","0","0","0","0","-25","[Beyonk] Synthetic Ticket (abc123)",,
```

## Versioning and migration

The version is this doc's: a file isn't marked. If Beyonk changes its columns, imports fail at rule 1 until this doc and the import are updated together (a version bump, approved by Jeff). Stored rows keep their raw copy, so they can be rebuilt after a change.

## Changelog

- DRAFT — 2026-11-30 — first draft, from the real export's header row (M1 task 6).
- DRAFT — 2026-12-01 — `description`'s bracketed code stored as `booking_reference`; session dates come from the bookings export (M1 task 6b).
