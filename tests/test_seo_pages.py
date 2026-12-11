"""The search pages (2026-11-27): eight pages at clean URLs, their stylesheet, the sitemap, llms.txt, the Viewmax
redirect, and the homepage's structured data, which must say what the page shows word for word."""
import html
import json
import re

from fastapi.testclient import TestClient

import webapp.server as server

SLUGS = ("viblo-alternative", "everygen-alternative", "viblo-vs-everygen", "crayo-alternative", "invideo-alternative",
         "vidiq-alternative", "clipchamp-alternative", "faceless-youtube-video-generator",
         "faceless-youtube-videos-with-claude", "clone-youtube-channel-style", "stick-figure-ai-video-generator",
         "how-to-make-videos-like-zack-d-films", "how-to-make-faceless-youtube-shorts",
         "how-to-make-videos-like-chloe-vs-history", "how-to-make-what-if-videos-with-claude",
         "how-to-make-a-documentary-with-ai", "long-form-ai-video-generator", "how-to-make-horror-stories-with-ai",
         "ai-explainer-video-generator", "ai-cartoon-video-generator", "ai-story-video-generator",
         "how-to-make-mythology-videos-with-ai", "how-to-start-a-faceless-youtube-channel-with-ai", "ai-video-automation",
         "how-to-make-10-minute-videos-with-ai", "how-to-make-biography-videos-with-ai",
         "how-to-make-youtube-shorts-with-claude", "how-to-make-paper-animation-with-ai")


def _ld(page: str) -> list:
    return [json.loads(b) for b in re.findall(r'<script type="application/ld\+json">(.*?)</script>', page, re.S)]


def test_each_page_is_served_at_its_clean_url():
    client = TestClient(server.app)
    assert server.SEO_PAGES == SLUGS
    for slug in SLUGS:
        r = client.get(f"/{slug}")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/html"), slug
        assert f'<link rel="canonical" href="https://channelrecipe.com/{slug}">' in r.text, slug
        assert re.search(r'<link rel="stylesheet" href="/static/seo\.css\?v=[0-9a-f]{10}">', r.text), slug
        assert _ld(r.text), slug  # the JSON-LD parses
        assert 'class="verify"' not in r.text and "<!--" not in r.text.split("<head>")[0], slug
        for rel in set(re.findall(r'"/static/([A-Za-z0-9_./-]+?)(?:\?v=[0-9a-f]+)?"', r.text)):
            assert (server.STATIC_DIR / rel).is_file(), (slug, rel)
        for link in set(re.findall(r'href="/([a-z0-9-]+)"', r.text)):
            if link in SLUGS:
                continue
            assert client.get(f"/{link}", follow_redirects=False).status_code in (200, 302), (slug, link)
    css = client.get("/static/seo.css")
    assert css.status_code == 200 and css.headers["content-type"].startswith("text/css")


def test_sitemap_llms_and_the_viewmax_redirect():
    client = TestClient(server.app)
    xml = client.get("/sitemap.xml").text
    for path in ("/app", *(f"/{s}" for s in SLUGS)):
        assert f"<loc>https://channelrecipe.com{path}</loc>" in xml, path
    llms = client.get("/llms.txt")
    assert llms.status_code == 200 and llms.headers["content-type"].startswith("text/plain")
    assert llms.text.startswith("# ChannelRecipe") and "https://channelrecipe.com/viblo-alternative" in llms.text
    moved = client.get("/viewmax-alternative", follow_redirects=False)
    assert moved.status_code == 301 and moved.headers["location"] == "/everygen-alternative"


