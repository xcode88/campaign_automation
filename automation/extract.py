"""
Step 1 - extraction.

Reads page 1 of a landing-page PDF (the two-column Canva format) and pulls out:
    header        the title text above the hero image
    body_html     the left-column body text below the hero, as an HTML fragment
    form_title    the right-column form sub-heading
    fields        the right-column form field labels (+ required flag)
    consents      the consent checkbox(es), each as HTML (links wrapped in <a>)
    button        the submit button label

It also writes, into output/<slug>/ :
    <slug>.txt    a human-readable dump of everything above
    logo.png      the small top-left logo            (best effort; needs PyMuPDF)
    hero.png      the main landing-page image        (best effort; needs PyMuPDF)

Text/layout extraction uses pdfplumber. Image export uses PyMuPDF and is
best-effort: if PyMuPDF is missing it is skipped with a warning, because the
campaign push does not need the images anyway.
"""

import os
import re

import pdfplumber

# x-position past which text belongs to the right-hand form column is computed
# per page as a fraction of page width:
RIGHT_COLUMN_FRACTION = 0.6
LINE_BUCKET = 3          # px bucket to group spans into one visual line
PARA_GAP = 32            # vertical gap (px) that starts a new paragraph
IMAGE_PAD = 10           # px padding added around cropped images
LOGO_PAD = 10            # even padding around the logo (descenders / TM)
HERO_FRAME_PAD = 4       # outward padding to capture a hairline border frame


def _pad_rect(box, pad, page):
    """Expand a box by `pad` on every side, clamped to the page."""
    x0, t, x1, b = box
    return (max(0, x0 - pad), max(0, t - pad),
            min(page.width, x1 + pad), min(page.height, b + pad))


def _frame_rect_for(page, box, tol=8):
    """A stroked, non-white rect that roughly surrounds `box` (e.g. the blue
    'Rapport' frame), or None. Returned as the union of the rect and the box."""
    bx0, bt, bx1, bb = box
    found = None
    for r in page.rects:
        col = r.get("stroking_color")
        if not col or col == (1, 1, 1):        # skip no-stroke / white
            continue
        rx0, rt, rx1, rb = r["x0"], r["top"], r["x1"], r["bottom"]
        if (abs(rx0 - bx0) <= tol and abs(rt - bt) <= tol
                and abs(rx1 - bx1) <= tol and abs(rb - bb) <= tol):
            found = (min(rx0, bx0), min(rt, bt), max(rx1, bx1), max(rb, bb))
    return found


def _hero_crop_rect(page, box):
    """Crop rect for the hero: the image box (unioned with any surrounding
    border frame), padded outward to catch the hairline frame on the sides and
    bottom, with the top clamped so text above (the heading) never bleeds in."""
    x0, t, x1, b = _frame_rect_for(page, box) or box
    pad = HERO_FRAME_PAD
    nx0 = max(0, x0 - pad)
    nx1 = min(page.width, x1 + pad)
    nb = min(page.height, b + pad)
    # top: pad outward, but stay clear of any text sitting above within the span
    above = [w for w in page.extract_words()
             if w["bottom"] <= t and not (w["x1"] < x0 or w["x0"] > x1)]
    ceiling = max((w["bottom"] for w in above), default=None)
    if ceiling is None:
        nt = max(0, t - pad)
    else:
        nt = t - min(pad, max(0, (t - ceiling) - 4))   # keep >=4px off the text
    return (nx0, nt, nx1, nb)


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _is_bold(word):
    return "bold" in (word.get("fontname", "") or "").lower()


def _lines_from_words(words):
    """Group words into visual lines with text, left-x, top, and bold flag."""
    buckets = {}
    for w in words:
        buckets.setdefault(round(w["top"] / LINE_BUCKET) * LINE_BUCKET, []).append(w)
    lines = []
    for top in sorted(buckets):
        ws = sorted(buckets[top], key=lambda w: w["x0"])
        lines.append({
            "top": top,
            "x0": min(w["x0"] for w in ws),
            "text": " ".join(w["text"] for w in ws),
            "bold": all(_is_bold(w) for w in ws),
        })
    return lines


