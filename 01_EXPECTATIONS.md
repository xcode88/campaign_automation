# Document 1 — Expectations & Requirements (Rebuild Spec)

**Project:** Hashbun Campaign Automation — v2 rebuild
**Audience:** Claude Code (implementing agent) building a fresh repository alongside the existing proof-of-concept (POC).
**Read alongside:** `02_API.md` (the Hashbun campaign API) and `03_POC.md` (what already exists and what to reuse).

---

## 1. What this system does (one paragraph)

A non-technical operator has a folder of single-page **PDF landing pages** (Workday / Gartner style marketing one-pagers, in several languages — French, German, English). Each PDF must become a **campaign** in the Hashbun backend via its API. A campaign is: a title, a URI/slug, body HTML, a hero image, a logo image, a lead-capture form (text fields, an email field, a country dropdown, a consent checkbox with a privacy link, a submit button), and some CSS. The tool reads the PDF, builds that campaign, and pushes it to the API. The POC does this in a terminal. **The v2 rebuild keeps all of that behaviour but moves it to a web interface, adds an image-completeness verification system, and improves heading detection.** Everything the POC already does correctly must be preserved.

---

## 2. The three headline requirements

These are the reasons for the rebuild. They are ranked by importance.

### 2.1 (MAJOR) Image completeness — verify against the PDF, adapt if wrong

**Problem in the POC:** the hero image is sometimes clipped — occasionally at the top, occasionally at the bottom — depending on how the image is detected and cropped inside the PDF. Different PDF layouts break the crop in different ways (a bare embedded image, an image wrapped in a vector border frame, a full-bleed photographic cover, etc.).

**Required behaviour:** the extractor must produce a hero image that is **provably complete** — i.e. it contains the entire image as it appears inside the PDF, nothing clipped on any edge. To guarantee this, implement a **compare-and-adapt loop**:

1. Produce a **candidate** hero image (see the extraction methods in `03_POC.md` §5 — native embedded-asset extraction is the default; region-render is used for framed reports).
2. Produce a **reference**: render the region of the PDF page where the image visually sits, at high resolution. This is the ground truth of "what the image looks like on the page."
3. **Compare** candidate vs reference. The candidate is complete if it covers the full visual extent of the reference with no missing edges. Practical checks (use several, not just one):
   - **Aspect-ratio match** between candidate and the placed image region.
   - **Edge-content check**: the reference should fade to the page background (white, or the frame border) at all four edges. If the reference still shows dense image content right at an edge that the candidate cut, that edge is clipped.
   - **Structural comparison** (e.g. downscale both to a common size and compare with SSIM / normalized cross-correlation) to confirm the candidate is the same picture, aligned, not a sub-crop.
4. If the candidate fails, **adapt** and retry, in this order until it passes:
   a. Use the native embedded asset at full extent (never clipped by definition).
   b. Expand the crop rectangle to the union of all image fragments plus any surrounding vector frame, then re-render.
   c. Fall back to a page-region render with generous padding, clamped only against neighbouring text.
5. Record in the log which method won and the final pass/fail. **Never silently ship a clipped image.**

**Operator-facing guarantee:** because the web UI (below) shows the actual hero image in the preview, the operator can also visually confirm completeness and manually re-crop as a final safety net. The automated loop should make manual correction rare, not required.

**Do not regress** the two layout cases the POC already handles:
- Framed "Rapport" reports (a thin **blue vector border** drawn around the image) must keep their border.
- Full-bleed photographic covers (portrait) must come out whole at their true aspect ratio (the display surface adapts to the image; do not force a fixed crop).

### 2.2 (MAJOR) Move from terminal to a web interface

**Problem in the POC:** the entire flow is a command-line script with a `[y/N]` prompt and a JSON review. The operator (limited English) cannot judge correctness from JSON.

**Required behaviour:** a local web app with a three-step flow.

**Step A — Extract.** Upload one or more PDFs (drag-and-drop). The app runs extraction and lists the resulting campaigns.

**Step B — Preview & Edit (the core new feature).** For each campaign, render the **reconstructed landing page as HTML** — the same visual the campaign will become: logo at top, heading, hero image, body text, and the form (sub-heading, field labels, country dropdown, consent checkbox with privacy link, submit button), with the campaign CSS applied. This is where the operator confirms the page looks right **before** anything is pushed.

