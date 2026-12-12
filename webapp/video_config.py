"""Funnel videos. One place to paste each Vidalytics embed.

Vidalytics v3 is a div plus a loader script, not an iframe URL. Each video is
the div id, the loader base URL (the folder that contains loader.min.js), and
the aspect padding-top from the embed code.

The VSL is the player under "Step 1: Watch the video below" on
https://headstartchannels.com. That homepage is a separate Vite app, not a
template in this repo. The embed is in /assets/index-CCCa38OK.js.
"""
from __future__ import annotations

import re

_DIV_ID = re.compile(r"^vidalytics_embed_[A-Za-z0-9_]+$")
_BASE = re.compile(r"^https://fast\.vidalytics\.com/embeds/[A-Za-z0-9_]+/[A-Za-z0-9_]+/$")
_PADDING = re.compile(r"^\d{1,3}(?:\.\d{1,2})?%$")

# DIVID, BASE, and PAD are replaced after the values are checked, so a pasted
# id or URL cannot break out of the embed.
_SNIPPET = """<div id="DIVID" style="width: 100%; position:relative; padding-top: PAD;"></div>
<script type="text/javascript">
(function (v, i, d, a, l, y, t, c, s) {
    y='_'+d.toLowerCase();c=d+'L';if(!v[d]){v[d]={};}if(!v[c]){v[c]={};}if(!v[y]){v[y]={};}var vl='Loader',vli=v[y][vl],vsl=v[c][vl + 'Script'],vlf=v[c][vl + 'Loaded'],ve='Embed';
    if (!vsl){vsl=function(u,cb){
        if(t){cb();return;}s=i.createElement("script");s.type="text/javascript";s.async=1;s.src=u;
        if(s.readyState){s.onreadystatechange=function(){if(s.readyState==="loaded"||s.readyState=="complete"){s.onreadystatechange=null;vlf=1;cb();}};}else{s.onload=function(){vlf=1;cb();};}
        i.getElementsByTagName("head")[0].appendChild(s);
    };}
    vsl(l+'loader.min.js',function(){if(!vli){var vlc=v[c][vl];vli=new vlc();}vli.loadScript(l+'player.min.js',function(){var vec=v[d][ve];t=new vec();t.run(a);});});
})(window, document, 'Vidalytics', 'DIVID', 'BASE');
</script>"""

_PLACEHOLDER = (
    '<div class="video-placeholder" role="status">'
    "VSL placeholder. Paste the Vidalytics div id, loader base, and padding-top "
    "into VSL in webapp/video_config.py."
    "</div>"
)


class VidalyticsEmbed:
    def __init__(self, div_id: str, loader_base: str, padding_top: str):
        self.div_id = div_id
        self.loader_base = loader_base
        self.padding_top = padding_top


# Winning call. Used on /call and /applied.
CALL = VidalyticsEmbed(
    div_id="vidalytics_embed_v3szB3EcYEolP8BX",
    loader_base="https://fast.vidalytics.com/embeds/tlH3XS0p/v3szB3EcYEolP8BX/",
    padding_top="56.25%",
)

# Webinar replay. Shown on /webinar-replay after the email gate.
WEBINAR = VidalyticsEmbed(
    div_id="vidalytics_embed_oIHdyfEi_KW5VE3y",
    loader_base="https://fast.vidalytics.com/embeds/tlH3XS0p/oIHdyfEi_KW5VE3y/",
    padding_top="56.21%",
)

# VSL. Same player as the live homepage, under "Step 1: Watch the video below".
VSL = VidalyticsEmbed(
    div_id="vidalytics_embed_FsUeuMprk2STLfto",
    loader_base="https://fast.vidalytics.com/embeds/tlH3XS0p/FsUeuMprk2STLfto/",
    padding_top="56.25%",
)


def render(embed: VidalyticsEmbed) -> str:
    """The Vidalytics v3 embed, or a visible placeholder when the video is not set."""
    if not embed.div_id and not embed.loader_base:
        return _PLACEHOLDER
    if not (_DIV_ID.match(embed.div_id) and _BASE.match(embed.loader_base) and _PADDING.match(embed.padding_top)):
        raise ValueError("Vidalytics embed must be a vidalytics_embed_ id, a fast.vidalytics.com loader base, and a padding-top like 56.25%")
    return _SNIPPET.replace("DIVID", embed.div_id).replace("BASE", embed.loader_base).replace("PAD", embed.padding_top)
