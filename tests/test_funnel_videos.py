"""The coaching funnel pages render Vidalytics from webapp/video_config.py."""
import pytest
from fastapi.testclient import TestClient

from webapp.video_config import CALL, VSL, WEBINAR, VidalyticsEmbed, render
import webapp.server as server


def test_call_embed_is_the_vidalytics_snippet():
    html = render(CALL)
    assert 'id="vidalytics_embed_v3szB3EcYEolP8BX"' in html
    assert "https://fast.vidalytics.com/embeds/tlH3XS0p/v3szB3EcYEolP8BX/" in html
    assert "padding-top: 56.25%" in html
    assert html.count("vidalytics_embed_v3szB3EcYEolP8BX") == 2
    assert "loader.min.js" in html and "player.min.js" in html
    assert ")(window, document, 'Vidalytics', 'vidalytics_embed_v3szB3EcYEolP8BX'," in html


def test_webinar_embed_uses_its_own_ratio():
    html = render(WEBINAR)
    assert 'id="vidalytics_embed_oIHdyfEi_KW5VE3y"' in html
    assert "https://fast.vidalytics.com/embeds/tlH3XS0p/oIHdyfEi_KW5VE3y/" in html
    assert "padding-top: 56.21%" in html
    assert "56.25%" not in html


def test_vsl_is_the_homepage_step_one_player():
    html = render(VSL)
    assert 'id="vidalytics_embed_FsUeuMprk2STLfto"' in html
    assert "https://fast.vidalytics.com/embeds/tlH3XS0p/FsUeuMprk2STLfto/" in html
    assert "padding-top: 56.25%" in html
    assert html.count("vidalytics_embed_FsUeuMprk2STLfto") == 2


def test_embed_config_rejects_a_value_that_could_break_the_script():
    bad = VidalyticsEmbed("vidalytics_embed_x';alert(1)//", CALL.loader_base, CALL.padding_top)
    with pytest.raises(ValueError):
        render(bad)


def test_pages_receive_the_configured_embeds():
    client = TestClient(server.app)
    call = client.get("/call").text
    applied = client.get("/applied").text
    webinar = client.get("/webinar-replay").text
    vsl = client.get("/vsl").text
    assert "vidalytics_embed_v3szB3EcYEolP8BX" in call
    assert "vidalytics_embed_v3szB3EcYEolP8BX" in applied
    assert "fast.vidalytics.com/embeds/tlH3XS0p/v3szB3EcYEolP8BX/" in call
    assert "<template id=\"webinar-embed\">" in webinar
    assert "vidalytics_embed_oIHdyfEi_KW5VE3y" in webinar
    assert "padding-top: 56.21%" in webinar
    assert "vidalytics_embed_FsUeuMprk2STLfto" in vsl
    assert "fast.vidalytics.com/embeds/tlH3XS0p/FsUeuMprk2STLfto/" in vsl
    assert "__CALL_EMBED__" not in call and "__WEBINAR_EMBED__" not in webinar and "__VSL_EMBED__" not in vsl
