from __future__ import annotations

import re
from typing import Optional

import requests
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .. import config

router = APIRouter()


class SubscribeRequest(BaseModel):
    name: str
    email: str
    utm_source: Optional[str] = None
    utm_medium: Optional[str] = None
    utm_campaign: Optional[str] = None


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@router.post("/api/subscribe/webinar-replay", include_in_schema=False)
def subscribe(req: SubscribeRequest):
    """Add a subscriber to the 'Webinar Replay' MailerLite group.

    Expects MAILERLITE_API_KEY and MAILERLITE_GROUP_ID in env (config.py).
    Uses the new MailerLite API (connect.mailerlite.com).
    """
    key = (config.MAILERLITE_API_KEY or "").strip()
    group_id = (config.MAILERLITE_GROUP_ID or "").strip()
    if not key or not group_id:
        # Keep the error clear and actionable for operators
        raise HTTPException(503, "Email capture not configured (MailerLite API key or group id missing)")
    name = (req.name or "").strip()
    email = (req.email or "").strip().lower()
    if not _EMAIL_RE.match(email):
        raise HTTPException(400, "Enter a valid email address")
    # New MailerLite API (Bearer token). Fields are optional and vary by account.
    body = {
        "email": email,
        "status": "active",
        "groups": [group_id],
        "fields": {},
    }
    if name:
        body["fields"]["name"] = name
    # Track UTM context when available (MailerLite fields must exist on account to persist)
    if req.utm_source:
        body["fields"]["utm_source"] = req.utm_source
    if req.utm_medium:
        body["fields"]["utm_medium"] = req.utm_medium
    if req.utm_campaign:
        body["fields"]["utm_campaign"] = req.utm_campaign
    try:
        r = requests.post(
            "https://connect.mailerlite.com/api/subscribers",
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            json=body,
            timeout=10,
        )
    except requests.RequestException as e:
        raise HTTPException(502, f"MailerLite connection failed: {type(e).__name__}") from None
    # Success 201 Created. 409 Conflict when already subscribed — treat as success.
    if r.status_code in (200, 201, 202, 204, 409):
        return JSONResponse({"ok": True})
    # Common operator error: trying the Classic API key on the new API
    if r.status_code == 401:
        raise HTTPException(502, "MailerLite rejected the API key (is this a Classic key?)")
    try:
        detail = r.json()
    except Exception:  # noqa: BLE001 - any non-JSON error body
        detail = {"status": r.status_code, "text": r.text[:300]}
    raise HTTPException(502, f"MailerLite error: {detail}")


def make_router() -> APIRouter:
    return router

