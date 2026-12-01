# Running imports on your machine

How to send a Beyonk or SumUp export to ArcadeHub with `hub import`, from Ubuntu in WSL on Windows. The command sends the file to the service's `/import` endpoint with the import token. It never prints figures: only counts and dates, or which row and column is wrong (spec R5.4, R5.9).

The export formats, and what's checked, are in `docs/beyonk-export-format.md` (transactions), `docs/beyonk-bookings-export-format.md` (bookings) and `docs/sumup-export-format.md`.

## One-off setup

In an Ubuntu (WSL) terminal:

1. **Python 3.12.** `python3 --version` should print `Python 3.12.x` (Ubuntu 24.04 has it). If not: `sudo apt install python3.12`.
2. **uv**, the tool that runs the project:

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

   Then close and reopen the terminal, and check `uv --version` prints a version.
3. **The code:**

   ```bash
   git clone https://github.com/TrapVector/ArcadeHub.git ~/ArcadeHub
   cd ~/ArcadeHub
   uv sync
   ```

   *Check:* `uv run hub import --help` lists `beyonk`, `beyonk-bookings` and `sumup`.
4. **The settings.** In Cloud Shell, run the two commands in `docs/deploy.md` step 16: one prints the service's URL, the other the import token. Both are secrets. Copy each straight into `~/ArcadeHub/.env`, nowhere else:

   ```bash
   cp .env.example .env
   chmod 600 .env
   nano .env   # paste the URL after ARCADEHUB_URL= and the token after ARCADEHUB_IMPORT_TOKEN=
   ```

   `.env` is git-ignored, so it can't be committed.

To update the code later: `cd ~/ArcadeHub && git pull && uv sync`.

## Getting the files ready

- Keep exports outside `~/ArcadeHub`, for example in Windows' Downloads folder, which WSL sees as `/mnt/c/Users/<your Windows name>/Downloads/`. They're git-ignored anyway, but they don't belong in the repo.
- **Beyonk:** the transactions export as it downloads (a `.csv` file). For session dates, cancellations, tickets and add-ons, also the bookings export, arranged by sale date, as it downloads. Its `--from` and `--to` are sale dates, like the transactions export's.
- **SumUp:** open the `.xlsx` export in Excel. For the **Sales** sheet, then the **Sales Items** sheet: click the sheet's tab, then **File → Save As → CSV UTF-8 (Comma delimited)**. Excel saves only the sheet you're on, and may warn about that: that's expected. You get two `.csv` files.
- Note the dates you exported for. `--from` is the first and `--to` the last. Don't include today: it isn't over yet. If the export runs to today, set `--to` to yesterday and add `--trim`, which drops the rows outside your dates and says how many.

## Importing

From `~/ArcadeHub`. For example, one week:

```bash
uv run hub import beyonk /mnt/c/Users/<you>/Downloads/transactions.csv --from 2026-11-23 --to 2026-11-29
```

```bash
uv run hub import beyonk-bookings /mnt/c/Users/<you>/Downloads/bookings.csv --from 2026-11-23 --to 2026-11-29
```

```bash
uv run hub import sumup --sales /mnt/c/Users/<you>/Downloads/sales.csv --items /mnt/c/Users/<you>/Downloads/items.csv --from 2026-11-23 --to 2026-11-29
```

What you see (synthetic numbers):

```
Imported sumup: 2026-11-23 to 2026-11-29 (7 days).
Rows: 412 new, 1,180 unchanged, 3 replaced, 2 removed (no longer in the file).
Skipped: 4 voided sales.
Line items: 1,904.
```

- **new:** sales not stored before. **unchanged:** already stored, the same. **replaced:** already stored, and something changed. **removed:** stored for those dates, but no longer in the file (for example a sale voided since).
- Importing the same file again is safe: everything comes back unchanged.
- An export replaces exactly the dates you give, nothing else (spec R5.8).

If anything in the file is wrong, nothing is imported, and you see which rows and columns, never their values:

