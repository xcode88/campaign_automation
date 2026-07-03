# Document 3 — Current Proof-of-Concept (POC): Architecture, Behaviours & Learnings

**Audience:** Claude Code, rebuilding this as v2 (see `01_EXPECTATIONS.md`). This document describes what already exists so you can reuse the proven logic and avoid re-hitting the bugs it already solved.

**Where the POC lives:** a Python project at `D:\PythonProjects\campaign_automation` (Windows, PyCharm). The rebuild starts a fresh repo alongside it and reads this POC for reference.

**One-line summary of the POC:** a two-step terminal pipeline — `step1_extract.py` (PDF → saved campaign state + images) and `step2_push.py` (state → review `[y/N]` → API). It works end-to-end and has produced live campaigns. Its shortcomings are exactly the three headline requirements in `01_EXPECTATIONS.md`.

---

## 1. Project layout

```
campaign_automation/
  step1_extract.py          # entry point: run_extract()
  step2_push.py             # entry point: run_push()
  automation/
    __init__.py
    extract.py              # PDF parsing + image extraction
    mapping.py              # extraction state -> API payload
    api.py                  # HTTP: uri check, create campaign
    images.py               # HTTP: image upload (multipart)
    cli.py                  # orchestration for both steps, review screen
    util.py                 # slugify, field_slug, month_year_suffix, country detect, rand_slug
    logutil.py              # master.log writer
  config.py                 # BEARER_TOKEN, API_BASE, PAGE_BASE, PUBLISH_LIVE, REQUEST_TIMEOUT  (git-ignored)
  config.example.py
  default_styles.css        # default campaign CSS (operator-owned, deploy-protected)
  countries.json            # global country list (operator-owned, deploy-protected)
  countries.example.json
  deploy_from_downloads.py  # applies an update zip while protecting operator files
  deploy.bat
  output/<uri>/             # per-campaign artifacts (see §3)
  logs/master.log           # append-only run log
  requirements.txt          # pdfplumber, requests, pymupdf
  .gitignore
```

**Reuse vs rebuild:** the `automation/` modules (`extract`, `mapping`, `api`, `images`, `util`, `logutil`) contain the hard-won logic — reuse them as the backend engine behind the new web API. `cli.py` (terminal orchestration + `[y/N]` review) is what the web UI replaces. `deploy_from_downloads.py` is a POC-era workaround for the "don't overwrite my config" problem; in v2, solve that with env vars / git-ignored config instead.

---

## 2. The PDF landing pages

Single-page marketing one-pagers (Workday/Gartner style), typically **1224 × 1728** points (Canva 2× export). Languages: French, German, English. Three layout families seen so far:

1. **Two-column** (Gartner/Workday): LEFT column = logo (top), heading/title, hero image (e.g. a Magic Quadrant chart), body text. RIGHT column = the form (sub-heading, field labels ending in `*`, a country dropdown with a placeholder, a consent checkbox with a privacy link, a submit button).
2. **Single-column "Rapport"**: a heading, then a tall report-preview image **wrapped in a thin blue vector border frame**, then body text; form on the right.
3. **Full-bleed cover**: a large portrait photographic cover image (with baked-in title text and a workday logo in-corner), a page heading above it, body below; form on the right.

The extractor must handle all three (see the image notes in §5).

---

## 3. Saved artifacts per campaign

`step1_extract.py` writes `output/<slug>/` containing:

- **`<slug>.txt`** — human-readable dump (HEADER, BODY HTML, FORM SUB-HEADING, FIELD LABELS, CONSENT, BUTTON). Convenience only.
- **`_extraction.json`** — the machine state consumed by push. Superset needed by v2's editable state. Key fields:
  - `slug`, `header`, `body_html`, `form_title`, `button`
  - `hero_file`, `logo_file` — the **unique** image filenames decided at extraction
  - `_hero_box`, `_logo_box` — final crop rectangles (padded/clamped), in PDF points
  - `_hero_has_frame` — bool; true = framed report (use region render to keep the border)
  - `_pdf_path`
  - `fields` — list of `{ label, required, is_dropdown, placeholder }`
  - `consents` — list of `{ html }` groups (normally exactly one)
- **`<slug>.png`** (hero) and **`logo-<random>.png`** (logo).
- **`<fieldslug>.json`** — empty `[]` option files for any non-country dropdown, for the operator to fill.

---

## 4. Extraction logic (`automation/extract.py`)

