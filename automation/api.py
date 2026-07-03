"""
API access for the Hashbun campaign endpoint.

- uri_exists(uri, config)          -> True if a campaign already uses this uri
- resolve_unique_uri(base, config) -> a free uri, appending -mmm-yy if needed
- create_campaign(payload, config) -> POST a new campaign (needs Bearer token)
"""

import requests

from .util import month_year_suffix


def _timeout(config):
    return getattr(config, "REQUEST_TIMEOUT", 30)


def uri_exists(uri, config):
    """Check the live system for an existing campaign with this uri.

    Uses GET /campaign/uri/{uri}. 200 -> exists, 404 -> free.
    Raises on other errors so we don't push blindly on an unknown state.
    """
    url = config.API_BASE.rstrip("/") + "/campaign/uri/" + uri
    r = requests.get(url, timeout=_timeout(config),
                     headers={"User-Agent": "HashbunCampaignTool"})
    if r.status_code == 404:
        return False
    r.raise_for_status()
    try:
        data = r.json()
    except ValueError:
        return False
    # some APIs return null/empty for "not found" with a 200
    if not data:
        return False
    if isinstance(data, dict) and data.get("uri"):
        return True
    return bool(data)


def resolve_unique_uri(base, config):
    """Return a free uri. If `base` is taken, append -mmm-yy, then -2, -3 ..."""
    if not uri_exists(base, config):
        return base
    stamped = base + month_year_suffix()
    if not uri_exists(stamped, config):
        return stamped
    n = 2
    while uri_exists(f"{stamped}-{n}", config):
        n += 1
    return f"{stamped}-{n}"


def create_campaign(payload, config):
    url = config.API_BASE.rstrip("/") + "/campaign/"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {config.BEARER_TOKEN}",
    }
    from .logutil import log
    log(f"  [campaign] POST /campaign/ uri={payload.get('uri')} "
        f"image={'set' if payload.get('image') else 'none'} "
        f"logo={'set' if payload.get('logo') else 'none'}")
    r = requests.post(url, json=payload, headers=headers, timeout=_timeout(config))
    log(f"  [campaign] HTTP {r.status_code}")
    if not r.ok:
        log(f"  [campaign] response: {r.text[:800]}")
        r.raise_for_status()
    data = r.json()
    log(f"  [campaign] created id={data.get('_id')} uri={data.get('uri')}")
    return data
