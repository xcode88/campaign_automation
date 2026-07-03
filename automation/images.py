"""
Upload images to the Hashbun backend (which stores them in Cloudinary).

POST {API_BASE}/image/  as multipart/form-data with:
    imageType : "Logo" (logo) or "Campaign" (hero)
    altText   : the name Cloudinary uses
    image     : the file bytes (filename = the unique on-disk name)

The filenames are decided at EXTRACTION time and are unique per campaign
(hero = <slug>.png, logo = logo-<random>.png), so the multipart filename and
altText differ for every campaign in a batch. Every request and response is
written to the master log.
"""

import os

import requests

from .logutil import log


def _auth_headers(config):
    token = getattr(config, "BEARER_TOKEN", "").strip()
    return {"Authorization": f"Bearer {token}"} if token else {}


def upload(folder, filename, image_type, config):
    """Upload folder/filename. altText = filename without extension.
    Returns the image object, or None if the file is missing or the upload fails.
    """
    if not filename:
        return None
    path = os.path.join(folder, filename)
    if not os.path.exists(path):
        log(f"  [image] {image_type}: file not found ({filename}) - skipping")
        return None

    alt = os.path.splitext(filename)[0]
    url = config.API_BASE.rstrip("/") + "/image/"
    log(f"  [image] POST /image/ type={image_type} alt={alt} file={filename}")
    try:
        with open(path, "rb") as fh:
            files = {"image": (filename, fh, "image/png")}
            data = {"imageType": image_type, "altText": alt}
            r = requests.post(url, data=data, files=files,
                              headers=_auth_headers(config),
                              timeout=getattr(config, "REQUEST_TIMEOUT", 30))
    except Exception as exc:
        log(f"  [image] {image_type}: request error: {exc}")
        return None

    log(f"  [image] {image_type}: HTTP {r.status_code}")
    if not r.ok:
        log(f"  [image] {image_type}: response: {r.text[:500]}")
        return None
    try:
        obj = r.json()
    except ValueError:
        log(f"  [image] {image_type}: non-JSON response: {r.text[:300]}")
        return None
    log(f"  [image] {image_type}: OK id={obj.get('_id')} url={obj.get('url')}")
    return obj