- Opens the PDF with **pdfplumber** for geometry (words, lines, images, rects) and **PyMuPDF (`fitz`)** for image extraction/rendering.
- **Columns:** splits lines into left/right by an x threshold (`RIGHT_COLUMN_FRACTION` of page width). Left = content, right = form.
- **Lines:** words are grouped into lines (`_lines_from_words`) carrying `top`, `x0`, text, and a `bold` flag derived from font name.
- **Heading (current, POC):** takes the dominant text above the hero in the left column. **This is the weak spot the enhancement in `01_EXPECTATIONS.md` §2.3 fixes** — for multi-line pre-image text it must pick only the boldest+biggest line(s) as the title and treat the rest (kicker/subtitle) as sub-heading.
- **Body HTML:** left-column lines below the hero become `<p>`/`<strong>`/`<a>`/`<ul><li>` fragments. Paragraph breaks on a vertical gap (`PARA_GAP`, ~32px) or a bold-state change.
- **Form fields:** right-column lines ending in `*` are labels. For each label, a non-`*` line within ~40px below is its dropdown **placeholder** (marks the field `is_dropdown`).
- **Consent:** right-column lines below the last label, excluding `*` labels and **dropdown placeholders** (any language — matched against detected placeholders plus a hint list: "sélectionnez", "bitte auswählen", "please select", "select", "seleccione", "selecione", "seleziona", "選択", "선택", "auswählen"). Remaining lines are grouped by `PARA_GAP` into consent groups; the isolated short last line becomes the **button**. Consent HTML has links wrapped inline via `_wrap_links` + `_hyperlinks_with_anchor`, **no `<p>` wrapper**.
- **Hyperlinks:** `_hyperlinks_with_anchor(page)` reads the PDF's link annotations and wraps matching text as `<a href target="_blank">`.
- **Images:** see §5.
- **Styles:** a default CSS string (from `default_styles.css`) applied to every campaign.

---

## 5. Image handling (the crux — `extract.py` `_save_images`, `_save_hero_native`, crop helpers)

This is where the POC evolved the most; it directly informs requirement §2.1.

**Filenames (solved bug):** originally every campaign wrote `hero.png` / `logo.png`. Identical multipart filenames across campaigns collided on the backend/Cloudinary and **broke every image after the first in a batch**. Fix: filenames are decided **at extraction** and are unique — hero = `<slug>.png`, logo = `logo-<rand6>.png` — stored in `_extraction.json` and used verbatim at upload. Keep this.

**Hero extraction (current strategy):**
- **Default = native embedded asset.** `_save_hero_native` picks the largest displayed image on the page (via `page.get_images(full=True)` + `get_image_rects`), then writes the original stored asset with `fitz.Pixmap(doc, xref)` (applying soft-mask if present; converting CMYK→RGB). The native asset is the complete image by definition, so it **cannot be clipped** — this fixed the recurring top/bottom clipping for bare images and full-bleed covers.
- **Exception = framed reports.** If a stroked, non-white rectangle roughly surrounds the hero image (`_frame_rect_for`), the hero is **region-rendered** from the page (`get_pixmap(clip=rect)`) so the **blue border survives**. The crop rect (`_hero_crop_rect`) unions the image box with the frame rect, pads outward ~4px to catch the hairline border on the sides/bottom, and clamps the **top** against the nearest text above so the page heading never bleeds in.
- **Fallback:** if native extraction fails, region-render the crop rect.

