# Database schema and views

**Version:** v1.4 (agreed 2026-12-01; v1 agreed 2026-11-29)
**Owner:** Jeff. Changes need Jeff's approval and a version bump; Claude doesn't edit this doc without it.

## Purpose

This is the shape of ArcadeHub's one Postgres database (spec §6). Ingest jobs and the import endpoint write the tables. The MCP server reads only the `v_*` views, and Claude sees those views' names, columns and definitions through `catalogue`. So view and column names here are model-facing wording, and the definitions are what `catalogue` will say.

Producers: `hub migrate` (creates everything), the sync job and `/import` (ingest role), the two context tools (context role). Consumers: the MCP tools (read role), and Claude through `query`.

## Where it lives

- One Neon Postgres database, schema `public`. Plain SQL migrations in `migrations/`, applied in filename order by `hub migrate` and recorded in `schema_migrations`.
- A test (`tests/db/test_schema_contract.py`) checks every table and view below against the migrated database: same names, same columns, same types. If this doc and the migrations disagree, `make check` fails.

## Terms and conventions

- **`unit_id`**: the arcade site, on every table. Today there's one row in `dim_unit`.
- **`source`**: one platform feed (spec §4 Terms), a key into `dim_source`. M1 sources: `bank_holidays`, `meta_page`, `instagram`, `meta_content`, `instagram_stories`, `meta_ads`, `beyonk`, `sumup`.
- **`platform`**: what a person calls the place the data came from. Marketing: `meta` (later `google`, `chatgpt`, `reddit`). Organic and content: `facebook`, `instagram` (`meta_content` covers both, so its own platform is `meta`, and each item says which). Takings: `till` (SumUp) and `bookings` (Beyonk). Bank holidays: `gov_uk`. Views show `platform`; tables store `source`, and `dim_source` maps one to the other.
- **Business date** (`date`, `business_date`): a date in Europe/London (R2.1). Marketing and organic rows use the platform's own calendar day. Takings use the date they were paid on, with no late-night cut-off (R2.5).
- **Timestamps** are `timestamptz`, stored and shown in UTC (R2.1), and end in `_at`.
- **Money** is `numeric`, never a float (R3.1), GBP only (R3.3), and every money column ends in `_gbp`. Its definition says net or gross of VAT (R3.2). Ad-platform money has 6 decimal places (Google reports micros); takings have 2.
- **Nulls**: a metric the platform didn't give is null, never zero (R4.3). A value Meta withheld for being small is null and its column name is listed in `below_threshold` (R4.7).
- **Untrusted**: free text written on a platform or by a person (captions, ad and campaign names, item names, notes). Marked **U** below. Tools list these columns on the result's `untrusted` line (R7.6).
- **Every business date in a fact table has a `dim_calendar` row** (R6.2). This is a foreign key, so a fact can't be written for a date the calendar doesn't have.
- **`sync_run_id`** on every ingested row points at the `sync_log` run that last wrote it; **`raw_payload_id`** at the stored payload it was derived from (R1.5).

## Tables

