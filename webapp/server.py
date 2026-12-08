"""
ChannelRecipe — Complete Web App

Pipeline + Tools + Settings + History.
Run:  python -m webapp.server
"""

from __future__ import annotations
from starlette.exceptions import HTTPException as StarletteHTTPException
import asyncio
import json
import os
import re
import shutil
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import Cookie, Depends, FastAPI, File, Form, HTTPException, Header, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from fastapi.concurrency import run_in_threadpool
from sse_starlette.sse import EventSourceResponse
from contextlib import asynccontextmanager

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv
load_dotenv(ROOT / ".env", override=True)

import config
from webapp import web_assets
from webapp import lifecycle_email as _lifecycle_email
from webapp import money_niche as _money_niche

WEBAPP_DIR = Path(__file__).resolve().parent
STATIC_DIR = WEBAPP_DIR / "static"
NICHES_DIR = WEBAPP_DIR / "niches"
OUTPUT_DIR = ROOT / "output"
UPLOAD_DIR = OUTPUT_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------------------
# Telemetry (all optional — completely inert if keys are not configured)
# ---------------------------------------------------------------------------
def _expected_provider_outcome(exc):
    """'code (detail)' for provider-side request outcomes, '' for anything that may be ours."""
    diagnostics = getattr(exc, "diagnostics", None)
    if not isinstance(diagnostics, dict):
        return ""
    code = diagnostics.get("code")
    upstream = diagnostics.get("upstream_error_type") or diagnostics.get("upstream_http") or ""
    # A malformed request or an unreadable answer could be our bug: keep those.
    if code in {"unreadable", "unsupported_model", "research_unsupported"}:
        return ""
    if code == "upstream_stream_error" and upstream in {"invalid_request_error", "other"}:
        return ""
    if code == "upstream_http" and upstream in (400, 404, 422):
        return ""
    return f"{code} ({upstream})" if upstream else str(code)


if config.SENTRY_DSN:
    try:
        import sentry_sdk
        from sentry_sdk.integrations.fastapi import FastApiIntegration
        from sentry_sdk.integrations.starlette import StarletteIntegration
        def _sentry_before_send(event, hint):
            """Drop expected client/user errors so Sentry stays signal-heavy."""
            try:
                # a creator's Kie key on its way to Kie through the Studio upload relay is never reported
                headers = (event.get("request") or {}).get("headers")
                if isinstance(headers, dict):
                    for name in [n for n in headers if str(n).lower() == "x-cr-kie-authorization"]:
                        headers[name] = "[removed]"
            except Exception:
                pass
            # Synthetic DSN spam (security scanners probing public ingest)
            try:
                msg = str(event.get("message") or "")
                logger = str(event.get("logger") or "")
                if logger == "security-test":
                    return None
                if "security test event" in msg.lower():
                    return None
                tags = event.get("tags") or {}
                tag_items = (
                    tags.items() if isinstance(tags, dict)
                    else ((t[0], t[1]) for t in tags if isinstance(t, (list, tuple)) and len(t) >= 2)
                )
                for k, v in tag_items:
                    if str(k) == "test" and "rate-limit" in str(v).lower():
                        return None
                    if str(k) == "logger" and str(v) == "security-test":
                        return None
                eid = str(event.get("event_id") or "")
                if eid and set(eid) <= {"0"}:
                    return None
            except Exception:
                pass
            exc_info = hint.get("exc_info")
            if exc_info:
                exc = exc_info[1]
                try:                                        # out of credit: filtered below, so say so to the team
                    from webapp import provider_alerts
                    provider_alerts.check(str(getattr(exc, "detail", "") or exc))
                except Exception:
                    pass
                # A model provider stopping an answer (overloaded, rate limited,
                # timed out, network) is recorded for the creator to review in
                # Studio; it isn't a product bug. Log it, don't alert on it.
                outcome = _expected_provider_outcome(exc)
                if outcome:
                    print(f"[brain] provider stopped a request: {outcome}")
                    return None
                # Fly machine stop / deploy / Ctrl-C — not app bugs
                if isinstance(exc, (KeyboardInterrupt, SystemExit, GeneratorExit)):
                    return None
                # FastAPI HTTPException — drop expected client / ops responses
                try:
                    from fastapi import HTTPException as _HTTPExc
                    if isinstance(exc, _HTTPExc):
                        if exc.status_code < 500:
                            return None
                        detail = str(exc.detail or "").lower()
                        # Known ops 503s — not product bugs
                        if exc.status_code == 503 and any(s in detail for s in (
                            "gemini access denied",
                            "niche video analysis",
                            "pick a recipe manually",
                            "coming soon",
                        )):
                            return None
                except Exception:
                    pass
                msg = str(exc).lower()
                # Provider outages / bad user input — ops issue, not a product bug
                if any(s in msg for s in (
                    "insufficient balance",
                    "no youtube channel found",
                    "could not extract channel",
                    "provider balance",
                    "gemini access denied",
                    "nicheanalysisunavailable",
                    "tts synthesis failed",
                    "atlas tts poll failed",
                    "atlas tts request failed",
                    "atlas tts generation failed",
                    "voiceover service is temporarily unavailable",
                )):
                    return None
            # Browser-extension / injected-script noise (e.g. nativeIframe redeclare)
            try:
                values = (event.get("exception") or {}).get("values") or []
                frames_blob = ""
                for v in values:
                    vtype = (v.get("type") or "")
                    vval = (v.get("value") or "")
                    if vtype == "SyntaxError" and "nativeiframe" in vval.lower():
                        return None
                    if "has already been declared" in vval.lower() and "nativeiframe" in vval.lower():
                        return None
                    # Wallet / random Chrome extensions injecting into the page
                    if "reading 'emit'" in vval.lower() or 'reading "emit"' in vval.lower():
                        return None
                    for frame in ((v.get("stacktrace") or {}).get("frames") or []):
                        frames_blob += " " + str(frame.get("filename") or "")
                        frames_blob += " " + str(frame.get("abs_path") or "")
                if "chrome-extension://" in frames_blob.lower():
                    return None
                # Also check request / breadcrumbs URL when present
                req_url = str(((event.get("request") or {}).get("url") or "")).lower()
                if "chrome-extension://" in req_url:
                    return None
            except Exception:
                pass
            return event

        sentry_sdk.init(
            dsn=config.SENTRY_DSN,
            integrations=[
                StarletteIntegration(transaction_style="endpoint"),
                FastApiIntegration(transaction_style="endpoint"),
            ],
            traces_sample_rate=0.15,
            send_default_pii=False,
            environment=os.getenv("APP_ENV", "production"),
            before_send=_sentry_before_send,
        )
        print("[telemetry] Sentry initialized (FastAPI)")
    except Exception as e:
        print(f"[telemetry] Sentry init failed: {e}")

_posthog = None
if config.POSTHOG_KEY:
    try:
        from posthog import Posthog
        _posthog = Posthog(project_api_key=config.POSTHOG_KEY, host=config.POSTHOG_HOST)
        print("[telemetry] PostHog initialized")
    except Exception as e:
        print(f"[telemetry] PostHog init failed: {e}")


def track(distinct_id: str | int, event: str, props: dict | None = None) -> None:
    """Fire-and-forget server-side analytics event. No-op without PostHog."""
    if not _posthog:
        return
    try:
        _posthog.capture(distinct_id=str(distinct_id), event=event, properties=props or {})
    except Exception as e:
        print(f"[telemetry] capture failed for {event}: {e}")


def identify_user(user_id: str | int, props: dict) -> None:
    """Update PostHog person properties (plan, credits, etc.)."""
    if not _posthog:
        return
    try:
        _posthog.identify(distinct_id=str(user_id), properties=props)
    except Exception as e:
        print(f"[telemetry] identify failed: {e}")


def capture_error(exc: Exception, context: dict | None = None) -> None:
    """Send an exception to Sentry with optional context tags."""
    try:
        import sentry_sdk
        with sentry_sdk.push_scope() as scope:
            if context:
                for k, v in context.items():
                    scope.set_extra(k, v)
            sentry_sdk.capture_exception(exc)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# App + lifespan (MCP Streamable HTTP needs session_manager.run())
# ---------------------------------------------------------------------------
_startup_fn = None


@asynccontextmanager
async def _app_lifespan(app: FastAPI):
    if _startup_fn is not None:
        await _startup_fn()
    try:
        try:
            from webapp.mcp_server import mcp as _cr_mcp
            async with _cr_mcp.session_manager.run():
                yield
        except Exception as e:
            print(f"[mcp] running without session manager: {e}")
            yield
    finally:
        try:
            from webapp.frontier_studio import close_relay_client
            await close_relay_client()                          # the media relay's shared connections to Kie
        except Exception as e:
            print(f"[relay] closing the shared client failed: {e}")


# The API reference stays private: set CR_API_DOCS=1 to serve /docs and /openapi.json (local development).
_API_DOCS = os.getenv("CR_API_DOCS", "").strip() == "1"
app = FastAPI(title="ChannelRecipe", lifespan=_app_lifespan, docs_url="/docs" if _API_DOCS else None,
              redoc_url="/redoc" if _API_DOCS else None, openapi_url="/openapi.json" if _API_DOCS else None)
app.add_middleware(web_assets.SecurityHeaders)


@app.exception_handler(StarletteHTTPException)
async def _provider_credit_alerts(request: Request, exc: StarletteHTTPException):
    """Every route's 5xx: one that says a site provider is out of credit tells the team (webapp/provider_alerts.py);
    the answer itself is FastAPI's usual one."""
    if exc.status_code >= 500:
        from webapp import provider_alerts
        provider_alerts.check(str(exc.detail or ""))
    from fastapi.exception_handlers import http_exception_handler
    return await http_exception_handler(request, exc)

# MCP is wrapped at module end (wrap_fastapi_with_mcp) so OAuth
# /.well-known routes live at the domain root for Claude.ai.
app.mount("/static", web_assets.CachedStatic(directory=str(STATIC_DIR)), name="static")

_jobs: dict[str, dict[str, Any]] = {}

# ---------------------------------------------------------------------------
# Voiceover async worker
# ---------------------------------------------------------------------------
import threading

_voiceover_worker_started = False
_voiceover_worker_lock = threading.Lock()


def _start_voiceover_worker():
    """Start the voiceover worker thread if not already running."""
    global _voiceover_worker_started
    with _voiceover_worker_lock:
        if _voiceover_worker_started:
            return
        _voiceover_worker_started = True
        t = threading.Thread(target=_voiceover_worker_loop, daemon=True, name="voiceover-worker")
        t.start()
        print("[voiceover] Background worker started")


def _voiceover_worker_loop():
    """Background worker that processes queued voiceover jobs."""
    from webapp.database import claim_next_voiceover_job, update_voiceover_job, get_user_by_id
    from core.atlas_runtime import use_atlas_key
    from core.voiceover_gen import generate_voiceover as gen_vo

    while True:
        try:
            job = claim_next_voiceover_job()
            if not job:
                time.sleep(2)
                continue

            job_id = job["job_id"]
            user_id = job["user_id"]
            print(f"[voiceover] Processing job {job_id} for user {user_id}")

            try:
                user = get_user_by_id(user_id)
                if not user:
                    raise RuntimeError("User not found")

                byok = _is_byok_email(user.get("email", ""))
                user_atlas = get_user_atlas_key(user_id) if byok else None

                out_dir = str(_unique_media_dir("voiceovers"))
                with use_atlas_key(user_atlas):
                    wav_path = gen_vo(
                        script=job["script"],
                        voice=job["voice"],
                        style_preset=job["style_preset"],
                        custom_notes=job["custom_notes"],
                        output_dir=out_dir,
                    )

                path, url = _stage_user_media(wav_path, user_id, "voiceover", "audio/wav")

                update_voiceover_job(
                    job_id,
                    status="complete",
                    result_path=path,
                    result_url=url,
                    finished=True,
                )
                print(f"[voiceover] Job {job_id} completed successfully")

            except Exception as e:
                error_msg = str(e)
                print(f"[voiceover] Job {job_id} failed: {error_msg}")
                update_voiceover_job(
                    job_id,
                    status="error",
                    error=error_msg,
                    finished=True,
                )

        except Exception as e:
            print(f"[voiceover] Worker error: {e}")
            time.sleep(5)


_COOK_DIED_MSG = (
    "This cook stopped responding and was ended automatically. "
    "Your credits have been returned. Please try again."
)
_COOK_NEVER_STARTED_MSG = (
    "This cook never started because no worker picked it up. "
    "Your credits have been returned. Please try again."
)


def _cook_death_reason(job_id: str, quiet_sec: float) -> str:
    """Why this running cook should be failed, or "" to leave it alone.

    Silence is weak evidence. Heartbeats only advance when a progress callback
    fires, and the final ffmpeg assembly of a long video emits none for many
    minutes on shared-cpu-2x — so treating a quiet cook as dead would kill
    healthy renders right before they finish.

    We therefore act on one of two things:
      * Fly confirms the Machine is gone or no longer running. Machines are
        one-shot per job, so this is proof the cook cannot resume.
      * The cook has been quiet past COOK_HUNG_SECONDS, far longer than any
        plausible assembly, which covers a genuinely wedged process.

    If Fly cannot be reached we fall back to the long timer only. Guessing
    during an API outage would fail every in-flight cook at once.
    """
    hung = quiet_sec >= config.COOK_HUNG_SECONDS

    if not COOK_ON_FLY:
        return "silent past hung threshold" if hung else ""

    from webapp import fly_bridge

    try:
        machine = fly_bridge.find_cook_machine(job_id)
    except Exception as e:
        print(f"[sweeper] fly lookup failed for {job_id}: {e}")
        return "silent past hung threshold (fly unreachable)" if hung else ""

    if machine is None:
        return "machine no longer exists"
    state = (machine.get("state") or "unknown").lower()
    if state in fly_bridge.DEAD_MACHINE_STATES:
        return f"machine is {state}"
    return "silent past hung threshold" if hung else ""


def _cook_sweep_reason(row: dict, quiet_sec: float) -> str:
    """Why this stale row should be failed, or '' to leave it alone."""
    status = row.get("status") or ""
    if status == "running":
        return _cook_death_reason(row.get("job_id") or "", quiet_sec)
    if status == "queued" and not COOK_ON_WEB:
        # A Machine is spawned per job at request time, so a long-queued row
        # means the spawn failed and nothing will ever claim it.
        return "no worker ever claimed it"
    # 'web_queued' belongs to the in-process FIFO, where waiting behind another
    # cook is normal and expected — sweeping it would cancel a valid job.
    return ""


def _size_sync_threads() -> int:
    """FastAPI runs every plain-def route and sync dependency on AnyIO's worker threads, under one limiter shared by the
    whole site (40 by default). Almost every route is a plain def (so the event loop never blocks), so the limiter
    follows the container's memory (config.WEB_SYNC_THREADS). Must run on the server's event loop."""
    import anyio.to_thread
    limiter = anyio.to_thread.current_default_thread_limiter()
    limiter.total_tokens = config.WEB_SYNC_THREADS
    return int(limiter.total_tokens)


async def _startup_tasks():
    # asyncio.to_thread (the loops below, progress streams, the Stripe webhook) uses the loop's default executor.
    try:
        import concurrent.futures
        loop = asyncio.get_running_loop()
        loop.set_default_executor(
            concurrent.futures.ThreadPoolExecutor(
                max_workers=config.WEB_THREADPOOL_SIZE,
                thread_name_prefix="web-sync",
            )
        )
        print(f"[web] ThreadPoolExecutor max_workers={config.WEB_THREADPOOL_SIZE}")
    except Exception as e:
        print(f"[web] Could not enlarge threadpool: {e}")
    try:
        print(f"[web] sync route threads={_size_sync_threads()}")
    except Exception as e:
        print(f"[web] Could not size the sync route threads: {e}")

    try:
        removed = await asyncio.to_thread(cleanup_expired)
        print(f"[db] Cleaned {removed} expired sessions/codes on startup")
    except Exception as e:
        print(f"[db] cleanup_expired failed: {e}")

    try:                                   # made once here, so two workers' first stopped videos never race to make it
        _studio_failures.initialize()
    except Exception as e:
        print(f"[studio-failures] table not ready: {type(e).__name__}")
    try:                                   # where new customers' setup is stuck (webapp/studio_setup.py)
        from webapp import studio_setup as _studio_setup
        _studio_setup.initialize()
    except Exception as e:
        print(f"[studio-setup] table not ready: {type(e).__name__}")

    try:                                   # Ranking clip watches a deploy stranded are picked up before anyone polls
        _studio_ranking.start_supervisor()
    except Exception as e:
        print(f"[ranking-watch] supervisor did not start: {e}")

    async def _periodic_cleanup():
        while True:
            await asyncio.sleep(3600)
            try:
                await asyncio.to_thread(cleanup_expired)       # a DELETE: never on the event loop
            except Exception:
                pass

    asyncio.create_task(_periodic_cleanup())

    async def _periodic_cook_sweeper():
        """Fail + refund cooks whose Machine died, and stop the Machine billing.

        One-shot Machines have restart policy "no" and an OOM/host loss sends no
        SIGTERM, so without this a dead cook sits at its last percentage forever
        with the user's credit gone and the VM still on the meter.

        The bar for acting is deliberately high, because a healthy cook can go
        quiet for a long time during ffmpeg assembly. See _cook_death_reason.
        """
        from webapp.database import (
            cook_silence_seconds,
            fail_cook_job_with_refund,
            list_stale_cook_jobs,
        )

        def _sweep_once() -> list[dict]:
            candidates = list_stale_cook_jobs(
                config.COOK_SILENT_SECONDS,
                config.COOK_ABANDON_QUEUED_SECONDS,
            )
            done: list[dict] = []
            for row in candidates:
                job_id = row.get("job_id")
                prev = row.get("status")
                if not job_id or not prev:
                    continue
                quiet = cook_silence_seconds(row)
                reason = _cook_sweep_reason(row, quiet)
                if not reason:
                    continue

                message = (
                    _COOK_DIED_MSG if prev == "running" else _COOK_NEVER_STARTED_MSG
                )
                failed, refunded = fail_cook_job_with_refund(job_id, prev, message)
                if not failed:
                    continue

                destroyed = ""
                if prev == "running" and COOK_ON_FLY:
                    from webapp import fly_bridge

                    destroyed = fly_bridge.destroy_cook_machine(job_id)

                done.append({
                    "job_id": job_id,
                    "user_id": row.get("user_id"),
                    "prev_status": prev,
                    "recipe": row.get("recipe") or "",
                    "refunded": refunded,
                    "reason": reason,
                    "quiet_sec": int(quiet),
                    "machine": destroyed,
                    "error_message": message,
                })
            return done

        while True:
            await asyncio.sleep(config.COOK_SWEEP_INTERVAL_SECONDS)
            try:
                swept = await asyncio.to_thread(_sweep_once)
            except Exception as e:
                print(f"[sweeper] cook sweep failed: {e}")
                continue
            for job in swept:
                print(
                    f"[sweeper] failed cook {job['job_id']}: {job['reason']} "
                    f"(quiet {job['quiet_sec']}s, refunded {job['refunded']})"
                    + (f" — {job['machine']}" if job["machine"] else "")
                )
                # Keep the in-memory view in step; COOK_ON_WEB=1 never refreshes from DB.
                mem = _jobs.get(job["job_id"])
                if isinstance(mem, dict):
                    mem["status"] = "error"
                    mem["error"] = job["error_message"]
                try:
                    track(job.get("user_id") or "system", "cook_abandoned_swept", {
                        "job_id": job["job_id"],
                        "prev_status": job["prev_status"],
                        "recipe": job["recipe"],
                        "credits_refunded": job["refunded"],
                        "reason": job["reason"],
                        "quiet_sec": job["quiet_sec"],
                    })
                except Exception:
                    pass

    asyncio.create_task(_periodic_cook_sweeper())

    async def _ensure_gta_niche_seed():
        """If prod library has no GTA pack, seed it once in the background."""
        await asyncio.sleep(3)

        def _run() -> str:
            try:
                from webapp.database import count_niche_channels
                n = count_niche_channels(q="gta 6", active_only=False)
                if n >= 5:
                    return f"gta pack already present ({n})"
                if not config.YOUTUBE_API_KEY:
                    return "skip seed — YOUTUBE_API_KEY missing"
                from core.niche_seed import seed_gta6_into_db
                out = seed_gta6_into_db(api_key=config.YOUTUBE_API_KEY)
                return (
                    f"seeded upserted={out.get('upserted')} "
                    f"enriched={(out.get('meta') or {}).get('enriched')} "
                    f"errors={len(out.get('errors') or [])}"
                )
            except Exception as e:
                return f"seed failed: {e}"

        try:
            msg = await asyncio.to_thread(_run)
            print(f"[niche_seed] startup: {msg}")
        except Exception as e:
            print(f"[niche_seed] startup task failed: {e}")

    asyncio.create_task(_ensure_gta_niche_seed())

    async def _daily_niche_populator():
        from webapp.niche_cron import run_daily_niche_cron_loop
        await run_daily_niche_cron_loop(start_hunt=_start_niche_hunt)

    # Defined later in module; resolved at task run time after import finishes.
    asyncio.create_task(_daily_niche_populator())
    # Setup emails: the hourly "need a hand installing?" check (webapp/lifecycle_email.py)
    asyncio.create_task(_lifecycle_email.run_loop())

_startup_fn = _startup_tasks

from webapp.database import (
    get_user_by_email, create_user, get_user_by_id, update_user,
    get_user_by_sub_id, get_user_by_customer_id, billing_plan_counts, list_billing_users,
    deduct_credit, deduct_credits, refund_credit, refund_credits, add_credits,
    create_verify_code, verify_code,
    create_session, get_session_user, delete_session,
    log_render_event, render_stats, backend_name, cleanup_expired,
    create_video, list_videos, get_video, update_video_kit, delete_video,
    create_cook_job, update_cook_job, get_cook_job,
    list_user_active_cooks, count_user_active_cooks,
    count_user_storyboard_packs, list_user_active_storyboard_packs,
    count_user_ranking_cooks,
    cook_queue_stats, announce_queued_jobs,
    set_user_heygen_key, get_user_heygen_key, user_heygen_status,
    set_user_atlas_key, get_user_atlas_key, user_atlas_status,
    create_voice_clone, list_voice_clones, count_voice_clones_since,
    list_unread_notices, mark_notice_read,
    upsert_niche_channels, list_niche_channels, count_niche_channels,
    create_niche_hunt_run, finish_niche_hunt_run, list_niche_hunt_runs,
    append_niche_hunt_progress, get_niche_hunt_run_by_job_id, get_latest_running_niche_hunt,
    cancel_niche_hunt_run, cancel_all_running_niche_hunts,
    ensure_user_mcp_api_key, rotate_user_mcp_api_key, get_user_by_mcp_api_key,
    stripe_event_once, StripeEventBusy, cancel_cook_job_with_refund,
)
from webapp import storage
from webapp import storyboard_staging as _sb_staging
from webapp import stripe_customers as _stripe_customers
from webapp import job_queue
from webapp import plans
from webapp.cook_runner import run_cook_job, hydrate_job_from_row, job_credits_charged
from config import COOK_ON_WEB, COOK_ON_MODAL, COOK_ON_FLY


def _current_user(request: Request) -> dict | None:
    """Extract the logged-in user from session cookie."""
    token = request.cookies.get("session")
    if not token:
        return None
    return get_session_user(token)


def require_user(request: Request) -> dict:
    """FastAPI dependency: reject anonymous requests to protected endpoints."""
    user = _current_user(request)
    if not user:
        raise HTTPException(401, "Sign in to continue.")
    return user


def require_active_plan(request: Request) -> dict:
    """Require sign-in AND an active subscription (or admin).

    Free users MUST go through Stripe checkout to start a trial.
    No generation is allowed on plan='free' regardless of credits.
    """
    user = require_user(request)
    if _is_admin_email(user.get("email", "")):
        return user
    if not plans.is_active_plan(user.get("plan")):
        raise HTTPException(402, "Start your free trial to generate videos.")
    return user


def require_admin(request: Request) -> dict:
    """FastAPI dependency: restrict ops-only endpoints (API-key settings) to admins."""
    user = require_user(request)
    admins = getattr(config, "ADMIN_EMAILS", [])
    if not admins or user.get("email", "").lower() not in admins:
        raise HTTPException(403, "Admin access required.")
    return user


# The admins' Showcase: the newest Studio videos, private, with signed download links (webapp/showcase.py).
from webapp import showcase as _showcase
app.include_router(_showcase.make_router(require_admin))
# Why customers' Studio videos stop: counts only (webapp/studio_failures.py).
from webapp import studio_failures as _studio_failures
app.include_router(_studio_failures.make_router(require_admin))
# How far new customers get: setup, first video started, first video finished (webapp/milestones.py).
from webapp import milestones as _milestones
app.include_router(_milestones.make_router(require_admin))


# ChannelRecipe Studio for subscribers. The router checks both web sessions
# and runner Bearer keys on every request. One-click connect comes first so its
# /api/studio/connect/* paths are never shadowed.
from webapp import studio_connect as _studio_connect
from webapp import style_watch as _style_watch
from webapp.frontier_studio import make_router as _frontier_router, studio_access as _studio_access
app.include_router(_studio_connect.make_router(_current_user))
app.include_router(_style_watch.make_router(_studio_access(_current_user)))
from webapp import cloud_wallet as _cloud_wallet
app.include_router(_cloud_wallet.make_router(_studio_access(_current_user)))
from webapp import cloud_jobs as _cloud_jobs
app.include_router(_cloud_jobs.make_router(_studio_access(_current_user)))
# Hosted edits for /creators: signed uploads, the creator_jobs row, one Fly Machine per edit (webapp/creators_jobs.py).
from webapp import creators_jobs as _creators_jobs
app.include_router(_creators_jobs.make_router(_current_user))
app.include_router(_creators_jobs.make_review_router(_current_user))       # before the /creators static mount
from webapp import studio_ranking as _studio_ranking
app.include_router(_studio_ranking.make_router(_studio_access(_current_user)))
# The niche agent's teaching and the niche database's breakouts for Studio (webapp/niche_agent.py): read-only.
from webapp import niche_agent as _niche_agent
app.include_router(_niche_agent.make_router(_studio_access(_current_user)))
app.include_router(_frontier_router(_current_user))
app.include_router(_frontier_router(_current_user, prefix="/api/studio"))


def require_analytics(request: Request) -> dict:
    """Admins or analytics-only viewers may read the analytics dashboard."""
    user = require_user(request)
    email = (user.get("email") or "").lower().strip()
    admins = {e.strip().lower() for e in (getattr(config, "ADMIN_EMAILS", []) or []) if e}
    viewers = {e.strip().lower() for e in (getattr(config, "ANALYTICS_EMAILS", []) or []) if e}
    if email and (email in admins or email in viewers):
        return user
    raise HTTPException(403, "Analytics access required.")


def _is_analytics_email(email: str) -> bool:
    e = (email or "").lower().strip()
    if not e:
        return False
    if _is_admin_email(e):
        return True
    viewers = getattr(config, "ANALYTICS_EMAILS", []) or []
    return e in {x.strip().lower() for x in viewers if x}


# ---------------------------------------------------------------------------
# Auth endpoints
# ---------------------------------------------------------------------------
class AuthSendCodeRequest(BaseModel):
    email: str

class AuthVerifyRequest(BaseModel):
    email: str
    code: str
    attribution: dict | None = None


# Deletes the lazy majority of trial-farming at zero cost to honest users.
_DISPOSABLE_EMAIL_DOMAINS = {
    "mailinator.com", "guerrillamail.com", "guerrillamail.info", "sharklasers.com",
    "grr.la", "10minutemail.com", "10minutemail.net", "temp-mail.org", "tempmail.com",
    "tempmailo.com", "throwawaymail.com", "yopmail.com", "yopmail.fr", "getnada.com",
    "trashmail.com", "trashmail.de", "maildrop.cc", "dispostable.com", "mailnesia.com",
    "fakeinbox.com", "spam4.me", "mohmal.com", "emailondeck.com", "moakt.com",
    "mailcatch.com", "tempinbox.com", "burnermail.io", "temp-mail.io", "mintemail.com",
    "1secmail.com", "1secmail.org", "1secmail.net", "mailtemp.net", "tempr.email",
    "discard.email", "einrot.com", "spambog.com", "harakirimail.com", "inboxbear.com",
    "vomoto.com", "tafmail.com", "byom.de", "gishpuppy.com", "mytemp.email",
}


@app.post("/api/auth/send-code")
def auth_send_code(req: AuthSendCodeRequest):
    email = req.email.strip().lower()
    if not email or "@" not in email or email.count("@") != 1 or "." not in email.split("@")[1]:
        raise HTTPException(400, "Invalid email")
    domain = email.split("@")[1]
    if domain in _DISPOSABLE_EMAIL_DOMAINS:
        raise HTTPException(400, "Please use a permanent email address. Temporary inboxes aren't supported.")
    code = create_verify_code(email)
    try:
        from webapp.email_service import send_verification_code
        sent = send_verification_code(email, code)
        if not sent:
            print(f"[auth] Email delivery not configured for {email}")
    except Exception as e:
        print(f"[auth] Email send failed for {email}: {e}")
    return {"ok": True, "message": "Verification code sent"}


@app.post("/api/auth/verify")
def auth_verify(req: AuthVerifyRequest, request: Request):
    email = req.email.strip().lower()
    if not verify_code(email, req.code):
        raise HTTPException(400, "Invalid or expired code")
    return _sign_in(email, request, req.attribution, method="email")


def _sign_in(email: str, request: Request, attribution: dict | None, *, method: str) -> JSONResponse:
    """Sign in (or sign up) the account for a verified email address: one account per address, however they
    proved it (an emailed code or Google)."""
    user = get_user_by_email(email)
    is_new = user is None
    if not user:
        user = create_user(email)
    attr = {}
    if isinstance(attribution, dict):
        # Only allow known marketing keys — never free-form PII dumps.
        allow = {
            "utm_source", "utm_medium", "utm_campaign", "utm_content", "utm_term",
            "gclid", "fbclid", "msclkid", "ttclid", "ref", "landing_path",
            "initial_utm_source", "initial_utm_medium", "initial_utm_campaign",
            "initial_utm_content", "initial_utm_term", "initial_gclid", "initial_fbclid",
            "initial_msclkid", "initial_ttclid", "initial_ref", "initial_landing_path",
        }
        for k, v in attribution.items():
            if k in allow and v is not None and str(v).strip():
                attr[k] = str(v).strip()[:200]
    person = {"email": email, "plan": user["plan"], **attr}
    if _posthog:
        try:
            identify_user(user["id"], person)
        except Exception:
            pass
    track(user["id"], "signup_completed" if is_new else "login", {
        "new_user": is_new,
        "method": method,
        **{k: attr[k] for k in ("utm_source", "utm_medium", "utm_campaign", "initial_utm_source", "initial_utm_campaign") if k in attr},
    })
    token = create_session(user["id"])
    resp = JSONResponse({"ok": True, "user": _safe_user(user), "is_new": is_new})
    is_secure = request.url.scheme == "https" or os.getenv("FORCE_SECURE_COOKIES") == "1"
    resp.set_cookie("session", token, httponly=True, samesite="lax", secure=is_secure, max_age=30 * 86400, path="/")
    return resp


# Sign in with Google (Google Identity Services, scopes openid email profile only). The button shows only when
# GOOGLE_CLIENT_ID is set. Google signs an ID token for our client id; we check it and sign in the account with
# that verified email, so someone who first used an email code keeps the same account.
class AuthGoogleRequest(BaseModel):
    credential: str = Field(max_length=8192)
    attribution: dict | None = None


def _google_client_id() -> str:
    return os.getenv("GOOGLE_CLIENT_ID", "").strip()


