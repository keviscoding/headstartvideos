import os
from pathlib import Path
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

PEXELS_KEY = os.getenv("PEXELS_KEY", "")
GEMINI_KEY = os.getenv("GEMINI_KEY", "")
ELEVENLABS_KEY = os.getenv("ELEVENLABS_KEY", "")
HEYGEN_KEY = os.getenv("HEYGEN_KEY", "")
ANTHROPIC_KEY = os.getenv("ANTHROPIC_KEY", "")
YOUTUBE_API_KEY = os.getenv("YOUTUBE_API_KEY", "")
# Netscape cookies.txt for yt-dlp (voice-clone YouTube import). Optional —
# without it we try android/ios clients; datacenter IPs often still get blocked.
YOUTUBE_COOKIES_FILE = (os.getenv("YOUTUBE_COOKIES_FILE", "") or "").strip()
DOWNSUB_KEY = os.getenv("DOWNSUB_KEY", "")
PIXABAY_KEY = os.getenv("PIXABAY_KEY", "")
ATLASCLOUD_KEY = os.getenv("ATLASCLOUD_KEY", "")
# Kie.ai makes the site's text, voices, pictures and clips (core/kie_site.py) since Atlas ran dry (owner 2026-11-15:
# "use Kie.AI instead of atlas"). The creators' Kie key serves when no KIE_API_KEY is set. SITE_AI_PROVIDER=atlas
# switches back; a customer's own Atlas key (BYOK) always stays on Atlas.
KIE_API_KEY = (os.getenv("KIE_API_KEY", "") or os.getenv("CREATORS_KIE_KEY", "")).strip()
SITE_AI_PROVIDER = (os.getenv("SITE_AI_PROVIDER", "kie") or "kie").strip().lower()
KIE_TEXT_MODEL = os.getenv("KIE_TEXT_MODEL", "gemini-3.8-flash")
# Groq — fast, cheap Whisper transcription API. If set, word-level alignment is
# offloaded here (large-v3-turbo) instead of running whisper on the local CPU.
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_WHISPER_MODEL = os.getenv("GROQ_WHISPER_MODEL", "whisper-large-v3-turbo")
# Trial grant (Stripe checkout with trial_period_days). Was 3; cut to 2 for COGS.
TRIAL_CREDITS = max(1, int(os.getenv("TRIAL_CREDITS", "2")))
# Card-backed free trial length for new subscriptions. 0 = no free trial: checkout
# charges immediately (the default since the Studio launch). Existing trials still
# convert or cancel normally.
FREE_TRIAL_DAYS = max(0, int(os.getenv("FREE_TRIAL_DAYS", "0")))
# Cheap Atlas text for titles/scripts/planning (~$0.25/$1.50 per 1M vs 3.5's $1.50/$9).
GEMINI_TEXT_MODEL = os.getenv("GEMINI_TEXT_MODEL", "gemini-3.1-flash-lite")
ATLAS_TEXT_MODEL = os.getenv("ATLAS_TEXT_MODEL", "google/gemini-3.1-flash-lite")
# Explainer hook stills only — never cinematic / body B-roll.
ATLAS_PREMIUM_IMAGE_MODEL = os.getenv(
    "ATLAS_PREMIUM_IMAGE_MODEL",
    "google/nano-banana-2-lite/text-to-image-developer",
)
# Storyboard on-site I2V (Seedance v1.5 Pro Fast — native audio).
ATLAS_I2V_MODEL = os.getenv(
    "ATLAS_I2V_MODEL",
    "bytedance/seedance-v1.5-pro/image-to-video-fast",
)
ATLAS_I2V_RESOLUTION = os.getenv("ATLAS_I2V_RESOLUTION", "720p")
ATLAS_I2V_GENERATE_AUDIO = os.getenv("ATLAS_I2V_GENERATE_AUDIO", "1").strip().lower() in (
    "1", "true", "yes", "on",
)
ATLAS_I2V_CONCURRENCY = max(1, int(os.getenv("ATLAS_I2V_CONCURRENCY", "5")))
# Soft ceiling on parallel Seedance scenes (Atlas overload). Raise via env if stable.
ATLAS_I2V_SOFT_CAP = max(1, int(os.getenv("ATLAS_I2V_SOFT_CAP", "6")))
# On-site Seedance cook hard cap (pack/stills may be longer; cook first N minutes only).
STORYBOARD_COOK_MAX_MINUTES = max(1.0, float(os.getenv("STORYBOARD_COOK_MAX_MINUTES", "8") or 8))
# Pack stills slider ceiling for paying users (trial capped separately).
STORYBOARD_PACK_MAX_MINUTES = max(
    STORYBOARD_COOK_MAX_MINUTES,
    float(os.getenv("STORYBOARD_PACK_MAX_MINUTES", "25") or 25),
)
# Trial pack length + quota (free packs, no on-site cook).
STORYBOARD_TRIAL_PACK_MAX_MINUTES = max(
    1.0,
    float(os.getenv("STORYBOARD_TRIAL_PACK_MAX_MINUTES", "8") or 8),
)
STORYBOARD_TRIAL_PACK_LIMIT = max(0, int(os.getenv("STORYBOARD_TRIAL_PACK_LIMIT", "2") or 2))
# Ranking & Countdown short-form: free cooks during Stripe trial, then 0.5 / 1.0.
RANKING_TRIAL_COOK_LIMIT = max(0, int(os.getenv("RANKING_TRIAL_COOK_LIMIT", "2") or 2))
RANKING_CREDIT_COST = max(0.0, float(os.getenv("RANKING_CREDIT_COST", "0.5") or 0.5))
# Total credits when AI commentary (vision + VO + karaoke) is enabled.
RANKING_CREDIT_COST_COMMENTARY = max(
    0.0,
    float(os.getenv("RANKING_CREDIT_COST_COMMENTARY", "1") or 1),
)
# Legacy alias (extra on top of base) — unused when commentary total is set.
RANKING_COMMENTARY_CREDIT_COST = max(
    0.0,
    float(os.getenv("RANKING_COMMENTARY_CREDIT_COST", "0") or 0),
)
# Optional — makes TikTok/Instagram ranking link import reliable (ViewHunt path).
APIFY_TOKEN = (os.getenv("APIFY_TOKEN", "") or "").strip()
# Pack credits: ceil(minutes / divisor). Preview (~1 min) → 1 credit when paid.
STORYBOARD_PACK_CREDITS_PER_2_MIN = max(
    1,
    int(os.getenv("STORYBOARD_PACK_CREDITS_PER_2_MIN", "1") or 1),
)  # credits charged per 2 minutes (ceil)
STORYBOARD_PACK_CREDITS_MIN = max(0, int(os.getenv("STORYBOARD_PACK_CREDITS_MIN", "1") or 1))
# On-site animate: flat charge (preferred) or per-minute fallback.
STORYBOARD_ANIMATE_CREDITS_FLAT = max(0, int(os.getenv("STORYBOARD_ANIMATE_CREDITS_FLAT", "12") or 12))
STORYBOARD_ANIMATE_CREDITS_PER_MIN = float(os.getenv("STORYBOARD_ANIMATE_CREDITS_PER_MIN", "0") or 0)
STORYBOARD_ANIMATE_CREDITS_MIN = max(0, int(os.getenv("STORYBOARD_ANIMATE_CREDITS_MIN", "0") or 0))
# Concept segmentation model (kept configurable so we can trade speed/quality).
CONCEPT_SEGMENTER_MODEL = os.getenv("CONCEPT_SEGMENTER_MODEL", GEMINI_TEXT_MODEL)
# Illustration generation concurrency (API-bound, safe to raise).
ILLUSTRATION_WORKERS = int(os.getenv("ILLUSTRATION_WORKERS", "16"))
# Trial / lite cooks — keep the box healthy under the FIFO cook queue.
ILLUSTRATION_WORKERS_LITE = int(os.getenv("ILLUSTRATION_WORKERS_LITE", "6"))
# Max simultaneous cooks on THIS process (web in-process queue or each worker).
MAX_CONCURRENT_COOKS = int(os.getenv("MAX_CONCURRENT_COOKS", "1"))
# When false, the web dyno only enqueues jobs — a separate `python -m webapp.worker`
# process must claim and run them (optimum / multi-worker setup).
COOK_ON_WEB = os.getenv("COOK_ON_WEB", "1").strip().lower() in ("1", "true", "yes", "on")
# When true, web spawns cooks on Modal (scale-to-zero). Prefer over always-on DO workers.
COOK_ON_MODAL = os.getenv("COOK_ON_MODAL", "0").strip().lower() in ("1", "true", "yes", "on")
MODAL_APP_NAME = (os.getenv("MODAL_APP_NAME", "channelrecipe-cook") or "channelrecipe-cook").strip()
# Cap parallel Modal cook containers (cost ceiling under burst).
MODAL_MAX_CONCURRENT = max(1, int(os.getenv("MODAL_MAX_CONCURRENT", "8")))
# Fly Machines one-shot cooks (alternative when Modal billing rejects cards).
COOK_ON_FLY = os.getenv("COOK_ON_FLY", "0").strip().lower() in ("1", "true", "yes", "on")
FLY_API_TOKEN = (os.getenv("FLY_API_TOKEN", "") or "").strip()
FLY_COOK_APP = (os.getenv("FLY_COOK_APP", "channelrecipe-cook") or "channelrecipe-cook").strip()
FLY_COOK_IMAGE = (os.getenv("FLY_COOK_IMAGE", "") or "").strip()
FLY_NICHE_IMAGE = (os.getenv("FLY_NICHE_IMAGE", "") or "").strip()
FLY_NICHE_MEMORY_MB = max(256, min(1024, int(os.getenv("FLY_NICHE_MEMORY_MB", "512"))))
FLY_COOK_REGION = (os.getenv("FLY_COOK_REGION", "sjc") or "sjc").strip()
FLY_COOK_CPUS = max(1, int(os.getenv("FLY_COOK_CPUS", "2")))
FLY_COOK_MEMORY_MB = max(1024, int(os.getenv("FLY_COOK_MEMORY_MB", "4096")))
# How often workers poll for new jobs (seconds).
WORKER_POLL_SECONDS = float(os.getenv("WORKER_POLL_SECONDS", "2"))
# Reclaim jobs stuck in "running" with a stale heartbeat (seconds).
# Keep short so redeploys don't strand cooks for 15 minutes.
WORKER_STALE_SECONDS = int(os.getenv("WORKER_STALE_SECONDS", "180"))
# How long a worker waits for in-flight cooks after SIGTERM before re-queueing them.
WORKER_DRAIN_SECONDS = int(os.getenv("WORKER_DRAIN_SECONDS", "1200"))
# Abandoned-cook sweeper (runs on the web dyno). One-shot Machines that die
# without SIGTERM leave rows stuck in running/queued with the credit taken and
# nothing to finish them.
#
# Silence is NOT proof of death: heartbeats come from progress callbacks, and a
# long ffmpeg assembly emits none for many minutes on shared-cpu-2x. So silence
# only makes a cook a *candidate*; it is failed either because Fly confirms the
# Machine is gone/stopped, or because it has been silent past COOK_HUNG_SECONDS.
# Never lower COOK_HUNG_SECONDS near a plausible assembly time.
COOK_SILENT_SECONDS = max(120, int(os.getenv("COOK_SILENT_SECONDS", "600")))
COOK_HUNG_SECONDS = max(1200, int(os.getenv("COOK_HUNG_SECONDS", "7200")))
COOK_ABANDON_QUEUED_SECONDS = max(300, int(os.getenv("COOK_ABANDON_QUEUED_SECONDS", "1800")))
COOK_SWEEP_INTERVAL_SECONDS = max(15, int(os.getenv("COOK_SWEEP_INTERVAL_SECONDS", "60")))
# Cap parallel Atlas TTS calls on the web dyno (each can take 30–90s).
MAX_CONCURRENT_VOICEOVERS = max(1, int(os.getenv("MAX_CONCURRENT_VOICEOVERS", "2")))
# Worker threads for asyncio.to_thread (the background loops, progress streams, the Stripe webhook).
WEB_THREADPOOL_SIZE = max(8, int(os.getenv("WEB_THREADPOOL_SIZE", "32")))


