"""Small helpers shared across the tool."""

import datetime
import re
import unicodedata


def _ascii(text):
    text = (text or "").replace("™", "").replace("®", "").replace("©", "")
    return (unicodedata.normalize("NFKD", text)
            .encode("ascii", "ignore").decode())


def slugify_uri(title):
    """Campaign name -> uri.

    Rule: lower-case the name and replace spaces with hyphens. We also strip
    characters that aren't URL-safe (®, ™, accents, punctuation) so the uri
    doesn't break, and collapse repeated hyphens.
    """
    t = _ascii(title).lower()
    t = re.sub(r"[^a-z0-9\s-]", "", t)      # drop non url-safe chars
    t = re.sub(r"\s+", "-", t.strip())       # spaces -> hyphens
    t = re.sub(r"-+", "-", t).strip("-")
    return t


def field_slug(label):
    """Field label -> the filename stem used for its dropdown options file."""
    t = _ascii(label).lower()
    t = re.sub(r"[^a-z0-9\s-]", "", t)
    t = re.sub(r"\s+", "-", t.strip())
    return re.sub(r"-+", "-", t).strip("-")


def month_year_suffix(when=None):
    """e.g. -jun-26  for June 2026."""
    when = when or datetime.date.today()
    return "-" + when.strftime("%b").lower() + "-" + when.strftime("%y")


# Country-field detection (multilingual). A field whose label contains any of
# these is treated as a country selector and uses the global countries.json.
COUNTRY_HINTS = ("pays", "country", "countries", "país", "pais",
                 "land", "paese", "国", "국가", "국")


def is_country_label(label):
    low = (label or "").lower()
    return any(h in low for h in COUNTRY_HINTS)


def rand_slug(n=6):
    """Short random slug (lowercase letters + digits), e.g. for logo filenames."""
    import random
    import string
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=n))