def _google_claims(credential: str, client_id: str) -> dict:
    """The verified claims of a Google ID token (signature, expiry, issuer and audience checked). Raises ValueError."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token
    return id_token.verify_oauth2_token(credential, google_requests.Request(), client_id)


@app.post("/api/auth/google")
def auth_google(req: AuthGoogleRequest, request: Request):
    client_id = _google_client_id()
    if not client_id:
        raise HTTPException(404, "Google sign-in isn't available. Use an email code instead.")
    try:
        claims = _google_claims(req.credential, client_id)
    except Exception as e:                                      # noqa: BLE001 - any failure is "not signed in"
        print(f"[auth] Google token rejected: {e}")
        raise HTTPException(400, "Google sign-in didn't work. Try again, or use an email code.") from None
    email = str(claims.get("email") or "").strip().lower()
    verified = claims.get("email_verified") in (True, "true")
    if (claims.get("aud") != client_id or claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com")
            or not email or "@" not in email or not verified):
        raise HTTPException(400, "That Google account has no verified email. Use an email code instead.")
    return _sign_in(email, request, req.attribution, method="google")


@app.get("/api/auth/me")
def auth_me(request: Request):
    user = _current_user(request)
    if not user:
        return JSONResponse({"user": None}, status_code=200)
    payload = {"user": _safe_user(user)}
    try:
        payload["notices"] = list_unread_notices(user.get("email") or "")
    except Exception:
        payload["notices"] = []
    return payload


@app.post("/api/notices/{notice_id}/ack")
def ack_notice(notice_id: int, request: Request):
    user = require_user(request)
    ok = mark_notice_read(notice_id, user.get("email") or "")
    return {"ok": bool(ok)}


@app.post("/api/auth/logout")
def auth_logout(request: Request):
    token = request.cookies.get("session")
    if token:
        delete_session(token)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie("session")
    return resp


def _is_admin_email(email: str) -> bool:
    admins = getattr(config, "ADMIN_EMAILS", [])
    return bool(admins) and (email or "").lower() in admins


def _is_byok_email(email: str) -> bool:
    allow = getattr(config, "BYOK_EMAILS", []) or []
    return bool(allow) and (email or "").lower() in allow


def _is_pro(user: dict | None) -> bool:
    """Admins always get full Pro treatment (clean renders, full length, no credit drain)."""
    if not user:
        return False
    if _is_admin_email(user.get("email", "")):
        return True
    return plans.is_active_plan(user.get("plan"))


def _is_trial(user: dict | None) -> bool:
    return bool(user) and plans.is_trial_plan(user.get("plan"))


# Trial (and free) users cannot generate scripts / cook videos longer than this.
TRIAL_MAX_MINUTES = 8


def _enforce_length_cap(user: dict, target_minutes: int | float, *, label: str = "Video") -> None:
    """Raise 402 if a trial/free user requests more than the allowed minutes."""
    if _is_admin_email(user.get("email", "")):
        return
    if plans.is_paid_plan(user.get("plan")):
        return
    cap = TRIAL_MAX_MINUTES
    if float(target_minutes or 0) > cap:
        raise HTTPException(
            402,
            f"{label} length is capped at {cap} minutes on trial. Start your plan for up to 20 min.",
        )


def _estimate_script_minutes(script: str) -> float:
    words = len((script or "").split())
    return round(words / 150, 2) if words else 0.0


def _safe_user(u: dict) -> dict:
    admins = getattr(config, "ADMIN_EMAILS", [])
    is_admin = bool(admins) and u.get("email", "").lower() in admins
    byok = _is_byok_email(u.get("email", ""))
    atlas = user_atlas_status(u["id"]) if byok else {"configured": False, "last4": ""}
    return {
        "id": u["id"],
        "email": u["email"],
        "plan": "pro" if is_admin else u["plan"],
        "credits": u["credits"],
        "created_at": u["created_at"],
        "is_admin": is_admin,
        # Analytics-only viewers get the dashboard, not is_admin / free pro / ops tools.
        "can_view_analytics": _is_analytics_email(u.get("email", "")),
        "byok_enabled": byok,
        "atlas_connected": bool(atlas.get("configured")),
        "trial_used": bool(u.get("trial_used")),
        "trial_credits": int(getattr(config, "TRIAL_CREDITS", 2) or 2),
        # A failed renewal forces plan='free' but leaves the Stripe subscription
        # live, so the UI must still offer the portal or they cannot cancel.
        "has_billing_account": bool((u.get("stripe_customer_id") or "").strip()),
        # the niche picked in the money-niche quiz: Studio opens on it
        "money_niche": _money_niche.chosen_of(u),
    }


# ---------------------------------------------------------------------------
# Stripe billing
# ---------------------------------------------------------------------------
class CheckoutRequest(BaseModel):
    plan: str = "daily_monthly"
    # True = charge today (no Stripe trial), even if the account never trialled.
    # Used by the post-verify "Full access (paid)" chooser.
    skip_trial: bool = False
    # Where the app reopens after Stripe: Studio by default, or the Classic
    # recipe flow when the paywall interrupted a v1 cook.
    return_to: Literal["local-studio", "pipeline"] = "local-studio"
    # Rewardful's referral id from the visitor's affiliate link (cr-affiliate.js); checked in _referral()
    referral: str = ""

class TopupRequest(BaseModel):
    credits: int = 5


class EndTrialRequest(BaseModel):
    tier: str | None = None
    interval: str | None = None

# Annual bills 12 months at once and the pricing page promises the year's
# credits up front ("420 credits/year"), so the grant must be 12x. There is no
# scheduler to drip them monthly. Tiers, prices and allowances live in
# webapp/plans.py; these wrappers keep the existing call sites and tests.
_ANNUAL_MONTHS = plans.ANNUAL_MONTHS


def _price_for_plan_key(key: str) -> str:
    """Stripe price for a checkout plan key such as 'studio_pro_annual'."""
    tier, interval = plans.parse_plan_key(key)
    return plans.price_for(tier, interval) if tier else ""


def _plan_key_credits(key: str) -> int:
    tier, interval = plans.parse_plan_key(key)
    return plans.allowance(tier or "starter", interval or "monthly")


def _channelrecipe_price_ids() -> set[str]:
    """Price IDs that belong to ChannelRecipe (ignore other businesses on same Stripe)."""
    return plans.subscription_price_ids() | {
        p.strip()
        for p in (config.STRIPE_PRICE_TOPUP_5, config.STRIPE_PRICE_TOPUP_15)
        if (p or "").strip()
    }


def _money_track(
    user_id: str | int,
    event: str,
    *,
    amount_cents: int | None = None,
    currency: str | None = None,
    price_id: str = "",
    plan: str = "",
    plan_key: str = "",
    source: str = "",
    **extra,
) -> None:
    """PostHog money event — always tagged as ChannelRecipe so multi-biz Stripe stays clean."""
    props: dict[str, Any] = {
        "product": "channelrecipe",
        "source": source or "stripe_webhook",
    }
    if plan:
        props["plan"] = plan
    if plan_key:
        props["plan_key"] = plan_key
    if price_id:
        props["price_id"] = price_id
        props["tier"] = _tier_from_price_id(price_id) or ""
        props["interval"] = _interval_from_price_id(price_id)
    if amount_cents is not None:
        props["amount_cents"] = int(amount_cents)
        props["amount_usd"] = round(int(amount_cents) / 100.0, 2)
        # PostHog revenue analytics convention
        props["revenue"] = round(int(amount_cents) / 100.0, 2)
        props["currency"] = (currency or "usd").lower()
    props.update({k: v for k, v in extra.items() if v is not None})
    track(user_id, event, props)


def _annual_price_ids() -> tuple[str, ...]:
    return plans.annual_price_ids()


def _interval_from_price_id(price_id: str) -> str:
    """'annual' or 'monthly' for an existing price, defaulting to monthly."""
    return plans.interval_from_price_id(price_id)


def _first_subscription_item(sub: Any) -> dict:
    """The priced item on a subscription, as a plain dict.

    stripe-python dropped the dict base class in v15, so a retrieved resource
    has no .get() and an isinstance(sub, dict) test reads as "no items at all".
    Everything is normalized through _stripe_obj_to_dict before being indexed.
    """
    data = ((_stripe_obj_to_dict(sub).get("items") or {}).get("data")) or []
    for item in data:
        item = _stripe_obj_to_dict(item)
        if item:
            return item
    return {}


def _subscription_interval(stripe, sub_id: str) -> str:
    """Billing interval of a subscription, without touching it.

    Used when the customer keeps the plan they already have: the grant still
    needs to know whether this is a monthly or annual subscription, but the
    price must not be rewritten, or a legacy trial price would be quietly
    migrated to the current one.
    """
    item = _first_subscription_item(stripe.Subscription.retrieve(sub_id))
    return _interval_from_price_id(_line_price_id(item)) if item else "monthly"


def _switch_trial_price(stripe, sub_id: str, want_tier: str, user_id: int,
                        want_interval: str | None = None) -> str:
    """Move a still-trialing subscription onto `want_tier`'s price.

    Returns the interval actually in force afterwards, which the caller needs to
    size the credit grant. `want_interval` of None keeps the customer on the
    interval they already have.

    Also writes the matching *_trial plan locally, so if the charge that follows
    fails the account is not left claiming a tier Stripe is not billing.
    """
    item = _first_subscription_item(stripe.Subscription.retrieve(sub_id))
    current_price = _line_price_id(item)
    interval = want_interval or _interval_from_price_id(current_price)

    # The UI sends the interval on every conversion, so the overwhelmingly
    # common "keep the plan I'm on" case arrives here as an explicit request.
    # Recognizing it up front means that path never writes to Stripe.
    if _tier_from_price_id(current_price) == want_tier \
            and _interval_from_price_id(current_price) == interval:
        return interval

    target_price = _price_for_tier(want_tier, interval)
    if not target_price:
        raise HTTPException(400, f"The {want_tier} {interval} plan is not configured.")
    # Already on the requested plan, so there is nothing to move. Checked before
    # the item id, so "keep my plan" never depends on reading one.
    if target_price == current_price:
        return interval
    if not item.get("id"):
        raise HTTPException(400, "Could not read your subscription. Please try again.")

    stripe.Subscription.modify(
        sub_id,
        items=[{"id": item.get("id"), "price": target_price, "quantity": 1}],
        proration_behavior="none",
    )
    update_user(user_id, plan=f"{want_tier}_trial")
    print(f"[stripe] Trial price swapped to {want_tier} {interval} for user {user_id}")
    return interval


def _price_for_tier(tier: str, interval: str) -> str:
    """Stripe price id for a tier at the billing interval the customer is already on.

    Converting a trial to the other tier must not silently move somebody from
    annual to monthly billing, so the interval is carried over rather than
    assumed.
    """
    return plans.price_for((tier or "").strip().lower(), interval)

_PAID_TIERS = plans.PAID_TIERS


def _tier_allowance(tier: str, interval: str = "monthly") -> int:
    """Credits one invoice at this tier buys.

    An annual invoice covers 12 months, so it must grant 12 months of credits.
    Defaults to monthly so existing callers keep their behaviour.
    """
    return plans.allowance(tier, interval)


def _tier_from_price_id(price_id: str) -> str:
    """Map a Stripe price id to a plan tier, or '' when unrecognized.

    Renewal credits must follow what the customer is actually paying for. A
    portal upgrade changes the Stripe price but historically left users.plan
    untouched, so trusting the DB row under-granted that customer every month
    for the life of the subscription.
    """
    return plans.tier_from_price_id(price_id)


def _line_price_id(line: dict) -> str:
    """Price id from an invoice line or subscription item, across API versions."""
    for key in ("price", "plan"):
        pid = _stripe_id(line.get(key))
        if pid:
            return pid
    # Basil (2025-03-31+) moved the price under pricing.price_details.
    details = (line.get("pricing") or {}).get("price_details") or {}
    return _stripe_id(details.get("price"))


def _billed_price_from_invoice(invoice: dict) -> str:
    """Price id this invoice is actually billing for.

    Upgrade invoices carry a proration credit for the old plan alongside the new
    one, so pick the recognized price with the largest amount rather than the
    first line, which is often the negative proration.
    """
    best_price, best_amount = "", None
    for line in (invoice.get("lines") or {}).get("data") or []:
        if not isinstance(line, dict):
            continue
        price_id = _line_price_id(line)
        if not _tier_from_price_id(price_id):
            continue
        amount = int(line.get("amount") or 0)
        if best_amount is None or amount > best_amount:
            best_price, best_amount = price_id, amount
    return best_price


def _tier_from_invoice(invoice: dict) -> str:
    """Tier this invoice is actually billing for."""
    return _tier_from_price_id(_billed_price_from_invoice(invoice))


def _interval_from_invoice(invoice: dict) -> str:
    """'annual' or 'monthly' for the plan this invoice bills, defaulting monthly."""
    return _interval_from_price_id(_billed_price_from_invoice(invoice))


def _billed_price_from_subscription(sub: dict) -> str:
    for item in (sub.get("items") or {}).get("data") or []:
        if isinstance(item, dict):
            price_id = _line_price_id(item)
            if _tier_from_price_id(price_id):
                return price_id
    return ""


def _tier_from_subscription(sub: dict) -> str:
    return _tier_from_price_id(_billed_price_from_subscription(sub))


def _interval_from_subscription(sub: dict) -> str:
    return _interval_from_price_id(_billed_price_from_subscription(sub))


def _subscription_price_changed(previous: dict) -> bool:
    """Did this update actually change the priced items?

    Gating on this keeps unrelated updates — a new card, a renewal date shift —
    from re-granting upgrade credits every time Stripe pings us.
    """
    if not isinstance(previous, dict):
        return False
    return any(key in previous for key in ("items", "plan", "quantity"))


def _upgrade_grant(row: dict, old_tier: str, new_tier: str,
                   interval: str = "monthly") -> int:
    """Credits to add for a mid-cycle upgrade, net of what this period already paid for.

    Granting the raw Daily−Starter difference let a customer downgrade and
    re-upgrade inside one period to mint 20 credits for roughly nothing in
    prorations. `period_tier` records the best tier already credited this
    period, so the second upgrade grants zero. Capping on credits held instead
    would have punished anyone holding top-up credits.

    Both sides are priced at the same interval, so an annual upgrade compares
    annual against annual rather than against a single month.
    """
    already = _tier_allowance(old_tier, interval)
    ratchet = (row.get("period_tier") or "").strip()
    if ratchet:
        already = max(already, _tier_allowance(ratchet, interval))
    return max(0, _tier_allowance(new_tier, interval) - already)


def _stripe_obj_to_dict(obj: Any) -> dict:
    """Normalize Stripe webhook objects to plain dicts."""
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "to_dict"):
        try:
            return obj.to_dict()
        except Exception:
            pass
    try:
        return json.loads(str(obj))
    except Exception:
        return {}


def _stripe_id(value: Any) -> str:
    """Stripe ids may arrive as strings or expanded objects."""
    if not value:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return str(value.get("id") or "")
    return str(getattr(value, "id", "") or "")


def _invoice_subscription_id(invoice: dict) -> str:
    """Resolve subscription id across classic + Basil (2025-03-31+) invoice shapes.

    Basil removed top-level invoice.subscription in favor of
    invoice.parent.subscription_details.subscription. Without this fallback,
    invoice.paid silently skips trial conversions and renewals.
    """
    sub_id = _stripe_id(invoice.get("subscription"))
    if sub_id:
        return sub_id
    parent = invoice.get("parent") or {}
    if isinstance(parent, dict):
        details = parent.get("subscription_details") or {}
        if isinstance(details, dict):
            sub_id = _stripe_id(details.get("subscription"))
            if sub_id:
                return sub_id
    # Last-resort: some payloads still nest it under lines
    lines = (invoice.get("lines") or {}).get("data") or []
    for line in lines:
        if not isinstance(line, dict):
            continue
        sub_id = _stripe_id(line.get("subscription"))
        if sub_id:
            return sub_id
        parent = line.get("parent") or {}
        if isinstance(parent, dict):
            for key in ("subscription_item_details", "invoice_item_details"):
                details = parent.get(key) or {}
                if isinstance(details, dict):
                    sub_id = _stripe_id(details.get("subscription"))
                    if sub_id:
                        return sub_id
    return ""


def _find_user_for_stripe(*, sub_id: str = "", customer_id: str = "") -> dict | None:
    row = get_user_by_sub_id(sub_id) if sub_id else None
    if row:
        return row
    if customer_id:
        row = get_user_by_customer_id(customer_id)
        if row and sub_id and not row.get("stripe_sub_id"):
            # Heal race: checkout webhook lagged behind invoice.paid
            update_user(row["id"], stripe_sub_id=sub_id)
            row["stripe_sub_id"] = sub_id
        return row
    return None


@app.post("/api/billing/checkout")
def create_checkout(req: CheckoutRequest, request: Request):
    """Create a Stripe Checkout session with 7-day trial (card required)."""
    import stripe
    if not config.STRIPE_SECRET_KEY:
        raise HTTPException(500, "Stripe not configured")
    stripe.api_key = config.STRIPE_SECRET_KEY

    tier, interval = plans.parse_plan_key(req.plan)
    # Starter is kept for existing subscribers only; new checkouts sell public tiers.
    price_id = plans.price_for(tier, interval) if tier in plans.PUBLIC_TIERS else ""
    print(f"[stripe] Checkout: plan={req.plan} → price_id={price_id}")
    if not price_id:
        raise HTTPException(400, f"Plan '{req.plan}' not configured. Please set Stripe price IDs.")

    user = _current_user(request)
    if not user:
        raise HTTPException(401, "Sign in first")

    plan = user.get("plan", "free")
    if plans.is_trial_plan(plan):
        raise HTTPException(400, "You already have an active trial. Use Billing → Start plan now to upgrade.")
    if plans.is_paid_plan(plan):
        raise HTTPException(400, "You already have an active subscription. Manage it from Billing.")

    # One free trial per account — returning users pay immediately.
    # Access-chooser "Full access" also sets skip_trial so new users can pay today.
    already_trialed = bool(user.get("trial_used"))
    trial_days = int(getattr(config, "FREE_TRIAL_DAYS", 0) or 0)
    want_skip_trial = bool(req.skip_trial) or already_trialed or trial_days <= 0

    # One Stripe customer per account, even for two checkouts at once (webapp/stripe_customers.py); never a failure.
    customer_id = _stripe_customers.customer_for(stripe, user)

    base_url = str(request.base_url).rstrip("/")
    session_kwargs = {
        "customer": customer_id,
        "mode": "subscription",
        "line_items": [{"price": price_id, "quantity": 1}],
        "payment_method_collection": "always",
        "allow_promotion_codes": True,
        "success_url": f"{base_url}/app?welcome=1#{req.return_to}",
        "cancel_url": f"{base_url}/app#{req.return_to}",
        "metadata": {"user_id": str(user["id"]), "plan": plans.plan_key(tier, interval)},
    }
    if not want_skip_trial:
        session_kwargs["subscription_data"] = {"trial_period_days": trial_days}
        session_kwargs["success_url"] = f"{base_url}/app?welcome=trial#{req.return_to}"
    else:
        session_kwargs["metadata"]["skip_trial"] = "1"
        session_kwargs["success_url"] = f"{base_url}/app?welcome=1#{req.return_to}"

    referral = _referral(req.referral)
    # whether this checkout carried an affiliate referral (never the id or the account): a missed one shows in the logs
    print(f"[affiliate] checkout {'with' if referral else 'without'} a referral", flush=True)
    if referral:
        # Rewardful credits the affiliate from the Checkout session's client_reference_id, and from the customer's
        # "referral" metadata for later invoices; both are only labels for Stripe, so a failure never stops a checkout
        session_kwargs["client_reference_id"] = referral
        try:
            stripe.Customer.modify(customer_id, metadata={"referral": referral})
        except Exception as e:                            # noqa: BLE001
            print(f"[affiliate] could not label customer {customer_id}: {e}")

    try:
        session = stripe.checkout.Session.create(**session_kwargs)
        return {"url": session.url}
    except Exception as e:
        print(f"[stripe] Checkout session creation failed: {e}")
        raise HTTPException(500, f"Payment setup failed: {e}")


@app.post("/api/billing/topup")
def create_topup(req: TopupRequest, request: Request):
    """Create a Stripe Checkout session for a one-time credit top-up."""
    import stripe
    if not config.STRIPE_SECRET_KEY:
        raise HTTPException(500, "Stripe not configured")
    stripe.api_key = config.STRIPE_SECRET_KEY

    if req.credits == 15 and config.STRIPE_PRICE_TOPUP_15:
        price_id = config.STRIPE_PRICE_TOPUP_15
        credit_amount = 15
    elif config.STRIPE_PRICE_TOPUP_5:
        price_id = config.STRIPE_PRICE_TOPUP_5
        credit_amount = 5
    else:
        raise HTTPException(500, "Top-up pricing not configured")

    user = _current_user(request)
    if not user:
        raise HTTPException(401, "Sign in first")
    if not plans.is_paid_plan(user.get("plan")):
        raise HTTPException(403, "Top-ups require an active subscription.")

    # One Stripe customer per account, even for two checkouts at once (webapp/stripe_customers.py); never a failure.
    customer_id = _stripe_customers.customer_for(stripe, user)

    base_url = str(request.base_url).rstrip("/")
    session = stripe.checkout.Session.create(
        customer=customer_id,
        mode="payment",
        line_items=[{"price": price_id, "quantity": 1}],
        success_url=f"{base_url}/app?topup=1#pipeline",
        cancel_url=f"{base_url}/app#pipeline",
        metadata={"user_id": str(user["id"]), "topup_credits": str(credit_amount)},
        payment_intent_data=_stripe_customers.no_affiliate_commission(),
    )
    return {"url": session.url}


@app.post("/api/billing/webhook")
async def stripe_webhook(request: Request):
    """Handle Stripe webhook events. Only the body is read here: checking the signature and applying the event (the
    database, Stripe and email calls) runs in a worker thread, so a slow call never holds up the event loop."""
    payload = await request.body()
    # FastAPI's threadpool (WEB_SYNC_THREADS), not the loop's default executor the progress streams poll through
    return await run_in_threadpool(_stripe_webhook_sync, payload, request.headers.get("stripe-signature", ""))


def _stripe_webhook_sync(payload: bytes, sig: str) -> dict:
    import stripe
    if not config.STRIPE_SECRET_KEY:
        raise HTTPException(500, "Stripe not configured")
    stripe.api_key = config.STRIPE_SECRET_KEY

    try:
        if not config.STRIPE_WEBHOOK_SECRET:
            raise HTTPException(500, "STRIPE_WEBHOOK_SECRET not configured")
        event = stripe.Webhook.construct_event(payload, sig, config.STRIPE_WEBHOOK_SECRET)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, f"Webhook signature verification failed: {e}")

    # construct_event returns a StripeObject — convert once so .get() works.
    event_dict = _stripe_obj_to_dict(event)
    return _apply_stripe_event_once(event_dict)


# The events _apply_stripe_event acts on; anything else is acknowledged without touching the database.
_STRIPE_EVENTS_APPLIED = frozenset({
    "checkout.session.completed", "checkout.session.async_payment_succeeded", "checkout.session.expired",
    "invoice.payment_failed", "invoice.paid",
    "customer.subscription.deleted", "customer.subscription.updated",
})
# One webhook at a time in this container: each one waiting for the database lock holds a pooled connection.
_stripe_event_lock = threading.Lock()
# The longest a delivery waits for its turn (this container's lock, then the database's, one budget): past it the
# answer is 503 and Stripe delivers it again later, instead of a stalled event queueing every delivery for ever.
STRIPE_LOCK_WAIT_SECONDS = 20.0
_STRIPE_BUSY = "Another billing event is being applied; Stripe will deliver this one again."


def _apply_stripe_event_once(event_dict: dict) -> dict:
    """Apply a verified Stripe event exactly once, one event at a time across every web container.

    Stripe retries a delivery it isn't sure arrived, and with two containers two deliveries can run at once (one
    event loop used to serialize them). A transaction-level advisory lock makes events apply one after another, in
    the order they got the lock, and the stripe_events table records each event id once it has applied: a repeat is
    acknowledged and changes nothing. An event that fails is not recorded, so Stripe's retry applies it."""
    evt_type = event_dict.get("type") or ""
    evt_id = str(event_dict.get("id") or "")
    if evt_type not in _STRIPE_EVENTS_APPLIED:
        print(f"[stripe] webhook {evt_type} id={evt_id} (not used)")
        return {"ok": True}
    started = time.monotonic()
    if not _stripe_event_lock.acquire(timeout=STRIPE_LOCK_WAIT_SECONDS):
        print(f"[stripe] webhook {evt_type} id={evt_id} waited {STRIPE_LOCK_WAIT_SECONDS:.0f}s for this container's "
              "turn; 503 so Stripe retries")
        raise HTTPException(503, _STRIPE_BUSY, headers={"Retry-After": "30"})
    try:
        left = max(1.0, STRIPE_LOCK_WAIT_SECONDS - (time.monotonic() - started))
        try:
            with stripe_event_once(evt_id, evt_type, lock_timeout_s=left) as fresh:
                if not fresh:
                    print(f"[stripe] webhook {evt_type} id={evt_id} already applied; skipped")
                    return {"ok": True, "duplicate": True}
                return _apply_stripe_event(event_dict)
        except StripeEventBusy:
            print(f"[stripe] webhook {evt_type} id={evt_id} waited {left:.0f}s for the database lock; 503 so Stripe "
                  "retries")
            raise HTTPException(503, _STRIPE_BUSY, headers={"Retry-After": "30"}) from None
    finally:
        _stripe_event_lock.release()


def _apply_stripe_event(event_dict: dict) -> dict:
    """What one Stripe event changes: plans, credits, the Studio Cloud balance, emails and analytics."""
    evt_type = event_dict.get("type") or ""
    data = event_dict.get("data") or {}
    if not isinstance(data, dict):
        data = _stripe_obj_to_dict(data)
    obj = _stripe_obj_to_dict(data.get("object"))
    print(f"[stripe] webhook {evt_type} id={event_dict.get('id', '')}")

    if evt_type == "checkout.session.completed":
        meta = obj.get("metadata") or {}
        user_id = meta.get("user_id")
        if not user_id:
            print(f"[stripe] checkout.session.completed missing user_id metadata: {obj.get('id')}")
        else:
            paid_as = _stripe_id(obj.get("customer"))
            if paid_as:
                # The customer this checkout paid as is the account's: later invoices find the account by it.
                update_user(int(user_id), stripe_customer_id=paid_as)
            amount_total = obj.get("amount_total")
            currency = obj.get("currency") or "usd"
            session_id = obj.get("id") or ""
            topup = meta.get("topup_credits")
            if meta.get("cloud_topup_cents"):
                # a Studio Cloud balance top-up: credited once per session, in cents (webapp/cloud_wallet.py)
                _cloud_wallet.on_checkout_completed(obj)
                print(f"[stripe] User {user_id} topped up the Studio Cloud balance")
                _money_track(user_id, "checkout_completed", amount_cents=amount_total, currency=currency,
                             source="checkout.session.completed", mode="payment", kind="cloud_topup",
                             checkout_session_id=session_id)
            elif topup:
                add_credits(int(user_id), int(topup))
                print(f"[stripe] User {user_id} topped up {topup} credits")
                _money_track(
                    user_id, "topup_completed",
                    amount_cents=amount_total,
                    currency=currency,
                    source="checkout.session.completed",
                    credits=int(topup),
                    checkout_session_id=session_id,
                )
                _money_track(
                    user_id, "checkout_completed",
                    amount_cents=amount_total,
                    currency=currency,
                    source="checkout.session.completed",
                    mode="payment",
                    kind="topup",
                    credits=int(topup),
                    checkout_session_id=session_id,
                )
            else:
                plan_key = meta.get("plan", "starter_monthly")
                skip_trial = meta.get("skip_trial") == "1"
                sub_id = _stripe_id(obj.get("subscription"))
                if skip_trial:
                    # Returning customer — charge immediately, full credits
                    plan_label = plans.parse_plan_key(plan_key)[0] or "starter"
                    credits = _plan_key_credits(plan_key)
                    update_user(int(user_id), plan=plan_label, credits=credits,
                                stripe_sub_id=sub_id,
                                trial_used=1)
                    print(f"[stripe] User {user_id} subscribed (no trial) → {plan_label} ({credits} credits)")
                    _lifecycle_email.on_subscribed(int(user_id))
                    identify_user(user_id, {"plan": plan_label, "credits": credits, "trial_used": True})
                    _money_track(
                        user_id, "subscription_started",
                        amount_cents=amount_total,
                        currency=currency,
                        plan=plan_label,
                        plan_key=plan_key,
                        source="checkout.session.completed",
                        credits=credits,
                        had_trial=False,
                        checkout_session_id=session_id,
                    )
                    _money_track(
                        user_id, "checkout_completed",
                        amount_cents=amount_total,
                        currency=currency,
                        plan=plan_label,
                        plan_key=plan_key,
                        source="checkout.session.completed",
                        mode="subscription",
                        kind="subscribe_no_trial",
                        checkout_session_id=session_id,
                    )
                else:
                    plan_label = plans.trial_plan(plans.parse_plan_key(plan_key)[0] or "starter")
                    trial_credits = int(getattr(config, "TRIAL_CREDITS", 2) or 2)
                    update_user(int(user_id), plan=plan_label, credits=trial_credits,
                                stripe_sub_id=sub_id,
                                trial_used=1)
                    print(f"[stripe] User {user_id} started trial ({plan_label}, {trial_credits} credits)")
                    _lifecycle_email.on_subscribed(int(user_id))
                    identify_user(user_id, {"plan": plan_label, "credits": trial_credits, "trial_used": True})
                    _money_track(
                        user_id, "trial_started",
                        amount_cents=amount_total if amount_total else 0,
                        currency=currency,
                        plan=plan_label,
                        plan_key=plan_key,
                        source="checkout.session.completed",
                        credits=trial_credits,
                        checkout_session_id=session_id,
                    )
                    _money_track(
                        user_id, "checkout_completed",
                        amount_cents=amount_total if amount_total else 0,
                        currency=currency,
                        plan=plan_label,
                        plan_key=plan_key,
                        source="checkout.session.completed",
                        mode="subscription",
                        kind="trial_start",
                        checkout_session_id=session_id,
                    )

    elif evt_type == "checkout.session.async_payment_succeeded":
        # a delayed payment (a bank debit) for a Studio Cloud top-up has cleared: credited now, once per session
        if (obj.get("metadata") or {}).get("cloud_topup_cents") and _cloud_wallet.on_checkout_completed(obj):
            print(f"[stripe] User {(obj.get('metadata') or {}).get('user_id')} Studio Cloud top-up cleared later")

    elif evt_type == "checkout.session.expired":
        meta = obj.get("metadata") or {}
        user_id = meta.get("user_id")
        if user_id:
            _money_track(
                user_id, "checkout_abandoned",
                amount_cents=obj.get("amount_total"),
                currency=obj.get("currency") or "usd",
                plan_key=meta.get("plan") or "",
                source="checkout.session.expired",
                checkout_session_id=obj.get("id") or "",
                kind="topup" if meta.get("topup_credits") else "subscription",
            )

    elif evt_type == "invoice.payment_failed":
        # Only ChannelRecipe customers (in our DB) — other businesses on the
        # same Stripe account are ignored.
        sub_id = _invoice_subscription_id(obj)
        customer_id = _stripe_id(obj.get("customer"))
        row = _find_user_for_stripe(sub_id=sub_id, customer_id=customer_id) if (sub_id or customer_id) else None
        if row:
            price_id = _billed_price_from_invoice(obj)
            # Extra safety: if we somehow matched a foreign customer, drop it
            if price_id and _channelrecipe_price_ids() and price_id not in _channelrecipe_price_ids():
                print(f"[stripe] invoice.payment_failed ignored (non-CR price {price_id})")
            else:
                attempt = (obj.get("attempt_count") or 0)
                _money_track(
                    row["id"], "payment_failed",
                    amount_cents=obj.get("amount_due") or obj.get("amount_remaining"),
                    currency=obj.get("currency") or "usd",
                    price_id=price_id,
                    plan=row.get("plan") or "",
                    source="invoice.payment_failed",
                    invoice_id=obj.get("id") or "",
                    attempt_count=attempt,
                    billing_reason=obj.get("billing_reason") or "",
                )

    elif evt_type == "invoice.paid":
        sub_id = _invoice_subscription_id(obj)
        customer_id = _stripe_id(obj.get("customer"))
        amount_paid = int(obj.get("amount_paid") or 0)
        if not sub_id:
            print(
                f"[stripe] invoice.paid missing subscription id "
                f"(invoice={obj.get('id')}, customer={customer_id}, amount={amount_paid})"
            )
        else:
            row = _find_user_for_stripe(sub_id=sub_id, customer_id=customer_id)
            if not row:
                print(
                    f"[stripe] invoice.paid no user for sub={sub_id} customer={customer_id} "
                    f"amount={amount_paid} invoice={obj.get('id')}"
                )
            else:
                plan = row.get("plan", "starter")
                price_id = _billed_price_from_invoice(obj)
                currency = obj.get("currency") or "usd"
                if plans.is_trial_plan(plan):
                    if amount_paid == 0:
                        print(f"[stripe] Skipping $0 trial invoice for user {row['id']} (trial credits already granted)")
                    else:
                        # The invoice says what they converted onto; the trial's
                        # own tier covers prices this deployment doesn't know.
                        new_plan = _tier_from_invoice(obj) or plans.tier_of(plan)
                        credits = _tier_allowance(new_plan, _interval_from_invoice(obj))
                        update_user(row["id"], plan=new_plan, credits=credits,
                                    trial_used=1, period_tier=new_plan)
                        print(f"[stripe] Trial converted: user {row['id']} → {new_plan} ({credits} credits)")
                        identify_user(row["id"], {"plan": new_plan, "credits": credits})
                        _money_track(
                            row["id"], "trial_converted",
                            amount_cents=amount_paid,
                            currency=currency,
                            price_id=price_id,
                            plan=new_plan,
                            source="invoice.paid",
                            from_plan=plan,
                            to_plan=new_plan,
                            credits=credits,
                        )
                        _money_track(
                            row["id"], "payment_succeeded",
                            amount_cents=amount_paid,
                            currency=currency,
                            price_id=price_id,
                            plan=new_plan,
                            source="invoice.paid",
                            kind="trial_conversion",
                        )
                else:
                    # Grant from the price on the invoice, not users.plan. A
                    # portal upgrade leaves the row stale, and trusting it meant
                    # a Daily customer was refilled 15 credits every month.
                    billed_price = price_id
                    billed_tier = _tier_from_price_id(billed_price)
                    db_tier = plans.tier_of(plan) or "starter"
                    tier = billed_tier or db_tier
                    # An annual invoice covers the year, so it grants the year.
                    credits = _tier_allowance(tier, _interval_from_price_id(billed_price))
                    # A paid invoice starts a fresh period, so reset the
                    # upgrade ratchet to what this invoice actually bought.
                    fields: dict[str, Any] = {"credits": credits, "period_tier": tier}
                    # Restoring 'free' is for the unpaid→recovered case, which
                    # keeps stripe_sub_id. subscription.deleted clears it, so a
                    # late invoice on a cancelled sub must not revive the plan.
                    restorable = plan in _PAID_TIERS or (
                        plan == "free" and bool((row.get("stripe_sub_id") or "").strip())
                    )
                    # Never overwrite 'pro' — that is the admin grant, not Stripe's.
                    if billed_tier and plan != billed_tier and restorable:
                        fields["plan"] = billed_tier
                    update_user(row["id"], **fields)
                    if "plan" in fields:
                        print(f"[stripe] Plan corrected {plan} → {billed_tier} "
                              f"from invoice price for user {row['id']}")
                    print(f"[stripe] Refilled {credits} credits for user {row['id']} ({tier})")
                    identify_user(row["id"], {"plan": fields.get("plan", plan), "credits": credits})
                    _money_track(
                        row["id"], "credits_refilled",
                        amount_cents=amount_paid,
                        currency=currency,
                        price_id=billed_price,
                        plan=fields.get("plan", plan),
                        source="invoice.paid",
                        credits=credits,
                        billed_tier=billed_tier,
                        plan_corrected="plan" in fields,
                    )
                    if amount_paid > 0:
                        _money_track(
                            row["id"], "payment_succeeded",
                            amount_cents=amount_paid,
                            currency=currency,
                            price_id=billed_price,
                            plan=fields.get("plan", plan),
                            source="invoice.paid",
                            kind="renewal",
                        )

    elif evt_type == "customer.subscription.deleted":
        sub_id = _stripe_id(obj.get("id"))
        customer_id = _stripe_id(obj.get("customer"))
        if sub_id:
            row = _find_user_for_stripe(sub_id=sub_id, customer_id=customer_id)
            if row:
                prev_plan = row.get("plan", "unknown")
                # Keep trial_used=1 so they cannot start another free trial
                update_user(row["id"], plan="free", credits=0,
                            stripe_sub_id="", period_tier="")
                print(f"[stripe] Subscription deleted — user {row['id']} downgraded to free (trial_used preserved)")
                identify_user(row["id"], {"plan": "free", "credits": 0})
                _money_track(
                    row["id"], "subscription_canceled",
                    plan=prev_plan,
                    source="customer.subscription.deleted",
                    from_plan=prev_plan,
                )
            else:
                print(f"[stripe] subscription.deleted no user for sub={sub_id} customer={customer_id}")

    elif evt_type == "customer.subscription.updated":
        sub_id = _stripe_id(obj.get("id"))
        customer_id = _stripe_id(obj.get("customer"))
        status = obj.get("status")
        if sub_id and status in ("canceled", "unpaid"):
            row = _find_user_for_stripe(sub_id=sub_id, customer_id=customer_id)
            if row and not plans.is_trial_plan(row.get("plan")):
                prev_plan = row.get("plan", "unknown")
                update_user(row["id"], plan="free", credits=0, period_tier="")
                print(f"[stripe] Subscription {status} — user {row['id']} downgraded to free")
                identify_user(row["id"], {"plan": "free", "credits": 0})
                _money_track(
                    row["id"], "subscription_canceled",
                    plan=prev_plan,
                    source="customer.subscription.updated",
                    from_plan=prev_plan,
                    status=status,
                )
            elif row:
                print(f"[stripe] Ignoring {status} for trial user {row['id']} (handled by end-trial endpoint)")
            else:
                print(f"[stripe] subscription.updated({status}) no user for sub={sub_id}")
        elif sub_id and status == "active":
            # Safety net: if end-trial or day-7 conversion left plan as *_trial, fix it
            row = _find_user_for_stripe(sub_id=sub_id, customer_id=customer_id)
            if row and plans.is_trial_plan(row.get("plan")):
                new_plan = _tier_from_subscription(obj) or plans.tier_of(row["plan"])
                credits = _tier_allowance(new_plan, _interval_from_subscription(obj))
                update_user(row["id"], plan=new_plan, credits=credits,
                            trial_used=1, period_tier=new_plan)
                print(f"[stripe] subscription.updated active — converted user {row['id']} → {new_plan}")
                identify_user(row["id"], {"plan": new_plan, "credits": credits})
                _money_track(
                    row["id"], "trial_converted",
                    plan=new_plan,
                    source="subscription.updated",
                    from_plan=row["plan"],
                    to_plan=new_plan,
                    credits=credits,
                )
            elif row and row.get("plan") in _PAID_TIERS:
                # Checkout refuses existing subscribers, so the portal is the
                # only upgrade path and it lands here. Without this the plan row
                # never moves and every later renewal under-grants.
                old_tier = row["plan"]
                new_tier = _tier_from_subscription(obj)
                changed = _subscription_price_changed(data.get("previous_attributes"))
                if new_tier and new_tier != old_tier and changed:
                    delta = _upgrade_grant(row, old_tier, new_tier,
                                           _interval_from_subscription(obj))
                    fields = {"plan": new_tier}
                    if delta > 0:
                        # Ratchet up so a later re-upgrade in the same period
                        # cannot claim this allowance a second time.
                        fields["period_tier"] = new_tier
                    update_user(row["id"], **fields)
                    if delta > 0:
                        add_credits(row["id"], delta)
                    print(f"[stripe] Plan change {old_tier} → {new_tier} for "
                          f"user {row['id']} (+{delta} credits)")
                    identify_user(row["id"], {"plan": new_tier})
                    track(row["id"], "plan_changed", {
                        "from_plan": old_tier, "to_plan": new_tier,
                        "credits_granted": delta,
                    })

    return {"ok": True}


@app.get("/api/billing/status")
def billing_status(request: Request):
    user = _current_user(request)
    if not user:
        return {"plan": "free", "credits": 0}
    return {
        "plan": user["plan"],
        "credits": user["credits"],
        "has_stripe": bool(config.STRIPE_SECRET_KEY),
        "publishable_key": config.STRIPE_PUBLISHABLE_KEY,
    }


