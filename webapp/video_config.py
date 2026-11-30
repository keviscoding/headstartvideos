"""
Single place to paste/update funnel video URLs.

Edit these constants with the final embed URLs (YouTube, Vimeo, or a hosted MP4 player URL).
They are HTML-escaped before being inserted into pages.
"""

# YouTube embed example: "https://www.youtube.com/embed/VIDEO_ID?rel=0"
# Vimeo embed example:  "https://player.vimeo.com/video/VIDEO_ID?h=HASH"

# 1) YouTube VSL page video
VSL_EMBED_URL: str = "https://www.youtube.com/embed/VIDEO_ID?rel=0"  # TODO: replace with final VSL embed URL

# 2) Webinar replay video (the 20–30 min webinar unlocked after the email gate)
WEBINAR_EMBED_URL: str = "https://www.youtube.com/embed/VIDEO_ID?rel=0"  # TODO: replace with final webinar embed URL

# 3) Winning-call video (appears on /call and on /applied thank-you)
CALL_EMBED_URL: str = "https://www.youtube.com/embed/VIDEO_ID?rel=0"  # TODO: replace with final winning-call embed URL

