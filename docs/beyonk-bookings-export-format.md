# Beyonk bookings export format

**Version:** v1.3 (agreed 2026-12-01)
**Owner:** Jeff. Changes need Jeff's approval and a version bump; Claude doesn't edit this doc without it.

## Purpose

What `hub import beyonk-bookings` accepts: Beyonk's bookings export, one row per booking, arranged by sale date, as Jeff downloads it from Beyonk. The import endpoint (`POST /import`, spec §5.5) reads it into `fact_booking` and `fact_booking_item` (source `beyonk_bookings`, platform `bookings`). Written from the real export's header row on 2026-12-01 (M1 task 6b); no real rows were kept.

It holds what Beyonk's transactions export (`docs/beyonk-export-format.md`) doesn't: each booking's session date and time (spec R5.3), whether it was cancelled (R5.7), its tickets and add-ons, and bookings with no Beyonk charge, such as those paid at the till (R5.6, O19). Money moved is still counted from the transactions export and the till.

## Where it lives

On Jeff's machine, or uploaded to a Claude session, never in the repo (spec R5.9). Synthetic examples are in `tests/fixtures/beyonk/`.

```
hub import beyonk-bookings <file.csv> --from <YYYY-MM-DD> --to <YYYY-MM-DD> [--trim]
```

`--from` and `--to` are the sale dates the export was made for (spec R5.8).

## Terms and coordinates