@app.get("/api/admin/billing")
def admin_billing_health(sync: int = 0, admin: dict = Depends(require_admin)):
    """Admin billing snapshot: plan counts + optional Stripe subscription sync.

    ?sync=1 retrieves each Stripe subscription status and flags DB mismatches
    (e.g. Stripe active/paid while DB still on *_trial, or missing sub ids).
    """
    import stripe

    plan_counts = billing_plan_counts()
    users = list_billing_users(limit=300)
    summary = {
        "plans": plan_counts,
        "trialing_db": sum(n for p, n in plan_counts.items() if plans.is_trial_plan(p)),
        "paid_db": sum(n for p, n in plan_counts.items() if plans.is_paid_plan(p)),
        "free_db": plan_counts.get("free", 0),
        "stripe_configured": bool(config.STRIPE_SECRET_KEY and config.STRIPE_WEBHOOK_SECRET),
        "price_ids": {
            **{plans.plan_key(tier, interval): bool(plans.price_for(tier, interval))
               for tier in plans.PAID_TIERS for interval in ("monthly", "annual")},
            "topup_5": bool(config.STRIPE_PRICE_TOPUP_5),
            "topup_15": bool(config.STRIPE_PRICE_TOPUP_15),
        },
        "users": [
            {
                "id": u["id"],
                "email": u["email"],
                "plan": u.get("plan"),
                "credits": u.get("credits"),
                "trial_used": bool(u.get("trial_used")),
                "has_customer": bool(u.get("stripe_customer_id")),
                "has_sub": bool(u.get("stripe_sub_id")),
                "created_at": u.get("created_at"),
            }
            for u in users
        ],
        "mismatches": [],
    }

    if not sync:
        return summary
    if not config.STRIPE_SECRET_KEY:
        raise HTTPException(500, "Stripe not configured")

    stripe.api_key = config.STRIPE_SECRET_KEY
    mismatches = []
    healed = 0
    for u in users:
        sub_id = (u.get("stripe_sub_id") or "").strip()
        if not sub_id:
            if plans.is_active_plan(u.get("plan")):
                mismatches.append({
                    "email": u["email"], "plan": u.get("plan"),
                    "issue": "missing_stripe_sub_id",
                })
            continue
        try:
            sub = stripe.Subscription.retrieve(sub_id)
            status = sub.get("status") if isinstance(sub, dict) else getattr(sub, "status", None)
            db_plan = u.get("plan") or "free"
            if status == "active" and plans.is_trial_plan(db_plan):
                billed_price = _line_price_id(_first_subscription_item(sub))
                new_plan = _tier_from_price_id(billed_price) or plans.tier_of(db_plan)
                credits = _tier_allowance(new_plan, _interval_from_price_id(billed_price))
                update_user(u["id"], plan=new_plan, credits=credits, trial_used=1)
                healed += 1
                mismatches.append({
                    "email": u["email"], "plan": db_plan, "stripe_status": status,
                    "issue": "trial_but_stripe_active", "healed_to": new_plan,
                })
            elif status in ("canceled", "unpaid", "incomplete_expired") and plans.is_paid_plan(db_plan):
                mismatches.append({
                    "email": u["email"], "plan": db_plan, "stripe_status": status,
                    "issue": "paid_in_db_but_stripe_dead",
                })
            elif status == "trialing" and plans.is_paid_plan(db_plan):
                mismatches.append({
                    "email": u["email"], "plan": db_plan, "stripe_status": status,
                    "issue": "paid_in_db_but_stripe_still_trialing",
                })
            elif status == "past_due":
                mismatches.append({
                    "email": u["email"], "plan": db_plan, "stripe_status": status,
                    "issue": "past_due",
                })
        except Exception as e:
            mismatches.append({
                "email": u["email"], "plan": u.get("plan"), "sub_id": sub_id,
                "issue": f"stripe_lookup_failed: {e}",
            })

    summary["mismatches"] = mismatches
    summary["healed"] = healed
    return summary


@app.post("/api/billing/portal")
def create_portal_session(request: Request):
    """Create a Stripe Customer Portal session for subscription management."""
    import stripe
    if not config.STRIPE_SECRET_KEY:
        raise HTTPException(500, "Stripe not configured")
    stripe.api_key = config.STRIPE_SECRET_KEY

    user = _current_user(request)
    if not user:
        raise HTTPException(401, "Sign in first")

    customer_id = user.get("stripe_customer_id")
    if not customer_id:
        raise HTTPException(400, "No billing account found. Start a subscription first.")

    base_url = str(request.base_url).rstrip("/")
    try:
        session = stripe.billing_portal.Session.create(
            customer=customer_id,
            return_url=f"{base_url}/app#billing",
        )
        return {"url": session.url}
    except Exception as e:
        print(f"[stripe] Portal session failed: {e}")
        raise HTTPException(500, f"Could not open billing portal: {e}")


@app.post("/api/billing/end-trial")
def end_trial_early(request: Request, req: EndTrialRequest | None = None):
    """End the 7-day trial immediately, charge the card, grant full credits.

    `tier` and `interval` let the customer convert onto any advertised plan.
    Without them a Starter monthly trial could only ever become Starter monthly,
    so the paywall had nothing to offer anyone who wanted more than one animated
    video a month, and the annual option was unreachable.
    """
    import stripe
    if not config.STRIPE_SECRET_KEY:
        raise HTTPException(500, "Stripe not configured")
    stripe.api_key = config.STRIPE_SECRET_KEY

    user = _current_user(request)
    if not user:
        raise HTTPException(401, "Sign in first")
    if not plans.is_trial_plan(user.get("plan")):
        raise HTTPException(400, "No active trial to end.")

    sub_id = user.get("stripe_sub_id")
    if not sub_id:
        raise HTTPException(400, "No subscription found.")

    trial_tier = plans.tier_of(user["plan"])
    want_tier = ((req.tier if req else "") or trial_tier).strip().lower()
    # Converting may move onto any plan we sell, or keep the trial's own tier.
    if want_tier not in plans.PUBLIC_TIERS and want_tier != trial_tier:
        raise HTTPException(400, f"Unknown plan '{want_tier}'.")

    want_interval = ((req.interval if req else "") or "").strip().lower() or None
    if want_interval and want_interval not in ("monthly", "annual"):
        raise HTTPException(400, f"Unknown billing interval '{want_interval}'.")

    try:
        if want_tier != trial_tier or want_interval:
            # Swap the price while still trialing: no invoice exists yet, so
            # there is nothing to prorate and the charge below bills the chosen
            # plan. Done first so a failure here cannot charge the old price.
            interval = _switch_trial_price(
                stripe, sub_id, want_tier, user["id"], want_interval
            )
        else:
            # Keeping the same plan: read the interval, change nothing.
            interval = _subscription_interval(stripe, sub_id)

        # End trial and create the first real invoice immediately
        stripe.Subscription.modify(sub_id, trial_end="now")
        print(f"[stripe] Trial end requested for user {user['id']} (sub {sub_id})")

        # Stripe may take a moment to charge — poll until active or failed
        sub_status = None
        for _ in range(8):
            sub = stripe.Subscription.retrieve(sub_id)
            sub_status = sub.get("status") if isinstance(sub, dict) else getattr(sub, "status", None)
            if sub_status == "active":
                break
            if sub_status in ("past_due", "unpaid", "canceled", "incomplete_expired"):
                break
            time.sleep(0.75)

        print(f"[stripe] End-trial poll result: user {user['id']} status={sub_status}")

        if sub_status == "active":
            new_plan = want_tier
            credits = _tier_allowance(new_plan, interval)
            update_user(user["id"], plan=new_plan, credits=credits,
                        trial_used=1, period_tier=new_plan)
            print(f"[stripe] Converted user {user['id']} → {new_plan} ({credits} credits)")
            identify_user(user["id"], {"plan": new_plan, "credits": credits})
            track(user["id"], "trial_converted", {
                "from_plan": user["plan"], "to_plan": new_plan,
                "credits": credits, "source": "end_trial_early",
            })
            return {"ok": True, "plan": new_plan, "credits": credits}
        if sub_status in ("past_due", "unpaid", "incomplete", "incomplete_expired"):
            raise HTTPException(402, "Payment failed. Please update your card via Manage in Stripe, then try again.")
        if sub_status == "trialing":
            # Charge still processing — leave trial intact, ask user to wait
            raise HTTPException(503, "Payment is still processing. Wait a few seconds and try again.")
        raise HTTPException(500, f"Unexpected subscription status: {sub_status}")
    except HTTPException:
        raise
    except Exception as e:
        print(f"[stripe] End trial failed: {e}")
        raise HTTPException(500, f"Could not end trial: {e}")


# Atlas Cloud xAI TTS voices (real voice_ids + official sample URLs)
CURATED_VOICES = [
    {
        "id": "leo", "name": "Leo", "tag": "Narrator", "gender": "male",
        "desc": "Authoritative and instructional. Best for documentaries",
        "preview_url": "https://data.x.ai/audio-samples/voice_leo.mp3",
        "default": True,
    },
    {
        "id": "rex", "name": "Rex", "tag": "Professional", "gender": "male",
        "desc": "Polished business tone. Great for explainers",
        "preview_url": "https://data.x.ai/audio-samples/voice_rex.mp3",
    },
    {
        "id": "sal", "name": "Sal", "tag": "Neutral", "gender": "male",
        "desc": "Versatile, clear delivery that fits most niches",
        "preview_url": "https://data.x.ai/audio-samples/voice_sal.mp3",
    },
    {
        "id": "78a495fdbb39", "name": "James", "tag": "Engaging", "gender": "male",
        "desc": "Young, energetic English narrator. Ideal for listicles",
        "preview_url": "https://static.atlascloud.ai/media/audios/47_James_78a495fdbb39.mp3",
    },
    {
        "id": "96819d0bd28d", "name": "Daniel", "tag": "Mature", "gender": "male",
        "desc": "Seasoned English voice with natural warmth",
        "preview_url": "https://static.atlascloud.ai/media/audios/42_Daniel_96819d0bd28d.mp3",
    },
    {
        "id": "ara", "name": "Ara", "tag": "Warm", "gender": "female",
        "desc": "Warm and conversational. Great for storytelling",
        "preview_url": "https://data.x.ai/audio-samples/voice_ara.mp3",
    },
    {
        "id": "eve", "name": "Eve", "tag": "Upbeat", "gender": "female",
        "desc": "Energetic and upbeat. Strong for viral formats",
        "preview_url": "https://data.x.ai/audio-samples/voice_eve.mp3",
    },
    {
        "id": "f8cf5c2c78d4", "name": "Grace", "tag": "Clear", "gender": "female",
        "desc": "Young, clear English voice. Approachable and bright",
        "preview_url": "https://static.atlascloud.ai/media/audios/29_Grace_f8cf5c2c78d4.mp3",
    },
    {
        "id": "79f3a8b96d43", "name": "Claire", "tag": "Steady", "gender": "female",
        "desc": "Calm, middle-aged English narrator. Steady pacing",
        "preview_url": "https://static.atlascloud.ai/media/audios/46_Claire_79f3a8b96d43.mp3",
    },
]


# ---------------------------------------------------------------------------
# Request models
# ---------------------------------------------------------------------------
class TitleRequest(BaseModel):
    niche: str
    topic: str = ""

class ScriptRequest(BaseModel):
    title: str
    niche: str
    target_minutes: int = 8

class VoiceoverRequest(BaseModel):
    script: str
    voice: str = "leo"

class VoicePreviewRequest(BaseModel):
    voice: str
    text: str = "Welcome to this episode. Today we uncover one of history's greatest untold stories."

class ThumbnailRequest(BaseModel):
    title: str
    niche_style: str = ""
    count: int = 2

class BuildRequest(BaseModel):
    script: str
    voiceover_path: str = ""
    title: str = ""
    niche: str = "animated_explainer"
    recipe: str = "animated_explainer"
    thumbnail_path: str = ""
    notify_email: str = ""
    avatar_id: str = ""
    voice_id: str = ""
    # standard (1 credit) | high (HQ_CREDIT_COST, paid plans only, max HQ_MAX_MINUTES)
    image_quality: str = "standard"


class HeyGenKeyRequest(BaseModel):
    api_key: str = ""
    test: bool = True

class UploadKitRequest(BaseModel):
    title: str
    script: str
    niche: str = ""

class ChannelFetchRequest(BaseModel):
    channel_url: str
    max_videos: int = 20

class ChannelBatchItem(BaseModel):
    channel_url: str
    max_videos: int = 20

class ChannelBatchFetchRequest(BaseModel):
    channels: list[ChannelBatchItem]

class ChannelAnalyzeRequest(BaseModel):
    channel_data: dict | None = None

class IdeasRequest(BaseModel):
    channel_data: dict | None = None
    num_ideas: int = 7
    analysis: str = ""

class ClaudeTitlesRequest(BaseModel):
    video_idea: str
    channel_data: dict | None = None

class ClaudeScriptRequest(BaseModel):
    title: str
    video_idea: str = ""
    channel_data: dict | None = None
    target_minutes: int = 8

class VoiceoverStudioRequest(BaseModel):
    script: str
    voice: str = "leo"
    style_preset: str = "Narrator"
    custom_notes: str = ""

class NicheAnalyzeRequest(BaseModel):
    youtube_url: str
    minutes: int = 5

class NicheIntelJobRequest(BaseModel):
    niche: str = "niche"
    channels: list[str] = []
    videos_per_channel: int = 10
    frames_per_video: int = 8


class StoryboardCastMember(BaseModel):
    id: str = ""
    name: str = ""
    included: bool = True
    look_prompt: str = ""
    portrait_url: str = ""
    sheet_url: str = ""
    portrait_path: str = ""
    sheet_path: str = ""


class StoryboardJobRequest(BaseModel):
    title: str = ""
    topic: str = ""  # legacy alias for story
    story: str = ""
    moral: str = ""  # optional takeaway
    cast: list[StoryboardCastMember] = []
    mistake_by: str = ""  # legacy / unused
    dialogue_mode: str = "generate"  # generate | paste
    script: str = ""
    target_minutes: float = 8
    thumbnail_path: str = ""
    pack_mode: str = "full"  # preview = first ~1 min · full = full length
    parent_job_id: str = ""  # continue full pack from a finished preview job
    visual_style: str = ""
    template: str = ""  # e.g. easy_english_family | ""


class StoryboardSuggestMoralsRequest(BaseModel):
    story: str = ""
    template: str = ""


class StoryboardCastSaveRequest(BaseModel):
    cast: list[StoryboardCastMember] = []
    visual_style: str = ""
    template: str = ""


class StoryboardLookRequest(BaseModel):
    id: str = ""
    name: str = ""
    look_prompt: str = ""
    make_sheet: bool = True
    visual_style: str = ""


class StoryboardExtractCastRequest(BaseModel):
    story: str = ""
    script: str = ""
    visual_style: str = ""


class StoryboardRegenBeatRequest(BaseModel):
    index: int
    note: str = ""  # optional direction: "make them look sadder", etc.
    visual_style: str = ""

class KeyTestRequest(BaseModel):
    key_name: str
    key_value: str = ""


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@app.get("/affiliates", response_class=HTMLResponse)
async def affiliates_page():
    """The affiliate program's page: live once the owner has set up Rewardful and its sign-up portal."""
    page = STATIC_DIR / "affiliates.html"
    portal = getattr(config, "AFFILIATE_PORTAL_URL", "")
    if not (_affiliates_on() and portal.startswith("https://") and page.exists()):
        raise HTTPException(404, "Not found")
    from html import escape
    return web_assets.html_page(page, fill={
        "__PORTAL_URL__": escape(portal, quote=True),
        "__COMMISSION_PCT__": str(int(config.AFFILIATE_COMMISSION_PCT)),
        "__COMMISSION_MONTHS__": str(int(config.AFFILIATE_COMMISSION_MONTHS))})


@app.get("/", response_class=HTMLResponse)
async def landing():
    lp = STATIC_DIR / "landing.html"
    if lp.exists():
        return web_assets.html_page(lp)
    return RedirectResponse("/app")


# The community Discord is for members. The invite never appears in public
# pages: links go through here, and only an active plan is sent on to it.
DISCORD_INVITE_URL = os.getenv("DISCORD_INVITE_URL", "https://discord.gg/aUbazAAqw3").strip()


def _community_member(request: Request) -> bool:
    user = _current_user(request)
    return bool(user) and (plans.is_active_plan(user.get("plan")) or _is_admin_email(user.get("email", "")))


@app.get("/api/community/access", include_in_schema=False)
def community_access(request: Request):
    return JSONResponse({"member": _community_member(request)}, headers={"Cache-Control": "private, no-store"})


@app.get("/community/discord", include_in_schema=False)
def community_discord(request: Request):
    if _community_member(request):
        return RedirectResponse(DISCORD_INVITE_URL, status_code=302)
    return web_assets.html_page(STATIC_DIR / "community.html", cache="private, no-store")