def test_homepage_structured_data_matches_the_page():
    page = TestClient(server.app).get("/").text
    assert "<title>ChannelRecipe: AI Faceless YouTube Video Generator, Any Style</title>" in page
    desc = re.search(r'<meta name="description" content="([^"]+)">', page).group(1)
    assert len(desc) <= 160
    h1 = re.sub(r"<[^>]+>", "", re.search(r'<h1 id="hero-title">(.*?)</h1>', page, re.S).group(1))
    assert h1 == "Whole faceless YouTube videos, made by AI, in any style you want"
    blocks = _ld(page)
    graph = {n["@type"]: n for b in blocks for n in b.get("@graph", [])}
    assert set(graph) == {"Organization", "SoftwareApplication"}
    assert not any("[" in u for u in graph["Organization"]["sameAs"])  # no placeholders
    assert TestClient(server.app).get(graph["Organization"]["logo"].replace("https://channelrecipe.com", "")).status_code == 200
    offers = {o["name"]: int(o["price"]) for o in graph["SoftwareApplication"]["offers"]}
    tiers = {t.label: t.monthly_usd for t in server.plans.TIERS.values() if t.public}
    assert offers == tiers, "the structured prices follow the plans"
    # FAQPage: the visible FAQ, word for word, in the same order
    faq = next(b for b in blocks if b.get("@type") == "FAQPage")["mainEntity"]
    section = page[page.index('<section class="faq-section">'):]
    section = section[:section.index("</section>")]
    text = lambda s: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()
    shown = [(text(q), text(a)) for q, a in
             re.findall(r'<div class="faq-q"[^>]*>(.*?)</div>\s*<div class="faq-a">(.*?)</div>', section, re.S)]
    assert [(q["name"], q["acceptedAnswer"]["text"]) for q in faq] == shown and len(shown) >= 8
    for slug in SLUGS:
        assert f'href="/{slug}"' in page, slug  # linked from the footer


def test_guides_faq_markup_matches_the_page_and_they_sell():
    """The four guides (2026-11-30): the FAQPage says what the visible FAQ says, every page asks for the sale more than
    once, and the Zack D Films page says we aren't affiliated."""
    client = TestClient(server.app)
    text = lambda s: re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()
    for slug in ("faceless-youtube-videos-with-claude", "clone-youtube-channel-style", "stick-figure-ai-video-generator",
                 "how-to-make-videos-like-zack-d-films", "how-to-make-faceless-youtube-shorts",
                 "how-to-make-videos-like-chloe-vs-history", "how-to-make-what-if-videos-with-claude",
                 "how-to-make-a-documentary-with-ai", "long-form-ai-video-generator",
                 "how-to-make-horror-stories-with-ai", "ai-explainer-video-generator", "ai-cartoon-video-generator",
                 "ai-story-video-generator", "how-to-make-mythology-videos-with-ai",
                 "how-to-start-a-faceless-youtube-channel-with-ai", "ai-video-automation",
                 "how-to-make-10-minute-videos-with-ai", "how-to-make-biography-videos-with-ai",
         "how-to-make-youtube-shorts-with-claude", "how-to-make-paper-animation-with-ai"):
        page = client.get(f"/{slug}").text
        graph = {n["@type"]: n for b in _ld(page) for n in b.get("@graph", [])}
        shown = [(text(q), text(a)) for q, a in
                 re.findall(r'<summary class="faq-q">(.*?)</summary><div class="faq-a">(.*?)</div>', page, re.S)]
        assert [(q["name"], q["acceptedAnswer"]["text"]) for q in graph["FAQPage"]["mainEntity"]] == shown, slug
        assert len(shown) >= 5 and graph["HowTo"]["step"], slug
        assert page.count('href="/app#local-studio"') >= 6, slug
        # The owner's long-form description is published as he wrote it (165 characters).
        # The owner's descriptions are published as he wrote them (long-form 165, explainer 170, cartoon 177 characters).
        limit = {"long-form-ai-video-generator": 165, "ai-explainer-video-generator": 170,
                 "ai-cartoon-video-generator": 177, "ai-story-video-generator": 203,
                 "how-to-make-mythology-videos-with-ai": 183}.get(slug, 160)
        assert len(re.search(r'<meta name="description" content="([^"]+)">', page).group(1)) <= limit, slug
    zack = client.get("/how-to-make-videos-like-zack-d-films").text
    assert "Not affiliated with or endorsed by Zack D Films" in zack
    chloe = client.get("/how-to-make-videos-like-chloe-vs-history").text
    assert "Not affiliated with or endorsed by Chloe vs History" in chloe


def test_owner_drafts_2026_12_01_ship_clean():
    """The owner's two drafts: no draft markers, short titles, no earnings or YouTube-safe claims, no free trial offer."""
    client = TestClient(server.app)
    for slug in ("how-to-make-faceless-youtube-shorts", "how-to-make-videos-like-chloe-vs-history"):
        page = client.get(f"/{slug}").text
        for bad in ("FOUNDER CONFIRM", "[VIDEO", "YouTube-safe", "2.1B", "noindex"):
            assert bad not in page, (slug, bad)
        assert len(re.search(r"<title>(.*?)</title>", page).group(1)) <= 60, slug
        assert page.count("<h1") == 1 and "Last checked: 1 Dec 2026" in page, slug
        assert "Disclosure: we make ChannelRecipe Studio" in page, slug


