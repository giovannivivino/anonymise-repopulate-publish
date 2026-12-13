# Restyle and publish

## Visual design (web design principles translated to Tableau)

- **Refine, don't replace.** Keep the layout and zones, because sheets are positioned on them. Change the
  palette, type and surfaces.
- **Colour:**
  - Use one accent colour for interaction and selection.
  - Use categorical colours only where they encode meaning (groups). Keep them muted and at similar
    lightness.
  - Use tinted neutrals from one family, and no pure black (`#000`).
- **Surfaces:** a warm or cool canvas, with slightly raised cards and a soft tinted shadow drawn in the
  background image. Vary the corner radius: cards larger than pills, pills larger than chips.
- **Type:** sentence-case labels and a clear title/subtitle hierarchy (Tableau Semibold 20 + Book 10
  muted). Mute legends and control titles.
- **Heat palettes:** sequential, from a near-canvas tone to the accent. Check label contrast on the darkest
  step, and cap the darkest colour if labels sit on it.
- **Identity:** brand-free. Invent a neutral name and a simple geometric mark. Never keep the original brand's typefaces
  or gradients.

## Tableau Public (desktop app)

Publishing makes the workbook public. Ask the user first, every time.

- `Ctrl+S` means *Salva su Tableau Public* (Save to Tableau Public). If the workbook is already linked to a viz on the profile, it's
  overwritten **without** the title dialog. The browser then opens the viz page, which you can use to
  confirm the upload.
- Profile listing API (for links):
  `https://public.tableau.com/public/apis/workbooks?profileName=<user>&start=0&count=50`. `count` is at most
  50; page through with `start`. When names collide, the URL gets a numeric suffix.
- Errors that block publishing:
  - **`.tde` extracts** ("connessioni live ed estrazioni con file .tde sono state deprecate", codes 38343434 / 8E9C2C7B):
    upgrade them to `.hyper` first.
  - **Non-extract data source** ("Le cartelle di lavoro salvate in Tableau Public devono utilizzare estrazioni", 3C242089).
  - **Malformed XML** ("missing required attribute 'object-id'", D2E8DA72).
  - **Generic "Impossibile completare il caricamento"** plus "origine dati … impossibile aprire": the extract can't be
    read. The details are masked in the log.