# Browsers, iOS and search engines request these at the site root.
@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return FileResponse(str(STATIC_DIR / "favicon.ico"), media_type="image/x-icon",
                        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/apple-touch-icon.png", include_in_schema=False)
@app.get("/apple-touch-icon-precomposed.png", include_in_schema=False)
async def apple_touch_icon():
    return FileResponse(str(STATIC_DIR / "apple-touch-icon.png"), media_type="image/png",
                        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/app", response_class=HTMLResponse)
async def index():
    return web_assets.html_page(STATIC_DIR / "index.html", cache=web_assets.APP)


@app.get("/privacy", response_class=HTMLResponse)
async def privacy_page():
    return web_assets.html_page(STATIC_DIR / "privacy.html")


@app.get("/terms", response_class=HTMLResponse)
async def terms_page():
    return web_assets.html_page(STATIC_DIR / "terms.html")


# The owner's full course (2026-10-27): a new account to a finished video, recorded on Windows. Public, so it can be
# shared in Discord and anywhere else; the video plays from the media CDN.
@app.get("/course", response_class=HTMLResponse)
async def course_page():
    return web_assets.html_page(STATIC_DIR / "course.html")


# Free guides linked from the owner's videos (lead magnets): public pages with their downloads beside them.
@app.get("/3d-harness", response_class=HTMLResponse)
async def harness_3d_page():
    return web_assets.html_page(STATIC_DIR / "harness" / "3d-documentary-harness.html")


# Search pages (2026-11-27): ChannelRecipe compared with other tools, and what Studio is. Each lives in static/seo/ under
# its own slug and is served at that clean URL, its head (canonical, meta, JSON-LD) exactly as written.
SEO_PAGES = ("viblo-alternative", "everygen-alternative", "viblo-vs-everygen", "crayo-alternative",
             "invideo-alternative", "vidiq-alternative", "clipchamp-alternative", "faceless-youtube-video-generator",
             # Guides (2026-11-30), from that day's search research: what people ask, answered with Studio.
             "faceless-youtube-videos-with-claude", "clone-youtube-channel-style", "stick-figure-ai-video-generator",
             "how-to-make-videos-like-zack-d-films",
             # Guides (2026-12-01), the owner's drafts: faceless Shorts with AI, and the cartoon history format.
             "how-to-make-faceless-youtube-shorts", "how-to-make-videos-like-chloe-vs-history",
             # Guides (2026-12-02), the owner's drafts: What If videos with Claude, and documentaries with AI.
             "how-to-make-what-if-videos-with-claude", "how-to-make-a-documentary-with-ai",
             # Guides (2026-12-03), the owner's drafts: long videos from a title, and horror stories.
             "long-form-ai-video-generator", "how-to-make-horror-stories-with-ai",
             # Guides (2026-12-04), the owner's drafts: explainer videos, and cartoon videos.
             "ai-explainer-video-generator", "ai-cartoon-video-generator",
             # Guides (2026-12-05), the owner's drafts: story videos, and mythology videos.
             "ai-story-video-generator", "how-to-make-mythology-videos-with-ai",
             # Guides (2026-12-06), the owner's drafts: starting a faceless channel with AI, and AI video automation.
             "how-to-start-a-faceless-youtube-channel-with-ai", "ai-video-automation",
             # Guides (2026-12-08), the owner's drafts: 10-minute videos with AI, and biography videos with AI.
             "how-to-make-10-minute-videos-with-ai", "how-to-make-biography-videos-with-ai")


def _seo_page(slug: str):
    async def page():
        return web_assets.html_page(STATIC_DIR / "seo" / f"{slug}.html")
    page.__name__ = "seo_" + slug.replace("-", "_")
    return page


for _slug in SEO_PAGES:
    app.get(f"/{_slug}", response_class=HTMLResponse)(_seo_page(_slug))


# Everygen was called Viewmax, and people still search the old name.
@app.get("/viewmax-alternative", include_in_schema=False)
async def viewmax_alternative():
    return RedirectResponse("/everygen-alternative", status_code=301)


# ChannelRecipe for creators (live but unannounced, noindex): the landing and its app prototype. Built from
# creators/web on the creator-edit branch by creators/web/publish.py; its videos and images live on the CDN under
# public/creators/. Relative links need the trailing slash, so /creators redirects to /creators/.
@app.get("/creators", include_in_schema=False)
async def creators_root():
    return RedirectResponse("/creators/", status_code=308)


@app.get("/creators/", response_class=HTMLResponse)
async def creators_page():
    return web_assets.html_page(STATIC_DIR / "creators" / "index.html")


app.mount("/creators", web_assets.RevalidatedStatic(directory=str(STATIC_DIR / "creators")), name="creators")


# The UGC creator sandbox (owner, 2026-11-01), for our paid UGC creators only: a creator kit (what's going viral per
# pathway, the hooks, the walkthrough script) and Studio's own style-clone page driven with videos made ahead, so a
# creator films the whole method in a minute. The link carries a key from UGC_SANDBOX_KEY (comma-separated; unset =
# closed to everyone). noindex. Built by big-frontier/faceless-ugc/sandbox/publish.py (workspace, not this repo).
UGC_SANDBOX_DIR = STATIC_DIR / "ugc-sandbox"
_UGC_HEADERS = {"X-Robots-Tag": "noindex, nofollow"}


def _ugc_key_ok(key: str) -> bool:
    import hmac
    keys = [k.strip() for k in (os.getenv("UGC_SANDBOX_KEY") or "").split(",") if k.strip()]
    return any(hmac.compare_digest(key, k) for k in keys)


def _ugc_connect_key() -> str:
    """The key in the shared connector link /ugc/connect shows: HMAC-SHA256(the first UGC_SANDBOX_KEY, "ugc-connect-v1"),
    as long as that key (16-64 hex). Deterministic, never a kit's key, and it opens only the demo connector (/ugc-mcp/,
    cached data), so a public page can carry it. No sandbox key: no connect page."""
    import hashlib
    import hmac
    keys = [k.strip() for k in (os.getenv("UGC_SANDBOX_KEY") or "").split(",") if k.strip()]
    if not keys:
        return ""
    return hmac.new(keys[0].encode(), b"ugc-connect-v1", hashlib.sha256).hexdigest()[:min(64, max(16, len(keys[0])))]


# The connector link, short to type on the laptop (the scriptwriter's walk, 2026-11-10: the link arrives on the creator's
# phone in Telegram but goes into claude.ai on their laptop, and nobody retypes 50 characters). Nothing per-creator, no
# sign-in. Declared before /ugc/{key}, which would take "connect" as a key.
@app.get("/ugc/connect", response_class=HTMLResponse, include_in_schema=False)
@app.get("/ugc/connect/", response_class=HTMLResponse, include_in_schema=False)
def ugc_connect():
    from html import escape
    key = _ugc_connect_key()
    if not key:
        raise HTTPException(404)
    base = (os.getenv("UGC_MCP_BASE") or "").strip().rstrip("/") or "https://channelrecipe.com"   # (the bot's same base:
    link = f"{base}/ugc-mcp/{key}/mcp"                  #  UGC_MCP_HOST's, where claude.ai finds no paid OAuth to force)
    return web_assets.html_page(UGC_SANDBOX_DIR / "connect.html", cache="private, no-store", headers=_UGC_HEADERS,
                                fill={"{{LINK}}": escape(link)})


@app.get("/ugc/{key}", include_in_schema=False)
def ugc_sandbox_root(key: str):
    if not _ugc_key_ok(key):
        raise HTTPException(404)
    return RedirectResponse(f"/ugc/{key}/", status_code=308)


@app.get("/ugc/{key}/", response_class=HTMLResponse, include_in_schema=False)
def ugc_sandbox_kit(key: str):
    if not _ugc_key_ok(key):
        raise HTTPException(404)
    return web_assets.html_page(UGC_SANDBOX_DIR / "kit.html", cache="private, no-store", headers=_UGC_HEADERS)


@app.get("/ugc/{key}/studio", response_class=HTMLResponse, include_in_schema=False)
def ugc_sandbox_studio(key: str):
    if not _ugc_key_ok(key):
        raise HTTPException(404)
    return web_assets.html_page(UGC_SANDBOX_DIR / "studio.html", cache="private, no-store", headers=_UGC_HEADERS)


app.mount("/ugc-sandbox", web_assets.RevalidatedStatic(directory=str(UGC_SANDBOX_DIR)), name="ugc-sandbox")


# The same creators' ChannelRecipe connector for Claude (webapp/ugc_mcp.py, owner 2026-11-03): a sandboxed MCP server
# they add in claude.ai and film, answering from the sandbox's cached data. Not the real MCP (/mcp), no sign-in.
def _ugc_mcp_ok(key: str) -> bool:
    """A creator kit's key, or the connect page's (_ugc_connect_key: the connector only)."""
    import hmac
    connect = _ugc_connect_key()
    return _ugc_key_ok(key) or bool(connect) and hmac.compare_digest(key, connect)


@app.post("/ugc-mcp/{key}/mcp", include_in_schema=False)
async def ugc_mcp_post(key: str, request: Request):
    if not _ugc_mcp_ok(key):
        raise HTTPException(404)
    from webapp import ugc_mcp
    body = await request.body()
    status, out = await run_in_threadpool(ugc_mcp.handle, body, key, request.query_params.get("speed", ""))
    if out is None:
        return Response(status_code=status, headers=_UGC_HEADERS)
    return JSONResponse(out, status_code=status, headers={**_UGC_HEADERS, "Cache-Control": "no-store"})


@app.api_route("/ugc-mcp/{key}/mcp", methods=["GET", "DELETE"], include_in_schema=False)
def ugc_mcp_other(key: str):
    if not _ugc_mcp_ok(key):
        raise HTTPException(404)
    return Response(status_code=405, headers={"Allow": "POST", **_UGC_HEADERS})   # no server stream, no sessions


# Find My Money Niche: the free quiz (webapp/money_niche.py). A shared result opens on its own page with its own
# share picture; what anyone sees there is only the taste (niche #1 and one proof channel).
@app.get("/money-niche", response_class=HTMLResponse)
async def money_niche_page():
    return web_assets.html_page(STATIC_DIR / "money-niche.html")


@app.get("/money-niche/c/{cid}", response_class=HTMLResponse)
async def money_niche_channel_check(cid: str):
    # a channel check's own address (private to whoever has the link; no share card)
    return web_assets.html_page(STATIC_DIR / "money-niche.html", cache="private, no-store")


@app.get("/money-niche/r/{rid}", response_class=HTMLResponse)
async def money_niche_shared(rid: str):
    from webapp.money_niche_web import share_text
    text = await asyncio.to_thread(share_text, rid)
    if not text:
        return RedirectResponse("/money-niche", status_code=302)
    import html as _html
    e = lambda v: _html.escape(v, quote=True)
    url = f"https://channelrecipe.com/money-niche/r/{rid}"
    return web_assets.html_page(STATIC_DIR / "money-niche.html", fill={
        "https://channelrecipe.com/money-niche/card.png": f"https://channelrecipe.com/money-niche/card/{rid}.png",
        '<link rel="canonical" href="https://channelrecipe.com/money-niche">': f'<link rel="canonical" href="{url}">',
        'content="https://channelrecipe.com/money-niche"': f'content="{url}"',
        "Find My Money Niche: which faceless channel should you make?": e(text["title"]),
        "Four taps, sixty seconds: the faceless YouTube niche that fits you, with real small channels as proof.":
            e(text["description"]),
    })


from webapp import money_niche_web as _money_niche_web
app.include_router(_money_niche_web.make_router(_current_user, require_user, require_admin,
                                                lambda *a, **k: track(*a, **k), frozenset(_DISPOSABLE_EMAIL_DOMAINS),
                                                youtube_key=lambda: config.YOUTUBE_API_KEY))


# ---------------------------------------------------------------------------
# Niches
# ---------------------------------------------------------------------------
@app.get("/api/health")
async def health():
    """Liveness probe — no DB, no secrets. Safe for DigitalOcean health checks. It stays async on purpose: it answers
    only while the event loop is free, which is what liveness means."""
    return {"status": "ok"}


@app.get("/api/ready")
def ready():
    """Readiness: this container can serve a request that needs the database. A plain def, so it takes the same worker
    thread and pooled connection as a real route: a database connection within 2 s, then SELECT 1. 503 otherwise."""
    from webapp import database as _database
    started = time.monotonic()
    try:
        _database.ping(timeout=2.0)
    except Exception as e:                                      # noqa: BLE001 - any failure means "not ready"
        print(f"[ready] database not reachable: {type(e).__name__}")
        return JSONResponse({"status": "unavailable", "db": "unreachable"}, status_code=503,
                            headers={"Cache-Control": "no-store"})
    return JSONResponse({"status": "ok", "db": "ok", "ms": round((time.monotonic() - started) * 1000)},
                        headers={"Cache-Control": "no-store"})


# One-click unsubscribe from the setup and release emails (the link is signed per customer). POST is the
# mail clients' one-click (List-Unsubscribe-Post); GET is the link in the email.
_UNSUB_PAGE = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
               "<title>ChannelRecipe emails</title><body style=\"font-family:system-ui,sans-serif;background:#F7F5F0;"
               "color:#16161A;display:grid;place-items:center;min-height:90vh;margin:0;padding:24px\"><div style=\"max-width:420px\">"
               "<h1 style=\"font-size:24px\">{heading}</h1><p style=\"color:#45454E;line-height:1.55\">{text}</p>"
               "<p><a href=\"/\" style=\"color:#5A48C9\">channelrecipe.com</a></p></div></body>")


@app.api_route("/email/unsubscribe", methods=["GET", "POST"], include_in_schema=False)
async def email_unsubscribe(u: int = 0, t: str = "", l: int = 0):
    # u: a customer's setup and release emails; l: a lead from the free tools (the quiz, /3d-harness)
    if l:
        ok = await asyncio.to_thread(_lifecycle_email.lead_opt_out, l, t)
        done = "You won't get niche emails from ChannelRecipe any more."
    else:
        ok = await asyncio.to_thread(_lifecycle_email.opt_out, u, t)
        done = "You won't get setup or release emails from ChannelRecipe any more. Sign-in codes and receipts still arrive."
    page = _UNSUB_PAGE.format(
        heading="You're unsubscribed" if ok else "That link didn't work",
        text=(done if ok else "Open the newest email from us and press its unsubscribe link, or write to hello@channelrecipe.com."))
    return HTMLResponse(page, status_code=200 if ok else 400, headers={"Cache-Control": "no-store"})


class ReleaseEmailRequest(BaseModel):
    build: int


@app.post("/api/admin/lifecycle/release-email", include_in_schema=False)
def admin_release_email(req: ReleaseEmailRequest, admin: dict = Depends(require_admin)):
    """Email one Studio release's notes to every Studio customer who hasn't had them (runs in the background)."""
    from webapp import frontier_studio
    entry = next((row for row in frontier_studio.changelog(50) if row.get("build") == req.build), None)
    if not entry:
        raise HTTPException(404, "No changelog entry for that build.")
    import threading
    threading.Thread(target=lambda: print("[lifecycle] release", _lifecycle_email.send_release(entry)), daemon=True).start()
    return {"started": True, "build": req.build}


@app.get("/robots.txt")
async def robots_txt():
    return PlainTextResponse("User-agent: *\nAllow: /\nDisallow: /api/\n\nSitemap: https://channelrecipe.com/sitemap.xml\n",
                             headers={"Cache-Control": web_assets.PAGE})


# What AI assistants read about the site (llmstxt.org): plain text.
@app.get("/llms.txt", include_in_schema=False)
async def llms_txt():
    return FileResponse(str(STATIC_DIR / "llms.txt"), media_type="text/plain; charset=utf-8",
                        headers={"Cache-Control": web_assets.PAGE})


# The public pages search engines should list.
SITEMAP_PAGES = ("/", "/app", "/course", "/money-niche", "/3d-harness", *(f"/{s}" for s in SEO_PAGES),
                 "/privacy", "/terms")
# When a page was published or last changed (only where we know it): search engines read it to re-crawl.
SITEMAP_LASTMOD = {"/how-to-make-what-if-videos-with-claude": "2026-12-02", "/how-to-make-a-documentary-with-ai": "2026-12-02",
                   "/long-form-ai-video-generator": "2026-12-03", "/how-to-make-horror-stories-with-ai": "2026-12-03",
                   "/ai-explainer-video-generator": "2026-12-04", "/ai-cartoon-video-generator": "2026-12-04",
                   "/ai-story-video-generator": "2026-12-05", "/how-to-make-mythology-videos-with-ai": "2026-12-05",
                   "/how-to-start-a-faceless-youtube-channel-with-ai": "2026-12-06", "/ai-video-automation": "2026-12-06",
                   "/how-to-make-10-minute-videos-with-ai": "2026-12-08", "/how-to-make-biography-videos-with-ai": "2026-12-08"}


@app.get("/sitemap.xml", include_in_schema=False)
async def sitemap_xml():
    urls = "".join(f"<url><loc>https://channelrecipe.com{p}</loc>"
                   + (f"<lastmod>{SITEMAP_LASTMOD[p]}</lastmod>" if p in SITEMAP_LASTMOD else "") + "</url>"
                   for p in SITEMAP_PAGES)
    body = ('<?xml version="1.0" encoding="UTF-8"?>'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>')
    return Response(body, media_type="application/xml", headers={"Cache-Control": web_assets.PAGE})


@app.get("/api/config")
async def get_client_config():
    """Public front-end config: analytics keys + feature flags (safe to expose)."""
    from core.fish_clone import clone_enabled
    return {
        "posthog_key": config.POSTHOG_KEY,
        "posthog_host": config.POSTHOG_HOST,
        "sentry_dsn": config.SENTRY_DSN,
        "voice_clone_enabled": clone_enabled(),
        "voice_clone_credit_cost": int(getattr(config, "VOICE_CLONE_CREDIT_COST", 1) or 0),
        "recipe_brain_enabled": bool(getattr(config, "RECIPE_BRAIN_ENABLED", False)),
        "max_voiceover_minutes": int(getattr(config, "MAX_VOICEOVER_MINUTES", 25) or 25),
        "max_voiceover_words": int(getattr(config, "MAX_VOICEOVER_WORDS", 3750) or 3750),
        "hq_credit_cost": int(getattr(config, "HQ_CREDIT_COST", 3) or 3),
        "hq_max_minutes": int(getattr(config, "HQ_MAX_MINUTES", 12) or 12),
        "storyboard_pack_max_minutes": float(getattr(config, "STORYBOARD_PACK_MAX_MINUTES", 25) or 25),
        "storyboard_trial_pack_max_minutes": float(getattr(config, "STORYBOARD_TRIAL_PACK_MAX_MINUTES", 8) or 8),
        "storyboard_trial_pack_limit": int(getattr(config, "STORYBOARD_TRIAL_PACK_LIMIT", 2) or 2),
        "storyboard_cook_max_minutes": float(getattr(config, "STORYBOARD_COOK_MAX_MINUTES", 8) or 8),
        "storyboard_animate_credits_flat": int(getattr(config, "STORYBOARD_ANIMATE_CREDITS_FLAT", 12) or 12),
        # Every tier on sale must have an annual price, or the toggle would
        # offer a plan that can only 400 at checkout.
        "annual_plans_available": all(t["annual_available"] for t in plans.catalog() if t["available"]),
        "plan_catalog": plans.catalog(),
        "free_trial_days": int(getattr(config, "FREE_TRIAL_DAYS", 0) or 0),
        # Sign in with Google shows only when the owner has set GOOGLE_CLIENT_ID (a public value, not a secret)
        "google_client_id": _google_client_id(),
        # the affiliate tracker loads only once the owner has connected Rewardful (a public key)
        "affiliate": {"provider": "rewardful", "key": config.REWARDFUL_PUBLIC_KEY} if _affiliates_on() else None,
    }


_REFERRAL = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def _affiliates_on() -> bool:
    return bool(getattr(config, "REWARDFUL_PUBLIC_KEY", ""))


def _referral(value) -> str:
    """Rewardful's referral id for this visitor, or "" (a bad value is ignored, never a failed checkout)."""
    value = str(value or "").strip()
    return value if _affiliates_on() and _REFERRAL.match(value) else ""


@app.get("/api/niches")
def get_niches(request: Request):
    user = _current_user(request)
    is_admin = user and _is_admin_email(user.get("email", ""))
    
    niches = []
    for f in sorted(NICHES_DIR.glob("*.json")):
        with open(f) as fh:
            niche = json.load(fh)
        
        # Skip admin-only recipes for non-admin users
        recipe_id = niche.get("recipe") or niche.get("id")
        if recipe_id:
            try:
                from core.recipes import get_recipe
                recipe_def = get_recipe(recipe_id)
                if recipe_def.get("admin_only") and not is_admin:
                    continue
            except KeyError:
                pass
        
        # Storyboard Pack: open for everyone to build cast + story.
        # Trial/paid is required later — only when they start stills.
        if niche.get("id") == "storyboard_pack" or niche.get("recipe") == "storyboard_pack":
            niche["status"] = niche.get("status") or "new"
            niche["available"] = True
            niche.pop("requires_trial", None)
        if not niche.get("format"):
            niche["format"] = "short" if (niche.get("recipe") or niche.get("id")) == "ranking_countdown" else "long"
        niches.append(niche)
    return niches


class RankingAssembleRequest(BaseModel):
    clips: list[dict]
    title: dict | None = None
    layout: dict | None = None
    style_preset: str = "viral"
    color_palette: str = "yellow"
    checkered_mode: bool = False
    commentary: bool = False
    ai_commentary: bool | None = None  # alias — some clients send this
    voice_name: str = "eve"
    subtitle_font: str = "Arial"
    subtitle_y: float = 50
    subtitle_color: str = "yellow"
    notify_email: str = ""


class RankingImportUrlRequest(BaseModel):
    url: str


@app.get("/api/ranking/access")
def ranking_access(user: dict = Depends(require_user)):
    """Trial quota remaining for Ranking & Countdown cooks."""
    from webapp.ranking_billing import (
        is_trial_plan, is_paid_plan, trial_ranking_allowed, ranking_credit_cost,
    )
    plan = user.get("plan") or "free"
    is_admin = _is_admin_email(user.get("email", ""))
    used = count_user_ranking_cooks(int(user["id"])) if user.get("id") else 0
    limit = int(getattr(config, "RANKING_TRIAL_COOK_LIMIT", 2) or 2)
    trial = is_trial_plan(plan)
    paid = is_paid_plan(plan, is_admin=is_admin)
    free_left = max(0, limit - used) if trial else 0
    base_cost = float(getattr(config, "RANKING_CREDIT_COST", 0.5) or 0.5)
    with_commentary = float(getattr(config, "RANKING_CREDIT_COST_COMMENTARY", 1) or 1)
    cost = ranking_credit_cost(
        is_trial=trial,
        cooks_used=used,
        trial_limit=limit,
        is_admin=is_admin,
        paid_cost=base_cost,
        commentary=False,
        commentary_total=with_commentary,
    )
    cost_commentary = ranking_credit_cost(
        is_trial=trial,
        cooks_used=used,
        trial_limit=limit,
        is_admin=is_admin,
        paid_cost=base_cost,
        commentary=True,
        commentary_total=with_commentary,
    )
    # Extra shown in UI as the delta between commentary and base (paid non-trial).
    commentary_extra = max(0.0, round(float(with_commentary) - float(base_cost), 2))
    return {
        "can_cook": paid,
        "is_trial": trial,
        "ranking_used": used,
        "ranking_limit": limit,
        "ranking_free_left": free_left if trial else None,
        "credit_cost": cost,
        "credit_cost_commentary": cost_commentary,
        "commentary_credit_cost": commentary_extra,
        # List prices for UI (ignore admin/trial $0 charge so the chip never says "0 credits").
        "list_price": base_cost,
        "list_price_commentary": with_commentary,
        "trial_allowed": trial_ranking_allowed(
            cooks_used=used, trial_limit=limit, is_trial=trial, is_admin=is_admin,
        ) if trial else True,
    }


@app.post("/api/ranking/upload")
def ranking_upload(file: UploadFile = File(...), user: dict = Depends(require_user)):
    """Upload a ranking clip; staged to Spaces for Fly cooks."""
    allowed = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
    ext = Path(file.filename or "clip.mp4").suffix.lower()
    if ext not in allowed:
        raise HTTPException(400, f"Unsupported format '{ext}'. Use MP4, MOV, or WEBM.")
    content = file.file.read()
    if len(content) > 120 * 1024 * 1024:
        raise HTTPException(400, "Clip too large (max 120MB).")
    if len(content) < 1000:
        raise HTTPException(400, "File looks empty.")

    out_dir = OUTPUT_DIR / "ranking_uploads" / str(user["id"])
    out_dir.mkdir(parents=True, exist_ok=True)
    fname = f"{int(time.time())}_{uuid.uuid4().hex[:8]}{ext}"
    local = out_dir / fname
    local.write_bytes(content)

    # Probe duration / size via ffprobe
    duration = 0.0
    width = height = 0
    try:
        from core.ranking_pipeline import probe_video
        info = probe_video(local)
        duration = float(info.get("duration") or 0)
        width = int(info.get("width") or 0)
        height = int(info.get("height") or 0)
    except Exception as e:
        print(f"[ranking] probe failed: {e}")

    path_for_cook, url = _stage_user_media(str(local), user["id"], "ranking_clip", "video/mp4")
    return {
        "success": True,
        "filename": fname,
        "url": path_for_cook if str(path_for_cook).startswith("http") else url,
        "browser_url": url,
        "duration": duration,
        "width": width,
        "height": height,
    }


@app.post("/api/ranking/import-url")
def ranking_import_url(req: RankingImportUrlRequest, user: dict = Depends(require_user)):
    """Download a TikTok / YouTube / Instagram clip into ranking uploads."""
    from webapp.ranking_import import import_ranking_url, detect_platform, short_url_label

    raw = (req.url or "").strip()
    if not raw:
        raise HTTPException(400, "URL required")
    if not re.match(r"^https?://.+", raw, re.I):
        raise HTTPException(400, "Invalid URL")

    platform = detect_platform(raw)
    out_dir = OUTPUT_DIR / "ranking_uploads" / str(user["id"])
    out_dir.mkdir(parents=True, exist_ok=True)
    fname = f"{int(time.time())}_{uuid.uuid4().hex[:8]}.mp4"
    local = out_dir / fname

    try:
        meta = import_ranking_url(raw, local)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    except RuntimeError as e:
        msg = str(e)
        tip = (
            "Public TikTok/YouTube usually work. Private or deleted videos need a manual upload."
            if getattr(config, "APIFY_TOKEN", "")
            else "Add APIFY_TOKEN to the web app env for reliable TikTok/IG imports, or upload the file."
        )
        raise HTTPException(
            422,
            detail={"message": msg, "platform": platform, "tip": tip, "code": "ranking_import_failed"},
        ) from e
    except Exception as e:
        print(f"[ranking] import-url failed: {e}")
        raise HTTPException(500, "Import failed. Try uploading the file instead.") from e

    duration = 0.0
    width = height = 0
    try:
        from core.ranking_pipeline import probe_video
        info = probe_video(local)
        duration = float(info.get("duration") or 0)
        width = int(info.get("width") or 0)
        height = int(info.get("height") or 0)
    except Exception as e:
        print(f"[ranking] import probe failed: {e}")

    path_for_cook, url = _stage_user_media(str(local), user["id"], "ranking_clip", "video/mp4")
    return {
        "success": True,
        "filename": fname,
        "url": path_for_cook if str(path_for_cook).startswith("http") else url,
        "browser_url": url,
        "duration": duration,
        "width": width,
        "height": height,
        "platform": meta.get("platform") or platform,
        "watermark_free": meta.get("watermark_free"),
        "source": meta.get("source"),
        "label_hint": short_url_label(raw),
    }


@app.post("/api/ranking/assemble")
def ranking_assemble(req: RankingAssembleRequest, user: dict = Depends(require_active_plan)):
    """Queue a ranking_countdown cook on Fly (or web) after trial/credit gate."""
    from webapp.ranking_billing import (
        is_trial_plan, trial_ranking_allowed, ranking_credit_cost,
    )

    clips = [c for c in (req.clips or []) if isinstance(c, dict)]
    if len(clips) < 1:
        raise HTTPException(400, "Add at least one clip before assembling.")
    if len(clips) > 20:
        raise HTTPException(400, "Maximum 20 clips per ranking video.")

    is_admin = _is_admin_email(user.get("email", ""))
    plan = user.get("plan") or "free"
    trial = is_trial_plan(plan)
    used = count_user_ranking_cooks(int(user["id"]))
    limit = int(getattr(config, "RANKING_TRIAL_COOK_LIMIT", 2) or 2)
    paid_cost = float(getattr(config, "RANKING_CREDIT_COST", 0.5) or 0.5)
    commentary_total = float(getattr(config, "RANKING_CREDIT_COST_COMMENTARY", 1) or 1)
    want_commentary = bool(req.commentary) or bool(req.ai_commentary)
    print(
        f"[ranking] assemble user={user.get('id')} clips={len(clips)} "
        f"commentary={want_commentary} (commentary={req.commentary!r} "
        f"ai_commentary={req.ai_commentary!r}) voice={req.voice_name!r}"
    )

    if trial and not is_admin and not trial_ranking_allowed(
        cooks_used=used, trial_limit=limit, is_trial=True, is_admin=False,
    ):
        raise HTTPException(
            402,
            detail={
                "code": "ranking_trial_exhausted",
                "message": (
                    f"You've used your {limit} free ranking shorts. "
                    "Upgrade to keep cooking."
                ),
                "ranking_used": used,
                "ranking_limit": limit,
            },
        )

    credit_cost = ranking_credit_cost(
        is_trial=trial,
        cooks_used=used,
        trial_limit=limit,
        is_admin=is_admin,
        paid_cost=paid_cost,
        commentary=want_commentary,
        commentary_total=commentary_total,
    )

    _enforce_user_cook_slot(user)

    # Bundle clips for Fly: zip any local files; prefer remote URLs in payload.
    stamp = int(time.time())
    stage = OUTPUT_DIR / "ranking_assemble" / str(user["id"]) / f"{stamp}_{uuid.uuid4().hex[:8]}"
    stage.mkdir(parents=True, exist_ok=True)
    clip_payload = []
    local_files: list[Path] = []

    for i, c in enumerate(clips):
        filename = (c.get("filename") or "").strip()
        url = (c.get("url") or "").strip()
        label = (c.get("label") or f"#{len(clips) - i}").strip()
        number = int(c.get("number") or (len(clips) - i))
        start = float(c.get("startTime") or 0)
        end = c.get("endTime")
        # Resolve local upload if still on disk
        local = OUTPUT_DIR / "ranking_uploads" / str(user["id"]) / filename if filename else None
        if local and local.is_file():
            local_files.append(local)
            if not url or not url.startswith("http"):
                try:
                    path_for_cook, browser = _stage_user_media(
                        str(local), user["id"], "ranking_clip", "video/mp4",
                    )
                    url = path_for_cook if str(path_for_cook).startswith("http") else browser
                except Exception as e:
                    print(f"[ranking] restage clip failed: {e}")
        clip_payload.append({
            "filename": filename or Path(url).name,
            "url": url,
            "number": number,
            "label": label,
            "startTime": start,
            "endTime": end,
            "originalDuration": c.get("originalDuration"),
        })

    clips_zip_url = ""
    if local_files:
        import zipfile as _zf
        zip_path = stage / "clips_bundle.zip"
        try:
            with _zf.ZipFile(zip_path, "w", _zf.ZIP_DEFLATED) as zf:
                for p in local_files:
                    zf.write(p, arcname=p.name)
            if zip_path.is_file() and zip_path.stat().st_size > 200:
                clips_zip_url = storage.store_file(
                    str(zip_path),
                    f"ranking/{user['id']}/assemble_clips_{stamp}.zip",
                )
        except Exception as e:
            print(f"[ranking] clips zip failed: {e}")
            if not COOK_ON_WEB and not any(
                (c.get("url") or "").startswith("http") for c in clip_payload
            ):
                raise HTTPException(500, "Could not stage clips for cook. Check storage.")

    credit_deducted = False
    if credit_cost > 0:
        if not deduct_credits(user["id"], credit_cost):
            raise HTTPException(
                402,
                detail={
                    "code": "credits",
                    "message": f"Need {credit_cost} credit(s) to cook this ranking short.",
                    "need": credit_cost,
                    "have": user.get("credits"),
                },
            )
        credit_deducted = True

    job_id = str(uuid.uuid4())
    title_obj = req.title if isinstance(req.title, dict) else {"text": str(req.title or "Ranking")}
    req_payload = {
        "recipe": "ranking_countdown",
        "clips": clip_payload,
        "clips_zip_url": clips_zip_url,
        "title": title_obj,
        "layout": req.layout or {},
        "style_preset": (req.style_preset or "viral").strip().lower(),
        "color_palette": (req.color_palette or "yellow").strip().lower(),
        "checkered_mode": bool(req.checkered_mode),
        "commentary": want_commentary,
        "voice_name": (req.voice_name or "eve").strip() or "eve",
        "subtitle_font": (req.subtitle_font or "Arial").strip() or "Arial",
        "subtitle_y": float(req.subtitle_y if req.subtitle_y is not None else 50),
        "subtitle_color": (req.subtitle_color or "yellow").strip().lower(),
        "credits_charged": credit_cost,
        "is_trial": trial,
        "notify_email": (req.notify_email or "").strip() or (user.get("email") or ""),
    }
    try:
        create_cook_job(
            job_id=job_id,
            user_id=user["id"],
            recipe="ranking_countdown",
            title=(title_obj.get("text") or "Ranking")[:120],
            request_json=json.dumps(req_payload),
            credit_deducted=credit_deducted,
            lite_mode=False,
            status="web_queued" if COOK_ON_WEB else "queued",
        )
    except Exception as e:
        print(f"[ranking] create_cook_job failed: {e}")
        if credit_deducted:
            try:
                add_credits(user["id"], credit_cost)
            except Exception:
                pass
        raise HTTPException(500, "Could not queue ranking cook.")

    job = {
        "status": "queued",
        "progress": [{"time": time.time(), "message": "Queued ranking short…", "phase": "queued"}],
        "result": None,
        "request": req_payload,
        "user_id": user["id"],
        "credit_deducted": credit_deducted,
        "error": "",
        "created_at": time.time(),
    }
    _jobs[job_id] = job

    if COOK_ON_WEB:
        job_queue.enqueue(job_id)
    else:
        if COOK_ON_FLY:
            try:
                from webapp.fly_bridge import spawn_cook as fly_spawn
                if fly_spawn(job_id):
                    job["progress"].append({
                        "time": time.time(),
                        "message": "Starting your cook…",
                        "phase": "queued",
                    })
                else:
                    print(f"[ranking] Fly spawn failed for {job_id}")
            except Exception as e:
                print(f"[ranking] Fly bridge error: {e}")
        try:
            update_cook_job(job_id, progress_json=json.dumps(job["progress"]), status="queued")
        except Exception:
            pass

    track(user["id"], "ranking_assemble_queued", {
        "job_id": job_id,
        "clip_count": len(clip_payload),
        "credits": credit_cost,
        "is_trial": trial,
        "style_preset": req_payload["style_preset"],
        "cook_on_fly": bool(COOK_ON_FLY),
    })
    return {
        "job_id": job_id,
        "status": "queued",
        "credits_charged": credit_cost,
        "ranking_used": used + 1,
        "ranking_limit": limit,
        "using_trial": credit_cost == 0 and trial,
    }


# ===========================================================================
# AI AVATAR GENERATOR
# ===========================================================================

class AvatarGenRequest(BaseModel):
    script: str
    title: str = ""
    avatar_source: str = ""  # "upload", "prompt", "url"
    avatar_prompt: str = ""
    avatar_url: str = ""
    reference_channel_url: str = ""
    target_minutes: float = 2.0
    length_preset: str = "short"  # "short" (2min), "medium" (5min), "long" (8min)


@app.post("/api/avatar-gen/cost")
async def avatar_gen_cost(req: AvatarGenRequest, user: dict = Depends(require_user)):
    """Calculate credit cost for avatar generator. ADMIN ONLY."""
    # ADMIN-ONLY: restrict to internal testing
    if not _is_admin_email(user.get("email", "")):
        raise HTTPException(403, "Avatar generator is currently in internal testing and not available to the public.")
    
    # Avatar generator cost: based on length
    # Short (2min): 3 credits
    # Medium (5min): 6 credits  
    # Long (8min): 10 credits
    length_preset = (req.length_preset or "short").strip().lower()
    target_minutes = float(req.target_minutes or 2.0)
    
    if length_preset == "short":
        target_minutes = 2.0
        credits = 3
    elif length_preset == "medium":
        target_minutes = 5.0
        credits = 6
    elif length_preset == "long":
        target_minutes = 8.0
        credits = 10
    else:
        # Custom length
        credits = max(1, int(math.ceil(target_minutes / 2.0)) * 3)
    
    return {
        "credits": credits,
        "target_minutes": target_minutes,
        "breakdown": {
            "length_preset": length_preset,
            "estimated_shots": int(target_minutes * 60 / 4),  # ~4sec per shot
        }
    }


@app.post("/api/avatar-gen/generate")
def avatar_gen_generate(
    script: str = Form(...),
    title: str = Form(""),
    avatar_source: str = Form("prompt"),
    avatar_prompt: str = Form(""),
    avatar_url: str = Form(""),
    reference_channel_url: str = Form(""),
    target_minutes: float = Form(2.0),
    length_preset: str = Form("short"),
    avatar_file: UploadFile = File(None),
    user: dict = Depends(require_active_plan)
):
    """Generate AI avatar video following reference channel pattern. ADMIN ONLY."""
    from webapp.database import deduct_credits
    
    # ADMIN-ONLY: restrict to internal testing
    if not _is_admin_email(user.get("email", "")):
        raise HTTPException(403, "Avatar generator is currently in internal testing and not available to the public.")
    
    script = (script or "").strip()
    if not script:
        raise HTTPException(400, "Script is required")
    
    # Validate script length
    words = len(script.split())
    if words < 50:
        raise HTTPException(400, "Script is too short (minimum 50 words)")
    if words > 2000:
        raise HTTPException(400, "Script is too long (maximum 2000 words)")
    
    # Calculate cost
    length_preset = (length_preset or "short").strip().lower()
    target_minutes = float(target_minutes or 2.0)
    
    if length_preset == "short":
        target_minutes = 2.0
        credits = 3
    elif length_preset == "medium":
        target_minutes = 5.0
        credits = 6
    elif length_preset == "long":
        target_minutes = 8.0
        credits = 10
    else:
        credits = max(1, int(math.ceil(target_minutes / 2.0)) * 3)
    
    # Check credits
    is_admin = _is_admin_email(user.get("email", ""))
    if not is_admin:
        balance = user.get("credits") or 0
        if balance < credits:
            raise HTTPException(
                402,
                detail={
                    "code": "insufficient_credits",
                    "message": f"Need {credits} credits. You have {balance}.",
                    "required": credits,
                    "balance": balance,
                }
            )
    
    _enforce_user_cook_slot(user)
    
    # Handle avatar source
    avatar_source_type = (avatar_source or "prompt").strip().lower()
    avatar_path_or_prompt = ""
    
    if avatar_source_type == "upload" and avatar_file:
        # Save uploaded avatar image
        content = avatar_file.file.read()
        if len(content) > 10 * 1024 * 1024:
            raise HTTPException(400, "Avatar image too large (max 10MB)")
        
        # Save locally first
        out_dir = OUTPUT_DIR / "avatar_uploads" / str(user["id"])
        out_dir.mkdir(parents=True, exist_ok=True)
        fname = f"{int(time.time())}_{uuid.uuid4().hex[:8]}.jpg"
        local = out_dir / fname
        local.write_bytes(content)
        
        # Upload to remote storage if configured (for Fly cook workers)
        if storage.is_remote():
            try:
                key = f"avatar_uploads/{user['id']}/{fname}"
                avatar_path_or_prompt = storage.store_file(str(local), key, "image/jpeg")
            except Exception as e:
                # If upload fails, the cook worker won't have access to the file
                raise HTTPException(500, f"Failed to upload avatar to remote storage: {e}") from e
        else:
            avatar_path_or_prompt = str(local)
    
    elif avatar_source_type == "prompt":
        # Generate avatar from prompt
        prompt = (avatar_prompt or "").strip()
        if not prompt:
            raise HTTPException(400, "Avatar prompt required when using 'prompt' source")
        avatar_path_or_prompt = f"prompt:{prompt}"
    
    elif avatar_source_type == "url":
        # Download avatar from URL
        url = (avatar_url or "").strip()
        if not url:
            raise HTTPException(400, "Avatar URL required when using 'url' source")
        
        # Save locally first
        out_dir = OUTPUT_DIR / "avatar_uploads" / str(user["id"])
        out_dir.mkdir(parents=True, exist_ok=True)
        fname = f"{int(time.time())}_{uuid.uuid4().hex[:8]}.jpg"
        local = out_dir / fname
        
        try:
            import httpx
            resp = httpx.get(url, follow_redirects=True, timeout=30)
            resp.raise_for_status()
            local.write_bytes(resp.content)
            
            # Upload to remote storage if configured (for Fly cook workers)
            if storage.is_remote():
                key = f"avatar_uploads/{user['id']}/{fname}"
                avatar_path_or_prompt = storage.store_file(str(local), key, "image/jpeg")
            else:
                avatar_path_or_prompt = str(local)
        except Exception as e:
            raise HTTPException(400, f"Could not download avatar image: {e}")
    
    else:
        raise HTTPException(400, f"Invalid avatar_source: {avatar_source_type}")
    
    # Fetch reference channel tags if URL provided
    reference_tags = []
    reference_url = (reference_channel_url or "").strip()
    if reference_url:
        # Parse tags from reference channel video
        # For now, we'll skip this and use default pattern
        # In production, would analyze reference video
        pass
    
    # Deduct credits
    if not is_admin:
        deduct_credits(int(user["id"]), credits)
    
    # Queue the job
    job_id = str(uuid.uuid4())
    title_text = (title or "AI Avatar Video").strip()
    
    request_data = {
        "recipe": "avatar_generator",
        "script": script,
        "title": title_text,
        "avatar_source": avatar_path_or_prompt,
        "reference_tags": reference_tags,
        "target_duration": target_minutes * 60.0,
        "credits_charged": credits,
        "notify_email": user.get("email") or "",
    }
    
    from webapp.database import create_cook_job
    
    # Add to in-memory job tracker
    _jobs[job_id] = {
        "status": "queued",
        "progress": [],
        "result": None,
        "request": request_data,
        "user_id": int(user["id"]),
        "credit_deducted": credits if not is_admin else 0,
        "lite_mode": False,
        "queue_position": 0,
        "est_wait_minutes": 0,
        "created_at": time.time(),
    }
    
    try:
        create_cook_job(
            job_id=job_id,
            user_id=int(user["id"]),
            recipe="avatar_generator",
            request_json=json.dumps(request_data),
            lite_mode=False,
            credit_deducted=True,
            status="queued" if not COOK_ON_WEB else "web_queued",
        )
    except Exception as e:
        print(f"[avatar-gen] create_cook_job failed: {e}")
        if not is_admin and credits:
            from webapp.database import add_credits
            add_credits(int(user["id"]), credits)
        raise HTTPException(500, "Could not queue your cook. Please try again.")
    
    # Start the cook
    if COOK_ON_WEB:
        job_queue.enqueue(job_id)
    else:
        try:
            from webapp.database import announce_queued_jobs
            announce_queued_jobs()
        except Exception:
            pass
        if COOK_ON_FLY:
            try:
                from webapp.fly_bridge import spawn_cook as fly_spawn
                if fly_spawn(job_id):
                    _jobs[job_id]["progress"].append({
                        "time": time.time(),
                        "message": "Starting cook (Fly elastic worker)...",
                        "phase": "queued",
                    })
                else:
                    print(f"[avatar-gen] Fly spawn failed for {job_id} — left in queue for DO worker")
            except Exception as e:
                print(f"[avatar-gen] Fly bridge error: {e}")
        elif COOK_ON_MODAL:
            try:
                from webapp.modal_bridge import spawn_cook
                if spawn_cook(job_id):
                    _jobs[job_id]["progress"].append({
                        "time": time.time(),
                        "message": "Starting cook (Modal scale-to-zero)...",
                        "phase": "queued",
                    })
            except Exception as e:
                print(f"[avatar-gen] Modal bridge error: {e}")
    
    return {
        "job_id": job_id,
        "credits": credits,
        "status": "queued",
        "message": f"Avatar video queued. Cost: {credits} credits."
    }


# ---------------------------------------------------------------------------
# Voices
# ---------------------------------------------------------------------------
@app.get("/api/voices")
async def get_voices():
    return CURATED_VOICES


@app.get("/api/voices/all")
async def get_all_voices():
    from core.voiceover_gen import VOICES
    return [{"id": name, "name": name, "tag": desc} for name, desc in VOICES.items()]


# ---------------------------------------------------------------------------
# Gemini helpers (titles / scripts)
# ---------------------------------------------------------------------------
def _extract_gemini_text(resp) -> tuple[str, str]:
    """Return (visible_text, finish_reason). Skips thought-only parts."""
    text = (getattr(resp, "text", None) or "").strip()
    finish = ""
    try:
        cands = list(getattr(resp, "candidates", None) or [])
        if not cands:
            pf = getattr(resp, "prompt_feedback", None)
            br = getattr(pf, "block_reason", None) if pf else None
            return "", f"blocked:{br}" if br else "no_candidates"
        cand = cands[0]
        finish = str(getattr(cand, "finish_reason", "") or "")
        if text:
            return text, finish
        content = getattr(cand, "content", None)
        parts = list(getattr(content, "parts", None) or [])
        chunks: list[str] = []
        for p in parts:
            if getattr(p, "thought", None):
                continue
            t = getattr(p, "text", None) or ""
            if t:
                chunks.append(t)
        return "".join(chunks).strip(), finish
    except Exception:
        return text, finish or "extract_error"


def _gemini_generate_text(
    client,
    prompt: str,
    *,
    max_output_tokens: int = 8192,
    retries: int = 2,
    label: str = "Generation",
) -> str:
    """Text generation via Atlas (preferred) or Google Gemini; retry empty replies."""
    from core.atlas_llm import generate_text, has_atlas

    last_err = ""
    for attempt in range(retries + 1):
        tokens = max_output_tokens if attempt == 0 else max(max_output_tokens, 16384)
        try:
            text = generate_text(prompt, max_tokens=tokens).strip()
            if text:
                return text
            last_err = "empty"
        except Exception as e:
            last_err = str(e)
            # Legacy path only if Atlas is not configured
            if not has_atlas() and client is not None:
                try:
                    from google.genai import types
                    resp = client.models.generate_content(
                        model=config.GEMINI_TEXT_MODEL,
                        contents=[{"role": "user", "parts": [{"text": prompt}]}],
                        config=types.GenerateContentConfig(max_output_tokens=tokens),
                    )
                    text, finish = _extract_gemini_text(resp)
                    last_err = finish or last_err
                    if text:
                        return text
                except Exception as e2:
                    last_err = str(e2)
        time.sleep(0.35 * (attempt + 1))

    raise HTTPException(
        503,
        f"{label} returned empty text ({last_err or 'unknown'}). Try again in a moment.",
    )


# ---------------------------------------------------------------------------
# Titles (Gemini-based)
# ---------------------------------------------------------------------------
@app.post("/api/titles")
def generate_titles(req: TitleRequest, user: dict = Depends(require_user)):
    from core.atlas_llm import has_atlas

    if not config.GEMINI_KEY and not has_atlas():
        raise HTTPException(500, "ATLASCLOUD_KEY or GEMINI_KEY not configured on backend")

    niche_data = _load_niche(req.niche)
    niche_name = niche_data.get("name", req.niche) if niche_data else req.niche
    recipe = (niche_data or {}).get("recipe") or req.niche or ""
    topic_hint = f"\nTopic hint from user: {req.topic}" if req.topic else ""

    # Storyboard Pack: ground titles on Easy English family-channel style bible
    if recipe == "storyboard_pack" or req.niche == "storyboard_pack":
        try:
            from core.storyboard_pack import generate_story_ideas
            ideas = generate_story_ideas(seed=req.topic or "", count=6)
            titles = [i["title"] for i in ideas if i.get("title")]
            if titles:
                return {"titles": titles[:6]}
        except Exception as e:
            print(f"[titles] storyboard style titles failed, falling back: {e}")

    prompt = (
        f"Generate exactly 3 viral YouTube video titles for the '{niche_name}' niche. "
        f"These should be compelling, curiosity-driven titles that get clicks. "
        f"Each title should be a different angle on a fascinating topic. "
        f"Return ONLY a JSON array of 3 strings, nothing else.{topic_hint}"
    )

    try:
        raw = _gemini_generate_text(
            None, prompt, max_output_tokens=2048, label="Title generation"
        )
        raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        titles = json.loads(raw)
        if not isinstance(titles, list) or len(titles) < 1:
            raise ValueError("Expected list of titles")
        return {"titles": titles[:3]}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Title generation failed: {e}")


# ---------------------------------------------------------------------------
# Script (Gemini-based)
# ---------------------------------------------------------------------------
@app.post("/api/script")
def generate_script(req: ScriptRequest, user: dict = Depends(require_user)):
    from core.atlas_llm import has_atlas

    _enforce_length_cap(user, req.target_minutes, label="Script")

    if not config.GEMINI_KEY and not has_atlas():
        raise HTTPException(500, "ATLASCLOUD_KEY or GEMINI_KEY not configured on backend")

    niche_data = _load_niche(req.niche)
    style_hint = ""
    if niche_data:
        style_hint = f"\nVideo style: {niche_data.get('description', '')}"

    word_target = req.target_minutes * 150
    # Keep scripts fast enough for App Platform HTTP timeouts (~100s).
    max_tokens = max(2048, min(12288, int(word_target * 1.8) + 1024))

    prompt = (
        f"Write a YouTube video script for this title: \"{req.title}\"\n\n"
        f"Target length: approximately {word_target} words ({req.target_minutes} minutes when narrated).{style_hint}\n\n"
        f"Rules:\n"
        f"- Write ONLY the narration script — no stage directions, no [brackets], no scene descriptions\n"
        f"- Open with a strong hook in the first 2 sentences\n"
        f"- Use short, punchy sentences for pacing\n"
        f"- Include specific facts, names, dates, numbers — not vague statements\n"
        f"- End with a thought-provoking conclusion\n"
        f"- Do NOT include any intro/outro channel plugs\n\n"
        f"Return ONLY the script text, nothing else."
    )

    try:
        script = _gemini_generate_text(
            None,
            prompt,
            max_output_tokens=max_tokens,
            label="Script generation",
        )
        return {"script": script, "word_count": len(script.split())}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"Script generation failed: {e}")


# ---------------------------------------------------------------------------
# Voiceover
# ---------------------------------------------------------------------------
def _provider_http_status(exc: Exception) -> int:
    """Map known provider/user errors to non-500 statuses (keeps Sentry quieter)."""
    msg = str(exc).lower()
    if "too many voiceovers" in msg:
        return 429
    if "insufficient balance" in msg or "provider balance" in msg or "temporarily unavailable" in msg:
        return 503
    # Fish Audio Cloudflare/gateway blips — not app bugs.
    if (
        "fish audio" in msg
        or "fish tts" in msg
        or "bad gateway" in msg
        or "fish.audio" in msg
    ):
        return 503
    if "tts synthesis failed" in msg or "atlas tts" in msg or "internal error" in msg:
        return 503
    if "image_other" in msg or "no parts found" in msg or "no_image" in msg:
        return 503
    if "thumbnail generation failed after retries" in msg or "thumbnails took too long" in msg:
        return 503
    if "output path missing" in msg:
        return 503
    # Atlas upstream HTML / rate-limit blips (ERNIE etc.) — not app bugs.
    if (
        "parse upstream" in msg
        or "invalid character '<'" in msg
        or "looking for beginning of value" in msg
        or "image provider is busy" in msg
        or "provider is busy" in msg
        or "过于频繁" in str(exc)
        or "rate limit" in msg
    ):
        return 503
    if "not found" in msg or "no youtube channel" in msg or "could not extract channel" in msg:
        return 400
    if "playlistnotfound" in msg or "httperror 404" in msg:
        return 400
    if "script is empty" in msg or "nothing to narrate" in msg:
        return 400
    if "not configured" in msg:
        return 503
    return 500


def _stage_user_media(local_path: str, user_id: int, kind: str, content_type: str) -> tuple[str, str]:
    """
    Return (path_for_cook, url_for_browser).
    When Spaces is configured, path_for_cook is a public HTTPS URL so workers
    can fetch it; otherwise both refer to local /api/files/... .
    """
    ts = int(time.time())
    ext = Path(local_path).suffix or ".bin"
    key = f"inputs/{user_id}/{ts}_{kind}{ext}"
    staged = storage.stage_input(local_path, key, content_type=content_type)
    if staged.startswith("http://") or staged.startswith("https://"):
        return staged, staged
    rel = os.path.relpath(local_path, str(ROOT))
    url = f"/api/files/{rel}"
    return local_path, url


def _unique_media_dir(*parts: str) -> Path:
    """Timestamp + uuid so concurrent requests never share a folder."""
    return OUTPUT_DIR.joinpath(*parts, f"{int(time.time())}_{uuid.uuid4().hex[:10]}")


@app.post("/api/voiceover")
def generate_voiceover(req: VoiceoverRequest, user: dict = Depends(require_user)):
    """Start an async voiceover job and return the job_id immediately."""
    import uuid
    from webapp.database import create_voiceover_job

    byok = _is_byok_email(user.get("email", ""))
    user_atlas = get_user_atlas_key(user["id"]) if byok else None
    if byok and not user_atlas:
        raise HTTPException(
            400,
            "Add your Atlas API key in Settings → Integrations before generating voiceovers.",
        )

    job_id = f"vo_{uuid.uuid4().hex[:16]}"
    create_voiceover_job(
        job_id=job_id,
        user_id=user["id"],
        script=req.script,
        voice=req.voice,
        style_preset="Narrator",
        custom_notes="",
    )

    _start_voiceover_worker()

    return {"job_id": job_id, "status": "queued"}



@app.post("/api/voiceover/upload")
def upload_voiceover(file: UploadFile = File(...), user: dict = Depends(require_user)):
    """Accept a user-uploaded voiceover file (WAV, MP3, M4A) and return its path."""
    import subprocess

    allowed = {".wav", ".mp3", ".m4a", ".ogg", ".webm"}
    ext = Path(file.filename or "audio.wav").suffix.lower()
    if ext not in allowed:
        raise HTTPException(400, f"Unsupported format '{ext}'. Use WAV, MP3, or M4A.")

    content = file.file.read()

    def _convert() -> str:
        out_dir = _unique_media_dir("voiceovers")
        out_dir.mkdir(parents=True, exist_ok=True)
        raw_path = out_dir / f"upload_raw{ext}"
        with open(raw_path, "wb") as f:
            f.write(content)
        wav_path = out_dir / "voiceover.wav"
        if ext == ".wav":
            shutil.copy(str(raw_path), str(wav_path))
        else:
            subprocess.run(
                ["ffmpeg", "-y", "-i", str(raw_path), "-ar", "24000", "-ac", "1", str(wav_path)],
                capture_output=True, check=True, timeout=60,
            )
        return str(wav_path)

    try:
        wav_path = _convert()
    except Exception as e:
        raise HTTPException(500, f"Audio conversion failed: {e}")

    path, url = _stage_user_media(wav_path, user["id"], "voiceover", "audio/wav")
    return {"path": path, "url": url}


@app.post("/api/voiceover/preview")
def voice_preview(req: VoicePreviewRequest, user: dict = Depends(require_user)):
    """Return a quick preview — prefer Atlas official sample URLs when available. On Kie (core.kie_site) those samples
    are another voice, so the preview is the Gemini voice that will read the video, made once and kept."""
    from core import kie_site
    on_kie = kie_site.active()
    for v in CURATED_VOICES:
        if v["id"] == req.voice and v.get("preview_url") and not on_kie:
            return {"url": v["preview_url"], "cached": True}

    from core.voiceover_gen import generate_voiceover as gen_vo

    out_dir = str(OUTPUT_DIR / "voice_previews")
    safe_name = ("kie_" if on_kie else "") + "".join(c if c.isalnum() else "_" for c in req.voice.lower())[:40]
    cache_path = Path(out_dir) / f"{safe_name}_preview.wav"

    if cache_path.exists():
        rel = os.path.relpath(str(cache_path), str(ROOT))
        return {"url": f"/api/files/{rel}"}

    try:
        wav_path = gen_vo(script=req.text, voice=req.voice, style_preset="Narrator", output_dir=out_dir)
        if Path(wav_path).exists() and not cache_path.exists():
            Path(wav_path).rename(cache_path)
            wav_path = str(cache_path)
        rel = os.path.relpath(wav_path, str(ROOT))
        return {"url": f"/api/files/{rel}"}
    except Exception as e:
        raise HTTPException(500, f"Voice preview failed: {e}")


@app.get("/api/voice/clones")
def get_voice_clones(user: dict = Depends(require_user)):
    from core.fish_clone import clone_enabled
    if not clone_enabled():
        return {"enabled": False, "clones": [], "credit_cost": 0}
    clones = list_voice_clones(user["id"])
    return {
        "enabled": True,
        "credit_cost": int(getattr(config, "VOICE_CLONE_CREDIT_COST", 1) or 0),
        "clones": [
            {
                "id": c["id"],
                "voice_id": f"fish:{c['fish_model_id']}",
                "name": c["title"],
                "source": c["source"],
                "consent_at": c["consent_at"],
                "created_at": c["created_at"],
            }
            for c in clones
        ],
    }


@app.post("/api/voice/clone")
def create_fish_voice_clone(
    request: Request,
    user: dict = Depends(require_user),
    file: UploadFile | None = File(None),
    youtube_url: str = Form(""),
    title: str = Form("My voice"),
    consent: str = Form(""),
):
    """
    Rights-gated Fish clone from upload or YouTube URL.
    Requires consent checkbox; refuses without it.
    """
    from core.fish_clone import (
        clone_enabled, create_voice_model, extract_youtube_audio, normalize_sample,
    )

    if not clone_enabled():
        raise HTTPException(503, "Voice clone is not enabled yet.")

    consent_ok = str(consent or "").strip().lower() in ("1", "true", "yes", "on")
    if not consent_ok:
        raise HTTPException(
            400,
            "Consent required: confirm you own this voice or have written permission.",
        )

    # Abuse rate limit: 3 clones / rolling 24h
    since = time.time() - 86400
    if count_voice_clones_since(user["id"], since) >= 3:
        raise HTTPException(429, "Clone limit reached (3 per day). Try again tomorrow.")

    cost = int(getattr(config, "VOICE_CLONE_CREDIT_COST", 1) or 0)
    charged = False
    if cost > 0:
        if not deduct_credits(user["id"], cost):
            raise HTTPException(402, f"Need {cost} credit(s) to create a voice clone.")
        charged = True

    tmp_dir = OUTPUT_DIR / "voice_clones" / str(user["id"]) / str(int(time.time()))
    tmp_dir.mkdir(parents=True, exist_ok=True)
    source = "upload"
    try:
        yt = (youtube_url or "").strip()
        has_file = file is not None and bool(file.filename)
        # Upload wins when both are present — people paste a YouTube link, it
        # gets bot-blocked, then drag in a screen recording without clearing the URL.
        if has_file:
            raw = file.file.read()
            if len(raw) < 1000:
                raise HTTPException(400, "File is too small.")
            ext = Path(file.filename or "sample.wav").suffix.lower() or ".wav"
            video_exts = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
            audio_exts = {".wav", ".mp3", ".m4a", ".ogg", ".aac", ".flac"}
            # .webm can be audio or video — allow either
            allowed = video_exts | audio_exts | {".webm"}
            if ext not in allowed:
                raise HTTPException(
                    400,
                    "Use a screen recording (MP4/MOV/WebM) or audio (WAV/MP3/M4A).",
                )
            # Screen recordings are larger; audio stays tighter.
            max_bytes = 100 * 1024 * 1024 if ext in video_exts else 40 * 1024 * 1024
            if len(raw) > max_bytes:
                mb = max_bytes // (1024 * 1024)
                raise HTTPException(400, f"File too large (max {mb}MB). Trim the recording and retry.")
            raw_path = tmp_dir / f"upload{ext}"
            raw_path.write_bytes(raw)
            sample_path = normalize_sample(str(raw_path), str(tmp_dir))
            source = "screen_recording" if ext in video_exts else "upload"
        elif yt:
            source = "youtube"
            sample_path = extract_youtube_audio(yt, str(tmp_dir))
        else:
            raise HTTPException(
                400,
                "Paste a YouTube URL, or upload a screen recording / audio sample.",
            )

        result = create_voice_model(
            sample_path,
            title=(title or "My voice").strip()[:80] or "My voice",
            description="Rights-gated ChannelRecipe clone",
        )
        row = create_voice_clone(
            user["id"],
            fish_model_id=result["fish_model_id"],
            title=(title or "My voice").strip()[:80] or "My voice",
            source=source,
            consent_at=time.time(),
        )
        refreshed = get_user_by_id(user["id"])
        return {
            "ok": True,
            "voice_id": f"fish:{row['fish_model_id']}",
            "title": row["title"],
            "source": source,
            "consent_at": row["consent_at"],
            "credits_remaining": refreshed.get("credits") if refreshed else None,
            "credit_cost": cost,
        }
    except HTTPException:
        if charged:
            add_credits(user["id"], cost)
        raise
    except ValueError as e:
        if charged:
            add_credits(user["id"], cost)
        raise HTTPException(400, str(e))
    except Exception as e:
        if charged:
            add_credits(user["id"], cost)
        raise HTTPException(500, f"Voice clone failed: {e}")


@app.post("/api/voiceover/studio")
def voiceover_studio(req: VoiceoverStudioRequest, user: dict = Depends(require_user)):
    """Start an async voiceover job and return the job_id immediately."""
    import uuid
    from webapp.database import create_voiceover_job

    if not (req.script or "").strip():
        raise HTTPException(400, "Paste a script first, then generate the voiceover.")

    byok = _is_byok_email(user.get("email", ""))
    user_atlas = get_user_atlas_key(user["id"]) if byok else None
    if byok and not user_atlas:
        raise HTTPException(
            400,
            "Add your Atlas API key in Settings → Integrations before generating voiceovers.",
        )

    job_id = f"vo_{uuid.uuid4().hex[:16]}"
    create_voiceover_job(
        job_id=job_id,
        user_id=user["id"],
        script=req.script,
        voice=req.voice,
        style_preset=req.style_preset,
        custom_notes=req.custom_notes,
    )

    _start_voiceover_worker()

    return {"job_id": job_id, "status": "queued"}


@app.get("/api/voiceover/status/{job_id}")
def voiceover_status(job_id: str, user: dict = Depends(require_user)):
    """Poll the status of a voiceover job."""
    from webapp.database import get_voiceover_job

    job = get_voiceover_job(job_id)
    if not job:
        raise HTTPException(404, "Voiceover job not found")
    if job["user_id"] != user["id"]:
        raise HTTPException(403, "Not authorized to view this job")

    return {
        "job_id": job_id,
        "status": job["status"],
        "path": job.get("result_path") or "",
        "url": job.get("result_url") or "",
        "error": job.get("error") or "",
    }



# ---------------------------------------------------------------------------
# Thumbnails
# ---------------------------------------------------------------------------
@app.post("/api/thumbnail/upload")
def upload_thumbnail(file: UploadFile = File(...), user: dict = Depends(require_user)):
    """Accept a finished thumbnail the user already has — no AI generation."""
    allowed = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
    ext = Path(file.filename or "thumb.png").suffix.lower()
    if ext not in allowed:
        raise HTTPException(400, "Use PNG, JPG, or WEBP.")
    content = file.file.read()
    if len(content) < 500:
        raise HTTPException(400, "Image file is too small.")
    if len(content) > 12 * 1024 * 1024:
        raise HTTPException(400, "Image too large (max 12MB).")
    out_dir = OUTPUT_DIR / "thumbnails" / str(user["id"]) / str(int(time.time()))
    out_dir.mkdir(parents=True, exist_ok=True)
    local = out_dir / f"upload{ext}"
    local.write_bytes(content)
    path, url = _stage_user_media(str(local), user["id"], "thumb_upload", "image/png" if ext == ".png" else "image/jpeg")
    return {"path": path, "url": url}


@app.post("/api/thumbnail")
def generate_thumbnail(req: ThumbnailRequest, user: dict = Depends(require_user)):
    from core.thumbnail_gen import generate_thumbnail_no_refs

    out_dir = str(OUTPUT_DIR / "thumbnails" / str(int(time.time())))
    try:
        paths = generate_thumbnail_no_refs(
            title=req.title,
            style_description=req.niche_style or "Bold, eye-catching YouTube thumbnail with dramatic lighting",
            output_dir=out_dir,
            count=req.count,
        )
        if not paths:
            raise ValueError("No thumbnails generated. Try again in a moment.")
        staged_paths = []
        urls = []
        for i, p in enumerate(paths[:req.count]):
            sp, su = _stage_user_media(p, user["id"], f"thumb_{i}", "image/png")
            staged_paths.append(sp)
            urls.append(su)
        return {"thumbnails": urls, "paths": staged_paths}
    except Exception as e:
        raise HTTPException(_provider_http_status(e), f"Thumbnail generation failed: {e}")


@app.post("/api/thumbnail/with-refs")
def generate_thumbnail_with_refs(
    title: str = Form(...),
    style: str = Form(""),
    count: int = Form(2),
    refs: list[UploadFile] = File(default=[]),
    user: dict = Depends(require_user),
):
    from core.thumbnail_gen import generate_thumbnails

    ref_paths = []
    for k, ref in enumerate(refs):
        dest = UPLOAD_DIR / f"ref_{int(time.time())}_{k}_{Path(ref.filename or 'ref.png').name}"
        with open(dest, "wb") as f:
            content = ref.file.read()
            f.write(content)
        ref_paths.append(str(dest))

    out_dir = str(OUTPUT_DIR / "thumbnails" / str(int(time.time())))

    def _run():
        return generate_thumbnails(
            title=title,
            reference_image_paths=ref_paths,
            style_prompt=style,
            num_images=count,
            output_dir=out_dir,
        )

    try:
        paths = _run()
        if not paths:
            raise ValueError("No thumbnails generated. Try again in a moment.")
        staged_paths = []
        urls = []
        for i, p in enumerate(paths):
            sp, su = _stage_user_media(p, user["id"], f"thumbref_{i}", "image/png")
            staged_paths.append(sp)
            urls.append(su)
        return {"thumbnails": urls, "paths": staged_paths}
    except Exception as e:
        raise HTTPException(_provider_http_status(e), f"Thumbnail generation failed: {e}")


# ---------------------------------------------------------------------------
# Build (recipe-aware + SSE progress)
# ---------------------------------------------------------------------------
def _safe_user_path(path_str: str, label: str) -> None:
    """Validate that a user-supplied path is local under OUTPUT_DIR or a remote HTTPS URL."""
    if not path_str:
        return
    if path_str.startswith("https://") or path_str.startswith("http://"):
        # Spaces / CDN inputs for worker cooks
        return
    resolved = Path(path_str).resolve()
    if not resolved.is_relative_to(OUTPUT_DIR.resolve()):
        raise HTTPException(400, f"Invalid {label} path")
    if not resolved.is_file():
        raise HTTPException(400, f"{label} file not found")


def _queue_info_for(job_id: str) -> dict:
    """In-process queue info when cooking on web; DB stats when workers own cooks."""
    if COOK_ON_WEB:
        return job_queue.queue_info(job_id)
    try:
        return cook_queue_stats(job_id)
    except Exception:
        return {"status": "queued", "queue_position": 1, "queue_length": 1,
                "running_count": 0, "est_wait_minutes": 0}


def _enforce_user_cook_slot(user: dict) -> None:
    """Block a new video cook when the user is already at their plan concurrency."""
    if not user or not user.get("id"):
        return
    email = user.get("email") or ""
    if _is_admin_email(email):
        limit = int(config.cook_concurrency_for_plan("pro"))
    else:
        limit = int(config.cook_concurrency_for_plan(user.get("plan")))
    active = count_user_active_cooks(int(user["id"]))
    if active >= limit:
        raise HTTPException(
            409,
            f"You're already cooking {active} video{'s' if active != 1 else ''}. "
            f"Your plan allows {limit} at a time. Wait for one to finish before starting another.",
        )


@app.get("/api/cooks/active")
def list_active_cooks(request: Request):
    """Active video cooks for the signed-in user (survives refresh / cleared localStorage)."""
    user = _current_user(request)
    if not user:
        raise HTTPException(401, "Sign in to continue.")
    email = user.get("email") or ""
    if _is_admin_email(email):
        limit = int(config.cook_concurrency_for_plan("pro"))
    else:
        limit = int(config.cook_concurrency_for_plan(user.get("plan")))
    jobs = list_user_active_cooks(int(user["id"]))
    out = []
    for j in jobs:
        recipe = (j.get("recipe") or "")
        if recipe.startswith("storyboard_"):
            kind = "storyboard"
        elif recipe == "ranking_countdown":
            kind = "ranking"
        elif recipe == "avatar_generator":
            kind = "avatar_generator"
        else:
            kind = "pipeline"
        progress = j.get("progress") or []
        last = ""
        if isinstance(progress, list) and progress:
            last_item = progress[-1]
            if isinstance(last_item, dict):
                last = last_item.get("message") or ""
            else:
                last = str(last_item)
        out.append({
            "job_id": j.get("job_id"),
            "status": j.get("status") or "queued",
            "recipe": recipe,
            "kind": kind,
            "title": (j.get("title") or "").strip() or "your video",
            "last_message": last,
            "created_at": j.get("created_at"),
            "started_at": j.get("started_at"),
        })
    return {
        "jobs": out,
        "count": len(out),
        "limit": limit,
        "slots_remaining": max(0, limit - len(out)),
    }


def _refresh_job_from_db(job_id: str, job: dict) -> None:
    """Pull latest status/progress from DB into the in-memory view (worker mode)."""
    row = get_cook_job(job_id)
    if not row:
        return
    try:
        progress = json.loads(row.get("progress_json") or "[]")
    except Exception:
        progress = []
    if isinstance(progress, list):
        job["progress"] = progress
    job["status"] = row.get("status") or job.get("status")
    job["error"] = row.get("error") or job.get("error") or ""
    if row.get("result_json"):
        try:
            job["result"] = json.loads(row["result_json"])
        except Exception:
            pass


def _execute_cook_job(job_id: str) -> None:
    """In-process queue runner (COOK_ON_WEB=1)."""
    job = _jobs.get(job_id)
    if not job or job.get("status") == "cancelled":
        return
    try:
        update_cook_job(job_id, status="running", started=True, heartbeat=True)
    except Exception:
        pass

    def cancel_check() -> bool:
        if job.get("status") == "cancelled":
            return True
        row = get_cook_job(job_id)
        return bool(row and row.get("status") == "cancelled")

    run_cook_job(
        job_id,
        job,
        track=track,
        capture_error=capture_error,
        cancel_check=cancel_check,
    )


if COOK_ON_WEB:
    job_queue.configure(_jobs, _execute_cook_job)
    print("[build] COOK_ON_WEB=1 — cooks run in this process")
elif COOK_ON_FLY:
    print("[build] COOK_ON_FLY=1 — cooks spawn on Fly Machines (ephemeral)")
elif COOK_ON_MODAL:
    print("[build] COOK_ON_MODAL=1 — cooks spawn on Modal (scale-to-zero)")
else:
    print("[build] COOK_ON_WEB=0 — enqueue only; start `python -m webapp.worker`")


@app.post("/api/build")
def start_build(req: BuildRequest, request: Request):
    user = _current_user(request)
    if not user:
        raise HTTPException(401, "Sign in to continue.")
    user_id = user["id"]

    is_admin = _is_admin_email(user.get("email", ""))
    is_byok = _is_byok_email(user.get("email", ""))
    byok_atlas = get_user_atlas_key(user_id) if is_byok else None
    if is_byok and not byok_atlas:
        raise HTTPException(
            400,
            "Add your Atlas API key in Settings → Integrations before cooking. "
            "Your cooks bill your Atlas account, not ChannelRecipe's.",
        )

    if not is_admin and not plans.is_active_plan(user.get("plan")):
        raise HTTPException(402, "Start your free trial to cook this video.")

    _enforce_user_cook_slot(user)

    # Trial/free: hard-cap finished video length (~150 wpm)
    if not is_admin:
        _enforce_length_cap(user, _estimate_script_minutes(req.script), label="Video")

    recipe = req.recipe or "animated_explainer"
    
    # Admin-only recipes: gate access
    from core.recipes import get_recipe
    try:
        recipe_def = get_recipe(recipe)
        if recipe_def.get("admin_only") and not is_admin:
            raise HTTPException(
                403,
                f"The {recipe_def.get('label', recipe)} recipe is not yet available. "
                "Check back soon or try another recipe."
            )
    except KeyError:
        raise HTTPException(400, f"Unknown recipe: {recipe}")
    
    heygen_key_for_job = ""
    if recipe == "avatar_plus_broll":
        if not (req.avatar_id or "").strip() or not (req.voice_id or "").strip():
            raise HTTPException(400, "Pick a HeyGen avatar and voice (or paste their IDs) before cooking.")
        heygen_key_for_job = (get_user_heygen_key(user_id) or "").strip()
        if not heygen_key_for_job:
            raise HTTPException(
                400,
                "Connect your HeyGen API key in Settings → Integrations before cooking an avatar video.",
            )
    else:
        _safe_user_path(req.voiceover_path, "voiceover")
        if not COOK_ON_WEB and req.voiceover_path and not (
            req.voiceover_path.startswith("http://") or req.voiceover_path.startswith("https://")
        ):
            if not storage.is_remote():
                raise HTTPException(
                    503,
                    "Worker mode requires Spaces for voiceovers. Configure SPACES_* env vars, "
                    "or set COOK_ON_WEB=1 until Spaces is ready.",
                )

    _safe_user_path(req.thumbnail_path, "thumbnail")

    image_quality = (req.image_quality or "standard").strip().lower()
    if image_quality in ("high", "hq", "pro"):
        image_quality = "high"
    else:
        image_quality = "standard"

    hq_cost = int(getattr(config, "HQ_CREDIT_COST", 3) or 3)
    hq_max = int(getattr(config, "HQ_MAX_MINUTES", 12) or 12)
    credit_cost = hq_cost if image_quality == "high" else 1

    if image_quality == "high":
        if not is_admin and not is_byok and not plans.is_paid_plan(user.get("plan")):
            raise HTTPException(
                402,
                "High quality is for paid plans. Upgrade to unlock GPT Image 2 renders.",
            )
        est_min = _estimate_script_minutes(req.script)
        if not is_admin and est_min > hq_max + 0.5:
            raise HTTPException(
                400,
                f"High quality caps at {hq_max} minutes. Shorten the script, "
                "or cook part 2 separately and stitch.",
            )

    # BYOK customers with Atlas connected: no ChannelRecipe credit drain.
    credit_deducted = 0
    if not is_admin and not (is_byok and byok_atlas):
        if not deduct_credits(user_id, credit_cost):
            have = int(user.get("credits") or 0)
            raise HTTPException(
                402,
                f"Need {credit_cost} credit{'s' if credit_cost != 1 else ''}. "
                f"You have {have}. Top up to cook this video.",
            )
        credit_deducted = credit_cost

    job_id = str(uuid.uuid4())
    lite_mode = (not is_admin) and not plans.is_paid_plan(user.get("plan"))
    req_payload = req.model_dump()
    req_payload["image_quality"] = image_quality
    req_payload["credits_charged"] = credit_deducted
    # Snapshot the decrypted HeyGen key into the job so Fly cook Machines can
    # use it even when their Fernet seed differs from the web dyno (missing
    # STRIPE_WEBHOOK_SECRET historically broke get_user_heygen_key on cooks).
    if heygen_key_for_job:
        req_payload["heygen_api_key"] = heygen_key_for_job
    _jobs[job_id] = {
        "status": "queued",
        "progress": [],
        "result": None,
        "request": req_payload,
        "user_id": user_id,
        "credit_deducted": credit_deducted,
        "lite_mode": lite_mode,
        "queue_position": 0,
        "est_wait_minutes": 0,
        "created_at": time.time(),
    }

    try:
        create_cook_job(
            job_id=job_id,
            user_id=user_id,
            recipe=req.recipe or "animated_explainer",
            title=req.title or "",
            request_json=json.dumps(req_payload),
            credit_deducted=bool(credit_deducted),
            lite_mode=lite_mode,
            # Workers only claim status=queued. web_queued = in-process only.
            status="queued" if not COOK_ON_WEB else "web_queued",
        )
    except Exception as e:
        print(f"[build] create_cook_job failed: {e}")
        if credit_deducted:
            add_credits(user_id, credit_deducted)
        raise HTTPException(500, "Could not queue your cook. Please try again.")

    if COOK_ON_WEB:
        qinfo = job_queue.enqueue(job_id)
    else:
        try:
            announce_queued_jobs()
        except Exception:
            pass
        if COOK_ON_FLY:
            try:
                from webapp.fly_bridge import spawn_cook as fly_spawn
                if fly_spawn(job_id):
                    _jobs[job_id]["progress"].append({
                        "time": time.time(),
                        "message": "Starting cook (Fly elastic worker)...",
                        "phase": "queued",
                    })
                else:
                    print(f"[build] Fly spawn failed for {job_id} — left in queue for DO worker")
            except Exception as e:
                print(f"[build] Fly bridge error: {e}")
        elif COOK_ON_MODAL:
            try:
                from webapp.modal_bridge import spawn_cook
                if spawn_cook(job_id):
                    _jobs[job_id]["progress"].append({
                        "time": time.time(),
                        "message": "Starting cook (elastic worker)...",
                        "phase": "queued",
                    })
                else:
                    print(f"[build] Modal spawn failed for {job_id} — left in queue for DO worker")
            except Exception as e:
                print(f"[build] Modal bridge error: {e}")
        qinfo = cook_queue_stats(job_id)
        # Seed first queue message into memory for immediate SSE
        wait_m = int(qinfo.get("est_wait_minutes") or 0)
        pos = qinfo.get("queue_position") or 1
        msg = (
            "You're next. Starting shortly..."
            if (pos <= 1 and not qinfo.get("running_count"))
            else f"Queued: position {pos} (~{max(wait_m, 1)} min wait)"
        )
        if not any(p.get("message") == msg for p in _jobs[job_id].get("progress") or []):
            _jobs[job_id]["progress"].append({
                "time": time.time(), "message": msg, "phase": "queued",
            })
        try:
            update_cook_job(
                job_id,
                progress_json=json.dumps(_jobs[job_id]["progress"]),
                status="queued",
            )
        except Exception:
            pass

    track(user_id, "cook_queued", {
        "recipe": req.recipe or "animated_explainer",
        "queue_position": qinfo.get("queue_position"),
        "queue_length": qinfo.get("queue_length"),
        "running_count": qinfo.get("running_count"),
        "est_wait_minutes": qinfo.get("est_wait_minutes"),
        "est_minutes_per_cook": qinfo.get("est_minutes_per_cook"),
        "lite_mode": lite_mode,
        "image_quality": image_quality,
        "credits_charged": credit_deducted,
        "plan": user.get("plan") or "",
        "cook_on_web": COOK_ON_WEB,
        "cook_on_modal": COOK_ON_MODAL,
        "cook_on_fly": COOK_ON_FLY,
    })
    return {
        "job_id": job_id,
        "status": qinfo.get("status", "queued"),
        "queue_position": qinfo.get("queue_position", 1),
        "queue_length": qinfo.get("queue_length", 1),
        "est_wait_minutes": qinfo.get("est_wait_minutes", 0),
        "max_concurrent": job_queue.MAX_CONCURRENT_COOKS,
        "cook_on_web": COOK_ON_WEB,
        "cook_on_modal": COOK_ON_MODAL,
        "cook_on_fly": COOK_ON_FLY,
        "image_quality": image_quality,
        "credits_charged": credit_deducted,
    }


def _get_user_job(job_id: str, request: Request) -> dict:
    """Validate job exists and belongs to the requesting user."""
    user = _current_user(request)
    if not user:
        raise HTTPException(401, "Sign in to continue.")
    job = _jobs.get(job_id)
    if job:
        if job.get("user_id") != user["id"]:
            raise HTTPException(403, "Access denied")
        if not COOK_ON_WEB:
            _refresh_job_from_db(job_id, job)
        return job
    # Fall back to durable row (e.g. after soft restart / worker-owned cook)
    row = get_cook_job(job_id)
    if not row or row.get("user_id") != user["id"]:
        raise HTTPException(404, "Job not found")
    job = hydrate_job_from_row(row)
    _jobs[job_id] = job
    return job


# How often an open progress stream re-reads its cook from the database (worker cooks). Each read runs in a worker
# thread, never on the event loop, which also answers /api/health: dozens of open streams reading every second on the
# loop could hold it long enough for the platform to see the site as down.
SSE_DB_POLL_SECONDS = 2.0


def _poll_build_progress(job_id: str, job: dict, last_announce: float) -> float:
    """One poll of a progress stream (in a worker thread); returns when the queue was last announced."""
    if COOK_ON_WEB:
        if job.get("status") == "queued":
            job_queue.queue_info(job_id)
        return last_announce
    try:
        _refresh_job_from_db(job_id, job)
        now = time.time()
        if job.get("status") == "queued" and now - last_announce >= 5:
            announce_queued_jobs()
            _refresh_job_from_db(job_id, job)
            last_announce = now
    except Exception as e:                                      # a database blip: the next poll tries again
        print(f"[build] progress refresh failed for {job_id}: {e}")
    return last_announce


@app.get("/api/build/{job_id}/progress")
async def build_progress(job_id: str, request: Request):
    job = await asyncio.to_thread(_get_user_job, job_id, request)

    async def stream():
        seen = 0
        last_announce = 0.0
        while True:
            if await request.is_disconnected():
                break
            last_announce = await asyncio.to_thread(_poll_build_progress, job_id, job, last_announce)
            for msg in job["progress"][seen:]:
                yield {"event": "progress", "data": json.dumps(msg)}
                seen += 1
            if job["status"] == "complete":
                yield {"event": "complete", "data": json.dumps(job["result"])}
                break
            elif job["status"] in ("error", "cancelled"):
                yield {"event": "error", "data": json.dumps({"error": job.get("error", "Unknown")})}
                break
            await asyncio.sleep(1 if COOK_ON_WEB else SSE_DB_POLL_SECONDS)

    return EventSourceResponse(stream())


@app.delete("/api/build/{job_id}")
def cancel_build(job_id: str, request: Request):
    job = _get_user_job(job_id, request)
    if job["status"] not in ("queued", "web_queued", "running"):
        return {"status": job["status"]}

    was_queued = False
    if COOK_ON_WEB:
        was_queued = job_queue.cancel_queued(job_id)
    else:
        was_queued = job.get("status") == "queued"
    # One transaction, guarded: the cook is cancelled only if it is still going, and its credits come back at most
    # once. A cancel sent twice (two clicks reaching both web containers), a cook that failed meanwhile and refunded
    # itself, or the sweeper can no longer pay twice.
    cancelled, refunded = cancel_cook_job_with_refund(job_id, "Cancelled by user")
    if not cancelled:
        try:
            _refresh_job_from_db(job_id, job)
        except Exception:
            pass
        return {"status": job["status"]}
    job["status"] = "cancelled"
    job["error"] = "Cancelled by user"
    job["credit_deducted"] = False
    job["progress"].append({
        "time": time.time(),
        "message": "Cancelled",
        "phase": "cancelled",
    })
    if refunded:
        print(f"[build] Refunded {refunded} credit(s) on cancel for user {job['user_id']} (queued={was_queued})")
    try:
        update_cook_job(job_id, progress_json=json.dumps(job["progress"][-40:]))
    except Exception:
        pass
    return {"status": "cancelled", "was_queued": was_queued}


@app.get("/api/build/{job_id}/result")
def build_result(job_id: str, request: Request):
    user = _current_user(request)
    job = _jobs.get(job_id)
    if job and not COOK_ON_WEB:
        _refresh_job_from_db(job_id, job)
    if not job:
        row = get_cook_job(job_id)
        if not row:
            raise HTTPException(404, "Job not found")
        if user and row.get("user_id") != user["id"]:
            raise HTTPException(403, "Access denied")
        if row["status"] != "complete":
            last = ""
            try:
                prog = json.loads(row.get("progress_json") or "[]")
                if isinstance(prog, list) and prog:
                    last_item = prog[-1]
                    last = last_item.get("message") if isinstance(last_item, dict) else str(last_item)
            except Exception:
                prog = []
            return {
                "status": row["status"],
                "progress": len(prog) if isinstance(prog, list) else 0,
                "last_message": last,
                **_queue_info_for(job_id),
            }
        try:
            return json.loads(row["result_json"] or "{}")
        except Exception:
            raise HTTPException(404, "Job result missing")
    if user and job.get("user_id") != user["id"]:
        raise HTTPException(403, "Access denied")
    if job["status"] != "complete":
        last = ""
        prog = job.get("progress") or []
        if isinstance(prog, list) and prog:
            last_item = prog[-1]
            last = last_item.get("message") if isinstance(last_item, dict) else str(last_item)
        return {
            "status": job["status"],
            "progress": len(prog) if isinstance(prog, list) else 0,
            "last_message": last,
            **_queue_info_for(job_id),
        }
    return job["result"]


# ---------------------------------------------------------------------------
# Upload Kit
# ---------------------------------------------------------------------------
# Trial outputs carry a clickable, measurable attribution line in the default
# description — the only trackable layer of the distribution loop.
_TRIAL_ATTRIBUTION = (
    "\n\n---\nMade with ChannelRecipe → "
    "https://channelrecipe.com/?utm_source=youtube&utm_medium=description&utm_campaign=trial"
)


def _maybe_attribute(kit: dict, user: dict) -> dict:
    if user and not _is_pro(user):
        desc = (kit.get("description") or "").rstrip()
        if "channelrecipe.com" not in desc:
            kit["description"] = desc + _TRIAL_ATTRIBUTION
    return kit


@app.post("/api/upload-kit")
def generate_upload_kit(req: UploadKitRequest, user: dict = Depends(require_user)):
    from core.atlas_llm import generate_text, has_atlas

    if not has_atlas() and not config.GEMINI_KEY:
        return _maybe_attribute({"description": f"Check out this video: {req.title}", "tags": ["youtube", "video"], "hashtags": []}, user)

    prompt = (
        f"Generate YouTube upload metadata for this video:\n"
        f"Title: \"{req.title}\"\nScript excerpt: \"{req.script[:500]}\"\n\n"
        f"Return a JSON object with:\n"
        f"- \"description\": a 150-200 word YouTube description with relevant keywords, 3 paragraph breaks, and a call to action\n"
        f"- \"tags\": array of 15-20 relevant YouTube tags for SEO\n"
        f"- \"hashtags\": array of 3 hashtags\n\nReturn ONLY valid JSON."
    )
    try:
        raw = generate_text(prompt, max_tokens=2048).strip()
        raw = raw.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        return _maybe_attribute(json.loads(raw), user)
    except Exception:
        return _maybe_attribute({"description": f"Check out this video: {req.title}", "tags": ["youtube", "video"], "hashtags": []}, user)


# ---------------------------------------------------------------------------
# Channel Data + Analysis (Script Studio)
# ---------------------------------------------------------------------------
def _channel_fetch_or_raise(channel_url: str, max_videos: int) -> dict:
    from core.channel_data import fetch_channel_data

    if not config.YOUTUBE_API_KEY:
        raise HTTPException(400, "YouTube API key not configured. Add it in Settings.")
    try:
        return fetch_channel_data(
            channel_url=channel_url,
            yt_api_key=config.YOUTUBE_API_KEY,
            downsub_key=config.DOWNSUB_KEY,
            max_videos=max(1, min(int(max_videos or 20), 50)),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    except HTTPException:
        raise
    except Exception as e:
        # YouTube HttpError 404s are bad channel input, not server bugs.
        status = _provider_http_status(e)
        detail = str(e)
        if "playlistNotFound" in detail or "HttpError 404" in detail:
            status = 400
            detail = (
                "That YouTube channel has no accessible uploads playlist. "
                "Try another channel URL with public videos."
            )
        raise HTTPException(status, f"Channel fetch failed: {detail}")


@app.post("/api/channel/fetch")
def fetch_channel(req: ChannelFetchRequest, user: dict = Depends(require_user)):
    return _channel_fetch_or_raise(req.channel_url, req.max_videos)


@app.post("/api/channel/fetch-batch")
def fetch_channel_batch(req: ChannelBatchFetchRequest, admin: dict = Depends(require_admin)):
    """Admin-only: fetch multiple channels in parallel."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    channels = (req.channels or [])[:12]
    if not channels:
        raise HTTPException(400, "Add at least one channel URL.")
    if not config.YOUTUBE_API_KEY:
        raise HTTPException(400, "YouTube API key not configured. Add it in Settings.")

    slots: list[dict | None] = [None] * len(channels)
    errors: list[dict] = []

    def _one(idx: int, item: ChannelBatchItem) -> tuple[int, str, dict | None, str]:
        url = (item.channel_url or "").strip()
        if not url:
            return idx, url, None, "Empty channel URL"
        try:
            data = _channel_fetch_or_raise(url, item.max_videos)
            data = dict(data)
            data["_input_url"] = url
            data["_max_videos"] = max(1, min(int(item.max_videos or 20), 50))
            return idx, url, data, ""
        except HTTPException as e:
            return idx, url, None, str(e.detail)
        except Exception as e:
            return idx, url, None, str(e)

    workers = min(6, max(1, len(channels)))
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(_one, i, c) for i, c in enumerate(channels)]
        for fut in as_completed(futs):
            idx, url, data, err = fut.result()
            if data is not None:
                slots[idx] = data
            else:
                errors.append({"channel_url": url, "error": err, "index": idx})

    ordered = [r for r in slots if r is not None]
    return {
        "ok": True,
        "count": len(ordered),
        "channels": ordered,
        "errors": sorted(errors, key=lambda e: e.get("index", 0)),
        "fetched_by": admin.get("email"),
    }
@app.post("/api/channel/analyze")
def analyze_channel(req: ChannelAnalyzeRequest, user: dict = Depends(require_user)):
    if not config.ANTHROPIC_KEY:
        return {"analysis": "Claude API key not configured. Add it in Settings to enable channel analysis."}

    try:
        from core.script_gen import analyze_channel as _analyze
        result = _analyze(channel_data=req.channel_data, api_key=config.ANTHROPIC_KEY)
        return {"analysis": result}
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"Channel analysis failed: {e}")


@app.post("/api/ideas")
def generate_ideas(req: IdeasRequest, user: dict = Depends(require_user)):
    if not config.ANTHROPIC_KEY:
        raise HTTPException(400, "Claude API key not configured. Add it in Settings.")

    try:
        from core.script_gen import generate_ideas as _gen, parse_ideas_response
        result = _gen(
            channel_data=req.channel_data,
            api_key=config.ANTHROPIC_KEY,
            num_ideas=req.num_ideas,
            analysis=req.analysis,
        )
        ideas = parse_ideas_response(result, limit=req.num_ideas or 7)
        return {"ideas": ideas, "raw": result}
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"Idea generation failed: {e}")


@app.post("/api/titles/claude")
def generate_titles_claude(req: ClaudeTitlesRequest, user: dict = Depends(require_user)):
    if not config.ANTHROPIC_KEY:
        raise HTTPException(400, "Claude API key not configured. Add it in Settings.")

    try:
        from core.script_gen import generate_titles as _gen, parse_titles_response
        result = _gen(
            video_idea=req.video_idea,
            channel_data=req.channel_data,
            api_key=config.ANTHROPIC_KEY,
        )
        titles = parse_titles_response(result, limit=5)
        return {"titles": titles, "raw": result}
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"Title generation failed: {e}")


@app.post("/api/script/claude")
def generate_script_claude(req: ClaudeScriptRequest, user: dict = Depends(require_user)):
    if not config.ANTHROPIC_KEY:
        raise HTTPException(400, "Claude API key not configured. Add it in Settings.")

    _enforce_length_cap(user, req.target_minutes, label="Script")

    try:
        from core.script_gen import generate_script as _gen
        result = _gen(
            title=req.title,
            video_idea=req.video_idea,
            channel_data=req.channel_data,
            api_key=config.ANTHROPIC_KEY,
            target_length_min=req.target_minutes,
        )
        return {"script": result, "word_count": len(result.split())}
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"Script generation failed: {e}")


# ---------------------------------------------------------------------------
# Niche Finder (shared niche database — browse for users, hunt for admin/cron)
# ---------------------------------------------------------------------------
# Jobs persist in niche_hunt_runs. Prefer a dedicated Fly Machine (same cook
# app image, different cmd) so refresh/restarts don't kill the scrape.
# Fallback: local daemon thread on the web dyno. Never uses the cook queue.
_niche_scrape_lock = __import__("threading").Lock()


def _niche_finder_can_browse(user: dict) -> bool:
    from webapp.storyboard_billing import niche_finder_can_browse
    return niche_finder_can_browse(
        user.get("plan") or "free",
        is_admin=_is_admin_email(user.get("email", "")),
    )


def _niche_finder_can_run(user: dict) -> bool:
    return _is_admin_email(user.get("email", ""))


class NicheFinderJobRequest(BaseModel):
    keywords: list[str] = []
    max_per_keyword: int = 0  # unused — kept for API compat
    max_channels: int = 0  # 0 = keep every channel found
    min_recent_avg_views: int = 0
    max_subscribers: int = 150_000
    scroll_count: int = 80
    max_video_age_days: int = 180
    profile: Literal["balanced", "avatar"] = "balanced"
    enrich_existing: bool = False
    existing_review_cap: int = Field(default=80,ge=0,le=200)
    time_budget_seconds: int = Field(default=600, ge=300, le=7200)
    target_channels: int = Field(default=50, ge=1, le=200)
    candidate_cap: int = Field(default=600, ge=20, le=1200)
    review_cap: int = Field(default=100, ge=5, le=400)
    search_cap: int = Field(default=100, ge=20, le=300)
    api_cap: int = Field(default=2000, ge=100, le=4000)


def _niche_job_response(run: dict) -> dict:
    return {
        "id": run.get("job_id") or "",
        "status": run.get("status") or "running",
        "progress": run.get("progress") or [],
        "hits": [],
        "meta": run.get("meta") or {},
        "channels_upserted": run.get("channels_upserted") or 0,
        "error": run.get("error") or None,
        "trigger": run.get("trigger") or "",
        "runner": (run.get("meta") or {}).get("runner") if isinstance(run.get("meta"), dict) else None,
    }


def _run_niche_hunt_locally(*, job_id: str, runner: str = "local") -> None:
    """Run the light discovery in this process: only in development (COOK_ON_FLY off).
    In production discovery runs on Fly only, never on the web server."""
    from core.niche_cloud import run_cloud_hunt
    try:
        run_cloud_hunt(job_id, runner=runner)
    except Exception as e:
        print(f"[niche_finder] {runner} discovery {job_id} failed: {type(e).__name__}: {e}")
    finally:
        _niche_scrape_lock.release()


def _start_niche_hunt(
    *,
    keywords: list[str],
    max_per_keyword: int,
    max_channels: int,
    min_recent_avg_views: int,
    max_subscribers: int,
    trigger: str,
    user_id: int | None = None,
    scroll_count: int = 20,
    max_video_age_days: int = 180,
    discovery_settings: dict | None = None,
) -> str:
    """
    Kick off lightweight performance-lead discovery on an isolated Fly Machine.
    Job state is in Postgres so page refresh can keep polling.
    """
    import threading

    existing = get_latest_running_niche_hunt()
    if existing and existing.get("job_id"):
        meta = existing.get("meta") or {}
        last_activity = float(meta.get("heartbeat_at") or existing.get("started_at") or 0)
        progress = existing.get("progress") or []
        if progress:
            last_activity = max(last_activity, float(progress[-1].get("t") or 0))
        if time.time() - last_activity > 15 * 60:
            finish_niche_hunt_run(int(existing["id"]),status="error",meta=meta,
                channels_upserted=int(existing.get("channels_upserted") or 0),
                error="Worker has had no heartbeat or progress for 15 minutes; checkpoints are retained.")
        else:
            raise HTTPException(409,detail={"message":"Discovery is already running.","job_id":existing["job_id"]})

    kws = [k.strip() for k in (keywords or []) if k and str(k).strip()]

    job_id = str(uuid.uuid4())
    request = {
        **(discovery_settings or {}),
        "keywords": kws,
        "max_per_keyword": max_per_keyword,
        "max_channels": max_channels,
        "min_recent_avg_views": min_recent_avg_views,
        "max_subscribers": max_subscribers,
        "scroll_count": scroll_count,
        "max_video_age_days": max_video_age_days,
        "user_id": user_id,
    }
    run_id = create_niche_hunt_run(
        job_id=job_id,
        trigger=trigger,
        keywords=kws,
        request=request,
    )
    append_niche_hunt_progress(job_id, "Queued niche discovery…")

    spawned = False
    machine_id = ""
    fly_reason = ""
    if COOK_ON_FLY:
        try:
            from webapp.fly_bridge import spawn_niche_scrape_machine_with_reason
            machine_id, fly_reason = spawn_niche_scrape_machine_with_reason(job_id)
            spawned = bool(machine_id)
        except Exception as e:
            print(f"[niche_finder] Fly spawn error: {e}")
            fly_reason = str(e)[:300]
            spawned = False

    if spawned:
        mid_note = f" ({machine_id})" if machine_id else ""
        append_niche_hunt_progress(job_id, f"Started lightweight Fly discovery…{mid_note}")
        return job_id

    # Discovery never runs on the web server in production: it would slow the site for everyone (owner, 2026-10-29).
    if COOK_ON_FLY:
        note = f" Fly said: {fly_reason}" if fly_reason else ""
        finish_niche_hunt_run(run_id,status="error",error=f"Cloud discovery worker could not start.{note}"[:500])
        raise HTTPException(503,"Cloud discovery worker could not start. Check the Fly worker image and credentials.")
    if not _niche_scrape_lock.acquire(blocking=False):
        finish_niche_hunt_run(run_id,status="error",error="Discovery worker on this server is busy.")
        raise HTTPException(409,"A discovery worker is already running on this server.")
    threading.Thread(target=_run_niche_hunt_locally,kwargs={"job_id":job_id,"runner":"local"},
                     daemon=True,name="niche-discovery").start()

    return job_id


@app.get("/api/niche-finder/access")
def niche_finder_access(user: dict = Depends(require_user)):
    from core.niche_finder import DEFAULT_KEYWORDS, MIN_DURATION_SEC

    can_browse = _niche_finder_can_browse(user)
    can_run = _niche_finder_can_run(user)
    plan = (user.get("plan") or "free").lower()
    if (can_browse):
        access = "ok"
        message = None
    elif plans.is_trial_plan(plan):
        access = "plan_required"
        message = (
            "Niche Finder is included in every paid plan. "
            "Start your plan to browse the niche library."
        )
    else:
        access = "plan_required"
        message = "Niche Finder is included in every paid plan."

    active_job_id = None
    if can_run:
        running = get_latest_running_niche_hunt()
        if running and running.get("job_id"):
            active_job_id = running["job_id"]

    return {
        "access": access,
        "can_browse": can_browse,
        "can_run": can_run,
        "message": message,
        "default_keywords": DEFAULT_KEYWORDS if can_run else [],
        "min_duration_sec": MIN_DURATION_SEC,
        "channel_count": count_niche_channels() if can_browse else 0,
        "active_job_id": active_job_id,
        "cook_on_fly": bool(COOK_ON_FLY),
    }


@app.get("/api/niche-finder/channels")
def niche_finder_channels(
    sort: str = "recent_revenue",
    limit: int = 40,
    offset: int = 0,
    min_recent_avg: float = 0,
    max_recent_avg: float = 0,
    min_subscribers: int = 0,
    max_subscribers: int = 0,
    min_videos: int = 0,
    max_videos: int = 0,
    min_recent_revenue: float = 0,
    max_recent_revenue: float = 0,
    active_recently: bool = False,
    has_recent_avg: bool = False,
    added_within_days: int = 0,
    ai_presenter: bool = False,
    q: str = "",
    user: dict = Depends(require_user),
):
    if not _niche_finder_can_browse(user):
        raise HTTPException(402, "Niche Finder is included in every paid plan.")
    filters = dict(
        ai_presenter=ai_presenter,
        added_since=time.time() - min(365, max(1, added_within_days)) * 86400 if added_within_days > 0 else None,
        min_recent_avg=min_recent_avg or None,
        max_recent_avg=max_recent_avg or None,
        min_subscribers=min_subscribers or None,
        max_subscribers=max_subscribers or None,
        min_videos=min_videos or None,
        max_videos=max_videos or None,
        min_recent_revenue=min_recent_revenue or None,
        max_recent_revenue=max_recent_revenue or None,
        active_recently=bool(active_recently),
        has_recent_avg=bool(has_recent_avg),
        q=(q or "").strip(),
    )
    effective_sort = "newest" if added_within_days > 0 else sort or "recent_revenue"
    channels = list_niche_channels(sort=effective_sort, limit=limit, offset=offset, **filters)
    total = count_niche_channels(**filters)
    return {
        "channels": channels,
        "total": total,
        "limit": max(1, min(int(limit or 40), 100)),
        "offset": max(0, int(offset or 0)),
        "sort": effective_sort,
        "filters": filters,
    }


@app.post("/api/niche-finder/jobs")
def start_niche_finder_job(
    req: NicheFinderJobRequest,
    admin: dict = Depends(require_admin),
):
    if not config.YOUTUBE_API_KEY:
        raise HTTPException(400, "YouTube API key not configured. Add it in Settings.")
    job_id = _start_niche_hunt(
        keywords=req.keywords or [],
        max_per_keyword=req.max_per_keyword,
        max_channels=req.max_channels,
        min_recent_avg_views=req.min_recent_avg_views,
        max_subscribers=req.max_subscribers,
        scroll_count=req.scroll_count,
        max_video_age_days=req.max_video_age_days,
        discovery_settings=req.model_dump(),
        trigger="admin",
        user_id=admin["id"],
    )
    return {"job_id": job_id, "status": "running"}


@app.get("/api/niche-finder/jobs/{job_id}")
def get_niche_finder_job(job_id: str, admin: dict = Depends(require_admin)):
    run = get_niche_hunt_run_by_job_id(job_id)
    if not run:
        raise HTTPException(404, "Job not found.")
    return _niche_job_response(run)


@app.post("/api/niche-finder/jobs/{job_id}/cancel")
def cancel_niche_finder_job(job_id: str, admin: dict = Depends(require_admin)):
    run = cancel_niche_hunt_run(job_id, reason="Cancelled by admin")
    if not run:
        raise HTTPException(404, "Job not found.")
    return _niche_job_response(run)


@app.post("/api/niche-finder/jobs/cancel-running")
def cancel_running_niche_finder_jobs(admin: dict = Depends(require_admin)):
    """Force-clear zombie 'running' hunts so Add niches unlocks."""
    n = cancel_all_running_niche_hunts(reason="Cancelled by admin (force clear)")
    return {"cancelled": n, "status": "ok"}


@app.get("/api/niche-finder/runs")
def niche_finder_runs(limit: int = 20, admin: dict = Depends(require_admin)):
    return {"runs": list_niche_hunt_runs(limit=limit)}


# ---------------------------------------------------------------------------
# Niche Intel (admin-only Shorts competitor packs for LLM drag-and-drop)
# ---------------------------------------------------------------------------
_NICHE_INTEL_JOBS: dict[str, dict[str, Any]] = {}
_niche_intel_lock = __import__("threading").Lock()


def _niche_intel_job_public(job: dict) -> dict:
    return {
        "job_id": job.get("job_id"),
        "status": job.get("status"),
        "progress": list(job.get("progress") or [])[-40:],
        "error": job.get("error") or "",
        "niche": job.get("niche") or "",
        "channels_ok": job.get("channels_ok") or 0,
        "errors": job.get("errors") or [],
        "zip_ready": bool(job.get("zip_path") and Path(job["zip_path"]).is_file()),
        "created_at": job.get("created_at"),
    }


def _run_niche_intel_job(job_id: str) -> None:
    import threading
    with _niche_intel_lock:
        job = _NICHE_INTEL_JOBS.get(job_id)
    if not job:
        return

    def progress(msg: str) -> None:
        with _niche_intel_lock:
            j = _NICHE_INTEL_JOBS.get(job_id)
            if not j:
                return
            j.setdefault("progress", []).append({"t": time.time(), "msg": msg})
            j["progress"] = j["progress"][-80:]

    try:
        with _niche_intel_lock:
            _NICHE_INTEL_JOBS[job_id]["status"] = "running"
        from core.niche_intel import build_pack
        result = build_pack(
            niche=job.get("niche") or "niche",
            channel_urls=list(job.get("channels") or []),
            videos_per_channel=int(job.get("videos_per_channel") or 10),
            frames_per_video=int(job.get("frames_per_video") or 8),
            out_root=OUTPUT_DIR / "niche_intel",
            progress=progress,
        )
        with _niche_intel_lock:
            j = _NICHE_INTEL_JOBS.get(job_id) or {}
            j.update({
                "status": "complete",
                "zip_path": result.get("zip_path") or "",
                "pack_dir": result.get("pack_dir") or "",
                "channels_ok": result.get("channels_ok") or 0,
                "errors": result.get("errors") or [],
            })
            _NICHE_INTEL_JOBS[job_id] = j
    except Exception as e:
        progress(f"FAILED: {e}")
        with _niche_intel_lock:
            j = _NICHE_INTEL_JOBS.get(job_id) or {}
            j["status"] = "error"
            j["error"] = str(e)
            _NICHE_INTEL_JOBS[job_id] = j


@app.post("/api/niche-intel/jobs")
def start_niche_intel_job(req: NicheIntelJobRequest, admin: dict = Depends(require_admin)):
    import threading
    if not config.YOUTUBE_API_KEY:
        raise HTTPException(400, "YouTube API key not configured. Add it in Settings.")
    channels = [c.strip() for c in (req.channels or []) if (c or "").strip()]
    if not channels:
        raise HTTPException(400, "Paste at least one channel URL.")
    if len(channels) > 12:
        raise HTTPException(400, "Max 12 channels per run.")

    job_id = str(uuid.uuid4())
    job = {
        "job_id": job_id,
        "status": "queued",
        "progress": [{"t": time.time(), "msg": "Queued…"}],
        "error": "",
        "niche": (req.niche or "niche").strip() or "niche",
        "channels": channels,
        "videos_per_channel": max(1, min(int(req.videos_per_channel or 10), 30)),
        "frames_per_video": max(2, min(int(req.frames_per_video or 8), 24)),
        "zip_path": "",
        "pack_dir": "",
        "channels_ok": 0,
        "errors": [],
        "created_at": time.time(),
        "user_id": admin["id"],
    }
    with _niche_intel_lock:
        _NICHE_INTEL_JOBS[job_id] = job
    threading.Thread(target=_run_niche_intel_job, args=(job_id,), daemon=True).start()
    return _niche_intel_job_public(job)


@app.get("/api/niche-intel/jobs/{job_id}")
def get_niche_intel_job(job_id: str, admin: dict = Depends(require_admin)):
    with _niche_intel_lock:
        job = _NICHE_INTEL_JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    return _niche_intel_job_public(job)


@app.get("/api/niche-intel/jobs/{job_id}/download")
def download_niche_intel_job(job_id: str, admin: dict = Depends(require_admin)):
    with _niche_intel_lock:
        job = _NICHE_INTEL_JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "Job not found.")
    zip_path = Path(job.get("zip_path") or "")
    if not zip_path.is_file():
        raise HTTPException(404, "Zip not ready yet.")
    return FileResponse(
        str(zip_path),
        media_type="application/zip",
        filename=zip_path.name,
    )


# ---------------------------------------------------------------------------
# Storyboard Pack (admin-only v1 — stills + I2V prompts zip)
# ---------------------------------------------------------------------------
@app.get("/api/storyboard/cast")
def get_storyboard_cast(admin: dict = Depends(require_user)):
    """Load persistent cast settings (empty cast by default — no forced family)."""
    from core.storyboard_pack import (
        VISUAL_STYLE_PRESETS,
        family_template_cast,
        normalize_cast,
        resolve_visual_style,
    )
    from webapp.database import get_user_storyboard_settings
    settings = get_user_storyboard_settings(int(admin["id"]))
    cast = normalize_cast(settings.get("cast") or [])
    style_id, _, _ = resolve_visual_style(settings.get("visual_style") or "")
    template = (settings.get("template") or "").strip()
    styles = [
        {"id": sid, "label": meta.get("label") or sid}
        for sid, meta in VISUAL_STYLE_PRESETS.items()
    ]
    return {
        "cast": cast,
        "visual_style": style_id,
        "template": template,
        "styles": styles,
        "family_template_available": True,
        "family_template_cast": family_template_cast(),
    }


@app.put("/api/storyboard/cast")
def save_storyboard_cast(req: StoryboardCastSaveRequest, admin: dict = Depends(require_user)):
    from core.storyboard_pack import normalize_cast, resolve_visual_style
    from webapp.database import set_user_storyboard_settings
    rows = []
    for m in req.cast or []:
        rows.append({
            "id": (m.id or "").strip().lower(),
            "name": (m.name or m.id or "").strip(),
            "included": bool(m.included),
            "look_prompt": (m.look_prompt or "").strip(),
            "portrait_url": (m.portrait_url or "").strip(),
            "sheet_url": (m.sheet_url or "").strip(),
            "portrait_path": (m.portrait_path or "").strip(),
            "sheet_path": (m.sheet_path or "").strip(),
        })
    cast = normalize_cast(rows)
    style_id, _, _ = resolve_visual_style(req.visual_style or "")
    template = (req.template or "").strip()
    set_user_storyboard_settings(
        int(admin["id"]),
        cast=cast,
        visual_style=style_id,
        template=template,
    )
    return {"cast": cast, "visual_style": style_id, "template": template, "saved": True}


@app.post("/api/storyboard/cast/extract")
def extract_storyboard_cast(
    req: StoryboardExtractCastRequest,
    admin: dict = Depends(require_user),
):
    """Propose recurring cast from story/script — user confirms before looks."""
    story = (req.story or "").strip()
    script = (req.script or "").strip()
    if not story and not script:
        raise HTTPException(400, "Paste a story or script first so we can find the characters.")
    from core.atlas_llm import AtlasContentFiltered
    try:
        from core.storyboard_pack import extract_cast_from_text, resolve_visual_style
        style_id, _, _ = resolve_visual_style(req.visual_style or "")
        cast = extract_cast_from_text(
            story=story,
            script=script,
            visual_style=style_id,
        )
    except AtlasContentFiltered as e:
        print(f"[storyboard] cast extract content_filter: {e}")
        raise HTTPException(
            422,
            "That story hit the safety filter. Soften the wording, or add characters manually.",
        )
    except Exception as e:
        print(f"[storyboard] cast extract failed: {e}")
        # Recoverable UX path — not a 500 (avoids Sentry noise for LLM flakiness).
        raise HTTPException(422, "Could not extract characters. Add them manually.")
    return {"cast": cast, "visual_style": style_id}


@app.post("/api/storyboard/cast/generate-look")
def generate_storyboard_cast_look(
    req: StoryboardLookRequest,
    admin: dict = Depends(require_user),
):
    """Generate portrait (+ optional sheet) for one cast member — Cast studio dopamine."""
    from core.storyboard_pack import (
        generate_character_portrait,
        generate_character_sheet,
        normalize_cast,
        resolve_visual_style,
    )
    from webapp.database import get_user_storyboard_settings, set_user_storyboard_settings

    cid = (req.id or "").strip().lower()
    name = (req.name or cid).strip() or cid
    if not cid and not name:
        raise HTTPException(400, "Character name required.")
    if not cid:
        from core.storyboard_pack import _cast_id_from_name
        cid = _cast_id_from_name(name)
    look = (req.look_prompt or "").strip() or f"consistent animated character named {name}"
    style_id, _, _ = resolve_visual_style(req.visual_style or "")

    out_dir = OUTPUT_DIR / "storyboard_cast" / str(admin["id"]) / cid
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = int(time.time())

    try:
        portrait_local = generate_character_portrait(
            name=name,
            look_prompt=look,
            out_path=out_dir / f"portrait_{stamp}.png",
            visual_style=style_id,
        )
        portrait_path, portrait_url = _stage_user_media(
            portrait_local, admin["id"], f"cast_{cid}_portrait", "image/png",
        )
        sheet_path, sheet_url = "", ""
        if req.make_sheet:
            sheet_local = generate_character_sheet(
                name=name,
                look_prompt=look,
                out_path=out_dir / f"sheet_{stamp}.png",
                portrait_path=portrait_local,
                visual_style=style_id,
            )
            sheet_path, sheet_url = _stage_user_media(
                sheet_local, admin["id"], f"cast_{cid}_sheet", "image/png",
            )
    except Exception as e:
        status = _provider_http_status(e)
        detail = str(e)
        if status == 503 and (
            "parse upstream" in detail.lower()
            or "invalid character" in detail.lower()
            or "busy" in detail.lower()
            or "rate limit" in detail.lower()
        ):
            detail = "Image provider is busy. Please try again in a moment."
        raise HTTPException(status, f"Look generation failed: {detail}")

    settings = get_user_storyboard_settings(int(admin["id"]))
    cast = normalize_cast(settings.get("cast") or [])
    for row in cast:
        if row.get("id") == cid:
            row["name"] = name
            row["look_prompt"] = look
            row["portrait_url"] = portrait_url
            row["portrait_path"] = portrait_path
            if sheet_url:
                row["sheet_url"] = sheet_url
                row["sheet_path"] = sheet_path
            row["included"] = True
            break
    else:
        cast.append({
            "id": cid,
            "name": name,
            "included": True,
            "look_prompt": look,
            "portrait_url": portrait_url,
            "sheet_url": sheet_url,
            "portrait_path": portrait_path,
            "sheet_path": sheet_path,
        })
        cast = normalize_cast(cast)
    set_user_storyboard_settings(
        int(admin["id"]),
        cast=cast,
        visual_style=style_id or settings.get("visual_style") or "pixar_lite",
        template=settings.get("template") or "",
    )
    member = next((c for c in cast if c.get("id") == cid), cast[0] if cast else {})
    return {"member": member, "cast": cast, "visual_style": style_id}


    return {"member": member, "cast": cast, "visual_style": style_id}


@app.post("/api/storyboard/thumbnail")
def storyboard_thumbnail(
    title: str = Form(...),
    story: str = Form(""),
    script: str = Form(""),
    moral: str = Form(""),
    visual_style: str = Form(""),
    niche_style: str = Form(""),
    cast_json: str = Form("[]"),
    count: int = Form(2),
    refs: list[UploadFile] = File(default=[]),
    admin: dict = Depends(require_user),
):
    """Story-aware thumbnail: cheap gist + main cast portraits as edit refs."""
    from core.storyboard_pack import (
        normalize_cast,
        resolve_visual_style,
        suggest_storyboard_thumbnail_brief,
    )
    from core.thumbnail_gen import generate_thumbnail_no_refs, generate_thumbnails
    from webapp.storage import fetch_to_local

    title = (title or "").strip()
    if not title:
        raise HTTPException(400, "Add a title first.")
    try:
        cast_raw = json.loads(cast_json or "[]")
    except Exception:
        cast_raw = []
    cast = normalize_cast(cast_raw if isinstance(cast_raw, list) else [])
    style_id, _, _ = resolve_visual_style(visual_style or "")
    n = max(1, min(int(count or 2), 3))

    try:
        brief = suggest_storyboard_thumbnail_brief(
            title=title,
            story=(story or "").strip(),
            script=(script or "").strip(),
            cast=cast,
            visual_style=style_id,
            moral=(moral or "").strip(),
        )
    except Exception as e:
        print(f"[storyboard] thumb brief failed: {e}")
        brief = {
            "style_prompt": (
                f"{niche_style or 'animated story YouTube thumbnail'}. "
                f"Title: {title}. Bold emotional character faces, 16:9."
            ),
            "cast_focus": [],
        }

    style_prompt = " ".join(
        p for p in [
            (brief.get("style_prompt") or "").strip(),
            (niche_style or "").strip(),
        ] if p
    )[:1400]

    # Resolve cast portrait refs (prefer focus names)
    focus = {str(n).strip().lower() for n in (brief.get("cast_focus") or []) if n}
    cache = OUTPUT_DIR / "storyboard_thumb_refs" / str(admin["id"]) / str(int(time.time()))
    cache.mkdir(parents=True, exist_ok=True)
    ref_paths: list[str] = []

    def _want(row: dict) -> bool:
        if not row.get("included", True):
            return False
        if not focus:
            return True
        name = str(row.get("name") or "").strip().lower()
        cid = str(row.get("id") or "").strip().lower()
        return name in focus or cid in focus

    prioritized = [r for r in cast if _want(r)] + [r for r in cast if not _want(r)]
    for row in prioritized:
        if len(ref_paths) >= 2:
            break
        for key in ("portrait_path", "portrait_url", "sheet_path", "sheet_url"):
            raw = (row.get(key) or "").strip()
            if not raw:
                continue
            try:
                if raw.startswith("http"):
                    local = fetch_to_local(raw, cache)
                elif Path(raw).is_file():
                    local = raw
                else:
                    continue
                if local and Path(local).is_file():
                    ref_paths.append(local)
                    break
            except Exception as e:
                print(f"[storyboard] thumb cast ref skip: {e}")

    # Optional channel/user refs (cap total 3)
    for ref in refs or []:
        if len(ref_paths) >= 3:
            break
        try:
            dest = cache / f"user_{int(time.time())}_{ref.filename or 'ref.png'}"
            with open(dest, "wb") as f:
                f.write(ref.file.read())
            if dest.is_file() and dest.stat().st_size > 100:
                ref_paths.append(str(dest))
        except Exception as e:
            print(f"[storyboard] user thumb ref failed: {e}")

    out_dir = str(OUTPUT_DIR / "thumbnails" / str(admin["id"]) / str(int(time.time())))
    try:
        if ref_paths:
            paths = generate_thumbnails(
                title,
                ref_paths,
                style_prompt,
                "",
                n,
                out_dir,
            )
        else:
            paths = generate_thumbnail_no_refs(
                title,
                style_prompt,
                "",
                out_dir,
                n,
            )
        if not paths:
            raise ValueError("No thumbnails generated")
        staged_paths, urls = [], []
        for i, p in enumerate(paths[:n]):
            sp, su = _stage_user_media(p, admin["id"], f"sb_thumb_{i}", "image/png")
            staged_paths.append(sp)
            urls.append(su)
        return {
            "thumbnails": urls,
            "paths": staged_paths,
            "brief": {
                "hook": brief.get("hook"),
                "emotion": brief.get("emotion"),
                "cast_focus": brief.get("cast_focus"),
                "composition": brief.get("composition"),
            },
            "visual_style": style_id,
        }
    except Exception as e:
        raise HTTPException(_provider_http_status(e), f"Thumbnail generation failed: {e}")


@app.post("/api/storyboard/suggest-morals")
def storyboard_suggest_morals(
    req: StoryboardSuggestMoralsRequest,
    admin: dict = Depends(require_user),
):
    """Optional takeaway suggestions from the user's story."""
    story = (req.story or "").strip()
    if not story:
        raise HTTPException(400, "Describe the story first, then suggest takeaways.")
    try:
        from core.storyboard_pack import suggest_morals_from_story
        morals = suggest_morals_from_story(story, template=(req.template or "").strip())
    except Exception as e:
        print(f"[storyboard] suggest-morals failed: {e}")
        raise HTTPException(500, "Could not suggest takeaways. Try writing one yourself.")
    return {"morals": morals}


@app.post("/api/storyboard/jobs")
def start_storyboard_job(req: StoryboardJobRequest, admin: dict = Depends(require_active_plan)):
    """Queue a storyboard pack build (credits for paying users; trial packs free but capped)."""
    title = (req.title or "").strip()
    story = (req.story or req.topic or "").strip()
    topic = story  # keep topic for older cook workers
    script = (req.script or "").strip()
    moral = (req.moral or "").strip()
    dialogue_mode = (req.dialogue_mode or "generate").strip().lower()
    if dialogue_mode not in ("generate", "paste"):
        dialogue_mode = "paste" if script else "generate"
    mistake_by = (req.mistake_by or "").strip()
    from core.storyboard_pack import normalize_cast, resolve_visual_style
    style_id, _, _ = resolve_visual_style(req.visual_style or "")
    template = (req.template or "").strip()

    cast_rows: list[dict] = []
    for m in req.cast or []:
        cast_rows.append({
            "id": (m.id or "").strip().lower(),
            "name": (m.name or m.id or "").strip(),
            "included": bool(m.included),
            "look_prompt": (m.look_prompt or "").strip(),
            "portrait_url": (m.portrait_url or "").strip(),
            "sheet_url": (m.sheet_url or "").strip(),
            "portrait_path": (m.portrait_path or "").strip(),
            "sheet_path": (m.sheet_path or "").strip(),
        })
    cast_rows = normalize_cast(cast_rows)
    has_look = any(
        c.get("included") and (c.get("portrait_url") or c.get("portrait_path") or c.get("sheet_url"))
        for c in cast_rows
    )
    if not has_look:
        raise HTTPException(
            400,
            "Generate at least one character look in Cast studio before packing.",
        )

    if not title:
        raise HTTPException(400, "Add a title for this video.")
    if dialogue_mode == "paste":
        if not script:
            raise HTTPException(400, "Paste your script, or switch to “Write dialogue for me”.")
    else:
        if not story:
            raise HTTPException(400, "Describe what happens in this story.")

    if not story and not script:
        raise HTTPException(400, "Describe the story you want to make, or paste a script.")

    thumb_path = (req.thumbnail_path or "").strip()
    if thumb_path:
        _safe_user_path(thumb_path, "thumbnail")

    is_admin = _is_admin_email(admin.get("email", ""))
    plan = (admin.get("plan") or "free").strip()
    is_paid = plans.is_paid_plan(plan)
    is_trial = plans.is_trial_plan(plan)
    paid_max = float(getattr(config, "STORYBOARD_PACK_MAX_MINUTES", 25) or 25)
    trial_max = float(getattr(config, "STORYBOARD_TRIAL_PACK_MAX_MINUTES", 8) or 8)
    trial_limit = int(getattr(config, "STORYBOARD_TRIAL_PACK_LIMIT", 2) or 2)

    try:
        mins = float(req.target_minutes or 8)
    except (TypeError, ValueError):
        mins = 8.0

    pack_mode = (req.pack_mode or "full").strip().lower()
    if pack_mode not in ("preview", "full"):
        pack_mode = "full"
    # Preview always targets ~1 minute of scenes
    if pack_mode == "preview":
        mins = min(mins, 1.2)

    from core.storyboard_pack import clamp_minutes
    if is_trial and not is_admin and mins > trial_max + 0.05:
        raise HTTPException(
            402,
            f"Trial packs are limited to {trial_max:.0f} minutes. "
            "Start your plan to unlock longer storyboards.",
        )
    mins = clamp_minutes(
        mins,
        is_admin=is_admin,
        is_paid=is_paid,
        paid_max=paid_max,
        free_max=trial_max,
    )
    if not is_admin and not is_paid and mins > trial_max + 0.05:
        raise HTTPException(
            402,
            f"Packs over {trial_max:.0f} minutes require a paid plan.",
        )
    if mins > paid_max + 0.05:
        raise HTTPException(400, f"Max pack length is {paid_max:.0f} minutes.")

    if is_trial and not is_admin:
        used = count_user_storyboard_packs(int(admin["id"]))
        if used >= trial_limit:
            raise HTTPException(
                402,
                f"Trial includes {trial_limit} storyboard packs. "
                "Start your plan to generate more.",
            )

    parent_job_id = (req.parent_job_id or "").strip()
    if parent_job_id:
        if pack_mode != "full":
            raise HTTPException(400, "Continue-from-preview only applies to a full pack.")
        parent = get_cook_job(parent_job_id)
        if not parent or parent.get("user_id") != admin["id"]:
            raise HTTPException(404, "Preview pack not found.")
        if (parent.get("recipe") or "") != "storyboard_pack":
            raise HTTPException(400, "Can only continue from a storyboard preview pack.")
        try:
            parent_req = json.loads(parent.get("request_json") or "{}")
        except Exception:
            parent_req = {}
        if (parent_req.get("pack_mode") or "").strip().lower() != "preview":
            raise HTTPException(400, "That pack was not a first-minute preview.")
        if (parent.get("status") or "") != "complete":
            raise HTTPException(400, "Wait until the preview pack finishes before continuing.")

    credit_cost = 0 if is_admin else _storyboard_pack_credit_cost(
        mins, pack_mode=pack_mode, is_trial=is_trial and not is_paid,
    )
    credit_deducted = False
    if credit_cost > 0:
        if not deduct_credits(admin["id"], credit_cost):
            have = int(admin.get("credits") or 0)
            raise HTTPException(
                402,
                f"Need {credit_cost} credit{'s' if credit_cost != 1 else ''} for this pack. "
                f"You have {have}. Top up or upgrade to continue.",
            )
        credit_deducted = True

    job_id = str(uuid.uuid4())
    req_payload = {
        "recipe": "storyboard_pack",
        "title": title or (story[:80] if story else "Storyboard Pack"),
        "topic": topic,
        "story": story,
        "moral": moral,
        "cast": cast_rows,
        "mistake_by": mistake_by,
        "dialogue_mode": dialogue_mode,
        "script": script if dialogue_mode == "paste" else (script or ""),
        "target_minutes": mins,
        "thumbnail_path": thumb_path,
        "pack_mode": pack_mode,
        "parent_job_id": parent_job_id,
        "visual_style": style_id,
        "template": template,
        "is_admin": is_admin,
        "is_paid": is_paid,
        "credits_charged": credit_cost,
        "notify_email": admin.get("email") or "",
    }

    try:
        create_cook_job(
            job_id=job_id,
            user_id=admin["id"],
            recipe="storyboard_pack",
            title=req_payload["title"],
            request_json=json.dumps(req_payload),
            credit_deducted=credit_deducted,
            lite_mode=is_trial and not is_admin,
            status="web_queued" if COOK_ON_WEB else "queued",
        )
    except Exception as e:
        print(f"[storyboard] create_cook_job failed: {e}")
        if credit_deducted:
            try:
                add_credits(admin["id"], credit_cost)
            except Exception:
                pass
        raise HTTPException(500, "Could not queue storyboard pack.")

    job = {
        "status": "queued",
        "progress": [{"time": time.time(), "message": (
            "Queued first-minute preview…" if pack_mode == "preview" else "Queued storyboard pack…"
        ), "phase": "queued"}],
        "result": None,
        "request": req_payload,
        "user_id": admin["id"],
        "credit_deducted": credit_deducted,
        "lite_mode": is_trial and not is_admin,
        "error": "",
        "created_at": time.time(),
    }
    _jobs[job_id] = job

    if COOK_ON_WEB:
        job_queue.enqueue(job_id)
    else:
        if COOK_ON_FLY:
            try:
                from webapp.fly_bridge import spawn_cook as fly_spawn
                if fly_spawn(job_id):
                    job["progress"].append({
                        "time": time.time(),
                        "message": "Starting your cook…",
                        "phase": "queued",
                    })
                else:
                    print(f"[storyboard] Fly spawn failed for {job_id}")
            except Exception as e:
                print(f"[storyboard] Fly bridge error: {e}")
        try:
            update_cook_job(job_id, progress_json=json.dumps(job["progress"]), status="queued")
        except Exception:
            pass

    track(admin["id"], "storyboard_pack_queued", {
        "job_id": job_id,
        "target_minutes": mins,
        "has_script": bool(script),
        "dialogue_mode": dialogue_mode,
        "pack_mode": pack_mode,
        "credits": credit_cost,
        "is_trial": is_trial,
        "cook_on_fly": bool(COOK_ON_FLY),
        "cook_on_web": bool(COOK_ON_WEB),
        "has_thumbnail": bool(req_payload.get("thumbnail_path")),
    })
    return {
        "job_id": job_id,
        "status": "queued",
        "target_minutes": mins,
        "title": req_payload["title"],
        "credits_charged": credit_cost,
        "pack_mode": pack_mode,
    }


@app.get("/api/storyboard/jobs/active")
def list_active_storyboard_pack_jobs(user: dict = Depends(require_user)):
    """In-flight stills packs for the signed-in user (close-tab / refresh resume)."""
    jobs = list_user_active_storyboard_packs(int(user["id"]))
    out = []
    for j in jobs:
        progress = j.get("progress") or []
        last = ""
        if isinstance(progress, list) and progress:
            last_item = progress[-1]
            if isinstance(last_item, dict):
                last = last_item.get("message") or ""
            else:
                last = str(last_item)
        out.append({
            "job_id": j.get("job_id"),
            "status": j.get("status") or "queued",
            "recipe": "storyboard_pack",
            "kind": "storyboard_pack",
            "title": (j.get("title") or "").strip() or "Storyboard pack",
            "last_message": last,
            "beat_count": int(j.get("beat_count") or 0),
            "stills_ready": int(j.get("stills_ready") or 0),
            "pack_mode": j.get("pack_mode") or "full",
            "target_minutes": j.get("target_minutes"),
            "created_at": j.get("created_at"),
            "started_at": j.get("started_at"),
        })
    return {"jobs": out, "count": len(out)}


@app.get("/api/storyboard/jobs/{job_id}")
def get_storyboard_job(job_id: str, admin: dict = Depends(require_active_plan)):
    job = _jobs.get(job_id)
    if job:
        if job.get("user_id") != admin["id"] and not _is_admin_email(admin.get("email", "")):
            raise HTTPException(403, "Access denied")
        _refresh_job_from_db(job_id, job)
    else:
        row = get_cook_job(job_id)
        if not row:
            raise HTTPException(404, "Job not found.")
        if row.get("user_id") != admin["id"] and not _is_admin_email(admin.get("email", "")):
            raise HTTPException(403, "Access denied")
        recipe = (row.get("recipe") or "")
        if recipe not in ("storyboard_pack", "storyboard_assemble", "storyboard_animate"):
            raise HTTPException(404, "Not a storyboard job.")
        job = hydrate_job_from_row(row)
        _jobs[job_id] = job

    result = job.get("result") if isinstance(job.get("result"), dict) else {}
    kind = result.get("kind") or ((job.get("request") or {}).get("recipe") or "storyboard_pack")
    return {
        "job_id": job_id,
        "status": job.get("status") or "queued",
        "progress": list(job.get("progress") or [])[-40:],
        "error": job.get("error") or "",
        "kind": kind,
        "zip_ready": bool(result.get("zip_url") or result.get("zip_path") or result.get("zip_ready")),
        "zip_url": result.get("zip_url") or "",
        "video_ready": bool(result.get("video_url") or result.get("video_path") or result.get("video_ready")),
        "video_url": result.get("video_url") or "",
        "match_report": result.get("match_report") or [],
        "title": result.get("title") or (job.get("request") or {}).get("title") or "",
        "beat_count": result.get("beat_count") or len(result.get("beats") or []),
        "target_minutes": result.get("target_minutes") or 0,
        "duration_sec": result.get("duration_sec") or 0,
        "caption_count": result.get("caption_count") or 0,
        "beats": result.get("beats") or [],
        "pack_mode": result.get("pack_mode") or (job.get("request") or {}).get("pack_mode") or "full",
        "parent_job_id": result.get("parent_job_id") or (job.get("request") or {}).get("parent_job_id") or "",
    }


@app.post("/api/storyboard/jobs/{job_id}/regen-beat")
def regen_storyboard_beat(
    job_id: str,
    req: StoryboardRegenBeatRequest,
    admin: dict = Depends(require_active_plan),
):
    """Regenerate one weak still; updates live board + re-zips when pack_dir exists."""
    job = _jobs.get(job_id)
    if not job:
        row = get_cook_job(job_id)
        if not row:
            raise HTTPException(404, "Job not found.")
        job = hydrate_job_from_row(row)
        _jobs[job_id] = job
    else:
        _refresh_job_from_db(job_id, job)

    if job.get("user_id") != admin["id"] and not _is_admin_email(admin.get("email", "")):
        raise HTTPException(403, "Access denied")
    if (job.get("request") or {}).get("recipe") != "storyboard_pack" and (
        get_cook_job(job_id) or {}
    ).get("recipe") not in ("storyboard_pack", None):
        pass

    result = job.get("result") if isinstance(job.get("result"), dict) else {}
    beats = list(result.get("beats") or [])
    target = None
    for b in beats:
        if int(b.get("index") or 0) == int(req.index):
            target = b
            break
    if not target:
        raise HTTPException(404, f"Beat {req.index} not found on this job.")

    cast = (job.get("request") or {}).get("cast") or []
    # Prefer live Cast studio settings — job cast often has Fly-local paths that
    # don't exist on the web dyno; settings keep portrait_url/sheet_url.
    try:
        from webapp.database import get_user_storyboard_settings
        settings = get_user_storyboard_settings(int(admin["id"]))
        live_cast = settings.get("cast") if isinstance(settings.get("cast"), list) else []
        if live_cast:
            cast = live_cast
        settings_style = (settings.get("visual_style") or "").strip()
    except Exception:
        settings_style = ""
    visual_style = (
        (req.visual_style or "").strip()
        or ((job.get("request") or {}).get("visual_style") or "").strip()
        or settings_style
        or "pixar_lite"
    )
    # Neighbor stills as style anchors so recreate matches the rest of the board.
    style_anchors: list[str] = []
    for b in beats:
        if int(b.get("index") or 0) == int(req.index):
            continue
        u = (b.get("image_url") or "").strip()
        if u.startswith("http"):
            style_anchors.append(u)
        if len(style_anchors) >= 2:
            break
    from core.storyboard_pack import Beat, regenerate_beat_still, zip_pack
    from webapp import storage as _storage

    out_dir = OUTPUT_DIR / "storyboard_regen" / job_id
    out_dir.mkdir(parents=True, exist_ok=True)
    beat_obj = Beat(
        index=int(target.get("index") or req.index),
        target_sec=float(target.get("target_sec") or 8),
        dialogue=str(target.get("dialogue") or ""),
        image_prompt=str(target.get("image_prompt") or ""),
        i2v_prompt=str(target.get("i2v_prompt") or ""),
        location=str(target.get("location") or ""),
        characters=str(target.get("characters") or ""),
        time_of_day=str(target.get("time_of_day") or ""),
        outfit_continuity=str(target.get("outfit_continuity") or ""),
    )

    try:
        updated = regenerate_beat_still(
            beat_obj,
            out_dir / f"{beat_obj.index:03d}_scene.jpg",
            cast=cast,
            note=(req.note or "").strip(),
            visual_style=visual_style,
            style_anchor_urls=style_anchors,
        )
    except Exception as e:
        raise HTTPException(_provider_http_status(e), f"Regen failed: {e}")
    if not updated.image_path or not Path(updated.image_path).is_file():
        raise HTTPException(500, updated.error or "Regen produced no image")

    url_path, url = _stage_user_media(
        updated.image_path, admin["id"], f"regen_{job_id}_{beat_obj.index}", "image/jpeg",
    )
    target.update({
        "image_url": url,
        "filename": Path(updated.image_path).name,
        "dialogue": updated.dialogue,
        "i2v_prompt": updated.i2v_prompt,
    })
    for i, b in enumerate(beats):
        if int(b.get("index") or 0) == beat_obj.index:
            beats[i] = target
            break
    result["beats"] = beats
    job["result"] = result

    # Best-effort: replace in pack_dir and rezip
    pack_dir = Path(result.get("pack_dir") or "")
    if pack_dir.is_dir():
        try:
            ext = Path(updated.image_path).suffix or ".jpg"
            dest = pack_dir / f"{beat_obj.index:03d}_scene{ext}"
            dest.write_bytes(Path(updated.image_path).read_bytes())
            zip_local = Path(result.get("zip_path") or (pack_dir.parent / f"{pack_dir.name}.zip"))
            zip_pack(pack_dir, zip_local)
            try:
                zip_url = _storage.store_file(
                    str(zip_local),
                    f"storyboard/{admin['id']}/{int(time.time())}_{job_id}.zip",
                    "application/zip",
                )
                result["zip_url"] = zip_url
                result["zip_path"] = str(zip_local)
            except Exception as up_e:
                print(f"[storyboard] regen zip upload failed: {up_e}")
        except Exception as e:
            print(f"[storyboard] pack_dir regen update failed: {e}")

    job["result"] = result
    try:
        update_cook_job(job_id, result_json=json.dumps(result), heartbeat=True)
    except Exception:
        pass
    return {"beat": target, "beats": beats, "zip_url": result.get("zip_url") or ""}


@app.get("/api/storyboard/jobs/{job_id}/download")
def download_storyboard_job(job_id: str, admin: dict = Depends(require_active_plan)):
    job = _jobs.get(job_id)
    if not job:
        row = get_cook_job(job_id)
        if not row:
            raise HTTPException(404, "Job not found.")
        job = hydrate_job_from_row(row)
        _jobs[job_id] = job
    else:
        _refresh_job_from_db(job_id, job)

    if job.get("user_id") != admin["id"] and not _is_admin_email(admin.get("email", "")):
        raise HTTPException(403, "Access denied")

    result = job.get("result") if isinstance(job.get("result"), dict) else {}
    # Assemble MP4
    video_url = (result.get("video_url") or "").strip()
    if video_url.startswith("http://") or video_url.startswith("https://"):
        return RedirectResponse(video_url)
    video_path = Path(result.get("video_path") or result.get("output_path") or "")
    if video_path.is_file() and video_path.suffix.lower() in (".mp4", ".mov", ".webm", ".mkv"):
        return FileResponse(
            str(video_path),
            media_type="video/mp4",
            filename=video_path.name,
        )
    if video_url.startswith("/api/files/"):
        return RedirectResponse(video_url)

    zip_url = (result.get("zip_url") or "").strip()
    if zip_url.startswith("http://") or zip_url.startswith("https://"):
        return RedirectResponse(zip_url)
    zip_path = Path(result.get("zip_path") or "")
    if zip_path.is_file():
        return FileResponse(
            str(zip_path),
            media_type="application/zip",
            filename=zip_path.name,
        )
    if zip_url.startswith("/api/files/"):
        return RedirectResponse(zip_url)
    raise HTTPException(404, "Download not ready yet.")


def _storyboard_pack_job_or_404(job_id: str, admin: dict) -> dict:
    job = _jobs.get(job_id)
    if not job:
        row = get_cook_job(job_id)
        if not row:
            raise HTTPException(404, "Job not found.")
        job = hydrate_job_from_row(row)
        _jobs[job_id] = job
    else:
        _refresh_job_from_db(job_id, job)
    if job.get("user_id") != admin["id"] and not _is_admin_email(admin.get("email", "")):
        raise HTTPException(403, "Access denied")
    recipe = ((job.get("request") or {}).get("recipe") or "").strip()
    row_recipe = (get_cook_job(job_id) or {}).get("recipe") or ""
    if recipe not in ("storyboard_pack", "") and row_recipe not in ("storyboard_pack", ""):
        # allow if result kind is pack
        kind = ((job.get("result") or {}) if isinstance(job.get("result"), dict) else {}).get("kind")
        if kind != "storyboard_pack":
            raise HTTPException(400, "Assemble requires a completed Storyboard Pack job.")
    return job


def _storyboard_beat_has_still(beat: dict) -> bool:
    if not isinstance(beat, dict):
        return False
    return bool(
        (beat.get("image_url") or beat.get("image_path")
         or beat.get("still_url") or beat.get("still_path") or "").strip()
    )


def _require_storyboard_stills_ready(
    job: dict,
    *,
    beat_from: int | None = None,
    beat_to: int | None = None,
) -> list:
    """
    Selected contiguous scenes must have stills.
    Full-board cook (no range) also requires the pack job to be finished.
    """
    result = job.get("result") if isinstance(job.get("result"), dict) else {}
    ranged = beat_from is not None and beat_to is not None
    if not ranged and not (result.get("zip_ready") or job.get("status") == "complete"):
        raise HTTPException(400, "Wait until every scene still is ready before cooking.")
    from core.storyboard_assemble import load_pack_beats
    pack_dir = Path(result.get("pack_dir") or "")
    beats = load_pack_beats(
        pack_dir=pack_dir if pack_dir.is_dir() else None,
        beats=result.get("beats") or [],
    )
    if not beats:
        raise HTTPException(400, "No scenes in this pack to cook.")
    beats = sorted(beats, key=lambda b: int(b.get("index") or 0))
    if ranged:
        lo, hi = (beat_from, beat_to) if beat_from <= beat_to else (beat_to, beat_from)
        sliced = [b for b in beats if lo <= int(b.get("index") or 0) <= hi]
        if not sliced:
            raise HTTPException(400, "That scene stretch isn’t in this storyboard.")
        present = {int(b.get("index") or 0) for b in sliced}
        gaps = [i for i in range(lo, hi + 1) if i not in present]
        if gaps:
            raise HTTPException(
                400,
                "That stretch has gaps in the storyboard. Pick a continuous run of scenes.",
            )
        beats = sliced
    missing = [
        str(int(b.get("index") or 0)).zfill(3)
        for b in beats if not _storyboard_beat_has_still(b)
    ]
    if missing:
        label = ", ".join(missing[:8])
        more = f" (+{len(missing) - 8} more)" if len(missing) > 8 else ""
        raise HTTPException(
            400,
            f"Still waiting on scene{'s' if len(missing) != 1 else ''} {label}{more}.",
        )
    return beats


def _save_assemble_uploads(
    files: list[UploadFile],
    dest_dir: Path,
) -> list[Path]:
    dest_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    for f in files or []:
        name = Path(f.filename or "clip.bin").name
        dest = dest_dir / name
        with open(dest, "wb") as out:
            shutil.copyfileobj(f.file, out, 1 << 20)          # a zip of clips can be large: copied, never held whole
        if dest.is_file() and dest.stat().st_size > 100:
            saved.append(dest)
    return saved


@app.post("/api/storyboard/jobs/{job_id}/assemble/match")
def match_storyboard_assemble(
    job_id: str,
    clips: list[UploadFile] = File(default=[]),
    admin: dict = Depends(require_active_plan),
):
    """Upload I2V clips (or a zip) and preview filename/pHash matching — no stitch yet."""
    from core.storyboard_assemble import (
        extract_clips_from_uploads,
        load_pack_beats,
        match_clips_to_beats,
        parse_clip_index,
    )

    job = _storyboard_pack_job_or_404(job_id, admin)
    result = job.get("result") if isinstance(job.get("result"), dict) else {}
    if not (result.get("zip_ready") or result.get("beats") or job.get("status") == "complete"):
        raise HTTPException(400, "Finish the storyboard pack first, then assemble.")

    stamp = int(time.time())
    stage = OUTPUT_DIR / "storyboard_assemble_uploads" / str(admin["id"]) / f"{job_id}_{stamp}"
    saved = _save_assemble_uploads(clips, stage)
    if not saved:
        raise HTTPException(400, "Upload at least one .mp4/.webm/.mov clip or a zip of clips.")

    ready_dir = stage / "clips"
    clip_paths = extract_clips_from_uploads(saved, ready_dir)
    if not clip_paths:
        raise HTTPException(400, "No video clips found in the upload.")

    pack_dir = Path(result.get("pack_dir") or "")
    if not pack_dir.is_dir():
        pack_dir = None
    beats = load_pack_beats(pack_dir=pack_dir, beats=result.get("beats") or [])
    matched = match_clips_to_beats(
        clip_paths, beats, pack_dir=pack_dir, work_dir=stage / "match",
    )
    # Also surface unmatched uploads for the UI
    matched_names = {Path(m["clip"]).name for m in matched}
    unmatched = [
        {
            "filename": c.name,
            "guess_index": parse_clip_index(c.name),
        }
        for c in clip_paths
        if c.name not in matched_names
    ]
    # Persist staging id for assemble start. Assemble may reach the other web container, so the matched clips go to
    # private storage with a record of the match (webapp/storyboard_staging.py); staging.json stays as this
    # container's own quick path.
    staging_id = f"{job_id}_{stamp}"
    meta_path = stage / "staging.json"
    meta_path.write_text(json.dumps({
        "staging_id": staging_id,
        "clips_dir": str(ready_dir),
        "parent_job_id": job_id,
        "user_id": admin["id"],
        "match_report": matched,
    }), encoding="utf-8")
    try:
        _sb_staging.save(admin["id"], staging_id, job_id, ready_dir, matched)
    except Exception as e:
        print(f"[sb-assemble] staging save failed for {staging_id}: {e}")
        raise HTTPException(503, "Couldn't save your matched clips. Try Match again in a moment.")

    return {
        "staging_id": staging_id,
        "matched": [
            {
                "index": m["index"],
                "filename": Path(m["clip"]).name,
                "method": m.get("method"),
                "confidence": m.get("confidence"),
                "dialogue": (m.get("dialogue") or "")[:120],
            }
            for m in matched
        ],
        "unmatched": unmatched,
        "beat_count": len(beats),
        "matched_count": len(matched),
    }


@app.post("/api/storyboard/jobs/{job_id}/assemble")
def start_storyboard_assemble(
    job_id: str,
    staging_id: str = Form(""),
    burn_captions: str = Form("1"),
    add_music: str = Form("1"),
    notify_email: str = Form(""),
    clips: list[UploadFile] = File(default=[]),
    admin: dict = Depends(require_active_plan),
):
    """Start assemble cook from a prior match staging_id and/or fresh clip uploads."""
    from core.storyboard_assemble import extract_clips_from_uploads, load_pack_beats

    job = _storyboard_pack_job_or_404(job_id, admin)
    result = job.get("result") if isinstance(job.get("result"), dict) else {}
    _require_storyboard_stills_ready(job)

    clips_dir: Path | None = None
    clips_zip_url = ""
    clip_count = 0
    sid = (staging_id or "").strip()
    if sid:
        # The match step makes "<job id>_<stamp>"; anything else (a "../<another account>/..." path) is refused, so
        # one account can never assemble another's clips.
        own = OUTPUT_DIR / "storyboard_assemble_uploads" / str(admin["id"])
        if not _sb_staging.valid_id(sid):
            raise HTTPException(400, "That match isn't valid. Run Match again, then assemble.")
        # The match's record: found whichever web container made it, only ever this account's own.
        record = _sb_staging.load(admin["id"], sid)
        if record and record.get("parent_job_id") != job_id:
            raise HTTPException(400, "That match is for another storyboard. Run Match again, then assemble.")
        if record and record.get("clips_key"):
            clips_zip_url = _sb_staging.clips_link(record)
            clip_count = int(record.get("clip_count") or 0)
        stage = own / sid
        meta_path = stage / "staging.json"
        if meta_path.resolve().is_relative_to(own.resolve()) and meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                cand = Path(meta.get("clips_dir") or "")
                if cand.is_dir():
                    clips_dir = cand
            except Exception:
                pass

    if clips:
        stamp = int(time.time())
        stage = OUTPUT_DIR / "storyboard_assemble_uploads" / str(admin["id"]) / f"{job_id}_{stamp}"
        saved = _save_assemble_uploads(clips, stage)
        ready = extract_clips_from_uploads(saved, stage / "clips")
        if ready:
            clips_dir = stage / "clips"
            sid = f"{job_id}_{stamp}"
            clips_zip_url = ""                                  # these new clips are bundled below

    if not clips_zip_url and (not clips_dir or not clips_dir.is_dir() or not any(clips_dir.iterdir())):
        raise HTTPException(
            400,
            "Upload your I2V clips (or run Match first), then assemble.",
        )

    _enforce_user_cook_slot(admin)

    # Clips uploaded here (or a match made before match records): zip + upload them privately so Fly cooks can fetch
    # them (local paths die with the web container) through a presigned link.
    if not clips_zip_url:
        clips_zip_local = clips_dir.parent / "clips_bundle.zip"
        try:
            clip_count = _sb_staging.bundle(clips_dir, clips_zip_local)
            if clips_zip_local.is_file() and clips_zip_local.stat().st_size > 200:
                clips_zip_url = storage.presigned_get_url(storage.store_private_file(
                    str(clips_zip_local),
                    f"storyboard/{admin['id']}/assemble_clips_{int(time.time())}_{job_id}.zip",
                    "application/zip",
                ), expires=_sb_staging.LINK_SECONDS)
        except Exception as e:
            print(f"[sb-assemble] clips zip upload failed: {e}")
            if not COOK_ON_WEB:
                raise HTTPException(
                    500,
                    "Could not stage clips for assemble. Check storage and try again.",
                )

    pack_dir = Path(result.get("pack_dir") or "")
    if not pack_dir.is_dir():
        pack_dir_s = ""
    else:
        pack_dir_s = str(pack_dir)

    beats = load_pack_beats(
        pack_dir=Path(pack_dir_s) if pack_dir_s else None,
        beats=result.get("beats") or [],
    )
    title = (
        (result.get("title") or "")
        or ((job.get("request") or {}).get("title") or "")
        or "Storyboard"
    ).strip()

    assemble_id = str(uuid.uuid4())
    req_payload = {
        "recipe": "storyboard_assemble",
        "parent_job_id": job_id,
        "title": title,
        "clips_dir": str(clips_dir) if clips_dir else "",
        "clips_zip_url": clips_zip_url or "",
        "pack_dir": pack_dir_s,
        "beats": beats,
        "burn_captions": (burn_captions or "1").strip() not in ("0", "false", "no"),
        "add_music": (add_music or "1").strip() not in ("0", "false", "no"),
        "staging_id": sid,
        "credits_charged": 0,
        "is_admin": True,
        "notify_email": (notify_email or "").strip() or (admin.get("email") or ""),
    }
    try:
        create_cook_job(
            job_id=assemble_id,
            user_id=admin["id"],
            recipe="storyboard_assemble",
            title=f"Assemble · {title}"[:120],
            request_json=json.dumps(req_payload),
            credit_deducted=False,
            lite_mode=False,
            status="web_queued" if COOK_ON_WEB else "queued",
        )
    except Exception as e:
        print(f"[sb-assemble] create_cook_job failed: {e}")
        raise HTTPException(500, "Could not queue assemble.")

    ajob = {
        "status": "queued",
        "progress": [{"time": time.time(), "message": "Queued. Cooking soon…", "phase": "queued"}],
        "result": None,
        "request": req_payload,
        "user_id": admin["id"],
        "credit_deducted": False,
        "lite_mode": False,
        "error": "",
        "created_at": time.time(),
    }
    _jobs[assemble_id] = ajob

    if COOK_ON_WEB:
        job_queue.enqueue(assemble_id)
    else:
        if COOK_ON_FLY:
            try:
                from webapp.fly_bridge import spawn_cook as fly_spawn
                if fly_spawn(assemble_id):
                    ajob["progress"].append({
                        "time": time.time(),
                        "message": "Starting your cook…",
                        "phase": "queued",
                    })
                else:
                    print(f"[sb-assemble] Fly spawn failed for {assemble_id}")
            except Exception as e:
                print(f"[sb-assemble] Fly bridge error: {e}")
        try:
            update_cook_job(assemble_id, progress_json=json.dumps(ajob["progress"]), status="queued")
        except Exception:
            pass

    track(admin["id"], "storyboard_assemble_queued", {
        "job_id": assemble_id,
        "parent_job_id": job_id,
        "clip_count": clip_count,
    })
    return {
        "job_id": assemble_id,
        "parent_job_id": job_id,
        "status": "queued",
        "staging_id": sid,
    }


def _storyboard_pack_credit_cost(
    target_minutes: float,
    *,
    pack_mode: str = "full",
    is_trial: bool = False,
) -> int:
    """Credits for a stills pack. Trial packs are free (quota-limited)."""
    from webapp.storyboard_billing import pack_credit_cost
    return pack_credit_cost(
        target_minutes,
        pack_mode=pack_mode,
        is_trial=is_trial,
        credits_per_2_min=int(getattr(config, "STORYBOARD_PACK_CREDITS_PER_2_MIN", 1) or 1),
        credits_min=int(getattr(config, "STORYBOARD_PACK_CREDITS_MIN", 1) or 1),
    )


def _storyboard_animate_credit_cost(target_minutes: float, *, byok: bool = False) -> int:
    """Credits for on-site Seedance cook. Flat charge preferred (default 12)."""
    from webapp.storyboard_billing import animate_credit_cost
    return animate_credit_cost(
        target_minutes,
        byok=byok,
        flat=int(getattr(config, "STORYBOARD_ANIMATE_CREDITS_FLAT", 12) or 0),
        per_min=float(getattr(config, "STORYBOARD_ANIMATE_CREDITS_PER_MIN", 0) or 0),
        floor=int(getattr(config, "STORYBOARD_ANIMATE_CREDITS_MIN", 0) or 0),
    )


@app.post("/api/storyboard/jobs/{job_id}/animate")
def start_storyboard_animate(
    job_id: str,
    burn_captions: str = Form("1"),
    add_music: str = Form("1"),
    notify_email: str = Form(""),
    beat_from: str = Form(""),
    beat_to: str = Form(""),
    admin: dict = Depends(require_active_plan),
):
    """Queue on-site Seedance I2V + assemble cook from a finished pack."""
    from webapp.database import get_user_atlas_key, deduct_credits

    is_admin = _is_admin_email(admin.get("email", ""))
    plan = (admin.get("plan") or "free").strip()
    is_paid = plans.is_paid_plan(plan)
    if not is_admin and not is_paid:
        raise HTTPException(
            402,
            "On-site cook is for paid plans. Start your plan to animate your storyboard.",
        )

    job = _storyboard_pack_job_or_404(job_id, admin)
    result = job.get("result") if isinstance(job.get("result"), dict) else {}

    _enforce_user_cook_slot(admin)

    range_from = range_to = None
    bf = (beat_from or "").strip()
    bt = (beat_to or "").strip()
    if bf and bt:
        try:
            range_from = int(bf)
            range_to = int(bt)
        except (TypeError, ValueError):
            raise HTTPException(400, "Scene stretch must be whole scene numbers.")

    beats = _require_storyboard_stills_ready(
        job, beat_from=range_from, beat_to=range_to,
    )
    # Full beat list (for credit scaling / cook-cap messaging)
    from core.storyboard_assemble import (
        load_pack_beats as _load_beats,
        beats_duration_minutes,
        clip_beats_to_max_minutes,
    )
    _pack = Path((result.get("pack_dir") or ""))
    all_beats = _load_beats(
        pack_dir=_pack if _pack.is_dir() else None,
        beats=result.get("beats") or [],
    ) or beats

    cook_cap = float(getattr(config, "STORYBOARD_COOK_MAX_MINUTES", 8) or 8)
    selected_mins = beats_duration_minutes(beats)
    cook_clipped = False
    if range_from is not None:
        # Explicit stretch — must fit under the cook cap (clever multi-pass ok;
        # we just won't run a single on-site cook past the cap).
        if selected_mins > cook_cap + 0.05:
            raise HTTPException(
                400,
                f"On-site cook is limited to {cook_cap:.0f} minutes. "
                f"That stretch is ~{selected_mins:.1f} min. Select fewer scenes.",
            )
    elif selected_mins > cook_cap + 0.05:
        # Full-board cook on a long pack → only the opening window
        beats = clip_beats_to_max_minutes(beats, cook_cap)
        cook_clipped = True
        if not beats:
            raise HTTPException(400, "No scenes available within the cook limit.")
        range_from = int(beats[0].get("index") or 0)
        range_to = int(beats[-1].get("index") or 0)
        selected_mins = beats_duration_minutes(beats)

    pack_dir = Path(result.get("pack_dir") or "")
    pack_dir_s = str(pack_dir) if pack_dir.is_dir() else ""

    title = (
        (result.get("title") or "")
        or ((job.get("request") or {}).get("title") or "")
        or "Storyboard"
    ).strip()
    try:
        target_minutes = float(
            result.get("target_minutes")
            or (job.get("request") or {}).get("target_minutes")
            or 8
        )
    except (TypeError, ValueError):
        target_minutes = 8.0
    pack_mode = str(result.get("pack_mode") or (job.get("request") or {}).get("pack_mode") or "full").lower()
    if pack_mode == "preview":
        target_minutes = min(target_minutes, 1.2)
    # Bill / ETA from the scenes we will actually cook (never above cook cap)
    target_minutes = min(cook_cap, max(0.5, round(selected_mins or target_minutes, 1)))
    if range_from is not None and all_beats and len(beats) < len(all_beats) and not cook_clipped:
        # Manual stretch shorter than pack — keep proportional estimate already in selected_mins
        target_minutes = min(cook_cap, max(0.5, round(selected_mins, 1)))

    byok = False
    try:
        byok = bool(get_user_atlas_key(int(admin["id"])))
    except Exception:
        byok = False
    credit_cost = 0 if is_admin else _storyboard_animate_credit_cost(target_minutes, byok=byok)
    credit_deducted = False
    if credit_cost > 0:
        if not deduct_credits(admin["id"], credit_cost):
            have = int(admin.get("credits") or 0)
            raise HTTPException(
                402,
                f"Need {credit_cost} credit{'s' if credit_cost != 1 else ''} to cook on ChannelRecipe. "
                f"You have {have}. Top up to continue.",
            )
        credit_deducted = True

    animate_id = str(uuid.uuid4())
    req_payload = {
        "recipe": "storyboard_animate",
        "parent_job_id": job_id,
        "title": title,
        "pack_dir": pack_dir_s,
        "beats": beats,
        "beat_from": range_from,
        "beat_to": range_to,
        "burn_captions": (burn_captions or "1").strip() not in ("0", "false", "no"),
        "add_music": (add_music or "1").strip() not in ("0", "false", "no"),
        "credits_charged": credit_cost,
        "is_admin": is_admin,
        "is_paid": is_paid,
        "notify_email": (notify_email or "").strip() or (admin.get("email") or ""),
        "target_minutes": target_minutes,
        "cook_max_minutes": cook_cap,
        "cook_clipped": cook_clipped,
    }
    try:
        stretch = ""
        if range_from is not None and range_to is not None:
            stretch = f" · {min(range_from, range_to):03d}–{max(range_from, range_to):03d}"
            if cook_clipped:
                stretch += f" · first {cook_cap:.0f} min"
        create_cook_job(
            job_id=animate_id,
            user_id=admin["id"],
            recipe="storyboard_animate",
            title=f"Animate · {title}{stretch}"[:120],
            request_json=json.dumps(req_payload),
            credit_deducted=credit_deducted,
            lite_mode=False,
            status="web_queued" if COOK_ON_WEB else "queued",
        )
    except Exception as e:
        if credit_deducted:
            try:
                from webapp.database import refund_credits
                refund_credits(admin["id"], credit_cost)
            except Exception:
                pass
        print(f"[sb-animate] create_cook_job failed: {e}")
        raise HTTPException(500, "Could not queue on-site generate.")

    first_msg = "Queued. Cooking soon…"
    if cook_clipped:
        lo = min(range_from, range_to) if range_from is not None else 0
        hi = max(range_from, range_to) if range_to is not None else 0
        first_msg = (
            f"Queued. Cooking the first ~{target_minutes:.0f} min "
            f"(scenes {lo:03d}–{hi:03d}; on-site cook capped at {cook_cap:.0f} min)…"
        )
    ajob = {
        "status": "queued",
        "progress": [{"time": time.time(), "message": first_msg, "phase": "queued"}],
        "result": None,
        "request": req_payload,
        "user_id": admin["id"],
        "credit_deducted": credit_deducted,
        "lite_mode": False,
        "error": "",
        "created_at": time.time(),
    }
    _jobs[animate_id] = ajob

    if COOK_ON_WEB:
        job_queue.enqueue(animate_id)
    else:
        if COOK_ON_FLY:
            try:
                from webapp.fly_bridge import spawn_cook as fly_spawn
                if fly_spawn(animate_id):
                    ajob["progress"].append({
                        "time": time.time(),
                        "message": "Starting your cook…",
                        "phase": "queued",
                    })
                else:
                    print(f"[sb-animate] Fly spawn failed for {animate_id}")
            except Exception as e:
                print(f"[sb-animate] Fly bridge error: {e}")
        try:
            update_cook_job(animate_id, progress_json=json.dumps(ajob["progress"]), status="queued")
        except Exception:
            pass

    track(admin["id"], "storyboard_animate_queued", {
        "job_id": animate_id,
        "parent_job_id": job_id,
        "beat_count": len(beats),
        "credits": credit_cost,
        "cook_clipped": cook_clipped,
        "target_minutes": target_minutes,
    })
    return {
        "job_id": animate_id,
        "parent_job_id": job_id,
        "status": "queued",
        "credits_charged": credit_cost,
        "beat_count": len(beats),
        "beat_from": range_from,
        "beat_to": range_to,
        "target_minutes": target_minutes,
        "cook_max_minutes": cook_cap,
        "cook_clipped": cook_clipped,
    }


@app.get("/api/storyboard/animate-cost")
def storyboard_animate_cost(
    minutes: float = 8,
    admin: dict = Depends(require_active_plan),
):
    """Preview credit cost for on-site animate (UI blurb)."""
    from webapp.database import get_user_atlas_key
    is_admin = _is_admin_email(admin.get("email", ""))
    plan = (admin.get("plan") or "free").strip()
    is_paid = plans.is_paid_plan(plan)
    is_trial = plans.is_trial_plan(plan)
    byok = False
    try:
        byok = bool(get_user_atlas_key(int(admin["id"])))
    except Exception:
        byok = False
    cook_cap = float(getattr(config, "STORYBOARD_COOK_MAX_MINUTES", 8) or 8)
    mins = min(cook_cap, max(0.5, float(minutes or 8)))
    cost = 0 if is_admin else _storyboard_animate_credit_cost(mins, byok=byok)
    return {
        "credits": cost,
        "byok": byok,
        "minutes": mins,
        "cook_max_minutes": cook_cap,
        "allowed": bool(is_admin or is_paid),
        "is_trial": is_trial and not is_paid,
        "pack_max_minutes": float(getattr(config, "STORYBOARD_PACK_MAX_MINUTES", 25) or 25),
        "trial_pack_max_minutes": float(getattr(config, "STORYBOARD_TRIAL_PACK_MAX_MINUTES", 8) or 8),
        "trial_pack_limit": int(getattr(config, "STORYBOARD_TRIAL_PACK_LIMIT", 2) or 2),
    }


@app.get("/api/storyboard/pack-cost")
def storyboard_pack_cost(
    minutes: float = 8,
    pack_mode: str = "full",
    admin: dict = Depends(require_user),
):
    """Preview credit cost + limits for a stills pack (free users can see trial offer)."""
    is_admin = _is_admin_email(admin.get("email", ""))
    plan = (admin.get("plan") or "free").strip()
    is_paid = plans.is_paid_plan(plan)
    is_trial = plans.is_trial_plan(plan)
    paid_max = float(getattr(config, "STORYBOARD_PACK_MAX_MINUTES", 25) or 25)
    trial_max = float(getattr(config, "STORYBOARD_TRIAL_PACK_MAX_MINUTES", 8) or 8)
    trial_limit = int(getattr(config, "STORYBOARD_TRIAL_PACK_LIMIT", 2) or 2)
    mode = (pack_mode or "full").strip().lower()
    if mode not in ("preview", "full"):
        mode = "full"
    try:
        mins = float(minutes or 8)
    except (TypeError, ValueError):
        mins = 8.0
    if mode == "preview":
        mins = min(mins, 1.2)
    max_allowed = paid_max if (is_admin or is_paid) else trial_max
    mins = min(max_allowed, max(1.0, mins))
    used = 0
    if is_trial and not is_admin:
        try:
            used = count_user_storyboard_packs(int(admin["id"]))
        except Exception:
            used = 0
    cost = 0 if is_admin else _storyboard_pack_credit_cost(
        mins, pack_mode=mode, is_trial=is_trial and not is_paid,
    )
    return {
        "credits": cost,
        "minutes": mins,
        "pack_mode": mode,
        "is_trial": is_trial and not is_paid,
        "is_paid": is_paid or is_admin,
        "requires_trial": not (is_admin or is_paid or is_trial),
        "pack_max_minutes": paid_max,
        "trial_pack_max_minutes": trial_max,
        "trial_pack_limit": trial_limit,
        "trial_packs_used": used,
        "trial_packs_remaining": max(0, trial_limit - used) if (is_trial and not is_admin) else None,
        "cook_allowed": bool(is_admin or is_paid),
        "animate_credits_flat": int(getattr(config, "STORYBOARD_ANIMATE_CREDITS_FLAT", 12) or 12),
    }


@app.post("/api/internal/niche-finder/cron")
def niche_finder_cron(
    req: NicheFinderJobRequest | None = None,
    authorization: str | None = Header(default=None),
):
    """
    Scheduled library refresh (1–2×/day). Auth: Authorization: Bearer <CRON_SECRET>.

    Example:
      curl -X POST https://channelrecipe.com/api/internal/niche-finder/cron \\
        -H "Authorization: Bearer $CRON_SECRET" \\
        -H "Content-Type: application/json" \\
        -d '{}'
    """
    secret = getattr(config, "CRON_SECRET", "") or ""
    if not secret:
        raise HTTPException(503, "CRON_SECRET not configured.")
    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if not token or token != secret:
        raise HTTPException(401, "Invalid cron secret.")
    if not config.YOUTUBE_API_KEY:
        raise HTTPException(400, "YouTube API key not configured.")

    body = req or NicheFinderJobRequest()
    # Empty keywords → today's spontaneous pack (not the full static list).
    kws = list(body.keywords or [])
    job_id = _start_niche_hunt(
        keywords=kws,
        max_per_keyword=0,
        max_channels=body.max_channels if body.max_channels is not None else 0,
        min_recent_avg_views=body.min_recent_avg_views or 0,
        max_subscribers=body.max_subscribers or 150_000,
        scroll_count=body.scroll_count or 80,
        max_video_age_days=body.max_video_age_days or 180,
        discovery_settings=body.model_dump(),
        trigger="cron",
        user_id=None,
    )
    used = kws
    return {
        "job_id": job_id,
        "status": "running",
        "trigger": "cron",
        "keywords": used,
        "keyword_count": len(used),
    }


# ---------------------------------------------------------------------------
# Niche Screener
# ---------------------------------------------------------------------------
@app.post("/api/niche/analyze")
def analyze_niche(req: NicheAnalyzeRequest, user: dict = Depends(require_user)):
    try:
        from core.video_analyzer import analyze_video, NicheAnalysisUnavailable
        profile = analyze_video(req.youtube_url, analyze_minutes=req.minutes)
        profile_dict = {
            "niche_name": profile.niche_name,
            "recipe": profile.recipe,
            "broll_type": profile.broll_type,
            "default_swap_rate": profile.default_swap_rate,
            "visual_style": profile.visual_style,
            "avatar_config": profile.avatar_config,
            "automatable_pct": profile.automatable_pct,
            "sample_queries": profile.sample_queries,
            "notes": profile.notes,
        }
        summary = (
            f"Niche: {profile.niche_name}\n"
            f"Recommended Recipe: {profile.recipe}\n"
            f"B-Roll Type: {profile.broll_type}\n"
            f"Swap Rate: {profile.default_swap_rate}\n"
            f"Automatable: {profile.automatable_pct}%\n"
            f"Notes: {profile.notes}"
        )
        return {"profile": profile_dict, "summary": summary}
    except NicheAnalysisUnavailable as e:
        raise HTTPException(503, str(e)) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except Exception as e:
        err = str(e)
        if "MIME type" in err or "text/html" in err:
            raise HTTPException(400, "Could not analyze this video. Make sure the URL is a public YouTube video (not a channel, playlist, or private video).") from None
        if any(x in err for x in ("PERMISSION_DENIED", "denied access", "403")):
            raise HTTPException(
                503,
                "Niche video analysis is temporarily unavailable (Google Gemini access denied). "
                "Pick a recipe manually for now. Cooking still works.",
            ) from None
        raise HTTPException(500, "Niche analysis failed. Please try a different video URL.") from None


# ---------------------------------------------------------------------------
# Recipe Brain
# ---------------------------------------------------------------------------
class BrainChatRequest(BaseModel):
    messages: list[dict] = []


@app.post("/api/brain/starter")
def brain_starter(user: dict = Depends(require_user)):
    """Always available — returns the curated 20-mistakes starter pack."""
    try:
        from core.recipe_brain import starter_pack
        return starter_pack()
    except Exception as e:
        raise HTTPException(500, f"Could not load starter pack: {e}")


@app.post("/api/brain/chat")
def brain_chat(req: BrainChatRequest, user: dict = Depends(require_user)):
    """Gated chat — 503 Coming Soon unless RECIPE_BRAIN_ENABLED=1."""
    if not getattr(config, "RECIPE_BRAIN_ENABLED", False):
        raise HTTPException(
            503,
            "Recipe Brain chat is Coming Soon. Use the starter pack for now.",
        )
    try:
        from core.recipe_brain import chat as brain_chat_fn
        return brain_chat_fn(req.messages or [])
    except ValueError as e:
        raise HTTPException(400, str(e))
    except RuntimeError as e:
        raise HTTPException(503, str(e))
    except Exception as e:
        raise HTTPException(500, f"Recipe Brain chat failed: {e}")


# ---------------------------------------------------------------------------
# Sauce / free resources (account to download, no paid plan)
# Paths avoid "/api/resources" — some ad blockers swallow that URL pattern.
# ---------------------------------------------------------------------------
def _sauce_catalog_payload(user: dict | None = None) -> dict:
    from webapp.resources_catalog import any_new_resources, list_resources
    from webapp.database import list_user_resource_unlocks
    unlocked = set()
    if user and user.get("id"):
        try:
            unlocked = list_user_resource_unlocks(int(user["id"]))
        except Exception:
            unlocked = set()
    items = list_resources(unlocked_ids=unlocked)
    return {"resources": items, "has_new": any_new_resources()}


def _sauce_file_response(resource_id: str):
    from webapp.resources_catalog import get_resource, resource_file_path
    item = get_resource(resource_id)
    if not item:
        raise HTTPException(404, "Resource not found")
    if int(item.get("credit_cost") or 0) > 0:
        raise HTTPException(400, "This resource is unlocked via credits, not file download.")
    path = resource_file_path(item)
    if not path.is_file():
        raise HTTPException(404, "Resource file missing")
    download_name = item.get("download_name") or path.name
    return FileResponse(
        path,
        filename=download_name,
        media_type="text/plain; charset=utf-8",
    )


@app.get("/api/sauce")
def api_list_sauce(request: Request):
    """Public catalog. Download / unlock still requires a signed-in account."""
    return _sauce_catalog_payload(_current_user(request))


@app.get("/api/sauce/{resource_id}/download")
def api_download_sauce(resource_id: str, user: dict = Depends(require_user)):
    """Signed-in account only — no card, trial, or active plan required."""
    return _sauce_file_response(resource_id)


@app.post("/api/sauce/{resource_id}/unlock")
def api_unlock_sauce(resource_id: str, user: dict = Depends(require_user)):
    """Spend credits to unlock a paid guide / doc. Idempotent if already unlocked."""
    from webapp.resources_catalog import get_resource
    from webapp.database import (
        deduct_credits,
        user_has_resource_unlock,
        unlock_user_resource,
        count_resource_unlocks,
    )

    item = get_resource(resource_id)
    if not item:
        raise HTTPException(404, "Resource not found")
    cost = int(item.get("credit_cost") or 0)
    unlock_url = (item.get("unlock_url") or "").strip()
    if cost <= 0 or not unlock_url:
        raise HTTPException(400, "This resource does not need an unlock.")

    uid = int(user["id"])
    already = user_has_resource_unlock(uid, resource_id)
    if already:
        track(uid, "resource_unlock_opened", {
            "resource_id": resource_id,
            "credits": 0,
            "already_owned": True,
        })
        return {
            "unlocked": True,
            "already_owned": True,
            "credits_charged": 0,
            "url": unlock_url,
            "title": item.get("title") or resource_id,
            "purchase_count": count_resource_unlocks(resource_id),
        }

    if not deduct_credits(uid, cost):
        have = int(user.get("credits") or 0)
        raise HTTPException(
            402,
            f"Need {cost} credits. You have {have}. Top up to unlock this guide.",
        )

    unlock_user_resource(uid, resource_id, credits=cost)
    purchase_count = count_resource_unlocks(resource_id)
    track(uid, "resource_unlocked", {
        "resource_id": resource_id,
        "credits": cost,
        "title": item.get("title") or resource_id,
        "purchase_count": purchase_count,
    })
    return {
        "unlocked": True,
        "already_owned": False,
        "credits_charged": cost,
        "url": unlock_url,
        "title": item.get("title") or resource_id,
        "purchase_count": purchase_count,
    }


# Back-compat aliases (may be blocked by ad blockers in some browsers)
@app.get("/api/resources")
def api_list_resources_legacy(request: Request):
    return _sauce_catalog_payload(_current_user(request))


@app.get("/api/resources/{resource_id}/download")
def api_download_resource_legacy(resource_id: str, user: dict = Depends(require_user)):
    return _sauce_file_response(resource_id)


@app.post("/api/resources/{resource_id}/unlock")
def api_unlock_resource_legacy(resource_id: str, user: dict = Depends(require_user)):
    return api_unlock_sauce(resource_id, user)


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------
RETENTION_FREE_DAYS = 7
RETENTION_PAID_DAYS = 30


def _retention_days(request: Request | None = None) -> int:
    if request:
        user = _current_user(request)
        if user and plans.is_active_plan(user.get("plan")):
            return RETENTION_PAID_DAYS
    return RETENTION_FREE_DAYS


def _video_to_entry(v: dict, retention_secs: float, now: float) -> dict:
    age = now - float(v.get("created_at") or now)
    expires_in_days = max(0, round((retention_secs - age) / 86400, 1))
    try:
        tags = json.loads(v.get("tags") or "[]")
    except Exception:
        tags = []
    try:
        hashtags = json.loads(v.get("hashtags") or "[]")
    except Exception:
        hashtags = []
    video_url = v.get("video_url") or ""
    thumb_url = v.get("thumbnail_url") or ""
    # Presign only — do NOT ACL every object on list (that made Refresh feel stuck).
    try:
        from webapp import storage as _storage
        if video_url:
            video_url = _storage.playable_url(video_url, ensure_public=False)
        if thumb_url:
            thumb_url = _storage.playable_url(thumb_url, ensure_public=False)
    except Exception as e:
        print(f"[media] playable_url rewrite failed: {e}")
    return {
        "id": v.get("id"),
        "type": "video",
        "title": v.get("title") or "Untitled",
        "recipe": v.get("recipe") or "",
        "url": video_url,
        "thumbnail_url": thumb_url,
        "description": v.get("description") or "",
        "tags": tags,
        "hashtags": hashtags,
        "timestamp": float(v.get("created_at") or now) * 1000,
        "expires_in_days": expires_in_days,
        "expired": age > retention_secs,
    }


@app.get("/api/media/playable")
def media_playable(url: str = "", user: dict = Depends(require_user)):
    """Return a browser-playable URL for a Spaces object (ACL + presign)."""
    if not url or not url.startswith("http"):
        raise HTTPException(status_code=400, detail="url required")
    from webapp import storage as _storage
    try:
        playable = _storage.playable_url(url)
    except Exception as e:
        raise HTTPException(status_code=502, detail=str(e)[:300]) from e
    return {"url": playable}


@app.get("/api/history")
def get_history(type: str = "all", request: Request = None, user: dict = Depends(require_user)):
    now = time.time()
    retention_secs = _retention_days(request) * 86400
    videos = list_videos(user["id"])
    entries = [_video_to_entry(v, retention_secs, now) for v in videos]
    return {"entries": entries, "retention_days": _retention_days(request)}


@app.get("/api/videos")
def api_list_videos(request: Request = None, user: dict = Depends(require_user)):
    now = time.time()
    retention_secs = _retention_days(request) * 86400
    videos = [_video_to_entry(v, retention_secs, now) for v in list_videos(user["id"])]
    return {"videos": videos, "retention_days": _retention_days(request)}


@app.get("/api/videos/{video_id}")
def api_get_video(video_id: int, request: Request = None, user: dict = Depends(require_user)):
    v = get_video(video_id, user["id"])
    if not v:
        raise HTTPException(status_code=404, detail="Video not found")
    return _video_to_entry(v, _retention_days(request) * 86400, time.time())


class VideoKitRequest(BaseModel):
    description: str = ""
    tags: list[str] | str = ""
    hashtags: list[str] | str = ""


@app.post("/api/videos/{video_id}/kit")
def api_save_video_kit(video_id: int, req: VideoKitRequest, user: dict = Depends(require_user)):
    v = get_video(video_id, user["id"])
    if not v:
        raise HTTPException(status_code=404, detail="Video not found")
    tags = req.tags if isinstance(req.tags, list) else [t.strip() for t in str(req.tags).split(",") if t.strip()]
    hashtags = req.hashtags if isinstance(req.hashtags, list) else [h.strip() for h in str(req.hashtags).split(",") if h.strip()]
    update_video_kit(video_id, user["id"], req.description, json.dumps(tags), json.dumps(hashtags))
    return {"ok": True}


@app.delete("/api/videos/{video_id}")
def api_delete_video(video_id: int, user: dict = Depends(require_user)):
    row = delete_video(video_id, user["id"])
    if not row:
        raise HTTPException(status_code=404, detail="Video not found")
    # Best-effort removal of stored objects when they live in Spaces.
    for url_field in ("video_url", "thumbnail_url"):
        url = row.get(url_field) or ""
        if storage.is_remote() and url and "digitaloceanspaces.com/" in url:
            key = url.split("digitaloceanspaces.com/", 1)[1]
            storage.delete_key(key)
    return {"ok": True}


@app.post("/api/history/cleanup")
def cleanup_history(request: Request, user: dict = Depends(require_user)):
    """Remove expired output directories."""
    output = ROOT / "output"
    if not output.exists():
        return {"removed": 0}
    now = time.time()
    retention_secs = _retention_days(request) * 86400
    removed = 0
    for d in output.iterdir():
        if not d.is_dir():
            continue
        if (now - d.stat().st_mtime) > retention_secs:
            shutil.rmtree(str(d), ignore_errors=True)
            removed += 1
    return {"removed": removed}


# ---------------------------------------------------------------------------
# User integrations (BYOK — HeyGen)
# ---------------------------------------------------------------------------
_HEYGEN_GUIDE = {
    "title": "Connect HeyGen",
    "steps": [
        "Sign in at app.heygen.com",
        "Open the API page from the left sidebar (API / Developers) and create an API key",
        "Copy the key and paste it below, then Save & test",
        "Optional: copy an Avatar ID or Voice ID in HeyGen if you prefer pasting over the grid",
    ],
    "docs_url": "https://developers.heygen.com/docs/api-key",
    "app_url": "https://app.heygen.com/home?nav=API",
}


@app.get("/api/me/integrations")
def get_my_integrations(user: dict = Depends(require_user)):
    byok = _is_byok_email(user.get("email", ""))
    payload = {
        "heygen": user_heygen_status(user["id"]),
        "byok_enabled": byok,
        "guide": {"heygen": _HEYGEN_GUIDE},
    }
    if byok:
        payload["atlas"] = user_atlas_status(user["id"])
    return payload


class AtlasKeyRequest(BaseModel):
    api_key: str = ""
    test: bool = True


def _require_byok_user(user: dict) -> None:
    if not _is_byok_email(user.get("email", "")):
        raise HTTPException(403, "Atlas BYOK is not enabled for this account.")


def _sanitize_atlas_key(raw: str) -> str:
    """Strip paste junk (Bearer prefix, quotes, zero-width chars, whitespace)."""
    key = (raw or "").strip()
    # Common copy/paste artifacts
    for ch in ("\u200b", "\u200c", "\u200d", "\ufeff", "\xa0"):
        key = key.replace(ch, "")
    key = key.strip().strip('"').strip("'")
    if key.lower().startswith("bearer "):
        key = key[7:].strip()
    # Collapse accidental newlines/spaces from password managers
    key = "".join(key.split())
    return key


def _test_atlas_key(key: str) -> tuple[bool, str]:
    """
    Auth-only probe. Do NOT require a successful generation:
    - 401/403 => invalid key
    - 200 / 402 (no balance) / 400 / 422 / 429 => key is accepted
    New Atlas accounts often have 0 balance (402) which used to false-fail Save & test.
    """
    import httpx

    key = _sanitize_atlas_key(key)
    if not key or len(key) < 16:
        return False, "That doesn’t look like a full Atlas API key. Paste the whole key."

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }

    def _classify(status: int, body: str) -> tuple[bool, str] | None:
        snippet = (body or "").strip().replace("\n", " ")[:180]
        if status in (401, 403):
            return False, snippet or "Atlas says this API key is invalid."
        # Valid key: success, empty wallet, bad payload, or rate limit
        if status in (200, 201, 400, 402, 422, 429):
            if status == 402:
                return True, "Key works, but your Atlas balance looks empty. Top up at atlascloud.ai/console/billing before cooking."
            return True, ""
        return None

    try:
        # 1) Media API (what voice/cook actually use) — empty body → 400 if key ok
        r = httpx.post(
            "https://api.atlascloud.ai/api/v1/model/generateAudio",
            headers=headers,
            json={},
            timeout=25,
        )
        classified = _classify(r.status_code, r.text or "")
        if classified is not None:
            return classified

        # 2) LLM chat as fallback (model/balance issues must not fail auth)
        r2 = httpx.post(
            "https://api.atlascloud.ai/v1/chat/completions",
            headers=headers,
            json={
                "model": getattr(config, "ATLAS_TEXT_MODEL", "google/gemini-3.1-flash-lite"),
                "messages": [{"role": "user", "content": "hi"}],
                "max_tokens": 4,
            },
            timeout=30,
        )
        classified = _classify(r2.status_code, r2.text or "")
        if classified is not None:
            return classified
        return False, f"Atlas returned HTTP {r2.status_code}: {(r2.text or '')[:160]}"
    except Exception as e:
        return False, f"Could not reach Atlas to verify the key ({e}). Try again in a moment."


@app.post("/api/me/integrations/atlas")
def save_atlas_key(req: AtlasKeyRequest, user: dict = Depends(require_user)):
    _require_byok_user(user)
    key = _sanitize_atlas_key(req.api_key or "")
    if not key:
        raise HTTPException(400, "Paste your Atlas Cloud API key.")
    warning = ""
    if req.test:
        ok, detail = _test_atlas_key(key)
        if not ok:
            raise HTTPException(
                400,
                detail or "Atlas rejected that key. Copy the full API key from atlascloud.ai/console/api-keys.",
            )
        warning = detail or ""
    set_user_atlas_key(user["id"], key)
    track(user["id"], "atlas_byok_connected", {})
    out = {"ok": True, "atlas": user_atlas_status(user["id"])}
    if warning:
        out["warning"] = warning
    return out


@app.delete("/api/me/integrations/atlas")
def delete_atlas_key(user: dict = Depends(require_user)):
    _require_byok_user(user)
    set_user_atlas_key(user["id"], None)
    return {"ok": True, "atlas": {"configured": False, "last4": ""}}


@app.post("/api/me/integrations/atlas/test")
def test_atlas_user_key(req: AtlasKeyRequest, user: dict = Depends(require_user)):
    _require_byok_user(user)
    key = _sanitize_atlas_key(req.api_key or "") or (get_user_atlas_key(user["id"]) or "")
    if not key:
        return {"ok": False, "error": "No Atlas key to test. Paste one first."}
    ok, detail = _test_atlas_key(key)
    return {"ok": ok, "error": "" if ok else (detail or "Atlas rejected that key."), "warning": detail if ok and detail else ""}


@app.post("/api/me/integrations/heygen")
def save_heygen_key(req: HeyGenKeyRequest, user: dict = Depends(require_user)):
    from core.heygen import sanitize_api_key, test_api_key

    key = sanitize_api_key(req.api_key or "")
    if not key:
        raise HTTPException(400, "Paste your HeyGen API key.")
    if req.test:
        ok, detail = test_api_key(key)
        if not ok:
            raise HTTPException(400, detail or (
                "HeyGen rejected that key. Generate a new one at "
                "app.heygen.com → API (sidebar) and paste the full token."
            ))
    set_user_heygen_key(user["id"], key)
    track(user["id"], "heygen_connected", {})
    return {"ok": True, "heygen": user_heygen_status(user["id"])}


@app.delete("/api/me/integrations/heygen")
def delete_heygen_key(user: dict = Depends(require_user)):
    set_user_heygen_key(user["id"], None)
    return {"ok": True, "heygen": {"configured": False, "last4": ""}}


@app.post("/api/me/integrations/heygen/test")
def test_heygen_key(req: HeyGenKeyRequest, user: dict = Depends(require_user)):
    from core.heygen import sanitize_api_key, test_api_key

    key = sanitize_api_key(req.api_key or "") or (get_user_heygen_key(user["id"]) or "")
    if not key:
        return {"ok": False, "error": "No HeyGen key to test. Paste one first."}
    ok, detail = test_api_key(key)
    return {"ok": ok, "error": "" if ok else (detail or "HeyGen rejected that key.")}


def _mcp_public_base(request: Request) -> str:
    """Public site origin for Claude Desktop connect snippets."""
    configured = (getattr(config, "PUBLIC_BASE_URL", None) or os.getenv("PUBLIC_BASE_URL") or "").strip().rstrip("/")
    if configured:
        return configured
    # Prefer Host from reverse proxy when available
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
    if host and "localhost" not in host and "127.0.0.1" not in host:
        return f"{proto}://{host}".rstrip("/")
    return "https://channelrecipe.com"


def _mcp_connect_payload(api_key: str, base: str) -> dict:
    from webapp import mcp_billing as billing
    mcp_url = f"{base.rstrip('/')}/mcp"
    claude_config = {
        "mcpServers": {
            "channelrecipe": {
                "type": "http",
                "url": mcp_url,
                "headers": {"Authorization": f"Bearer {api_key}"},
            }
        }
    }
    return {
        "mcp_url": mcp_url,
        "api_key": api_key,
        "last4": api_key[-4:] if api_key else "",
        "claude_desktop_json": claude_config,
        "claude_desktop_json_text": json.dumps(claude_config, indent=2),
        "free_limits": {
            "niches": billing.FREE_NICHES,
            "subjects": billing.FREE_SUBJECTS,
            "channels": billing.FREE_CHANNELS,
            "scripts": billing.FREE_SCRIPTS,
            "thumbnails": billing.FREE_THUMBS,
        },
        "trial_limits": {
            "niches": billing.TRIAL_NICHES,
            "subjects": billing.TRIAL_SUBJECTS,
            "channels": billing.TRIAL_CHANNELS,
            "scripts": billing.FREE_SCRIPTS,
            "thumbnails": billing.FREE_THUMBS,
        },
        "upgrade_url": billing.UPGRADE_URL,
        "upgrade_cta": billing.UPGRADE_CTA,
        "howto": [
            f"In Claude.ai open Settings → Connectors → Add custom connector.",
            f"Name it ChannelRecipe and paste this link: {mcp_url}",
            "Click Add, then Connect, and paste your API key from below when Claude asks.",
            "In Claude, try: “Use ChannelRecipe to list niches.”",
        ],
    }


@app.get("/api/me/mcp")
def get_my_mcp(request: Request, user: dict = Depends(require_user)):
    from webapp import mcp_billing as billing
    key = ensure_user_mcp_api_key(int(user["id"]))
    fresh = get_user_by_id(int(user["id"])) or user
    payload = _mcp_connect_payload(key, _mcp_public_base(request))
    plan = (fresh.get("plan") or "free")
    payload["plan"] = plan
    payload["discovery_limits"] = billing.discovery_limits(plan)
    payload["discovery_capped"] = billing.discovery_capped(plan)
    payload["is_trial"] = billing.is_trial_plan(plan)
    payload["is_paid"] = billing.is_paid_plan(plan)
    payload["upgrade_cta"] = billing.upgrade_cta_for(plan)
    payload["free_scripts_used"] = int(fresh.get("mcp_free_scripts_used") or 0)
    payload["free_thumbs_used"] = int(fresh.get("mcp_free_thumbs_used") or 0)
    return payload


@app.post("/api/me/mcp/rotate")
def rotate_my_mcp(request: Request, user: dict = Depends(require_user)):
    key = rotate_user_mcp_api_key(int(user["id"]))
    track(user["id"], "mcp_api_key_rotated", {})
    payload = _mcp_connect_payload(key, _mcp_public_base(request))
    payload["plan"] = (user.get("plan") or "free")
    return payload


@app.post("/api/admin/niche/seed-gta6")
def admin_seed_gta6(admin: dict = Depends(require_admin)):
    """Resolve + upsert the 14 GTA pack channels (source_keyword='gta 6')."""
    if not config.YOUTUBE_API_KEY:
        raise HTTPException(400, "YOUTUBE_API_KEY not configured")
    from core.niche_seed import seed_gta6_into_db

    result = seed_gta6_into_db(api_key=config.YOUTUBE_API_KEY)
    track(admin["id"], "niche_seed_gta6", {
        "enriched": (result.get("meta") or {}).get("enriched"),
        "upserted": result.get("upserted"),
        "errors": len(result.get("errors") or []),
    })
    return {
        "ok": True,
        "upserted": result.get("upserted") or 0,
        "meta": result.get("meta") or {},
        "errors": result.get("errors") or [],
        "sample": [
            {"name": h.get("channel_name"), "url": h.get("channel_url")}
            for h in (result.get("hits") or [])[:5]
        ],
    }


@app.post("/api/internal/niche/seed-gta6")
def internal_seed_gta6(authorization: str | None = Header(default=None)):
    """Ops seed via CRON_SECRET (same auth as niche-finder cron)."""
    secret = getattr(config, "CRON_SECRET", "") or ""
    if not secret:
        raise HTTPException(503, "CRON_SECRET not configured.")
    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    if not token or token != secret:
        raise HTTPException(401, "Invalid cron secret.")
    if not config.YOUTUBE_API_KEY:
        raise HTTPException(400, "YOUTUBE_API_KEY not configured")
    from core.niche_seed import seed_gta6_into_db

    result = seed_gta6_into_db(api_key=config.YOUTUBE_API_KEY)
    return {
        "ok": True,
        "upserted": result.get("upserted") or 0,
        "meta": result.get("meta") or {},
        "errors": result.get("errors") or [],
    }


def _user_heygen_or_400(user: dict) -> str:
    key = get_user_heygen_key(user["id"])
    if not key:
        raise HTTPException(
            400,
            "Connect your HeyGen API key in Settings → Integrations first.",
        )
    return key


@app.get("/api/heygen/avatars")
def heygen_avatars(user: dict = Depends(require_user)):
    from core.heygen import list_avatars
    key = _user_heygen_or_400(user)
    try:
        avatars = list_avatars(api_key=key)
    except Exception as e:
        raise HTTPException(
            502,
            f"Could not load HeyGen avatars: {e}. "
            "You can still paste an avatar/look ID below and cook.",
        )
    return {"avatars": avatars, "guide": _HEYGEN_GUIDE}


@app.get("/api/heygen/voices")
def heygen_voices(user: dict = Depends(require_user)):
    from core.heygen import list_voices
    key = _user_heygen_or_400(user)
    try:
        voices = list_voices(api_key=key)
    except Exception as e:
        raise HTTPException(502, f"Could not load HeyGen voices: {e}")
    return {"voices": voices, "guide": _HEYGEN_GUIDE}


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
KEY_MAP = {
    "gemini": "GEMINI_KEY",
    "claude": "ANTHROPIC_KEY",
    "youtube": "YOUTUBE_API_KEY",
    "atlascloud": "ATLASCLOUD_KEY",
    "heygen": "HEYGEN_KEY",
    "pexels": "PEXELS_KEY",
    "downsub": "DOWNSUB_KEY",
}


@app.get("/api/admin/stats")
def admin_stats(days: int = 30, user: dict = Depends(require_analytics)):
    """Lightweight COGS / render-health snapshot (admin or analytics viewers).

    PostHog owns the pretty funnels; this is the authoritative unit-economics
    view straight from our own render log.
    """
    return render_stats(days=days)


class CreditGrantRequest(BaseModel):
    email: str
    amount: int = 1
    reason: str = ""


@app.post("/api/admin/credits")
def admin_grant_credits(req: CreditGrantRequest, admin: dict = Depends(require_admin)):
    """Support: grant cook credits to a user by email."""
    email = (req.email or "").lower().strip()
    amount = int(req.amount or 0)
    if not email or "@" not in email:
        raise HTTPException(400, "Valid email required")
    if amount < 1 or amount > 100:
        raise HTTPException(400, "amount must be 1–100")
    user = get_user_by_email(email)
    if not user:
        raise HTTPException(404, f"No user with email {email}")
    add_credits(user["id"], amount)
    updated = get_user_by_id(user["id"])
    print(
        f"[admin] {admin.get('email')} granted +{amount} credits to {email} "
        f"(now {updated['credits']}) reason={req.reason!r}"
    )
    return {"ok": True, "email": email, "granted": amount, "credits": updated["credits"]}


@app.get("/api/settings/keys")
async def get_settings(admin: dict = Depends(require_admin)):
    result = {}
    for short, env_name in KEY_MAP.items():
        val = os.environ.get(env_name, "") or getattr(config, env_name, "")
        result[short] = {"configured": bool(val), "env_name": env_name}
    return result


@app.post("/api/settings/keys")
async def save_settings(keys: dict, admin: dict = Depends(require_admin)):
    if storage.is_remote():
        # On the hosted site a key saved here reached one container only, was lost on the next deploy, and was written
        # to an .env file in the app folder. Production keys live in the DigitalOcean app settings.
        raise HTTPException(409, "Set this key in the DigitalOcean app settings: keys saved here don't reach every "
                                 "server and are lost on the next deploy.")
    env_path = ROOT / ".env"
    existing = {}
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            line = line.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                existing[k.strip()] = v.strip()

    for short, value in keys.items():
        env_name = KEY_MAP.get(short)
        if env_name and value:
            existing[env_name] = value
            os.environ[env_name] = value
            setattr(config, env_name, value)
            # Renewing DownSub after an unpaid 403 used to leave the process
            # latch stuck off until redeploy — clear it when the key changes.
            if short == "downsub":
                try:
                    from core.channel_data import reset_downsub_circuit
                    reset_downsub_circuit("settings key updated")
                except Exception as e:
                    print(f"[settings] could not reset DownSub circuit: {e}")

    with open(env_path, "w") as f:
        for k, v in existing.items():
            f.write(f"{k}={v}\n")

    return {"message": "Keys saved successfully"}


@app.post("/api/settings/test-key")
def test_key(req: KeyTestRequest, admin: dict = Depends(require_admin)):
    env_name = KEY_MAP.get(req.key_name)
    key_val = req.key_value or os.environ.get(env_name or "", "") or getattr(config, env_name or "", "")

    if not key_val:
        return {"ok": False, "error": "Key not provided"}

    try:
        if req.key_name == "gemini":
            from google import genai
            client = genai.Client(api_key=key_val)
            client.models.generate_content(model=config.GEMINI_TEXT_MODEL, contents="Say hi")
            return {"ok": True}

        elif req.key_name == "claude":
            import anthropic
            client = anthropic.Anthropic(api_key=key_val)
            client.messages.create(model="claude-haiku-4-5", max_tokens=10, messages=[{"role": "user", "content": "Hi"}])
            return {"ok": True}

        elif req.key_name == "youtube":
            import httpx
            r = httpx.get(f"https://www.googleapis.com/youtube/v3/channels?part=id&id=UC_x5XG1OV2P6uZZ5FSM9Ttw&key={key_val}", timeout=10)
            return {"ok": r.status_code == 200}

        elif req.key_name == "pexels":
            import httpx
            r = httpx.get("https://api.pexels.com/v1/search?query=test&per_page=1", headers={"Authorization": key_val}, timeout=10)
            return {"ok": r.status_code == 200}

        elif req.key_name == "heygen":
            from core.heygen import test_api_key
            ok, detail = test_api_key(key_val)
            if not ok:
                return {"ok": False, "error": detail or "HeyGen rejected that key."}
            return {"ok": True}

        elif req.key_name == "atlascloud":
            import httpx
            r = httpx.post(
                "https://api.atlascloud.ai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {key_val}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": getattr(config, "ATLAS_TEXT_MODEL", "google/gemini-3.1-flash-lite"),
                    "messages": [{"role": "user", "content": "Say hi"}],
                    "max_tokens": 8,
                },
                timeout=30,
            )
            if r.status_code >= 400:
                return {"ok": False, "error": r.text[:200]}
            return {"ok": True}

        elif req.key_name == "downsub":
            import httpx
            # Real probe — previously this fell through to "ok if non-empty",
            # so a denied key looked fine in Settings.
            r = httpx.post(
                "https://api.downsub.com/download",
                headers={
                    "Authorization": f"Bearer {key_val}",
                    "Content-Type": "application/json",
                },
                json={"url": "https://www.youtube.com/watch?v=jNQXAC9IVRw"},
                timeout=45,
            )
            if r.status_code in (401, 403):
                return {"ok": False, "error": (r.text or f"HTTP {r.status_code}")[:200]}
            if r.status_code != 200:
                return {"ok": False, "error": (r.text or f"HTTP {r.status_code}")[:200]}
            data = r.json() if r.content else {}
            if (data.get("status") or "").lower() == "error":
                return {"ok": False, "error": str(data.get("error") or data)[:200]}
            try:
                from core.channel_data import reset_downsub_circuit
                reset_downsub_circuit("settings key test ok")
            except Exception:
                pass
            return {"ok": True}

        else:
            return {"ok": bool(key_val)}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}