Only the roles in [Roles](#roles) can reach these. Claude can't read any table directly.

### `schema_migrations`
Grain: one row per applied migration file.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `filename` | text | no | Primary key. For example `0001_initial.sql`. |
| `sha256` | text | no | Checksum of the file when it was applied. `hub migrate` refuses to run if an applied file has changed. |
| `applied_at` | timestamptz | no | When it was applied. |

### `dim_unit`
Grain: one row per arcade site.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id` | text | no | Primary key. Today `hemel`. |
| `name` | text | no | The site's name. |
| `time_zone` | text | no | IANA time zone for business dates. `Europe/London`. |

Seeded by the migration with the one site (its name is already public in the spec).

### `dim_source`
Grain: one row per source.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `source` | text | no | Primary key. One of the M1 sources above. |
| `platform` | text | no | See Terms. |
| `kind` | text | no | `api` (scheduled sync), `import` (CSV via `hub import`), `webhook` (pushed by the platform), or `reference` (public data, like bank holidays). |
| `description` | text | no | One line, shown in `catalogue`. |

Seeded by the migration with the eight M1 sources. A later source adds its row in its own migration.

### `dim_account`
Grain: one row per platform account (Page, Instagram account, ad account).

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id` | text | no | |
| `source` | text | no | |
| `account_id` | text | no | The platform's own ID. Primary key with `source`. |
| `name` | text | yes | **U** The account's name on the platform. |
| `time_zone` | text | yes | The account's own time zone (R2.2). Null if the platform doesn't say. |
| `currency` | text | yes | ISO 4217 code. Anything but `GBP` fails the run (R3.3). |
| `updated_at` | timestamptz | no | |

### `dim_calendar`
Grain: one row per unit per date.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id` | text | no | Primary key with `date`. |
| `date` | date | no | |
| `dow` | smallint | no | ISO day of week: 1 Monday … 7 Sunday. |
| `dow_name` | text | no | `Mon` … `Sun`. |
| `week_start` | date | no | The Monday of its week (weeks run Monday to Sunday, `docs/mcp-api.md`). |
| `month_start` | date | no | The first of its month. |
| `is_bank_holiday` | boolean | no | England and Wales bank holiday, from GOV.UK's list. |
| `bank_holiday_name` | text | yes | GOV.UK's title for it, when `is_bank_holiday`. |

Written by the ingest role from `core/calendar.py`. The school period isn't stored here: it's worked out when read, in `v_calendar`, from `school_periods`. That way a `set_school_period` call shows up straight away, and the context role never needs to write the calendar (spec R6.1).

### `sync_log`
Grain: one row per sync run, import or webhook delivery (R1.6).

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `sync_run_id` | bigint | no | Primary key, generated. |
| `unit_id` | text | no | |
| `source` | text | no | |
| `run_kind` | text | no | `incremental`, `backfill`, `rebuild`, `import`, `webhook` or `poll`. |
| `started_at` | timestamptz | no | |
| `finished_at` | timestamptz | yes | Null while running. |
| `date_from`, `date_to` | date | yes | Business dates the run covered. |
| `status` | text | no | `running`, `success` or `failed`. |
| `rows_inserted`, `rows_updated`, `rows_deleted` | integer | yes | Counts of fact rows. |
| `error_type` | text | yes | A short code, for example `auth_expired`, `rate_limited`, `bad_currency`. |
| `error_summary` | text | yes | Plain words, never payload data or figures (R1.6, R9.2). |

### `raw_payload`
Grain: one row per API response, webhook body or import file, as received minus personal data (R1.5, R9.1). Kept indefinitely. Never readable by Claude.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `raw_payload_id` | bigint | no | Primary key, generated. |
| `unit_id` | text | no | |
| `source` | text | no | |
| `sync_run_id` | bigint | no | The run that received it. |
| `received_at` | timestamptz | no | |
| `request` | text | no | What was asked for, for example an endpoint path and date range, or an import file's name. No credentials. |
| `payload` | jsonb | no | The body. An import file is stored as a JSON array of row objects, with personal columns removed. |
| `sha256` | text | no | Checksum of `payload`, so a repeated delivery can be spotted. |

### `fact_marketing_daily`
Grain: one row per unit, source, account, date, campaign, ad group and ad. Unique on those; ad group and ad may be null for platforms or campaigns that only report higher up (Google, M2).

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id`, `source`, `account_id` | text | no | |
| `date` | date | no | The platform's calendar day. |
| `campaign_id` | text | no | |
| `ad_group_id` | text | yes | Meta calls this an ad set. |
| `ad_id` | text | yes | |
| `spend_gbp` | numeric(18,6) | yes | Amount spent, excluding VAT, as the platform reports it. |
| `impressions` | bigint | yes | Times the ad was shown. Meta reports this as Views (renamed Nov 2025). |
| `clicks` | bigint | yes | All clicks. |
| `link_clicks` | bigint | yes | Clicks through to the destination. |
| `conversions` | numeric(18,4) | yes | Conversions as the platform counts them (can be fractional on Google). Which events count is agreed in task 10 (O11). |
| `conversion_value_gbp` | numeric(18,6) | yes | Value the platform attributes to those conversions, as reported (VAT treatment as the advertiser set it up; the definition in `catalogue` says so). |
| `metrics_json` | jsonb | no | Platform-specific extras, by ArcadeHub metric name (R4.2). `{}` when none. |
| `below_threshold` | text[] | no | Names of metrics withheld for small counts (R4.7). `{}` when none. |
| `sync_run_id`, `raw_payload_id` | bigint | no | |

### `dim_campaign`
Grain: one row per campaign, with its latest name. Primary key: `source`, `account_id`, `campaign_id`.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id`, `source`, `account_id` | text | no | |
| `campaign_id` | text | no | The platform's ID. |
| `name` | text | yes | **U** Latest name on the platform. |
| `status` | text | yes | Latest delivery status as the platform words it, for example `ACTIVE`, `PAUSED`. |
| `updated_at` | timestamptz | no | |

### `dim_ad_group`
Grain: one row per ad group (Meta: ad set), with its latest name. Primary key: `source`, `account_id`, `ad_group_id`.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id`, `source`, `account_id` | text | no | |
| `ad_group_id` | text | no | The platform's ID. |
| `campaign_id` | text | no | Its campaign. |
| `name` | text | yes | **U** Latest name on the platform. |
| `status` | text | yes | As on `dim_campaign`. |
| `updated_at` | timestamptz | no | |

### `dim_ad`
Grain: one row per ad, with its latest name. Primary key: `source`, `account_id`, `ad_id`.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id`, `source`, `account_id` | text | no | |
| `ad_id` | text | no | The platform's ID. |
| `ad_group_id` | text | no | Its ad group. |
| `name` | text | yes | **U** Latest name on the platform. |
| `status` | text | yes | As on `dim_campaign`. |
| `updated_at` | timestamptz | no | |

### `fact_reach_period`
Grain: one row per reported period, exactly as the platform reported it (R4.1). Never summed.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id`, `source`, `account_id` | text | no | |
| `level` | text | no | `account`, `campaign`, `ad_group` or `ad`. |
| `object_id` | text | no | The account, campaign, ad group or ad ID. |
| `period_start`, `period_end` | date | no | The period the platform's figure covers, inclusive. A daily figure has both equal. |
| `reach` | bigint | yes | Unique people or accounts reached in that period. Meta reports this as Viewers (renamed Jun 2026). |
| `frequency` | numeric(10,4) | yes | Average times each was reached, in that period. |
| `below_threshold` | text[] | no | |
| `sync_run_id`, `raw_payload_id` | bigint | no | |

Unique on unit, source, account, level, object and period. Organic account reach (Page, Instagram) goes here too, at `level = account`, so no daily table holds a reach column.

### `fact_organic_daily`
Grain: one row per unit, source, account and date. Account-level organic metrics for the Facebook Page and Instagram account. Task 8 confirms the list against Meta's current metrics; anything else goes in `metrics_json`.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id`, `source`, `account_id` | text | no | |
| `date` | date | no | The platform's calendar day. |
| `views` | bigint | yes | Times the account's content was shown that day. |
| `interactions` | bigint | yes | Likes, comments, shares, saves and replies that day. |
| `profile_visits` | bigint | yes | Visits to the Page or profile. |
| `link_clicks` | bigint | yes | Taps on the website or contact links on the profile. |
| `followers` | bigint | yes | Follower count at the end of the day. A level, not a sum: don't add across days. |
| `follows` | bigint | yes | New follows that day. |
| `metrics_json` | jsonb | no | |
| `below_threshold` | text[] | no | |
| `sync_run_id`, `raw_payload_id` | bigint | no | |

### `dim_content`
Grain: one row per post, reel or story.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id`, `source`, `account_id` | text | no | |
| `content_id` | text | no | The platform's media or post ID. Primary key with `source`. |
| `platform` | text | no | `facebook` or `instagram`. |
| `content_type` | text | no | `post`, `reel`, `story` or `album`. |
| `published_at` | timestamptz | no | |
| `published_date` | date | no | `published_at` as a Europe/London date (no cut-off). |
| `permalink` | text | yes | Link to it on the platform. |
| `caption` | text | yes | **U** The caption or post text. |
| `updated_at` | timestamptz | no | |

### `fact_content`
Grain: one row per item: its latest metrics (R4.5).

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id`, `source`, `content_id` | text | no | Primary key: `source`, `content_id`. |
| `captured_at` | timestamptz | no | When these figures were read. |
| `views` | bigint | yes | Times it was shown, lifetime. |
| `reach` | bigint | yes | Unique accounts reached by this one item, lifetime. Not addable across items. |
| `likes`, `comments`, `shares`, `saves` | bigint | yes | Lifetime. |
| `profile_visits` | bigint | yes | Profile visits from this item, lifetime. |
| `follows` | bigint | yes | Follows from this item, lifetime. |
| `metrics_json` | jsonb | no | |
| `below_threshold` | text[] | no | |
| `sync_run_id`, `raw_payload_id` | bigint | no | |

### `fact_content_snapshot`
Grain: one row per item per capture. Daily for 28 days after publishing (R4.5); for stories, each webhook delivery and each poll (R4.6). Never overwritten: the ingest role can insert here but not update or delete.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id`, `source`, `content_id` | text | no | |
| `capture_method` | text | no | `daily`, `webhook` or `poll`. |
| `captured_at` | timestamptz | no | |
| `snapshot_date` | date | no | `captured_at` as a Europe/London date. |
| `is_final` | boolean | no | True for a story's webhook capture, false otherwise. A story with only `poll` captures is possibly short of final (R4.6). |
| `views`, `reach`, `likes`, `comments`, `shares`, `saves`, `profile_visits`, `follows` | bigint | yes | As on `fact_content`, as of `captured_at`. |
| `metrics_json` | jsonb | no | |
| `below_threshold` | text[] | no | |
| `sync_run_id`, `raw_payload_id` | bigint | no | |

Unique on source, content, method and `captured_at`; at most one `daily` row per item per `snapshot_date`, and one `webhook` row per story.

### `fact_takings`
Grain: one row per till sale or booking payment, refund included, identified by the source's own ID (R5.2). Written by `/import` from the formats in `docs/sumup-export-format.md` and `docs/beyonk-export-format.md`.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id`, `source` | text | no | `source` is `sumup` (till) or `beyonk` (bookings). |
| `transaction_id` | text | no | The source's own transaction or order ID. Primary key with `source`. |
| `kind` | text | no | `sale` or `refund`. |
| `sold_at` | timestamptz | no | When it was paid (or refunded). |
| `business_date` | date | no | `sold_at` as a Europe/London date (R2.5). For a refund, the refund's own date (R5.7). |
| `original_business_date` | date | yes | Refunds only, when the export gives it: the business date of the sale it refunds (R5.7). |
| `item_name` | text | yes | **U** Bookings: what was bought, as Beyonk names it. Null for till sales: their products are listed per line. |
| `quantity` | integer | yes | Items or tickets in the transaction. |
| `amount_net_gbp` | numeric(12,2) | yes | Amount excluding VAT. Null for bookings, whose export has no ex-VAT amount (R3.4). Negative for a refund. |
| `amount_gross_gbp` | numeric(12,2) | yes | Amount including VAT, when the export gives it. Negative for a refund. |
| `extra_json` | jsonb | no | Other non-personal columns from the export, by name, and the till's `order_note_mentions_refund` flag. |
| `fees_gbp` | numeric(12,2) | yes | Bookings only: the fees Beyonk and the card processor kept, including VAT. |
| `booking_reference` | text | yes | The booking the row is for: for a booking payment, Beyonk's reference from the end of `item_name`; for a till sale, SumUp's `Booking Reference`. Empty when there's none. |
| `booking_provider` | text | yes | Till sales only: SumUp's `Booking Provider`, when the sale was linked to a booking. |
| `sync_run_id`, `raw_payload_id` | bigint | no | |

### `fact_takings_item`
Grain: one row per line of a till sale (a booking's tickets and add-ons are in `fact_booking_item`). Primary key: `source`, `transaction_id`, `line_no`. A sale's lines are replaced whenever the sale is imported, and go when it goes.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id`, `source` | text | no | |
| `transaction_id` | text | no | The sale the line belongs to, in `fact_takings`. |
| `line_no` | integer | no | 1, 2, … in the export's order within the sale. |
| `product_id` | text | yes | The source's own product ID. |
| `item_name` | text | yes | **U** Product name as the source shows it. |
| `category` | text | yes | **U** Product category as set up on the till. |
| `quantity` | integer | yes | Items on the line. Negative for a refund. |
| `vat_rate` | numeric(5,2) | yes | VAT rate in percent, for example 20.00. |
| `amount_net_gbp` | numeric(12,2) | yes | Line amount excluding VAT. Negative for a refund. |
| `vat_gbp` | numeric(12,2) | yes | VAT on the line. Negative for a refund. |
| `amount_gross_gbp` | numeric(12,2) | yes | Line amount including VAT. Negative for a refund. |
| `extra_json` | jsonb | no | Other non-personal columns from the export, by name, and the `item_note_mentions_party` flag. |
| `sync_run_id`, `raw_payload_id` | bigint | no | |

### `fact_booking`
Grain: one row per Beyonk booking, cancelled or not, paid on Beyonk or at the till (R5.3, R5.7, O19). Written by `/import` from `docs/beyonk-bookings-export-format.md`. Charges and refunds in `fact_takings` take their session from here, through `booking_reference`.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id`, `source` | text | no | `source` is `beyonk_bookings`. |
| `booking_reference` | text | no | Beyonk's booking reference. Primary key with `source`. Charges and refunds carry it too. |
| `sold_at` | timestamptz | no | When the booking was made. |
| `business_date` | date | no | `sold_at` as a Europe/London date (R2.5). |
| `session_at` | timestamptz | yes | When the session starts. Empty when Beyonk gives only its date. |
| `session_end_at` | timestamptz | yes | When the session ends. |
| `session_date` | date | no | The session's Europe/London date (R5.3). |
| `cancelled` | boolean | no | True when the booking was cancelled (R5.7). |
| `channel` | text | no | How the booking was made, as Beyonk records it, for example `booking_system`. `external` is a booking entered by staff and paid at the till. |
| `paid_at_till` | boolean | no | True when `channel` is `external`: the booking's money is in the till's takings, not Beyonk's (R5.6). |
| `experience_id` | text | yes | Beyonk's ID for what was booked. |
| `experience_name` | text | yes | **U** What was booked, as Beyonk names it. |
| `ticket_count` | integer | yes | Tickets in the booking. |
| `attendee_count` | integer | yes | People the booking is for. |
| `recorded_attendees` | integer | yes | People checked in. |
| `has_voucher` | boolean | no | True when a voucher code was used. The code isn't kept. |
| `payment_gbp` | numeric(12,2) | yes | What the customer paid on Beyonk, including VAT. |
| `refunds_gbp` | numeric(12,2) | yes | What was paid back, as Beyonk shows it. |
| `balance_gbp` | numeric(12,2) | yes | Payment less refunds, as Beyonk shows it. |
| `customer_booking_fee_gbp` | numeric(12,2) | yes | The booking fee the customer paid, as Beyonk shows it. |
| `beyonk_fee_gbp` | numeric(12,2) | yes | Beyonk's fee, including VAT. |
| `processing_fee_gbp` | numeric(12,2) | yes | The card processing fee, including VAT. |
| `net_revenue_gbp` | numeric(12,2) | yes | Payment less Beyonk's and the card processor's fees, still including VAT (R3.4). |
| `heard_about` | text | yes | The customer's answer to "Where did you hear about us?": Google, Local, Facebook, Instagram, Friend or TikTok, or other for any other answer. Empty when not asked or not answered. |
| `extra_json` | jsonb | no | Other non-personal columns from the export, by name. |
| `sync_run_id`, `raw_payload_id` | bigint | no | |

### `fact_booking_item`
Grain: one row per ticket type or add-on in a booking. Primary key: `source`, `booking_reference`, `line_no`. A booking's lines are replaced whenever it's imported, and go when it goes. The export gives no prices for them.

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `unit_id`, `source` | text | no | |
| `booking_reference` | text | no | The booking the line belongs to, in `fact_booking`. |
| `line_no` | integer | no | 1, 2, …: ticket types in the export's column order, then add-ons in the order listed. |
| `kind` | text | no | `ticket` or `addon`. |
| `item_name` | text | no | **U** The ticket type or add-on, as Beyonk names it. |
| `quantity` | integer | no | How many of it the booking has. |
| `sync_run_id`, `raw_payload_id` | bigint | no | |

### `annotations`
Grain: one row per note (§4.8). Append-only: nothing is updated or deleted (R8.3).

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `annotation_id` | bigint | no | Primary key, generated. Later entries have higher IDs. |
| `unit_id` | text | no | |
| `date_from`, `date_to` | date | no | Inclusive; `date_from` ≤ `date_to`. |
| `note` | text | no | **U** 1–500 characters. No personal data (R8.4). |
| `created_at` | timestamptz | no | |

### `school_periods`
Grain: one row per entry (§4.8). Append-only. For any date, the entry with the highest `entry_id` that covers it wins (R8.3).

| Column | Type | Null | Meaning |
| :- | :- | :- | :- |
| `entry_id` | bigint | no | Primary key, generated. |
| `unit_id` | text | no | |
| `date_from`, `date_to` | date | no | Inclusive; `date_from` ≤ `date_to`. |
| `period` | text | no | `term`, `half_term`, `holiday` or `inset`. |
| `source_note` | text | no | **U** Where the dates came from, 1–200 characters. |
| `created_at` | timestamptz | no | |

## Views

The only things Claude can read. Each is a plain projection of the tables above, with names joined in and `source` mapped to `platform`. `metrics` (task 11) builds on these; it may add views then, with a version bump.

| View | Grain | Columns |
| :- | :- | :- |
| `v_calendar` | unit, date | `unit_id`, `date`, `dow`, `dow_name`, `week_start`, `month_start`, `is_bank_holiday`, `bank_holiday_name`, `school_period` (`term`, `half_term`, `holiday`, `inset`, or `unknown` when no entry covers the date: R6.2, never assumed to be term) |
| `v_sources` | source | `source`, `platform`, `kind`, `description` |
| `v_accounts` | source, account | `unit_id`, `source`, `platform`, `account_id`, `name` **U**, `time_zone`, `currency` |
| `v_sync_runs` | run | `sync_run_id`, `unit_id`, `source`, `run_kind`, `started_at`, `finished_at`, `date_from`, `date_to`, `status`, `rows_inserted`, `rows_updated`, `rows_deleted`, `error_type`, `error_summary` |
| `v_marketing_daily` | unit, source, account, date, campaign, ad group, ad | `unit_id`, `source`, `platform`, `account_id`, `date`, `campaign_id`, `campaign_name` **U**, `ad_group_id`, `ad_group_name` **U**, `ad_id`, `ad_name` **U**, `spend_gbp`, `impressions`, `clicks`, `link_clicks`, `conversions`, `conversion_value_gbp`, `metrics_json`, `below_threshold` |
| `v_reach_period` | as `fact_reach_period` | `unit_id`, `source`, `platform`, `account_id`, `level`, `object_id`, `period_start`, `period_end`, `reach`, `frequency`, `below_threshold` |
| `v_organic_daily` | unit, source, account, date | `unit_id`, `source`, `platform`, `account_id`, `date`, `views`, `interactions`, `profile_visits`, `link_clicks`, `followers`, `follows`, `metrics_json`, `below_threshold` |
| `v_content` | item | `unit_id`, `source`, `platform`, `account_id`, `content_id`, `content_type`, `published_at`, `published_date`, `permalink`, `caption` **U**, `captured_at`, `views`, `reach`, `likes`, `comments`, `shares`, `saves`, `profile_visits`, `follows`, `metrics_json`, `below_threshold` |
| `v_content_snapshots` | item, capture | `unit_id`, `source`, `platform`, `content_id`, `content_type`, `capture_method`, `captured_at`, `snapshot_date`, `days_since_published`, `is_final`, `views`, `reach`, `likes`, `comments`, `shares`, `saves`, `profile_visits`, `follows`, `metrics_json`, `below_threshold` |
| `v_takings` | transaction | `unit_id`, `source`, `platform`, `transaction_id`, `kind`, `sold_at`, `business_date`, `session_at`, `session_date` (both from the booking with the same `booking_reference`), `original_business_date`, `item_name` **U**, `quantity`, `amount_net_gbp`, `amount_gross_gbp`, `fees_gbp`, `booking_provider`, `booking_reference`, `mentions_party` (till sales: true when any line's notes mention a party) |
| `v_takings_items` | line | `unit_id`, `source`, `platform`, `transaction_id`, `line_no`, `kind`, `sold_at`, `business_date`, `product_id`, `item_name` **U**, `category` **U**, `quantity`, `vat_rate`, `amount_net_gbp`, `vat_gbp`, `amount_gross_gbp`, `item_note_mentions_party` |
| `v_bookings` | booking | `unit_id`, `source`, `platform`, `booking_reference`, `sold_at`, `business_date`, `session_at`, `session_end_at`, `session_date`, `cancelled`, `channel`, `paid_at_till`, `experience_id`, `experience_name` **U**, `ticket_count`, `attendee_count`, `recorded_attendees`, `has_voucher`, `payment_gbp`, `refunds_gbp`, `balance_gbp`, `customer_booking_fee_gbp`, `beyonk_fee_gbp`, `processing_fee_gbp`, `net_revenue_gbp`, `heard_about` |
| `v_booking_items` | booking line | `unit_id`, `source`, `platform`, `booking_reference`, `line_no`, `kind`, `item_name` **U**, `quantity`, `sold_at`, `business_date`, `session_date`, `cancelled` (the booking's) |
| `v_annotations` | note | `annotation_id`, `unit_id`, `date_from`, `date_to`, `note` **U**, `created_at` |
| `v_school_periods` | entry | `entry_id`, `unit_id`, `date_from`, `date_to`, `period`, `source_note` **U**, `created_at`, `superseded` (true when a later entry covers all of its dates) |

Not exposed: `raw_payload` (payloads stay out of Claude's reach), `schema_migrations`, `fact_takings.extra_json` and `fact_takings_item.extra_json` (until task 6a shows what's in them).

## Roles

Three group roles (`NOLOGIN`), created by the migration. Task 5 creates one login role per group in Neon, with its password in Secret Manager (`db-urls`), and grants it membership. Migrations run as the database owner, which owns every table and view.

| Role | Used by | Can |
| :- | :- | :- |
| `arcadehub_ingest` | sync job, `/import` | Select, insert, update and delete on `dim_*` (except `dim_unit`, `dim_source`: select only) and `fact_*`. Select, insert and update on `sync_log` (a run is finished, never deleted). Select and insert only on `raw_payload` (kept indefinitely) and `fact_content_snapshot` (never overwritten, R4.5). Select only on `annotations` and `school_periods`. No views. |
| `arcadehub_reader` | MCP read tools | Select on `v_*` views. Nothing else: no table, no write (R7.2). The statement timeout is set on its login role (task 5) and per connection by the server (task 3a). |
| `arcadehub_context` | `add_annotation`, `set_school_period` | Insert into `annotations` and `school_periods`, and read back the new row's ID. Select on `v_*` views, to report what an entry supersedes. Nothing else (R8.1, R8.2). |

No role but the owner can create objects, temporary tables included, and the `public` schema grants nothing to `PUBLIC`. Tests prove each line of this table, including what each role can't do.

## Validation rules

Each rule gets a passing and a failing test.

1. Every table and view in this doc exists with exactly the columns and types listed, and no other `v_*` view exists.
2. `hub migrate` on an empty database applies every file in order; a second run applies nothing; an applied file whose contents changed stops the run before anything is applied.
3. A fact row for a business date with no `dim_calendar` row is rejected (R6.2).
4. Every money column is `numeric` and ends in `_gbp` (R3.1, R3.2).
5. Every table has a `unit_id` column (except `schema_migrations` and `dim_source`, which aren't per site).
6. `school_period`, `kind` (`sale` or `refund` on takings; `ticket` or `addon` on booking lines), `capture_method`, `status`, `run_kind`, `level` and `content_type` only take the values listed.
7. The read role can select every `v_*` view and no table, and can't insert, update, delete or create anything.
8. The context role can insert into `annotations` and `school_periods` and nowhere else, and can't update or delete either.
9. The ingest role can't update or delete `fact_content_snapshot` or `raw_payload`, can't delete from `sync_log`, and can't write `annotations` or `school_periods`.
10. `v_calendar.school_period` is `unknown` for a date no entry covers, and the latest entry wins where entries overlap.

## Example

Synthetic rows from `v_calendar` (dates real, entries made up):

```
unit_id,date,dow,dow_name,week_start,month_start,is_bank_holiday,bank_holiday_name,school_period
hemel,2026-05-22,5,Fri,2026-05-18,2026-05-01,false,,term
hemel,2026-05-25,1,Mon,2026-05-25,2026-05-01,true,Spring bank holiday,half_term
hemel,2026-09-01,2,Tue,2026-08-31,2026-09-01,false,,unknown
```

## Versioning and migration

Each change is a new migration file; applied files are never edited (`hub migrate` refuses). Adding a column, table or view is a minor version (v1.1), approved in its PR. Renaming or removing anything Claude can see (a `v_*` view or column) is a major version (v2), and `docs/mcp-api.md` and the companion skill are checked in the same PR.

## Changelog

- DRAFT — 2026-11-29 — first draft, M1 task 2.
- v1 — 2026-11-29 — first agreed version (Jeff, [PR #5](https://github.com/TrapVector/ArcadeHub/pull/5)).
- v1.1 DRAFT — 2026-11-30 — M1 task 6, `migrations/0002_takings_import.sql`: `business_date` without the 04:00 cut-off; `fact_takings.amount_net_gbp` nullable and `fees_gbp` added (R3.4); `fact_takings_item` and `v_takings_items` for till lines.
- v1.2 DRAFT — 2026-12-01 — M1 task 6b, `migrations/0003_beyonk_bookings.sql`: `fact_booking`, `fact_booking_item`, `v_bookings` and `v_booking_items` from Beyonk's bookings export; `fact_takings.booking_reference` and `booking_provider`; `v_takings` takes session dates from the booking and adds `booking_provider`, `booking_reference` and `mentions_party`; `v_takings_items` adds `item_note_mentions_party` (O18, O19). `fact_takings.session_at` and `session_date`, always empty, are dropped; `v_takings` keeps both columns.
- v1.2 — 2026-12-01 — agreed: view and column names, definitions and caveats (Jeff, [PR #18](https://github.com/TrapVector/ArcadeHub/pull/18)).
- v1.3 DRAFT — 2026-12-01 — M1 task 6b, in `migrations/0003_beyonk_bookings.sql` (not yet applied anywhere): `fact_booking.heard_about` and `v_bookings.heard_about` (O20).
- v1.3 — 2026-12-01 — agreed (Jeff, [PR #18](https://github.com/TrapVector/ArcadeHub/pull/18)).
- v1.4 DRAFT — 2026-12-01 — `heard_about` can also be TikTok (definition only; no migration).
- v1.4 — 2026-12-01 — agreed (Jeff, [PR #19](https://github.com/TrapVector/ArcadeHub/pull/19)).
