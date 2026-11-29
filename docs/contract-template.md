# <name> format

<!-- Template for a contract doc: a data format, API, schema or message format that code, people or stored data depend on. Save as docs/<name>-format.md or docs/<name>-api.md. One per contract. -->

**Version:** <!-- "DRAFT" until Jeff approves, then "v1 (agreed YYYY-MM-DD)" -->
**Owner:** Jeff. Changes need Jeff's approval and a version bump; Claude doesn't edit this doc without it.

## Purpose

<!-- what this describes, who produces it (a person, a tool, a service) and who consumes it. -->

## Where it lives

<!-- e.g. "One JSON file per item in `puzzles/`, named `YYYY-MM-DD.json`." or the endpoint base URL. -->

## Terms and coordinates

<!-- any terms or coordinate systems needed to read the fields. A small table or diagram if it helps. -->

## Fields

<!-- a table per object: field, type, required, meaning, constraints. -->

| Field | Type | Required | Meaning |
| :- | :- | :- | :- |

## Validation rules

Each rule is numbered and gets a passing and a failing test fixture. The validator reports the file (or request), the field and the problem in plain words.

<!--
1. …
2. …
-->

## Example

<!-- a complete, valid example. -->

## Versioning and migration

<!-- how versions are marked in the data, what happens to old data when the version changes. -->

## Changelog

<!-- "v1 — YYYY-MM-DD — first agreed version." -->