```
Nothing imported: 2 problems.
Sales file, row 14, column "Net": not an amount like 12.50 (at most 2 decimal places, no £ or commas).
Sales file, row 90, column "Sale Date": not a date like 2026-11-02 or 02/11/2026.
```

## A long export: a month at a time

A first import of several months is best done a month at a time from the same files, with `--trim`: the service has limited memory, and one month needs far less. For example, SumUp from June to November (`--to` for November is yesterday):

```bash
S=/mnt/c/Users/<you>/Downloads/sales.csv
I=/mnt/c/Users/<you>/Downloads/items.csv
for first in 2026-06-01 2026-07-01 2026-08-01 2026-09-01 2026-10-01; do
  last="$(date -d "$first +1 month -1 day" +%F)"
  uv run hub import sumup --sales "$S" --items "$I" --from "$first" --to "$last" --trim
done
uv run hub import sumup --sales "$S" --items "$I" --from 2026-11-01 --to 2026-11-29 --trim
```

The same works for Beyonk, with `beyonk "$FILE"` or `beyonk-bookings "$FILE"` in place of the SumUp arguments. If an import fails with "the import failed" or "can't reach ArcadeHub" partway, re-run that month: nothing from a failed import is kept.

## In a Claude session

A session can run the same command on a file you upload to it (spec R5.9): it passes the file to `hub import` without opening or reading it, and never commits it. Set this up once, after the task 6 merge has deployed (`/import` doesn't exist before that).

**1. Get the two values in Cloud Shell.**
- The service's host: run the first command in `docs/deploy.md` step 16, and keep only the part after `https://`.
- The import token: `gcloud secrets versions access latest --secret=import-token`

**2. Add them to the `arcadehub` cloud environment.** In a session, open the cloud environment menu in the title bar, then `arcadehub` → **Edit**. Type the values in yourself; never paste them into a chat (the URL is a secret too, spec §0).
- **Network secrets:** add one for the service's host, with the `Authorization` header, the `Bearer` prefix, and the import token as the value. The network proxy adds it to requests to that host, so a session never sees the token. Saving it also lets sessions reach the host.
- **Environment variables:**

  ```
  ARCADEHUB_URL=https://<the service's host>
  ARCADEHUB_IMPORT_TOKEN=injected-by-proxy
  ```

  `hub import` won't run without a token value, so the variable holds a placeholder. The proxy replaces it with the real token on the way out.

**3. Use it.** Start a new session (environment changes apply to new sessions), upload the export, and ask, for example: "Import this SumUp export, sales and items, for 2026-11-23 to 2026-11-29." The session replies with the counts, or the rows and columns of any problems. For a long export, ask it to import a month at a time with `--trim`, as in the section above.

Every session on the `arcadehub` environment carries the token, so any of them can import, including task sessions. To keep imports apart, put the same two settings on a separate environment used only for imports.

*Check:* the session's first import prints `Imported …`, and `catalogue` then shows that source's coverage. Don't test with the synthetic fixtures: they would write made-up rows into the real store.

## Errors

| Message | What to do |
| :- | :- |
| `ARCADEHUB_URL … isn't set` | `.env` is missing, or you're not in `~/ArcadeHub`. |
| `the import token was refused` | The token in `.env` is wrong or was changed (`docs/deploy.md`, "Changing the token"). |
| `can't reach ArcadeHub` | Check your connection and the URL in `.env`. |
| `looks like the SumUp Sales Items file, not the SumUp Sales file` | `--sales` and `--items` are swapped. |
| `isn't UTF-8 text` | Save the sheet again as **CSV UTF-8**, not plain CSV. |
| `its columns don't match` | The export's layout changed. Nothing is imported until the format doc and the import are updated together: start a session ("SumUp's export columns changed"). |
| `is outside … add --trim` | A row is outside `--from`/`--to`: check the dates, or add `--trim`. |
| `the files are too big for one import` | Export fewer dates per file. |