def _container_memory_bytes() -> int:
    """This container's memory limit (cgroup v2, then v1), else the machine's RAM, else 2 GB."""
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            with open(path, encoding="utf-8") as f:
                raw = f.read().strip()
        except OSError:
            continue
        if raw.isdigit() and 0 < int(raw) < (1 << 50):         # "max" or a huge number means no limit
            return int(raw)
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, ValueError, OSError):
        return 2 << 30


# Threads for FastAPI's plain-def routes and sync dependencies (AnyIO's limiter, 40 by default and shared by the whole
# site). Nearly every route is a plain def so the event loop never blocks; a thread waiting on Stripe, Fly or the
# database costs little memory, so the limit follows the container's memory: 1 per 20 MB, between 40 and 200 (a 2 GB
# container gets about 100).
WEB_SYNC_THREADS = max(8, int(os.getenv("WEB_SYNC_THREADS", "0") or 0)
                       or min(200, max(40, _container_memory_bytes() // (20 << 20))))
# Fallback queue ETA when we lack recent render_events (minutes).
EST_MINUTES_PER_COOK = float(os.getenv("EST_MINUTES_PER_COOK", "7"))
# Per-user concurrent video cooks (plan-based). Pack stills don't count.
COOK_CONCURRENCY_DEFAULT = max(1, int(os.getenv("COOK_CONCURRENCY_DEFAULT", "1")))
COOK_CONCURRENCY_DAILY = max(1, int(os.getenv("COOK_CONCURRENCY_DAILY", "2")))
COOK_CONCURRENCY_PRO = max(1, int(os.getenv("COOK_CONCURRENCY_PRO", "3")))


def cook_concurrency_for_plan(plan: str | None) -> int:
    """How many video cooks a user may run at once."""
    p = (plan or "").strip().lower()
    if p in ("pro", "studio_pro", "studio_max"):
        return COOK_CONCURRENCY_PRO
    if p == "daily":
        return COOK_CONCURRENCY_DAILY
    return COOK_CONCURRENCY_DEFAULT

# Recipe Brain chat (starter pack API always works; chat gated).
RECIPE_BRAIN_ENABLED = os.getenv("RECIPE_BRAIN_ENABLED", "0").strip().lower() in (
    "1", "true", "yes", "on",
)

# Fish Audio voice clone (rights-gated).
# Auto-on when FISH_API_KEY is set; set VOICE_CLONE_ENABLED=0 to hide the UI.
FISH_API_KEY = (os.getenv("FISH_API_KEY", "") or "").strip()
_vc_raw = (os.getenv("VOICE_CLONE_ENABLED") or "").strip().lower()
if _vc_raw in ("0", "false", "no", "off"):
    VOICE_CLONE_ENABLED = False
elif _vc_raw in ("1", "true", "yes", "on"):
    VOICE_CLONE_ENABLED = True
else:
    VOICE_CLONE_ENABLED = bool(FISH_API_KEY)
# Premium: credits charged to create a persistent Fish clone (0 = free when enabled).
VOICE_CLONE_CREDIT_COST = max(0, int(os.getenv("VOICE_CLONE_CREDIT_COST", "1")))
# TTS model header for Fish /v1/tts.
# Default: free S2.1 Pro promo (fair-use; ends ~end of July 2026).
# Paid production: set FISH_TTS_MODEL=s2.1-pro or s2-pro.
FISH_TTS_MODEL = (os.getenv("FISH_TTS_MODEL", "s2.1-pro-free") or "s2.1-pro-free").strip()
# Hard cap for TTS generation (~150 wpm). Blocks runaway / abuse scripts.
MAX_VOICEOVER_MINUTES = max(1, int(os.getenv("MAX_VOICEOVER_MINUTES", "25")))
VOICEOVER_WORDS_PER_MIN = max(100, int(os.getenv("VOICEOVER_WORDS_PER_MIN", "150")))
MAX_VOICEOVER_WORDS = MAX_VOICEOVER_MINUTES * VOICEOVER_WORDS_PER_MIN

# High-quality image cooks (GPT Image 2 Developer via Atlas). Pro/paid only.
# ALWAYS use the cheapest *valid* 16:9 + lowest quality.
# 1024x576 is rejected (below GPT Image 2 min pixel budget).
# 1536x864 = exact 16:9 at the 1K long-edge floor (NOT 2048x1152 2K, NOT 4K).
HQ_IMAGE_MODEL = (
    os.getenv("HQ_IMAGE_MODEL", "") or "openai/gpt-image-2-developer/text-to-image"
).strip()
HQ_IMAGE_QUALITY = "low"
HQ_IMAGE_SIZE = "1536x864"
HQ_CREDIT_COST = max(1, int(os.getenv("HQ_CREDIT_COST", "3")))
HQ_MAX_MINUTES = max(3, int(os.getenv("HQ_MAX_MINUTES", "12")))

RESEND_KEY = os.getenv("RESEND_KEY", "")
STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "")
STRIPE_PUBLISHABLE_KEY = os.getenv("STRIPE_PUBLISHABLE_KEY", "")
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")
# Legacy (kept for backward compat)
STRIPE_PRICE_ID = os.getenv("STRIPE_PRICE_ID", "")
STRIPE_PRICE_ID_ANNUAL = os.getenv("STRIPE_PRICE_ID_ANNUAL", "")
# Plan prices (tiers are defined in webapp/plans.py). Starter is legacy-only;
# Daily is sold as Creator; Pro and Max are the Studio tiers.
STRIPE_PRICE_STARTER_MONTHLY = os.getenv("STRIPE_PRICE_STARTER_MONTHLY", "")
STRIPE_PRICE_STARTER_ANNUAL = os.getenv("STRIPE_PRICE_STARTER_ANNUAL", "")
STRIPE_PRICE_DAILY_MONTHLY = os.getenv("STRIPE_PRICE_DAILY_MONTHLY", "")
STRIPE_PRICE_DAILY_ANNUAL = os.getenv("STRIPE_PRICE_DAILY_ANNUAL", "")
STRIPE_PRICE_PRO_MONTHLY = os.getenv("STRIPE_PRICE_PRO_MONTHLY", "")
STRIPE_PRICE_PRO_ANNUAL = os.getenv("STRIPE_PRICE_PRO_ANNUAL", "")
STRIPE_PRICE_MAX_MONTHLY = os.getenv("STRIPE_PRICE_MAX_MONTHLY", "")
STRIPE_PRICE_MAX_ANNUAL = os.getenv("STRIPE_PRICE_MAX_ANNUAL", "")
STRIPE_PRICE_TOPUP_5 = os.getenv("STRIPE_PRICE_TOPUP_5", "")
STRIPE_PRICE_TOPUP_15 = os.getenv("STRIPE_PRICE_TOPUP_15", "")

# Fernet key (or passphrase) for encrypting per-user BYOK secrets (HeyGen, etc.).
# Generate once: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
SECRETS_KEY = (os.getenv("SECRETS_KEY", "") or "").strip()

# Admin emails (comma-separated). Required for /api/admin/* and Settings keys.
# Founder is always included so a missing DO/Fly env var can't silently demote admin UI.
_ADMIN_EMAILS_ENV = [
    e.strip().lower()
    for e in (os.getenv("ADMIN_EMAILS", "") or "").split(",")
    if e.strip()
]
_ADMIN_EMAILS_DEFAULT = {
    "nwalikelv@gmail.com",
}
ADMIN_EMAILS = sorted(_ADMIN_EMAILS_DEFAULT | set(_ADMIN_EMAILS_ENV))

# Temporary / read-only analytics viewers (comma-separated).
# Can open the in-app Analytics page + /api/admin/stats — NOT full admin
# (no keys, credits, niche intel, billing heal, free pro plan, etc.).
_ANALYTICS_EMAILS_ENV = [
    e.strip().lower()
    for e in (os.getenv("ANALYTICS_EMAILS", "") or "").split(",")
    if e.strip()
]
_ANALYTICS_EMAILS_DEFAULT = {
    "yourkingyami@gmail.com",
}
ANALYTICS_EMAILS = sorted(_ANALYTICS_EMAILS_DEFAULT | set(_ANALYTICS_EMAILS_ENV))

# Secret for POST /api/internal/niche-finder/cron (Bearer token). Blank = cron disabled.
CRON_SECRET = (os.getenv("CRON_SECRET", "") or "").strip().strip('"').strip("'")

# Custom BYOK customers — Atlas key only; titles/scripts/thumbs stay on platform.
# Comma-separated env BYOK_EMAILS can add more without a deploy.
_BYOK_EMAILS_ENV = [
    e.strip().lower()
    for e in (os.getenv("BYOK_EMAILS", "") or "").split(",")
    if e.strip()
]
_BYOK_EMAILS_DEFAULT = {
    "javinavarro28@gmail.com",
}
BYOK_EMAILS = sorted(_BYOK_EMAILS_DEFAULT | set(_BYOK_EMAILS_ENV))

# Telemetry (all optional — everything stays inert if these are blank)
POSTHOG_KEY = (os.getenv("POSTHOG_KEY", "") or "").strip()

# Affiliate program (Rewardful, connected to our Stripe in Rewardful's dashboard). Off until the owner sets
# REWARDFUL_PUBLIC_KEY (the public "data-rewardful" key, not a secret) and AFFILIATE_PORTAL_URL (where affiliates sign up).
REWARDFUL_PUBLIC_KEY = (os.getenv("REWARDFUL_PUBLIC_KEY", "") or "").strip()
AFFILIATE_PORTAL_URL = (os.getenv("AFFILIATE_PORTAL_URL", "") or "").strip()
AFFILIATE_COMMISSION_PCT = max(0, int(os.getenv("AFFILIATE_COMMISSION_PCT", "30") or 30))
AFFILIATE_COMMISSION_MONTHS = max(0, int(os.getenv("AFFILIATE_COMMISSION_MONTHS", "12") or 12))
POSTHOG_HOST = (os.getenv("POSTHOG_HOST", "https://us.i.posthog.com") or "").strip()
SENTRY_DSN = (os.getenv("SENTRY_DSN", "") or "").strip()

# Headstart Channels coaching funnel — application link + MailerLite capture
# APPLICATION_URL: Typeform/Calendly link for "Apply" / "Book a call" CTAs
APPLICATION_URL = (os.getenv("APPLICATION_URL", "") or "").strip()
# MailerLite (new) API key and Group ID for /webinar-replay email gate
MAILERLITE_API_KEY = (os.getenv("MAILERLITE_API_KEY", "") or "").strip()
MAILERLITE_GROUP_ID = (os.getenv("MAILERLITE_GROUP_ID", "") or "").strip()

# Object storage (DigitalOcean Spaces / S3). If unset, files stay on local disk.
# Strip whitespace carefully — DO/Fly env paste often leaves a trailing \n.
def _env_clean(name: str) -> str:
    return "".join((os.getenv(name, "") or "").split())

def _env_secret(name: str) -> str:
    # Access keys/secrets: trim ends + quotes only (preserve + / = inside).
    return (os.getenv(name, "") or "").strip().strip('"').strip("'")

SPACES_KEY = _env_secret("SPACES_KEY")
SPACES_SECRET = _env_secret("SPACES_SECRET")
SPACES_BUCKET = _env_clean("SPACES_BUCKET")
SPACES_REGION = _env_clean("SPACES_REGION")                 # e.g. "fra1", "nyc3"
SPACES_ENDPOINT = _env_clean("SPACES_ENDPOINT")            # e.g. "https://fra1.digitaloceanspaces.com"
SPACES_CDN_ENDPOINT = _env_clean("SPACES_CDN_ENDPOINT")    # optional CDN base for public URLs

OUTPUT_DIR = ROOT_DIR / "output"
OUTPUT_DIR.mkdir(exist_ok=True)

VIDEO_WIDTH = 1920
VIDEO_HEIGHT = 1080
VIDEO_FPS = 30

WIKIMEDIA_USER_AGENT = "VideoFactory/1.0 (https://github.com/videofactory; contact@videofactory.dev)"
WIKIMEDIA_API = "https://commons.wikimedia.org/w/api.php"
PEXELS_API = "https://api.pexels.com/v1/search"
PEXELS_VIDEO_API = "https://api.pexels.com/v1/videos/search"
PIXABAY_VIDEO_API = "https://pixabay.com/api/videos/"
HEYGEN_API = "https://api.heygen.com"

SWAP_RATE_PRESETS = {
    "fast": (2, 4),
    "medium": (5, 10),
    "slow": (10, 20),
}