def _body_to_html(body_lines):
    """Left-column lines below the hero -> <p>/<strong> HTML fragment."""
    paras, cur, prev = [], [], None
    for ln in body_lines:
        brk = prev is not None and (
            (ln["top"] - prev["top"] > PARA_GAP) or (ln["bold"] != prev["bold"])
        )
        if brk and cur:
            paras.append(cur)
            cur = []
        cur.append(ln)
        prev = ln
    if cur:
        paras.append(cur)

    out = []
    for para in paras:
        text = " ".join(p["text"] for p in para)
        if all(p["bold"] for p in para):
            out.append(f"<p><strong>{_esc(text)}</strong></p>")
        else:
            out.append(f"<p>{_esc(text)}</p>")
    return "\n".join(out)


def _wrap_links(text, hyperlinks):
    """Wrap any hyperlink anchor text found in `text` with an <a target=_blank>."""
    result = _esc(text)
    for h in hyperlinks:
        anchor = (h.get("anchor") or "").strip()
        uri = h.get("uri")
        if anchor and uri and _esc(anchor) in result:
            result = result.replace(
                _esc(anchor),
                f'<a href="{uri}" target="_blank">{_esc(anchor)}</a>',
                1,
            )
    return result


def _hyperlinks_with_anchor(page):
    """Attach the underlying text to each hyperlink rectangle.

    A word counts as part of the anchor if it overlaps the link box by at least
    40% of its own width (so a word clipped by a few px at the edge still
    counts) and its vertical centre sits within the link box.
    """
    out = []
    words = page.extract_words()
    for h in page.hyperlinks:
        hx0, hx1, ht, hb = h["x0"], h["x1"], h["top"], h["bottom"]
        picked = []
        for w in words:
            ymid = (w["top"] + w["bottom"]) / 2
            if not (ht - 4 <= ymid <= hb + 4):
                continue
            overlap = min(w["x1"], hx1) - max(w["x0"], hx0)
            if overlap > 0.4 * max(w["x1"] - w["x0"], 1):
                picked.append(w)
        anchor = " ".join(w["text"] for w in sorted(picked, key=lambda w: w["x0"])).strip()
        out.append({"uri": h.get("uri"), "anchor": anchor,
                    "x0": hx0, "top": ht})
    return out