def test_owner_drafts_2026_12_02_ship_clean():
    """What If videos with Claude + documentaries with AI: clean claims, own canonical, in the sitemap with a lastmod,
    linked from the footer and from the pages the drafts named."""
    client = TestClient(server.app)
    sitemap = client.get("/sitemap.xml").text
    for slug in ("how-to-make-what-if-videos-with-claude", "how-to-make-a-documentary-with-ai"):
        page = client.get(f"/{slug}").text
        for bad in ("FOUNDER CONFIRM", "[VIDEO", "YouTube-safe", "2.1B", "noindex", "RPM", "free trial", "<iframe"):
            assert bad not in page or (bad == "free trial" and "There is no free trial" in page), (slug, bad)
        assert len(re.search(r"<title>(.*?)</title>", page).group(1)) <= 60, slug
        assert f'<link rel="canonical" href="https://channelrecipe.com/{slug}">' in page, slug
        assert page.count("<h1") == 1 and "Last checked: 2 Dec 2026" in page, slug
        assert "Disclosure: we make ChannelRecipe Studio" in page, slug
        assert page.count('href="/app#local-studio"') >= 3, slug
        assert "$49" in page and "$79" in page and "$119" in page, slug
        assert f"<loc>https://channelrecipe.com/{slug}</loc><lastmod>2026-12-02</lastmod>" in sitemap, slug
        assert f'href="/{slug}"' in client.get("/").text, slug
    for src in ("/stick-figure-ai-video-generator", "/clone-youtube-channel-style"):
        assert 'href="/how-to-make-what-if-videos-with-claude"' in client.get(src).text, src
    assert 'href="/how-to-make-a-documentary-with-ai"' in client.get("/3d-harness").text


def test_owner_drafts_2026_12_03_ship_clean():
    """Long-form AI video generator + horror stories with AI: titles as the owner wrote them, own canonical, in the
    sitemap with a lastmod, linked from the footer and from related guides."""
    client = TestClient(server.app)
    sitemap = client.get("/sitemap.xml").text
    llms = client.get("/llms.txt").text
    titles = {"long-form-ai-video-generator": "Long-Form AI Video Generator for YouTube: Whole Videos from a Title",
              "how-to-make-horror-stories-with-ai": "How to Make Horror Story Videos with AI (Shorts and Long Videos)"}
    for slug, title in titles.items():
        page = client.get(f"/{slug}").text
        for bad in ("FOUNDER CONFIRM", "[VIDEO", "YouTube-safe", "noindex", "RPM", "free trial", "<iframe", "**", "```"):
            assert bad not in page, (slug, bad)
        assert f"<title>{title}</title>" in page, slug
        assert f'<link rel="canonical" href="https://channelrecipe.com/{slug}">' in page, slug
        assert f'<meta property="og:url" content="https://channelrecipe.com/{slug}">' in page, slug
        assert page.count("<h1") == 1 and "Last checked: 3 Dec 2026" in page, slug
        assert "Disclosure: we make ChannelRecipe Studio" in page, slug
        assert page.count('href="/app#local-studio"') >= 3, slug
        assert "$49" in page and "$79" in page and "$119" in page, slug
        assert f"<loc>https://channelrecipe.com/{slug}</loc><lastmod>2026-12-03</lastmod>" in sitemap, slug
        assert f"https://channelrecipe.com/{slug}" in llms, slug
        assert f'href="/{slug}"' in client.get("/").text, slug
        steps = next(n for b in _ld(page) for n in b.get("@graph", []) if n["@type"] == "HowTo")["step"]
        assert len(steps) == 5 and not any("<" in s["text"] for s in steps), slug
    for src in ("/how-to-make-a-documentary-with-ai", "/faceless-youtube-video-generator",
                "/faceless-youtube-videos-with-claude", "/clone-youtube-channel-style"):
        assert '<a href="/long-form-ai-video-generator"><b>' in client.get(src).text, src
    for src in ("/how-to-make-faceless-youtube-shorts", "/how-to-make-videos-like-zack-d-films"):
        assert '<a href="/how-to-make-horror-stories-with-ai"><b>' in client.get(src).text, src