- **Booking:** one row, identified by `booking_id`. The same code ends the transactions export's `description`, in brackets, so a charge or refund is linked to its booking.
- **UK time:** `when`, `start` and `finish` are wall-clock times in Europe/London, like `2026-11-21 14:19` (seconds allowed). A time in the repeated hour when the clocks go back is taken as the first one; a time in the hour skipped when they go forward fails the import. (Assumed from the export; checked after Jeff's first import, spec O21.)
- **UK date:** a time's calendar date in Europe/London, with no late-night cut-off (spec R2.5). A booking's sale date is `when`'s.
- **Range:** from 00:00 UK time on `--from` up to midnight at the end of `--to`, by sale time.
- **Empty:** a cell that is blank, or holds only `-`, is empty.
- **Ticket-type column:** any column not named below. Beyonk adds one per ticket type set up on its experiences (for example `Adult (16+)`), so they change when Jeff's ticket types do. Each holds how many of that ticket the booking has.

## Fields

The first line is the header. Every column in the table must be there, once, in any order. Question columns and ticket-type columns may be added, each once. Values are plain text: no `£` signs, no thousands separators.

| Field | Type | Required | Meaning | Stored as |
| :- | :- | :- | :- | :- |
| `booking_id` | text | yes | Beyonk's booking reference, unique in the file. | `booking_reference` |
| `when` | UK time | yes | When the booking was made. | `sold_at`; its UK date is `business_date` |
| `source` | text | yes | How the booking was made, as Beyonk records it. `external` is a booking entered by staff, paid at the till. | `channel`; `paid_at_till` is true when it's `external` |
| `via` | text | no | | `extra_json` |
| `experience_id` | text | no | Beyonk's ID for what was booked. | `experience_id` |
| `experience_title` | text | no | What was booked, as Beyonk names it. Untrusted text. | `experience_name` |
| `customer_id` | text | no | **Personal**: identifies a customer. | dropped before anything is stored |
| `ticket_count` | count | no | Tickets in the booking. | `ticket_count` |
| `attendee_count` | count | no | People the booking is for. | `attendee_count` |
| `addons` | add-on list | no | Extras bought with the booking. | one `fact_booking_item` row each, `kind` `addon` |
| `voucher_code` | text | no | A gift or discount code. Works like cash, so it isn't kept. | dropped; `has_voucher` is true when it isn't empty |
| `customer_booking_fee` | money | no | The booking fee the customer paid. | `customer_booking_fee_gbp` |
| `currency` | `gbp`, any case | yes | Anything else fails the import (spec R3.3). | not stored |
| `payment` | money | no | What the customer paid on Beyonk, VAT included. | `payment_gbp` |
| `refunds` | money | no | What was paid back, as Beyonk shows it. | `refunds_gbp` |
| `balance` | money | no | `payment` less `refunds`, as Beyonk shows it. | `balance_gbp` |
| `beyonk_fee_inc_vat` | money | no | Beyonk's fee, VAT included. | `beyonk_fee_gbp` |
| `processing_fee_inc_vat` | money | no | The card processing fee, VAT included. | `processing_fee_gbp` |
| `beyonk_vat` | money | no | VAT on the fees. | `extra_json` |
| `payment_provider_fee` | money | no | | `extra_json` |
| `net_revenue` | money | no | `payment` less the fees, still VAT included (spec R3.4). | `net_revenue_gbp` |
| `date` | `YYYY-MM-DD` | yes | The session's date. | `session_date` when `start` is empty |
| `timeslot` | text | no | The session's start, as Beyonk shows it. | `extra_json` |
| `start` | UK time | no | When the session starts. | `session_at`; its UK date is `session_date` |
| `finish` | UK time | no | When the session ends. | `session_end_at` |
| `cancelled` | `yes` or `no`, any case | yes | Whether the booking was cancelled. | `cancelled` |
| `recorded_attendees` | count | no | People checked in. | `recorded_attendees` |
| `notes` | text | no | **Free text, may be personal.** | dropped before anything is stored |
| `customer_name` | text | no | **Personal.** | dropped before anything is stored |
| `customer_phone` | text | no | **Personal.** | dropped before anything is stored |
| `customer_email` | text | no | **Personal.** | dropped before anything is stored |
| `customer_address` | text | no | **Personal.** | dropped before anything is stored |
| `customer_postcode` | text | no | **Personal.** | dropped before anything is stored |
| `marketing_consent` | text | no | **Personal.** | dropped before anything is stored |
| `experience_question_<n>`, `global_question_<n>` | text | no, any number of them | A customer's answers to booking questions, each as `<question>: <answer>`. **Free text, may be personal.** | dropped before anything is stored, except the answer to "Where did you hear about us?", kept as `heard_about` (below, spec O20) |
| any other column | count | no | A ticket type: how many the booking has. The column's name is the ticket's name. Untrusted text. | one `fact_booking_item` row per ticket type above zero, `kind` `ticket` |

**Money** is a decimal with at most 10 digits before the point and an optional leading minus, for example `110.07`, `-4.5`, `0`. Beyonk sometimes writes an amount as a computer's float, like `0.47000000000000003` for 0.47: a value with more than 2 decimal places is stored as its whole number of pence when it's within a millionth of a pound of one, and fails the import otherwise (a real fraction of a penny, like `0.4675`). An empty money field is stored as null.

**Count** is a whole number, zero or more.

**Add-on list** is `Name: count`, separated by `, `, for example `Hot Dog: 2, Slush, Large: 1`. A name may hold commas: it ends at the first `: ` that is followed by a count and then `, ` or the end of the cell. Each count is a whole number, zero or more.

**Where did you hear about us?** The first question column whose question is `Where did you hear about us?` (any case) gives `heard_about`. Beyonk's option labels (any case) are stored as short names:

| Answer in the file | `heard_about` |
| :- | :- |
| `Facebook` | `Facebook` |
| `From a friend` | `Friend` |
| `Google Search` | `Google` |
| `Instagram` | `Instagram` |
| `Local - I saw you!` | `Local` |
| `Tiktok` | `TikTok` |
| `No answer provided` | empty |

It's a single-choice question, so a cell holds one label. Any answer that isn't one of these labels is stored as `other`. The value is empty when no column asks the question or it wasn't answered. No other text from the answer is kept. The labels are the question's options in Beyonk (Jeff, 2026-12-01). A new option is stored as `other` until this doc and the import are updated.

**Lines.** A booking's `fact_booking_item` rows are its ticket types above zero, in the header's order, then its add-ons, in the list's order, numbered 1, 2, … in that order. Neither has a price in the export, so lines have a quantity and no amount.

`extra_json` holds the non-empty values of the columns marked so above, by column name. The raw copy (`raw_payload`) holds every row of the file as received, minus the columns dropped above, with `has_voucher` in place of `voucher_code` and `heard_about` in place of the question columns (spec R9.1).

## Validation rules

The import reads the whole file first. Any problem means nothing is imported, and the error lists each problem's row (the spreadsheet row number: the header is row 1) and column, never a value (spec R5.4). Each rule has a passing and a failing test in `tests/sources/test_beyonk_bookings_parse.py`.

1. The file is UTF-8 text (a byte-order mark is allowed) with no NUL characters. Its header has every column in the table, once, and no column twice. Otherwise it's rejected before any row is read, naming the missing or repeated columns from the table, and counting other repeated columns without naming them.
2. The file has at least one row.
3. `booking_id` isn't empty, and no two rows share one.
4. `when` is a UK time that exists, as above. `start` and `finish` are too, or are empty.
5. `date` is a date like `2026-11-22`.
6. `currency` is `gbp`, in any case (spec R3.3).
7. The money columns are money or empty, with no fraction of a penny beyond a float's rounding.
8. `ticket_count`, `attendee_count`, `recorded_attendees` and every ticket-type column are counts or empty. A value in a column with no name fails too.
9. `cancelled` is `yes` or `no`, in any case.
10. `addons` is an add-on list or empty.
11. Every row's sale date (`when`'s UK date) is within `--from` to `--to`. With `--trim`, rows outside are dropped and counted instead, before any other rule is checked, so a long export can be imported a month at a time.

