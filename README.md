# anonymise-repopulate-publish

An agent skill that turns a real Tableau workbook into one you can share: it removes identifying details, replaces the
data, and helps you restyle the result and prepare it for Tableau Public.

Use it for portfolio pieces, demos and external examples built from a dashboard whose data must stay private.

## Install

Copy this repository into your agent's skills folder as `anonymise-repopulate-publish`, for example
`~/.claude/skills/` or `~/.copilot/skills/`. The agent starts from [SKILL.md](SKILL.md).

Example requests:

- "Make a demo version of `sales.twbx` with invented data."
- "Anonymise the customer names in this workbook but keep the real rows."
- "Get this dashboard ready for my Tableau Public profile."

## What it does

| Step | Result |
|---|---|
| Anonymise | Replaces the names, codes and e-mails you list, and removes server addresses, thumbnails and author metadata |
| Repopulate | Generates synthetic rows designed to fit the workbook's filters, or exports the real rows with personal columns replaced |
| Check | Validates the XML, counts the rows each worksheet keeps after its filters, and searches the result for the names you list |
| Restyle | Guidance on colour, type and layout for a neutral, brand-free look |
| Publish | Guidance for Tableau Public, including the errors that block an upload. You approve and publish |

## Scripts

| Script | What it does |
|---|---|
| `sqlproxy_to_excel.py` | Replaces every published data source with one Excel file of synthetic data |
| `verify_excel_filters.py` | Counts the rows each worksheet keeps after its filters |
| `remap_demo_workbook.py` | Replaces remaining names, codes and fields, and removes what Tableau added on the last save |
| `check_leaks.py` | Searches the finished workbook, including Excel and Hyper data, for the real names you list |
| `real_csv/export_csv.py` | Exports real data to CSV with the listed personal columns anonymised |
| `real_csv/rewrite_twb.py` | Points the workbook at those CSV files and updates its filters |
| `real_csv/tab_rest.py` | Small Tableau REST helper for downloading sources (macOS, token from the Keychain) |
| `check_all_sheets.py` | Adds temporary dashboards to a copy so every worksheet can be rendered |
| `twb_tool.py` | Inspects, validates, unpacks and packs workbooks |

## Example

`config.json`, for a workbook connected to published data sources:

```json
{
  "key_columns": ["customer_name"],
  "member_labels": {"customer_name": "Customer"},
  "code_prefixes": "AB",
  "text_map": {"Real Brand": "Demo"},
  "default_rows": 5000
}
```

```bash
python3 scripts/sqlproxy_to_excel.py sales.twbx demo.twbx demo.xlsx config.json
python3 scripts/verify_excel_filters.py demo.twb demo.xlsx
python3 scripts/check_leaks.py demo.twbx --terms real-names.txt
```

`text_map` is applied everywhere: sheet names, titles, texts, fields and file names. `real-names.txt` has one real name,
code or address per line.

All options are described at the top of each script.

## Guides

- [Anonymise](references/anonymise.md): where identifying details hide in a workbook
- [Synthetic data](references/synthetic-data.md): believable data, filters, Hyper extracts
- [Real data to CSV](references/real-data-csv.md): same rows, personal values replaced
- [Restyle and publish](references/restyle-and-publish.md): visual design and Tableau Public
- [Windows](references/windows.md): encoding, Python and opening Tableau from scripts

## Requirements

- Python 3 and `openpyxl` for the synthetic-data scripts
- `tableauhyperapi` for the real-data scripts, and for checking Hyper extracts
- `xmllint` or `lxml` for schema validation
- Tableau Desktop on macOS for rendering only

Run the tests with `python3 -m unittest discover -s scripts/tests`.

## Before you share a workbook

**No script can guarantee that a workbook is anonymous.** These replace what they recognise and what you list.

- Run `check_leaks.py` with every real name, and look at the images yourself. It finds only what you list.
- Keep config files, name lists, value maps and `*.analysis.json` private: they identify the original data.
- With real rows, unusual amounts, dates or locations can still identify someone even when names are gone.
- Make sure you are allowed to share the dashboard.

## License

[MIT](LICENSE), except the files in `schemas/`, which come from
[tableau-document-schemas](https://github.com/tableau/tableau-document-schemas) and keep their
[Apache-2.0 license](schemas/LICENSE-tableau-document-schemas.txt).

Unofficial, not affiliated with Tableau or Salesforce.