def test_owner_drafts_2026_12_04_ship_clean():
    """AI explainer + AI cartoon video generator: titles as the owner wrote them, own canonical, in the sitemap with a
    lastmod, in llms.txt, linked from the homepage footer and from related guides."""
    client = TestClient(server.app)
    sitemap = client.get("/sitemap.xml").text
    llms = client.get("/llms.txt").text
    titles = {"ai-explainer-video-generator": "AI Explainer Video Generator for YouTube: Whole Explainers from a Title",
              "ai-cartoon-video-generator": "AI Cartoon Video Generator for YouTube: Whole Cartoon Videos, One Consistent Look"}
    for slug, title in titles.items():
        page = client.get(f"/{slug}").text
        for bad in ("FOUNDER CONFIRM", "[VIDEO", "YouTube-safe", "noindex", "RPM", "free trial", "<iframe", "**", "```"):
            assert bad not in page, (slug, bad)
        assert f"<title>{title}</title>" in page, slug
        assert f'<link rel="canonical" href="https://channelrecipe.com/{slug}">' in page, slug
        assert page.count("<h1") == 1 and "Last checked: 4 Dec 2026" in page, slug
        assert "Disclosure: we make ChannelRecipe Studio" in page, slug
        assert page.count('href="/app#local-studio"') >= 3, slug
        assert "$49" in page and "$79" in page and "$119" in page, slug
        assert '<code class="cmd">/plugin install channelrecipe' in page, slug
        assert f"<loc>https://channelrecipe.com/{slug}</loc><lastmod>2026-12-04</lastmod>" in sitemap, slug
        assert f"https://channelrecipe.com/{slug}" in llms, slug
        assert f'href="/{slug}"' in client.get("/").text, slug
    for src in ("/stick-figure-ai-video-generator", "/how-to-make-videos-like-zack-d-films"):
        assert '<a href="/ai-explainer-video-generator"><b>' in client.get(src).text, src
    for src in ("/how-to-make-videos-like-chloe-vs-history", "/how-to-make-what-if-videos-with-claude"):
        assert '<a href="/ai-cartoon-video-generator"><b>' in client.get(src).text, src


def test_owner_drafts_2026_12_05_ship_clean():
    """AI story video generator + mythology videos with AI: titles as the owner wrote them, own canonical, HowTo steps from
    the draft's step list, plan cards, in the sitemap with a lastmod, in llms.txt, linked from the homepage and related guides."""
    client = TestClient(server.app)
    sitemap = client.get("/sitemap.xml").text
    llms = client.get("/llms.txt").text
    home = client.get("/").text
    titles = {"ai-story-video-generator": ("AI Story Video Generator for YouTube: Whole Story Videos in One Consistent Style", 5),
              "how-to-make-mythology-videos-with-ai": ("How to Make Mythology Videos with AI (and Claude): Long Videos and Shorts", 6)}
    for slug, (title, steps) in titles.items():
        page = client.get(f"/{slug}").text
        for bad in ("FOUNDER CONFIRM", "[VIDEO", "YouTube-safe", "noindex", "RPM", "free trial", "<iframe", "**", "```"):
            assert bad not in page, (slug, bad)
        assert f"<title>{title}</title>" in page, slug
        assert f'<link rel="canonical" href="https://channelrecipe.com/{slug}">' in page, slug
        assert page.count("<h1") == 1 and "Last checked: 5 Dec 2026" in page, slug
        graph = {n["@type"]: n for b in _ld(page) for n in b.get("@graph", [])}
        assert len(graph["HowTo"]["step"]) == steps, slug
        assert page.count('class="plan') >= 3 and "$49" in page and "$79" in page and "$119" in page, slug
        assert f"<loc>https://channelrecipe.com/{slug}</loc><lastmod>2026-12-05</lastmod>" in sitemap, slug
        assert f"https://channelrecipe.com/{slug}" in llms, slug
        assert f'href="/{slug}"' in home, slug
    assert '<code class="cmd">/niche-agent mythology</code>' in client.get("/how-to-make-mythology-videos-with-ai").text
    for src in ("/stick-figure-ai-video-generator", "/how-to-make-horror-stories-with-ai", "/ai-cartoon-video-generator"):
        assert '<a href="/ai-story-video-generator"><b>' in client.get(src).text, src
    for src in ("/how-to-make-a-documentary-with-ai", "/how-to-make-videos-like-chloe-vs-history", "/ai-cartoon-video-generator"):
        assert '<a href="/how-to-make-mythology-videos-with-ai"><b>' in client.get(src).text, src


