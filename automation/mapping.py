"""
Build the campaign API payload from a saved extraction + option files.

Field typing:
    label looks like a country            -> "DropDown" from the GLOBAL countries.json
                                             (if that list is empty -> BLOCKER, no push)
    other label with a per-campaign file  -> "DropDown" (options from that file)
    label looks like email                -> "Email"
    field flagged dropdown but no file    -> "TextBox" + warning
    everything else                       -> "TextBox"
    consent block                         -> "CheckBox", name = consent HTML
"""

import json
import re
import os

from .util import field_slug, is_country_label

EMAIL_HINTS = ("mail", "e-mail", "email", "courriel")


def _looks_like(label, hints):
    low = (label or "").lower()
    return any(h in low for h in hints)


def options_from_raw(raw):
    """[{code,value}, ...] (any code type) -> API fieldValues shape."""
    return [{
        "code": str(item.get("code")),
        "value": item.get("value"),
        "associatedValue": item.get("associatedValue", ""),
    } for item in raw]


def _read_options_file(path):
    with open(path, encoding="utf-8") as f:
        return options_from_raw(json.load(f))


def _find_options(field, folder):
    """Per-campaign options file for a NON-country dropdown, or None."""
    for name in (field_slug(field["label"]) + ".json",
                 field_slug(field["label"]) + ".txt",
                 field_slug(field["label"])):
        path = os.path.join(folder, name)
        if os.path.exists(path):
            try:
                opts = _read_options_file(path)
            except (ValueError, OSError):
                return None
            if opts:
                return opts
    return None


def _field(name, code, required, ftype, used, values=None):
    base = code or "field"
    code = base
    n = 2
    while code in used:
        code = f"{base}_{n}"
        n += 1
    used.add(code)
    return {
        "name": name, "code": code, "isVisible": True, "defaultValue": "",
        "isMandatory": bool(required), "type": ftype,
        "fieldValues": values or [], "rowNumber": None,
        "associatedField": None, "conditionalField": None, "conditionalValue": None,
    }


def build_fields(state, folder, country_values):
    """Returns (fields, warnings, blockers)."""
    used, fields, warnings, blockers = set(), [], [], []
    for f in state["fields"]:
        label, required = f["label"], f["required"]
        code = field_slug(label).replace("-", "_")

        if is_country_label(label):
            if country_values:
                fields.append(_field(label, "country", required, "DropDown",
                                     used, country_values))
            else:
                blockers.append(
                    f'"{label}" is a country field but the global countries.json '
                    f'is missing or empty - fill it before pushing.')
                fields.append(_field(label, "country", required, "DropDown", used))
            continue

        options = _find_options(f, folder)
        if options:
            fields.append(_field(label, code, required, "DropDown", used, options))
        elif _looks_like(label, EMAIL_HINTS):
            fields.append(_field(label, "email", required, "Email", used))
        else:
            if f.get("is_dropdown"):
                warnings.append(
                    f'"{label}" looks like a dropdown but no options file was '
                    f'found ({field_slug(label)}.json) - leaving it as a text box.')
            fields.append(_field(label, code, required, "TextBox", used))

    # Build the consent checkbox(es). A consent group that is essentially just
    # the privacy-policy <a> link (broke onto its own line) is merged back into
    # the preceding consent rather than becoming a second checkbox.
    consent_htmls = []
    for c in state["consents"]:
        html = (c["html"] or "").strip()
        if html.lower().startswith("<p>") and html.lower().endswith("</p>"):
            html = html[3:-4].strip()          # drop a wrapping <p>...</p>
        text_only = re.sub(r"<[^>]+>", "", html).strip()
        link_only = html.lower().startswith("<a ") or (
            "href=" in html.lower() and len(text_only.split()) <= 4)
        if link_only and consent_htmls:
            consent_htmls[-1] = (consent_htmls[-1].rstrip() + " " + html).strip()
        else:
            consent_htmls.append(html)

    for i, name in enumerate(consent_htmls):
        code = "consent" if i == 0 else f"consent_{i + 1}"
        used.add(code)
        fields.append({
            "name": name, "code": code, "isVisible": True, "defaultValue": "",
            "isMandatory": True, "type": "CheckBox", "fieldValues": [],
            "rowNumber": None, "associatedField": None,
            "conditionalField": None, "conditionalValue": None,
        })
    return fields, warnings, blockers


def build_payload(state, folder, config, uri, country_values=None,
                  image_ref=None, logo_ref=None, styles=None):
    fields, warnings, blockers = build_fields(state, folder, country_values)
    payload = {
        "title": state["header"],
        "uri": uri,
        "isPublished": bool(getattr(config, "PUBLISH_LIVE", True)),
        "content": state["body_html"],
        "formTitle": state["form_title"],
        "submitButtonTitle": state["button"] or "Download",
        "fields": fields,
        "privacySettings": {"type": "disabled", "label": None, "target": None, "url": None},
        "termSettings": {"type": "disabled", "label": None, "target": None, "url": None},
        "formSuccessMessage": "Success! Your download will begin shortly.",
        "snackSuccessMessage": "Thank you",
        "submitURL": None,
        "customFieldsLayout": False,
        "noOfLayoutRows": None,
        "styles": styles,
        "campaignType": "general",
        "emailDesign": {"content": None, "emailFieldCode": None, "subject": None},
        "externalAPI": [],
        "image": image_ref,
        "logo": logo_ref,
        "resource": None,
    }
    return payload, warnings, blockers