def extract_pdf(pdf_path):
    """Return the structured extraction dict for page 1 of pdf_path."""
    with pdfplumber.open(pdf_path) as pdf:
        page = pdf.pages[0]
        pw = page.width
        right_x = pw * RIGHT_COLUMN_FRACTION

        images = sorted(
            page.images,
            key=lambda im: (im["x1"] - im["x0"]) * (im["bottom"] - im["top"]),
        )
        hero = images[-1] if images else None
        logo = images[0] if len(images) > 1 else None
        hero_top = hero["top"] if hero else 0
        hero_bottom = hero["bottom"] if hero else 0

        words = page.extract_words(extra_attrs=["fontname"])
        lines = _lines_from_words(words)
        left = [l for l in lines if l["x0"] < right_x]
        right = [l for l in lines if l["x0"] >= right_x]

        header = " ".join(l["text"] for l in left if l["top"] < hero_top).strip()
        body_lines = [l for l in left if l["top"] > hero_bottom]
        body_html = _body_to_html(body_lines)

        # ---- right column: sub-heading, labels, consents, button ----
        label_lines = [l for l in right if l["text"].rstrip().endswith("*")]
        first_label_top = min((l["top"] for l in label_lines), default=1e9)
        form_title = " ".join(
            l["text"] for l in right if l["top"] < first_label_top
        ).strip()

        fields = []
        label_tops = sorted(l["top"] for l in label_lines)
        for l in label_lines:
            lab = re.sub(r"\s*\*\s*$", "", l["text"]).strip()
            nxt = next((t for t in label_tops if t > l["top"]), 1e9)
            placeholder = None
            for r in right:
                if l["top"] < r["top"] < nxt and not r["text"].rstrip().endswith("*"):
                    if r["top"] - l["top"] <= 40:   # a "Select…" line right below
                        placeholder = r["text"].strip()
                        break
            fields.append({
                "label": lab,
                "required": True,
                "is_dropdown": placeholder is not None,
                "placeholder": placeholder,
            })

        hyper = _hyperlinks_with_anchor(page)
        last_label_top = max((l["top"] for l in label_lines), default=0)
        # Lines that are dropdown placeholders ("Bitte auswählen", "Sélectionnez
        # votre pays", "Please select", ...) must not be read as consents. Use the
        # placeholders we already detected per field, plus a language fallback.
        placeholders = {f["placeholder"].strip().lower()
                        for f in fields if f.get("placeholder")}
        PLACEHOLDER_HINTS = ("sélectionnez", "bitte auswählen", "please select",
                             "select", "seleccione", "selecione", "seleziona",
                             "選択", "선택", "auswählen")
        button = ""
        consent_lines = []
        for l in right:
            if l["top"] <= last_label_top:
                continue
            if l["text"].rstrip().endswith("*"):
                continue
            txt = l["text"].strip().lower()
            if txt in placeholders or any(txt.startswith(h) for h in PLACEHOLDER_HINTS):
                continue
            consent_lines.append(l)

        # The button is the last short, isolated line in the right column.
        if consent_lines:
            button_line = consent_lines[-1]
            # treat the trailing line as the button only if it is short
            if len(button_line["text"]) <= 30 and len(consent_lines) > 1:
                button = button_line["text"].strip()
                consent_lines = consent_lines[:-1]

        # Group remaining consent lines into paragraphs = individual checkboxes.
        consents = []
        cur, prev = [], None
        for l in consent_lines:
            if prev is not None and (l["top"] - prev["top"] > PARA_GAP) and cur:
                consents.append(cur)
                cur = []
            cur.append(l)
            prev = l
        if cur:
            consents.append(cur)
        consent_html = [
            {"html": _wrap_links(" ".join(x["text"] for x in grp), hyper)}
            for grp in consents
        ]

        stem = os.path.splitext(os.path.basename(pdf_path))[0]
        from .util import slugify_uri, rand_slug
        slug = slugify_uri(header) or slugify_uri(stem)
        hero_box = (hero["x0"], hero["top"], hero["x1"], hero["bottom"]) if hero else None
        logo_box = (logo["x0"], logo["top"], logo["x1"], logo["bottom"]) if logo else None
        # Final crop rectangles are decided HERE (we have the layout data). The
        # hero is padded outward to capture any hairline border frame around it
        # (the blue "Rapport" frame), with the top clamped so the heading above
        # never bleeds in. The logo gets even padding so descenders aren't cut.
        hero_crop = _hero_crop_rect(page, hero_box) if hero_box else None
        logo_crop = _pad_rect(logo_box, LOGO_PAD, page) if logo_box else None
        # A hero wrapped in a stroked frame (the blue "Rapport" border) must be
        # region-rendered to keep that frame; everything else is pulled out as its
        # native embedded asset so it can never be clipped.
        hero_has_frame = bool(_frame_rect_for(page, hero_box)) if hero_box else False
        return {
            "stem": stem,
            "slug": slug,
            # Image filenames are decided HERE, once, and are unique per campaign
            # (hero = the slug, logo = logo-<random>). This prevents the upload
            # from sending identical filenames across campaigns in a batch.
            "hero_file": (slug + ".png") if hero_box else None,
            "logo_file": ("logo-" + rand_slug() + ".png") if logo_box else None,
            "header": header,
            "body_html": body_html,
            "form_title": form_title,
            "fields": fields,
            "consents": consent_html,
            "button": button,
            "_hero_box": hero_crop,
            "_hero_has_frame": hero_has_frame,
            "_logo_box": logo_crop,
            "_pdf_path": pdf_path,
        }


def _slug(text):
    from .util import slugify_uri
    return slugify_uri(text)


# --------------------------------------------------------------------------- #
# Output writing (txt always; images best-effort via PyMuPDF)
# --------------------------------------------------------------------------- #
def write_outputs(extraction, out_root):
    out_dir = os.path.join(out_root, extraction["slug"])
    os.makedirs(out_dir, exist_ok=True)
    _write_txt(extraction, out_dir)
    _write_state(extraction, out_dir)
    needed = _write_dropdown_templates(extraction, out_dir)
    saved = _save_images(extraction, out_dir)
    return out_dir, saved, needed