## How an import changes the store

- The range replaces what's stored for it (spec R5.8). A stored booking whose `when` falls in the range and isn't in the file is removed, with its lines, and counted. Bookings outside the range aren't touched.
- A booking whose `booking_id` is already stored is updated if anything changed, else left alone (spec R5.2). A booking's lines are replaced whenever it's imported. The import reports new, unchanged, replaced and removed counts, trimmed rows if any, and how many lines were written.
- A cancelled booking stays, with `cancelled` true (spec R5.7). Its refund, if any, is in the transactions export.
- Importing the same file twice changes nothing the second time.
- Charges and refunds from the transactions export take `session_at` and `session_date` from their booking (spec R5.3), whichever was imported first.

## Example

A complete, valid file (synthetic), with two ticket types and one question column:

```
"booking_id","when","source","via","experience_id","experience_title","customer_id","ticket_count","attendee_count","addons","voucher_code","customer_booking_fee","currency","payment","refunds","balance","beyonk_fee_inc_vat","processing_fee_inc_vat","beyonk_vat","payment_provider_fee","net_revenue","date","timeslot","start","finish","cancelled","recorded_attendees","notes","customer_name","customer_phone","customer_email","customer_address","customer_postcode","marketing_consent","global_question_1","Standard Ticket","Party Guest"
"syn001","2026-11-02 10:15","booking_system",,"exp_SYN1","Synthetic Session","cus_SYN1","2","2","Synthetic Drink: 2",,"1.00","gbp","25","0","25","1.00","0.60","0.28","-","23.40","2026-11-07","11:30","2026-11-07 11:30","2026-11-07 13:30","no","2",,"Test Person","+440000000000","test@example.com","1 Test Street","AA1 1AA","false","-","2","0"
"syn005","2026-11-03 16:00","external",,"exp_SYN2","Synthetic Party",,"10","10",,,"0","gbp","0","0","0","0","0","0","-","0","2026-11-08","14:00","2026-11-08 14:00","2026-11-08 16:00","no",,,,,,,,,,"0","10"
```

## Versioning and migration

The version is this doc's: a file isn't marked. If Beyonk renames or drops a column in the table, imports fail at rule 1 until this doc and the import are updated together (a version bump, approved by Jeff). A new column Beyonk adds is read as a ticket type: if it doesn't hold counts, imports fail at rule 8, naming it. Stored rows keep their raw copy, so they can be rebuilt after a change.

## Changelog

- DRAFT — 2026-12-01 — first draft, from the real export's header row and Jeff's notes (M1 task 6b).
- v1 — 2026-12-01 — agreed (Jeff, [PR #18](https://github.com/TrapVector/ArcadeHub/pull/18)).
- v1.1 DRAFT — 2026-12-01 — the answer to "Where did you hear about us?" kept as `heard_about`, limited to its options (spec O20).
- v1.1 — 2026-12-01 — agreed (Jeff, [PR #18](https://github.com/TrapVector/ArcadeHub/pull/18)).
- v1.2 DRAFT — 2026-12-01 — `heard_about` reads Beyonk's own option labels (for example `Google Search`), adds TikTok, and treats `No answer provided` as no answer (Jeff's list of the labels). One label per cell: it's a single-choice question (Jeff).
- v1.2 — 2026-12-01 — agreed (Jeff, [PR #19](https://github.com/TrapVector/ArcadeHub/pull/19)).
- v1.3 DRAFT — 2026-12-01 — money written as a float (for example `0.47000000000000003`) is read as its whole number of pence; a real fraction of a penny still fails (Jeff, after the first real import).
- v1.3 — 2026-12-01 — agreed (Jeff, [PR #20](https://github.com/TrapVector/ArcadeHub/pull/20)).
