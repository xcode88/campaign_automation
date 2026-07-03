"""
Two-step monitored flow.

  STEP 1  (step1_extract.py):  read PDFs in pdfs/  ->  output/<uri>/ with the
          .txt, images, machine state, and an empty options file for every
          detected dropdown.

  -- you then paste dropdown options into those files (e.g. countries) --

  STEP 2  (step2_push.py):  read each output/<uri>/ folder, attach the dropdown
          options, build the payload, auto-generate + uniqueness-check the uri,
          show the mapping, ask for go-ahead, then push live.
"""

import glob
import json
import os
import sys

from . import extract, mapping, api, images, logutil
from .util import slugify_uri

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PDF_DIR = os.path.join(ROOT, "pdfs")
OUT_DIR = os.path.join(ROOT, "output")
STYLES_FILE = os.path.join(ROOT, "default_styles.css")
COUNTRIES_FILE = os.path.join(ROOT, "countries.json")


def _load_default_styles():
    """One default CSS applied to every campaign (or None if the file is empty)."""
    try:
        with open(STYLES_FILE, encoding="utf-8") as f:
            css = f.read().strip()
        return css or None
    except OSError:
        return None


def _load_global_countries():
    """The one global country list (project root) in API fieldValues shape."""
    try:
        with open(COUNTRIES_FILE, encoding="utf-8") as f:
            raw = json.load(f)
        return mapping.options_from_raw(raw) if raw else []
    except (OSError, ValueError):
        return []


def _load_config(require_token):
    try:
        import config
    except ImportError:
        sys.exit("Missing config.py - copy config.example.py to config.py first.")
    if require_token and not getattr(config, "BEARER_TOKEN", "").strip():
        sys.exit("config.py has no BEARER_TOKEN - add it before pushing.")
    return config


# --------------------------------------------------------------------------- #
# STEP 1
# --------------------------------------------------------------------------- #
def run_extract():
    pdfs = sorted(glob.glob(os.path.join(PDF_DIR, "*.pdf")))
    if not pdfs:
        sys.exit(f"No PDFs found in {PDF_DIR}. Drop your landing-page PDFs there.")

    from .util import is_country_label
    for pdf in pdfs:
        e = extract.extract_pdf(pdf)
        out_dir, saved, needed = extract.write_outputs(e, OUT_DIR)
        print(f"\nExtracted: {os.path.basename(pdf)}")
        print(f"  -> {out_dir}")
        print(f"  title: {e['header']}")
        print(f"  uri  : {e['slug']}  (auto from title; uniqueness checked at push)")
        if saved:
            print(f"  images: {', '.join(os.path.basename(s) for s in saved)}")
        if any(is_country_label(f["label"]) for f in e["fields"]):
            print("  country field detected -> uses global countries.json (project root)")
        if needed:
            print("  other dropdown fields - paste options into these files:")
            for label, fname in needed:
                print(f"     {label}  ->  {os.path.join(out_dir, fname)}")
    print("\nStep 1 done. Fill any dropdown option files, then run step 2 (push).")


# --------------------------------------------------------------------------- #
# STEP 2
# --------------------------------------------------------------------------- #
def _folders_with_state():
    out = []
    for path in sorted(glob.glob(os.path.join(OUT_DIR, "*"))):
        if os.path.isfile(os.path.join(path, "_extraction.json")):
            out.append(path)
    return out


def _review(state, payload, warnings, folder, final_uri, has_hero, has_logo, styles):
    print("\n" + "=" * 64)
    print(f"  {state['header']}")
    print("=" * 64)
    print(f"  folder: {folder}")
    print(f"  uri   : {final_uri}")
    print(f"  live  : {payload['isPublished']}")
    print(f"  hero  : {'yes' if has_hero else 'none'}")
    print(f"  logo  : {'yes' if has_logo else 'none'}")
    print(f"  styles: {'default_styles.css (' + str(len(styles)) + ' chars)' if styles else 'none'}")
    print("\n  FIELD MAPPING")
    print("  " + "-" * 58)
    for f in payload["fields"]:
        opts = f"  [{len(f['fieldValues'])} options]" if f["fieldValues"] else ""
        req = " *" if f["isMandatory"] else ""
        name = f["name"] if f["type"] != "CheckBox" else "(consent HTML)"
        print(f"   - {f['type']:<9} {name[:40]}{req}{opts}")
    print("  " + "-" * 58)
    for w in warnings:
        print(f"  WARNING: {w}")

    print("\n  Full payload to be POSTed (image/logo attach on push):")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return input("\n  Push this campaign LIVE now? [y/N]: ").strip().lower() == "y"


def run_push():
    config = _load_config(require_token=True)
    folders = _folders_with_state()
    if not folders:
        sys.exit(f"No extracted campaigns in {OUT_DIR}. Run step 1 first.")

    country_values = _load_global_countries()
    country_values = _load_global_countries()
    logutil.banner(f"PUSH RUN  ({len(folders)} campaign folder(s))  live={getattr(config,'PUBLISH_LIVE',True)}")
    pushed = 0
    for folder in folders:
        with open(os.path.join(folder, "_extraction.json"), encoding="utf-8") as f:
            state = json.load(f)

        logutil.log(f"\n[campaign] {state['header']}")
        base_uri = slugify_uri(state["header"]) or state["slug"]
        try:
            final_uri = api.resolve_unique_uri(base_uri, config)
        except Exception as exc:
            logutil.log(f"  uri uniqueness check failed: {exc} - skipping")
            continue
        if final_uri != base_uri:
            logutil.log(f"  note: '{base_uri}' already exists -> using '{final_uri}'")
        else:
            logutil.log(f"  uri: {final_uri}")

        styles = _load_default_styles()
        payload, warnings, blockers = mapping.build_payload(
            state, folder, config, final_uri,
            country_values=country_values, styles=styles)

        if blockers:
            for b in blockers:
                logutil.log(f"  BLOCKED: {b}")
            logutil.log("  Not pushing. Fill countries.json at the project root, "
                        "then run step 2 again.")
            continue

        hero_file = state.get("hero_file")
        logo_file = state.get("logo_file")
        has_hero = bool(hero_file) and os.path.exists(os.path.join(folder, hero_file))
        has_logo = bool(logo_file) and os.path.exists(os.path.join(folder, logo_file))
        if not _review(state, payload, warnings, folder, final_uri,
                       has_hero, has_logo, styles):
            logutil.log("  skipped by user")
            continue

        # On confirm: upload images (by their unique names), attach by id, create.
        hero = images.upload(folder, hero_file, "Campaign", config)
        if hero:
            payload["image"] = hero["_id"]
        logo = images.upload(folder, logo_file, "Logo", config)
        if logo:
            payload["logo"] = logo["_id"]
        if (hero_file and not hero) or (logo_file and not logo):
            logutil.log("  WARNING: one or more images failed to upload "
                        "(see lines above); creating campaign anyway")

        try:
            result = api.create_campaign(payload, config)
            uri = result.get("uri", final_uri)
            print(f"  URL: {config.PAGE_BASE.rstrip('/')}/{uri}")
            pushed += 1
        except Exception as exc:
            logutil.log(f"  FAILED to create campaign: {exc}")

    logutil.log(f"\nDone. {pushed} campaign(s) created. Log: {logutil.LOG_PATH}")
