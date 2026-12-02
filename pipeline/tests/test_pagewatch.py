from conftest import FakeResp

from veille.pagewatch import METHOD, stable_fingerprint, watch

BASE = "<html><body><h1>PNDS</h1><ul><li>PNDS sarcoïdose (2024)</li><li>PNDS HTAP (2025)</li></ul>{dyn}</body></html>"


class SeqHttp:
    def __init__(self, pages):
        self.pages = list(pages)

    def get(self, url, **kw):
        return FakeResp(200, text=self.pages.pop(0))


def test_dynamic_lines_ignored():
    a = BASE.format(dyn="<p>Session a8f3c2d19e7b4a61f0c3</p><p>Mis à jour à 14:02</p><div>Visiteurs : 1201</div>")
    b = BASE.format(dyn="<p>Session 77aa01bb02cc03dd04ee</p><p>Mis à jour à 14:03</p><div>Visiteurs : 1202</div>")
    c = BASE.format(dyn="")
    assert stable_fingerprint(a, b)[0] == stable_fingerprint(c, c)[0]


def test_alert_only_on_stable_change():
    p1 = BASE.format(dyn="")
    p2 = BASE.replace("PNDS HTAP (2025)", "PNDS HTAP (2026)").format(dyn="")
    t = [{"id": "x", "name": "Liste PNDS", "url": "https://example.org"}]
    state, alerts = watch(SeqHttp([p1, p1]), t, {}, pause=0)
    assert not alerts and state["x"]["method"] == METHOD
    state, alerts = watch(SeqHttp([p1, p1]), t, state, pause=0)
    assert not alerts
    state, alerts = watch(SeqHttp([p2, p2]), t, state, pause=0)
    assert alerts and alerts[0]["type"] == "page_modifiee"


def test_old_method_state_does_not_alert():
    t = [{"id": "x", "name": "n", "url": "u"}]
    _, alerts = watch(SeqHttp([BASE.format(dyn=""), BASE.format(dyn="")]), t, {"x": {"hash": "ancien"}}, pause=0)
    assert not alerts