def test_owner_drafts_2026_12_06_ship_clean():
    """Start a faceless channel with AI + AI video automation: titles as the owner wrote them, own canonical, HowTo steps
    (Step N headings / How it works), pricing tables as plan cards, in the sitemap with a lastmod, in llms.txt, linked
    from the homepage and related guides, and none of the owner's banned claims."""
    client = TestClient(server.app)
    sitemap = client.get("/sitemap.xml").text
    llms = client.get("/llms.txt").text
    home = client.get("/").text
    titles = {"how-to-start-a-faceless-youtube-channel-with-ai": ("How to Start a Faceless YouTube Channel With AI (2026)", 7),
              "ai-video-automation": ("AI Video Automation for YouTube: Whole Videos From a Title", 3)}
    for slug, (title, steps) in titles.items():
        page = client.get(f"/{slug}").text
        for bad in ("FOUNDER CONFIRM", "[VIDEO", "YouTube-safe", "noindex", "RPM", "free trial", "2.1B", "<iframe", "**", "```",
                    "&lt;strong&gt;"):
            assert bad not in page, (slug, bad)
        assert f"<title>{title}</title>" in page, slug
        assert f'<link rel="canonical" href="https://channelrecipe.com/{slug}">' in page, slug
        assert page.count("<h1") == 1 and "Last checked: 6 Dec 2026" in page, slug
        graph = {n["@type"]: n for b in _ld(page) for n in b.get("@graph", [])}
        assert len(graph["HowTo"]["step"]) == steps, slug
        assert all("<" not in s["text"] for s in graph["HowTo"]["step"]), slug
        assert page.count('class="plan"') == 3 and "$49" in page and "$79" in page and "$119" in page, slug
        assert 'class="final-cta"' in page and page.count('href="/app#local-studio"') >= 5, slug
        assert f"<loc>https://channelrecipe.com/{slug}</loc><lastmod>2026-12-06</lastmod>" in sitemap, slug
        assert f"https://channelrecipe.com/{slug}" in llms, slug
        assert f'href="/{slug}"' in home, slug
    for src in ("/faceless-youtube-video-generator", "/faceless-youtube-videos-with-claude", "/how-to-make-faceless-youtube-shorts"):
        assert '<a href="/how-to-start-a-faceless-youtube-channel-with-ai"><b>' in client.get(src).text, src
    for src in ("/faceless-youtube-videos-with-claude", "/long-form-ai-video-generator", "/clone-youtube-channel-style"):
        assert '<a href="/ai-video-automation"><b>' in client.get(src).text, src