# ---------------------------------------------------------------------------
# File serving
# ---------------------------------------------------------------------------
@app.get("/api/files/{file_path:path}")
async def serve_file(file_path: str):
    """Files the site made, under output/ only. This route has no sign-in, and it used to serve the whole app folder,
    so the .env that Settings > keys wrote there, the Dockerfile and the code were readable by anyone (2026-10-26).
    Dot-files and dot-folders are never served; anything else answers 404, so nothing reveals what exists."""
    if any(part.startswith(".") for part in Path(file_path).parts):
        raise HTTPException(404, "File not found")
    full = (ROOT / file_path).resolve()
    if not full.is_relative_to(OUTPUT_DIR.resolve()) or not full.is_file():
        raise HTTPException(404, "File not found")
    return FileResponse(str(full))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _load_niche(niche_key: str) -> dict | None:
    path = NICHES_DIR / f"{niche_key}.json"
    if path.exists():
        with open(path) as f:
            return json.load(f)
    return None


@app.get("/oauth/mcp/login")
async def oauth_mcp_login_get(request: Request):
    from webapp.mcp_oauth import render_login
    return await render_login(request)


@app.post("/oauth/mcp/login")
async def oauth_mcp_login_post(request: Request):
    from webapp.mcp_oauth import handle_login_post
    return await handle_login_post(request)


# MCP + OAuth at domain root (/.well-known, /authorize, /token, /register, /mcp)
try:
    from webapp.mcp_server import wrap_fastapi_with_mcp
    app = wrap_fastapi_with_mcp(app)
    print("[mcp] OAuth + /mcp mounted at domain root")
except Exception as e:
    print(f"[mcp] wrap skipped: {e}")

# The UGC creators' demo connector on its own host (web_assets.UgcHostGate, UGC_MCP_HOST): there only /ugc-mcp/* and
# /ugc/connect, so claude.ai finds no OAuth metadata and connects without a sign-in. Outside the MCP wrap, so its
# /.well-known routes are covered too.
app = web_assets.UgcHostGate(app)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    print(f"\n  ChannelRecipe")
    print(f"  http://localhost:8000\n")
    uvicorn.run(app, host="0.0.0.0", port=8000)