The preview must be **editable inline**. At minimum the operator can edit:
- Heading text (title) and any sub-heading/kicker.
- Body HTML text.
- Each form field label; whether a field is a dropdown/text/email; whether it is required.
- The country dropdown source (uses the global country list — see §3.4).
- Consent text and the privacy-link URL.
- Submit button text.
- The hero image and logo: re-crop, nudge crop edges, or replace/re-upload; and see the completeness check result.
- The URI/slug (with live uniqueness feedback from the API).

Edits must be **integrated into the payload** that gets pushed — what the operator sees and approves in the preview is exactly what is sent.

**Step C — Push.** A single **Push** button. On click, the app uploads the images, attaches them, and creates the campaign via the API, then shows a clear visual result (success/failure, the live URI, the campaign id, a link). This replaces the terminal `y/N`. It is still an explicit confirm step — just visual instead of JSON.

**Duplicate handling stays operator-controlled:** if the URI already exists, warn clearly in the UI (and offer the dated-suffix URI, see `03_POC.md` §7) but never auto-skip or auto-create; the operator decides per campaign.

### 2.3 (ENHANCEMENT) Heading detection for multi-line pre-image text

**Problem:** PDFs vary. Some have a single heading line before the hero image. Others (including new samples) have **three or four lines of text** before the image — a small kicker/eyebrow (e.g. "Globale Studie", "Rapport"), a large multi-line title, and sometimes a subtitle.

**Required behaviour:** among the text that appears **before/above the hero image** in the content column, the **heading (campaign title) is the boldest and biggest text only**. Concretely:
- Measure font size and weight (bold) for each candidate line.
- The title = the line(s) with the **maximum font size + bold** (the visually dominant text). Contiguous lines that share that dominant style are joined into one multi-line title.
- Every other pre-image line (smaller or lighter — the kicker, the subtitle) is **not** the title. Capture it separately as a sub-heading/kicker (available in the preview, but it does not become the campaign title or drive the slug).

The detected title feeds the campaign **title** and the **URI/slug**. Getting this right is what makes the slug and the on-page H1 correct for these denser layouts.

---

## 3. Full functional requirements (must all be preserved)

Everything below already works in the POC and must survive the rebuild. See `03_POC.md` for how each is currently implemented.

### 3.1 PDF extraction (page 1)
Parse the first page into: title/heading (per §2.3), body HTML (paragraphs, bold, links, simple lists), form sub-heading, form field labels (with required `*`), consent checkbox HTML, submit button text, hero image, logo image, and CSS/styles. Support the two-column layout (content left, form right) and single-column "Rapport" layout and full-bleed cover layout.

### 3.2 Body HTML
Emit clean HTML fragments (`<p>`, `<strong>`, `<a>`, simple `<ul><li>`) — not a full HTML document. Preserve bold and hyperlinks.

### 3.3 Form fields → API field types
Map each detected field to the correct API field type:
- Email-looking label → `Email`
- Country-looking label → `DropDown` fed by the global country list (§3.4)
- Other label with a per-campaign options file/UI entries → `DropDown`
- Consent → `CheckBox` whose `name` is the consent HTML (see §3.5)
- Everything else → `TextBox`
Preserve required/optional and a stable unique `code` per field.

### 3.4 Country handling (global list, multilingual)
There is **one global country list** maintained by the operator (a `countries.json` at project root in the POC; in v2 it can be a file and/or a UI-managed list). Any country field — `Pays` (FR), `Land` (DE), `Country` (EN), `国` etc. — is detected by label in any language and fed this global list. **Never** create a per-campaign country file. If a country field is detected but the global list is empty/missing, **block the push** for that campaign with a clear warning (do not silently make it a text box). Dropdown **placeholder** lines ("Bitte auswählen", "Sélectionnez votre pays", "Please select", …) must never be mistaken for a field or a consent.

### 3.5 Consent (exactly one checkbox)
The consent is a single `CheckBox` field whose `name` is the consent sentence **with the privacy link inline as an `<a>` tag**, and **no `<p>` wrapper**. If the privacy link wraps onto its own line and would otherwise become a second checkbox, it must be merged back into the one consent. Result: exactly one consent checkbox per form (unless a page genuinely has two distinct consents).

