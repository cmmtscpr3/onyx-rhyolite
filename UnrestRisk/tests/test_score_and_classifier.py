import numpy as np
import pytest

from unrest import ml
from unrest.classify import label
from unrest.stats import stationary_indices

K = "https://megapolitan.kompas.com/read/2022/09/06/12013601/"


@pytest.mark.parametrize("slug,expected", [
    ("demo-tolak-kenaikan-harga-bbm-di-dpr-buruh-jangan-pulang", (True, True, True)),
    ("ribuan-buruh-unjuk-rasa-tuntut-kenaikan-upah", (True, True, True)),
    ("mahasiswa-papua-gelar-aksi-damai-di-jayapura", (True, True, False)),
    ("massa-aksi-bela-palestina-padati-monas-harga-mati", (True, True, False)),
    ("harga-cabai-naik-jelang-lebaran-di-pasar-senen", (True, False, False)),
    ("ketum-demokrat-bertemu-presiden-bahas-koalisi", (True, False, False)),
    ("suporter-persib-ricuh-usai-laga-lawan-persija", (True, False, False)),
    ("demo-hong-kong-ribuan-orang-turun-ke-jalan", (True, False, False)),
])
def test_headlines(slug, expected):
    assert label(K + slug) == expected


def test_foreign_press_is_dropped():
    assert label("https://www.reuters.com/world/indonesia-demo-harga-bbm-buruh-jakarta") == (False, False, False)


def test_score_is_50_at_the_base_rate_and_keeps_the_ranking():
    assert ml.risk_score(.3, .3) == pytest.approx(50)
    p = np.linspace(.01, .99, 50)
    s = ml.risk_score(p, .3)
    assert (np.diff(s) > 0).all() and s.min() >= 0 and s.max() <= 100


def test_bootstrap_blocks_have_the_asked_length():
    i = stationary_indices(20000, 6, np.random.default_rng(0))
    breaks = (np.diff(i) % 20000 != 1).sum()
    assert 20000 / breaks == pytest.approx(6, rel=.1)


def test_confusion_counts():
    c = ml.confusion([1, 1, 0, 0, 0], [1, 0, 1, 0, 0])
    assert (c["tp"], c["fn"], c["fp"], c["tn"]) == (1, 1, 1, 2) and c["precision"] == .5 and c["recall"] == .5