def _write_state(e, out_dir):
    """Machine-readable state so step 2 (push) doesn't re-parse the PDF."""
    import json
    from .util import field_slug
    state = {
        "stem": e["stem"],
        "slug": e["slug"],
        "header": e["header"],
        "body_html": e["body_html"],
        "form_title": e["form_title"],
        "button": e["button"],
        "hero_file": e.get("hero_file"),
        "logo_file": e.get("logo_file"),
        "fields": [{
            "label": f["label"],
            "required": f["required"],
            "is_dropdown": f["is_dropdown"],
            "options_file": field_slug(f["label"]) + ".json",
        } for f in e["fields"]],
        "consents": e["consents"],
    }
    with open(os.path.join(out_dir, "_extraction.json"), "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _write_dropdown_templates(e, out_dir):
    """Create an empty options file for each detected NON-country dropdown.
    Country fields use the global countries.json, so they're skipped here."""
    from .util import field_slug, is_country_label
    needed = []
    for f in e["fields"]:
        if not f["is_dropdown"] or is_country_label(f["label"]):
            continue
        fname = field_slug(f["label"]) + ".json"
        needed.append((f["label"], fname))
        path = os.path.join(out_dir, fname)
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("[]\n")
    return needed


def _write_txt(e, out_dir):
    from .util import field_slug, is_country_label
    lines = ["===== HEADER =====", e["header"], "",
             "===== BODY (HTML) =====", e["body_html"], "",
             "===== FORM SUB-HEADING =====", e["form_title"], "",
             "===== FORM FIELD LABELS ====="]
    for f in e["fields"]:
        note = ""
        if is_country_label(f["label"]):
            note = "   [COUNTRY -> uses global countries.json at project root]"
        elif f["is_dropdown"]:
            note = f"   [DROPDOWN - put options in: {field_slug(f['label'])}.json]"
        lines.append(f["label"] + (" *" if f["required"] else "") + note)
    lines += ["", "===== CONSENT CHECKBOX(ES) (HTML) ====="]
    lines += [c["html"] for c in e["consents"]]
    lines += ["", "===== BUTTON =====", e["button"], ""]
    with open(os.path.join(out_dir, f"{e['slug']}.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def _save_hero_native(doc, page, path):
    """Save the hero as its full native embedded image (never clipped).

    Picks the largest displayed image on the page (= the hero; the logo is
    smaller) and writes the original stored asset. Returns True on success.
    """
    try:
        import fitz
        best, best_area = None, 0.0
        for info in page.get_images(full=True):
            xref = info[0]
            smask = info[1] if len(info) > 1 else 0
            try:
                rects = page.get_image_rects(xref)
            except Exception:
                rects = []
            if not rects:
                continue
            area = max(r.width * r.height for r in rects)
            if area > best_area:
                best_area, best = area, (xref, smask)
        if not best:
            return False
        xref, smask = best
        pix = fitz.Pixmap(doc, xref)
        if smask:                                   # apply soft-mask transparency
            try:
                pix = fitz.Pixmap(pix, fitz.Pixmap(doc, smask))
            except Exception:
                pix = fitz.Pixmap(doc, xref)
        if pix.colorspace and pix.colorspace.n >= 4:   # CMYK -> RGB
            pix = fitz.Pixmap(fitz.csRGB, pix)
        pix.save(path)
        return True
    except Exception:
        return False


def _save_images(e, out_dir):
    """Write logo.png and hero.png. Needs PyMuPDF."""
    if not e["_hero_box"] and not e["_logo_box"]:
        return []
    try:
        import fitz  # PyMuPDF - lazy import so the rest works without it
    except ImportError:
        print("  (PyMuPDF not installed - skipping image export; "
              "campaign push does not need images)")
        return []

    saved = []
    doc = fitz.open(e["_pdf_path"])
    page = doc[0]
    zoom = fitz.Matrix(2, 2)  # 144 dpi

    # LOGO: region render (small, padded so descenders/TM aren't clipped).
    if e["_logo_box"] and e.get("logo_file"):
        box = e["_logo_box"]
        pix = page.get_pixmap(matrix=zoom, clip=fitz.Rect(box[0], box[1], box[2], box[3]))
        path = os.path.join(out_dir, e["logo_file"])
        pix.save(path)
        saved.append(path)

    # HERO: native embedded asset (never clipped). Framed reports keep their
    # vector border via region render. Region render is also the fallback.
    if e["_hero_box"] and e.get("hero_file"):
        path = os.path.join(out_dir, e["hero_file"])
        done = False
        if not e.get("_hero_has_frame"):
            done = _save_hero_native(doc, page, path)
        if not done:
            box = e["_hero_box"]
            pix = page.get_pixmap(matrix=zoom, clip=fitz.Rect(box[0], box[1], box[2], box[3]))
            pix.save(path)
        saved.append(path)

    doc.close()
    return saved