**Logo:** region-rendered from `_logo_box` = the logo image box padded ~10px on all sides (so descenders / ™ aren't clipped).

**What §2.1 adds on top of this:** a **verify-against-the-PDF** step. Native extraction is complete for a single embedded image, but it can still be the *wrong* image (e.g. a page that composes the hero from multiple fragments, or where the largest image isn't the intended hero). The v2 requirement is to render the placed image region as a reference and confirm the produced hero matches it in full, adapting if not. The POC does not yet do this comparison — it trusts the native asset. Build the compare-and-adapt loop as the robust successor to the current heuristics, keeping the two proven special cases (framed border; portrait cover).

**How this reorganizes in v2:** these three POC methods — native asset, region-render-with-frame, and the logo pad — become the **per-template hero handlers** dispatched by the template registry (`01_EXPECTATIONS.md` §4). The POC already contains the two hardest handlers (native asset for bare/cover images; region-render for the blue-framed report); v2 wraps them behind `classify → dispatch → generic fallback → verify` and adds handlers for the remaining templates (square/boxed, simple). The frame detector (`_frame_rect_for`) and the largest-image selection are exactly the classification signals the registry needs — reuse them as detectors.

**Rendering scale:** the POC renders regions at 2× (`fitz.Matrix(2,2)` ≈ 144 dpi). Native assets come at their stored resolution (often modest, e.g. ~400px wide); the old region-render looked higher-res but was only upscaling the same source pixels — no real detail was lost by switching to native.

**Sandbox note for whoever tests:** PyMuPDF and network were unavailable in the environment where this POC was iterated; geometry was validated with pdfplumber + poppler (`pdftoppm`, `pdfimages`) + Pillow. On a real machine with PyMuPDF installed, the image code runs directly.

---

## 6. Mapping (`automation/mapping.py`)

Turns `_extraction.json` into the API payload (see `02_API.md` for the schema).

- **Field typing:** country label → `DropDown` from the global country list (blocker if the list is empty); label with a per-campaign options file → `DropDown`; email-looking label → `Email`; flagged dropdown but no options → `TextBox` + warning; else `TextBox`.
- **Consent:** builds the `CheckBox`(es). Strips any wrapping `<p>`. **Merges a consent group that is essentially just the privacy `<a>` link into the preceding consent**, so a wrapped privacy link never becomes a second checkbox. Result: exactly one consent checkbox.
- **Country values:** loaded from the global `countries.json` and converted to `fieldValues` (`{code,value,associatedValue}`), codes stringified.
- **Payload:** assembles all the defaults documented in `02_API.md` §3 and attaches `image`/`logo` by id.
- Returns `(payload, warnings, blockers)`. Blockers (e.g. empty country list) stop the push for that campaign.

---

## 7. URI uniqueness & duplicates (`api.py`, `cli.py`, `util.py`)

- `slugify_uri` (in `util.py`): lowercase, spaces→hyphens, strip punctuation/™/®/©, accents→ASCII, drop leading articles, ≤~60 chars.
- `api.resolve_unique_uri(base, config)`: `GET /campaign/uri/{uri}`; on 200 (exists) append `month_year_suffix()` (e.g. `-jun-26`), then `-2`, `-3`, re-checking until 404.
- **Duplicate policy:** every PDF is processed independently in a loop; the review always prompts per campaign; **nothing is auto-skipped or auto-created**. The dated suffix is the visible "this already exists" flag. One failure/skip/block never aborts the batch. **v2 keeps this operator-controlled behaviour, surfaced visually.**

---

## 8. API & images layers (`api.py`, `images.py`)

Thin HTTP wrappers — see `02_API.md` for the full contract.
- `images.upload(folder, filename, image_type, config)` — multipart `POST /image/`, `imageType` = `"Campaign"`/`"Logo"`, `altText` = filename stem, unique multipart filename; logs status/url/id; returns the image object (or `None` on failure).
- `api.resolve_unique_uri(...)` and `api.create_campaign(payload, config)` — logs the create request and response (status, id, uri) and the response body on failure.
- Both use `Authorization: Bearer <config.BEARER_TOKEN>`.

---

## 9. Logging (`automation/logutil.py`)

Appends to `logs/master.log` with timestamps. Records every image upload (status, URL, id), every campaign create (status, id, uri), and the server's response body on any failure. Purpose: **no silent failures** — if images were broken or a create failed, it is in the log. Keep this guarantee in v2 (the operator uses it to cross-check Cloudinary).

---

## 10. Config & operator-owned files

- `config.py` (git-ignored): `BEARER_TOKEN`, `API_BASE`, `PAGE_BASE`, `PUBLISH_LIVE`, `REQUEST_TIMEOUT`.
- `default_styles.css`, `countries.json`: operator-maintained, updated per batch.
- `deploy_from_downloads.py` protects `config.py`, `countries.json`, `default_styles.css`, `output/`, `pdfs/` from being overwritten by an update. **In v2, prefer env vars / a git-ignored config file over the deploy-zip workaround.**

---

## 11. Known limitations / open issues carried into v2

1. **Heading detection** is naive for multi-line pre-image layouts → fixed by §2.3 (boldest+biggest = title), and driven per-template by the registry (`01_EXPECTATIONS.md` §4): simple templates use single-line, dense templates use boldest+biggest.
2. **Image completeness is trusted, not verified** — native extraction is robust for a single embedded image but there is no compare-against-the-PDF check → fixed by §2.1.
3. **Terminal-only review** (`[y/N]` over JSON) is unusable for the operator → fixed by the web UI (§2.2).
4. **Config drift** — the POC once broke because an old update zip was manually unzipped over the project, reverting code and wiping the token (causing 401s), and because stale `__pycache__` masked updates. v2 should avoid the zip-deploy model and keep credentials in the environment.

---

## 12. Suggested reuse map for the rebuild

| Need in v2 | Reuse from POC |
|---|---|
| PDF parsing, columns, fields, consent, dropdown/placeholder detection | `extract.py` (keep; upgrade heading + add image-verify) |
| Native image extraction + framed-report render + logo pad | `extract.py` `_save_hero_native`, `_frame_rect_for`, `_hero_crop_rect` |
| State → payload, field typing, consent merge, country values | `mapping.py` |
| API create + uri uniqueness + suffixing | `api.py`, `util.py` |
| Image upload (multipart, unique names, ids) | `images.py` |
| Master logging | `logutil.py` |
| Slugify, field_slug, country detection, rand_slug, month suffix | `util.py` |
| Template classification signals (frame detect, largest-image, column split, aspect) | `extract.py` `_frame_rect_for`, image/line geometry |

Wrap these behind a FastAPI backend; add the **template registry** (`01_EXPECTATIONS.md` §4) as the top-level dispatch (`classify → dispatch → generic fallback → verify`); build the three-step web UI (Extract → Preview/Edit → Push) on top; add the image compare-and-adapt loop and the per-template heading detection. Everything else in the POC is behaviour to preserve, not to reinvent.
