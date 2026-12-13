# Windows and tooling

- `Expand-Archive` refuses the `.twbx` extension. Use `[IO.Compression.ZipFile]::ExtractToDirectory(...)`
  or Python `zipfile`.
- **Encoding:** never round-trip files through PowerShell `Get-Content`/`Set-Content`, which default to ANSI.
  Non-ASCII characters become mojibake (`·` → `Â·`, `Æ` → `Ã†`). Use `[IO.File]::ReadAllText/WriteAllText`
  with `UTF8Encoding($false)`. In Python source, prefer `\u00c6` / `\u00b7` escapes.
- PowerShell single-quoted strings don't expand `` `n ``. The newline ends up as literal text, and it can
  comment out the next statement in a generated script.
- Anaconda Python outside its own prompt: add `<conda>;<conda>\Library\bin` to `PATH`. Otherwise pip
  fails with "SSL module is not available".
- Install the Hyper API without touching the user's environment:
  `python -m pip install --target <scratch>\pylib tableauhyperapi`, then set `PYTHONPATH=<scratch>\pylib`.
- Python's `hash()` of a string changes on every run. Use a deterministic function such as
  `sum(map(ord, s))` for reproducible synthetic data.
- **Open and close Tableau from scripts:** run `Start-Process file.twbx`, then poll `Get-Process tabpublic`
  until `MainWindowTitle` contains the workbook name (about 5–20 s). Close it with `.CloseMainWindow()`,
  which asks "save changes?" if the workbook is dirty, or with `Stop-Process -Force` when the copy is
  disposable. Launching the exe again opens a second instance.
- Tableau Public log: `Documents\Repository personale di Tableau\Log\log.txt` (Italian UI; the folder
  name is localised). It's JSON lines with error codes. The details are often masked as `*****`.
