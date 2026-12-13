---
name: anonymise-repopulate-publish
description: 'Turn a real Tableau workbook (.twb/.twbx) into one that is safe to share: remove names, servers, e-mails, logos and other identifying traces, replace the data with synthetic rows or anonymised real rows, restyle it, and prepare it for Tableau Public. Use when the user wants to anonymise, sanitise, demo, showcase, share externally or add a Tableau dashboard to a portfolio, or to replace published data sources with Excel, CSV or Hyper. Not for ordinary edits to a workbook that keeps its own data.'
argument-hint: 'Path to the .twbx, and whether the data should be synthetic or anonymised real rows'
user-invocable: true
disable-model-invocation: false
---

# Anonymise, repopulate and publish a Tableau workbook

Run the commands below from this skill's folder. Read only the reference the task needs.

## Rules

- Never edit the original. Work on a copy in a scratch folder and write each build under a new name.
- Config files, value maps, `*.analysis.json`, exported reports and intermediate builds identify the real data. Keep
  them out of the delivered folder and tell the user they are private.
- The scripts replace only what they recognise and what the config lists. They don't prove a workbook is clean: the
  leak check in step 5 is mandatory.
- Never publish, upload or send the workbook without the user's explicit approval for that action.
- Ask before opening Tableau: rendering takes over the screen.

## Choose the path

| The user wants | Read | Scripts |
|---|---|---|
| Demo or portfolio workbook with invented data | [anonymise](references/anonymise.md), [synthetic-data](references/synthetic-data.md) | `sqlproxy_to_excel.py`, `verify_excel_filters.py` |
| Same rows as the real data, with names and codes replaced | [real-data-csv](references/real-data-csv.md) | `real_csv/export_csv.py`, `real_csv/rewrite_twb.py` |
| A saved demo workbook cleaned again | [anonymise](references/anonymise.md#before-sharing) | `remap_demo_workbook.py` |
| New look, or publishing to Tableau Public | [restyle-and-publish](references/restyle-and-publish.md) | none |
| Any of these on Windows | [windows](references/windows.md) | none |

`sqlproxy_to_excel.py` handles published data sources (`class='sqlproxy'`). For packaged Hyper extracts, rebuild the
extract as described in [synthetic-data](references/synthetic-data.md).

## Workflow

1. **Inspect.** List pages, data sources and calculations. Ask the user which names, brands, codes and people
   must not survive, and write them to a private keyword list.
2. **Write the config.** The format is in the docstring of each script. Put brands and people in `text_map`, which covers
   sheet names, titles, texts, fields and file names; `literal_map` covers only formulas, filters and captions.
3. **Build.** Run the scripts for the chosen path.
4. **Validate.** Check the structure, then check that the filters leave rows in every worksheet.
5. **Check for leaks.** Run `check_leaks.py` on every file to deliver, with the keyword list. Any finding, or a file it
   could not check, means going back to step 2. Look at the images yourself: the script only lists them.
6. **Review in Tableau.** Ask the user to open the result, or offer to render it. Desktop adds identifying metadata
   on every save, so repeat the clean-up and step 5 after the last save.
7. **Deliver.** Say what was replaced, what was not checked, and which files are private.

## Commands

```bash
python3 scripts/twb_tool.py pages book.twbx
python3 scripts/twb_tool.py refs book.twbx "Real Brand"       # where a name is used
python3 scripts/twb_tool.py unpack book.twbx work_dir
python3 scripts/twb_tool.py pack work_dir new.twbx

# synthetic data
python3 scripts/sqlproxy_to_excel.py book.twbx demo.twbx demo.xlsx config.json
python3 scripts/verify_excel_filters.py demo.twb demo.xlsx
python3 scripts/remap_demo_workbook.py saved.twbx final.twbx final.xlsx remap.json

# anonymised real rows
python3 scripts/real_csv/export_csv.py config.json csv_dir
python3 scripts/real_csv/rewrite_twb.py book.twbx out.twbx csv_dir config.json

# validation
python3 scripts/check_leaks.py demo.twbx demo.xlsx --terms real-names.txt
python3 scripts/twb_tool.py validate demo.twbx --against book.twbx
python3 scripts/twb_tool.py xsd demo.twbx --against book.twbx
python3 scripts/check_all_sheets.py demo.twb check.twb        # copy with every sheet on a dashboard
python3 scripts/twb_tool.py render check.twbx -d "CHK 1" --yes   # macOS, only after the user agrees
```

`check_all_sheets.py` writes a `.twb`: put it in a copy of the unpacked package and `pack` it before rendering.

Passing these checks does not prove that Tableau will load the workbook or that no identifying detail is left. Say so
when you report.