def test_owner_drafts_2026_12_08_ship_clean():
    """10-minute videos with AI + biography videos with AI: titles as the owner wrote them, own canonical, HowTo from the
    "### N." steps, pricing tables as plan cards, the "Get started" line as the final CTA, in the sitemap with a lastmod, in
    llms.txt, linked from the homepage, from each other and from the pages his README named, and none of his banned claims."""
    client = TestClient(server.app)
    sitemap = client.get("/sitemap.xml").text
    llms = client.get("/llms.txt").text
    home = client.get("/").text
    titles = {"how-to-make-10-minute-videos-with-ai": "How to Make 10 Minute Videos With AI (Step by Step)",
              "how-to-make-biography-videos-with-ai": "How to Make Biography Videos With AI: Faceless, Step by Step"}
    for slug, title in titles.items():
        page = client.get(f"/{slug}").text
        for bad in ("FOUNDER CONFIRM", "[VIDEO", "YouTube-safe", "noindex", "RPM", "free trial", "2.1B", "<iframe", "**", "```",
                    "&lt;strong&gt;", "(draft"):
            assert bad not in page, (slug, bad)
        assert f"<title>{title}</title>" in page, slug
        assert f'<link rel="canonical" href="https://channelrecipe.com/{slug}">' in page, slug
        assert page.count("<h1") == 1 and "Last checked: 8 Dec 2026" in page, slug
        assert "Claude Pro or Max" in page and "Kie.ai or Atlas Cloud" in page, slug
        graph = {n["@type"]: n for b in _ld(page) for n in b.get("@graph", [])}
        assert len(graph["HowTo"]["step"]) == 6, slug
        assert all("<" not in s["text"] and not s["text"].endswith(":") for s in graph["HowTo"]["step"]), slug
        assert page.count('class="plan"') == 3 and "$49" in page and "$79" in page and "$119" in page, slug
        assert 'class="final-cta"' in page and page.count('href="/app#local-studio"') >= 5, slug
        assert f"<loc>https://channelrecipe.com/{slug}</loc><lastmod>2026-12-08</lastmod>" in sitemap, slug
        assert f"https://channelrecipe.com/{slug}" in llms, slug
        assert f'href="/{slug}"' in home, slug
    for src, dst in (("/long-form-ai-video-generator", "how-to-make-10-minute-videos-with-ai"),
                     ("/how-to-make-biography-videos-with-ai", "how-to-make-10-minute-videos-with-ai"),
                     ("/how-to-make-a-documentary-with-ai", "how-to-make-biography-videos-with-ai"),
                     ("/how-to-make-10-minute-videos-with-ai", "how-to-make-biography-videos-with-ai")):
        assert f'<a href="/{dst}"><b>' in client.get(src).text, (src, dst)


def test_owner_drafts_2026_12_11_ship_clean():
    """YouTube Shorts with Claude + paper animation with AI: titles as the owner wrote them, own canonical, HowTo from the
    "### N." steps, plan cards, the "**Lead.** sentence **[Get started]**" line as the final CTA (its sentence kept), FAQ
    structured data in plain text (a draft had a Markdown link in an answer), sitemap + llms.txt + homepage + cross-links."""
    client = TestClient(server.app)
    sitemap = client.get("/sitemap.xml").text
    llms = client.get("/llms.txt").text
    home = client.get("/").text
    pages = {"how-to-make-youtube-shorts-with-claude": ("How to Make YouTube Shorts With Claude (Step by Step, 2026)", 6, "Ask for it in one line"),
             "how-to-make-paper-animation-with-ai": ("How to Make Paper Animation With AI (Full YouTube Videos)", 5, "Pick Paper Economics or clone")}
    for slug, (title, steps, final_sub) in pages.items():
        page = client.get(f"/{slug}").text
        for bad in ("FOUNDER CONFIRM", "[VIDEO", "YouTube-safe", "noindex", "RPM", "free trial", "2.1B", "<iframe", "**", "```",
                    "&lt;strong&gt;", "(draft", "](/"):
            assert bad not in page, (slug, bad)
        assert f"<title>{title}</title>" in page, slug
        assert f'<link rel="canonical" href="https://channelrecipe.com/{slug}">' in page, slug
        assert page.count("<h1") == 1 and "Last checked: 11 Dec 2026" in page, slug
        assert "Claude Pro or Max" in page and "Kie.ai or Atlas Cloud" in page, slug
        graph = {n["@type"]: n for b in _ld(page) for n in b.get("@graph", [])}
        assert len(graph["HowTo"]["step"]) == steps, slug
        assert all("[" not in q["acceptedAnswer"]["text"] for q in graph["FAQPage"]["mainEntity"]), slug
        assert page.count('class="plan"') == 3 and "$49" in page and "$79" in page and "$119" in page, slug
        final = page[page.index('class="final-cta"'):]
        assert final_sub in final and 'href="/app#local-studio"' in final, slug
        assert f"<loc>https://channelrecipe.com/{slug}</loc><lastmod>2026-12-11</lastmod>" in sitemap, slug
        assert f"https://channelrecipe.com/{slug}" in llms, slug
        assert f'href="/{slug}"' in home, slug
    for src, dst in (("/faceless-youtube-videos-with-claude", "how-to-make-youtube-shorts-with-claude"),
                     ("/how-to-make-faceless-youtube-shorts", "how-to-make-youtube-shorts-with-claude"),
                     ("/ai-explainer-video-generator", "how-to-make-paper-animation-with-ai"),
                     ("/clone-youtube-channel-style", "how-to-make-paper-animation-with-ai")):
        assert f'<a href="/{dst}"><b>' in client.get(src).text, (src, dst)