### 3.6 Images
- **Filenames are decided at extraction, unique per campaign** (hero named from the slug, logo named `logo-<random>`), and stored in the campaign's saved state. Identical filenames across campaigns previously caused backend/Cloudinary collisions and broke every image after the first — do not reintroduce that.
- Hero completeness per §2.1. Logo padded so descenders / ™ aren't clipped.
- Upload via the image endpoint, attach by returned id (see `02_API.md`).

### 3.7 URI / slug + uniqueness
Slug = title lowercased, spaces→hyphens, punctuation/™/®/© stripped, accents→ASCII, leading articles dropped, under ~60 chars. Check uniqueness against the API; if taken, append a dated suffix (`-jun-26` = month+2-digit-year), then `-2`, `-3`. The suffix is also the visible "this is a duplicate" flag.

### 3.8 Styles
Apply a default CSS to every campaign (operator-maintained). Keep it editable/overridable.

### 3.9 Logging
Every run appends to a master log: each image upload (HTTP status, returned URL, id), each campaign create (status, id, uri), and any error with the server's response body. A silent failure must never be possible — if an image or create fails, it is in the log.

### 3.10 Batch behaviour
Process each PDF independently. One failure, skip, or block never aborts the batch. Summarize at the end (created / skipped / failed).

### 3.11 Protected operator data
The token/credentials, the global country list, and the default CSS are operator-owned. Updating the app's code must never overwrite them. Keep secrets out of the repo.

---

## 4. Template registry & detection (how the three requirements fit together)

The PDFs are **received from vendors** (Workday, Gartner, etc.), not authored in-house — which is good, because vendor design systems are consistent, so real incoming PDFs cluster into a small, stable set of recognizable layouts. Rather than one universal image/heading heuristic that every layout quietly breaks, v2 should **classify each PDF into a known template, then dispatch to a handler tuned for that template.** This is the organizing architecture for §2.1 (images) and §2.3 (heading) — they are not separate ad-hoc paths; they are per-template behaviours.

### 4.1 The pipeline shape

`classify → dispatch → (generic fallback) → verify`

1. **Classify.** Compute a handful of cheap, measurable signals from the PDF and map them to a template id.
2. **Dispatch.** Run the handler registered for that template — it knows which hero-extraction method, which heading rule, and which layout config to use.
3. **Fallback.** If no template matches, run a best-effort generic handler and **flag the campaign in the web preview** as "unrecognized template — please check." Never hard-fail; new vendor layouts land here visibly instead of breaking silently.
4. **Verify.** Regardless of template, the image-completeness check (§2.1) still runs as a backstop. Templates make the first guess right; verification proves it and catches misclassification. Keep both — neither replaces the other.

### 4.2 Classification signals (all available via pdfplumber / PyMuPDF)

- **Column structure:** is there a right-hand cluster of `*`-ending labels (a form column)? → two-column vs single-column.
- **Frame:** is the largest image wrapped in a stroked, non-white rectangle? → framed report.
- **Hero aspect ratio:** portrait / square / wide, from the hero image box.
- **Hero position & size** relative to the page.
- **Pre-image text:** how many text lines sit above the hero, and do they share one dominant bold size or several distinct sizes/weights? → simple vs dense heading.
- **Logo position** (typically top-left) and **page dimensions** (e.g. 1224×1728).

### 4.3 The registry

Each template is a registry entry:

```
Template:
  name
  detect(signals) -> bool        # priority-ordered; most specific first; first match wins
  hero_method                    # native asset | region-render-with-frame | full-bleed | ...
  heading_method                 # single-line | boldest+biggest (see §2.3)
  layout_config                  # column split, body region, form region
  expected_aspect                # used by the §2.1 verify step as a sanity signal
```

The classifier runs each template's `detect()` in priority order and picks the first match; if none match, the generic fallback handler is used.

### 4.4 Likely initial template set (calibrate from real samples)

Based on what's been seen plus the operator's examples — treat as a starting set of ~5, with room for a 6th; do not over-engineer before the samples confirm the clusters:

| # | Template | Hero method | Heading method |
|---|---|---|---|
| A | Two-column, wide inline graphic (Gartner chart) | native asset | single dominant line |
| B | Single-column framed report, blue border (Rapport) | region-render **keeping the frame** | boldest+biggest |
| C | Full-bleed portrait cover (German KI cover) | native asset, kept whole at true aspect | boldest+biggest (title may be baked into image; use the page H1) |
| D | Square / boxed image | native asset | boldest+biggest |
| E | Simple: logo + one line + image directly | native asset | single line |
| F | (reserve) dense multi-line pre-image text | native asset | boldest+biggest |

**Two-axis note:** a template is really *page layout* (two-column vs single-column) × *hero type* (portrait / square / wide / framed). Sometimes these vary independently. Start with whole-template dispatch as above; only split into composable layout-detector + image-detector if a real PDF appears that doesn't fit one of the whole templates.

### 4.5 Calibration from samples (required before shipping detection)

The detector thresholds must be set from **real geometry, not assumptions**. The operator is collecting 2–3 sample PDFs per template into a `samples/` (or `pdfs/`) folder. For each template, measure the real signals from those samples and fill in the thresholds:

| Template | Signal thresholds (fill from samples) |
|---|---|
| A | e.g. right-column label count ≥ N; hero aspect ratio range … |
| B | surrounding stroked rect present; stroke colour ≈ blue (…); … |
| C | hero aspect ratio ≤ … (portrait); no frame; … |
| D | hero aspect ratio ≈ 1.0 ± … |
| E | ≤ 1 text line above hero; … |
| F | ≥ 3 text lines above hero with mixed sizes; … |

Each template's handler should be validated against at least one real sample end-to-end (extract → preview → the §2.1 verify passes).

---

## 5. Suggested architecture (guidance, not a mandate)

- **Language:** Python (the POC is Python; reuse its extraction/mapping/api logic — see `03_POC.md`).
- **PDF libraries:** PyMuPDF (`fitz`) for image extraction/rendering and font weight/size; `pdfplumber` for layout/word/line/rect geometry. Both are already proven in the POC.
- **Backend:** a small web server (FastAPI recommended) exposing: `POST /extract` (upload PDFs → per-campaign state + reconstructed-preview data), `GET/PUT /campaign/{id}` (fetch/patch the editable state), `POST /campaign/{id}/reimage` (re-crop/replace hero/logo, returns the completeness result), `GET /uri-check`, `POST /campaign/{id}/push`.
- **Frontend:** keep it simple — a single-page app (plain HTML/JS or a light React) with the three steps. The preview is HTML rendered from the campaign state + CSS; edits PATCH the state; Push calls the push endpoint.
- **State:** one JSON state object per campaign (superset of the POC's `_extraction.json`), holding everything editable plus image file references and the completeness result. The pushed payload is built from this state, so preview == what is sent.
- **Keep the API layer identical** to the POC's proven behaviour (auth header, endpoints, payload shape). Do not re-derive the API from scratch — see `02_API.md`.

---

## 6. Acceptance criteria (how "done" is judged)

1. Given each of the sample PDFs (two-column Gartner, single-column framed Rapport, full-bleed German cover), the app extracts, previews as HTML that visually matches the PDF's landing page, and pushes a campaign that renders correctly in the Hashbun system.
2. The hero image is complete (no top/bottom/side clipping) for all three layouts; the completeness check reports pass; the blue-frame report keeps its border; the portrait cover comes out whole.
3. Multi-line pre-image layouts yield the correct single title (boldest+biggest) and the correct slug; kicker/subtitle are captured separately, not merged into the title.
4. The form has the right field types; exactly one consent checkbox with the inline privacy link and no `<p>`; the country field is a dropdown from the global list; no placeholder-as-field artifacts.
5. Editing any previewed field changes the pushed payload accordingly.
6. Duplicate URIs are flagged in the UI and left to the operator; nothing is auto-created or auto-skipped.
7. Every image upload and campaign create is in the master log with status + id/url; failures include the server response body.
8. Operator token, country list, and CSS are never clobbered by a code update; no secrets in the repo.
9. Each sample PDF is classified into the correct template; a deliberately odd PDF lands in the generic fallback and is flagged in the preview rather than breaking; the §2.1 completeness check passes for every template.

---

## 7. Out of scope

- SEO, analytics, or any change to the Hashbun backend itself.
- Multi-page PDF handling (only page 1 matters).
- The separate Hashbun **editorial article-generation** workflow — unrelated to this tool.
- Authentication/multi-user for the web app (single local operator is fine).
