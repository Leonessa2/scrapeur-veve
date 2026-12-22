"""22/12/2026 : le corps d'un autre article ne doit plus entrer dans C-BLOG."""
import copy
import datetime as dt

from scraper import blog, blog_relire

AR = "VeVe Comic Bubbles AR Quest: Create, Share and Earn Rewards. Step into AR."
JOUR = dt.date(2026, 12, 9)


def art(slug="frank", texte="Frank Miller, creator of Sin City, has died at 69.", **k):
    return {"slug": slug, "date": "2026-12-08", "title": "Remembering Frank Miller",
            "excerpt": "Frank Miller, creator of Sin City, has died", "content": texte, **k}


def test_bon_texte_garde():
    assert blog.ecarter_suspects([art()], {}, JOUR) == [art()]


def test_premier_mauvais_texte_ecarte_sans_jumeau():
    assert blog.ecarter_suspects([art(texte=AR)], {}, JOUR) == []


def test_copie_exacte_ecartee():
    bon = art()["content"]
    assert blog.ecarter_suspects([art()], {"autre": bon}, JOUR) == []
    deux = [art("a"), art("b")]
    assert [a["slug"] for a in blog.ecarter_suspects(deux, {}, JOUR)] == ["a"]


def test_apres_sept_jours_on_prend_quand_meme():
    assert blog.ecarter_suspects([art(texte=AR)], {}, dt.date(2026, 12, 15))


def test_article_deja_recupere_ou_sans_texte_jamais_ecarte():
    sans = {k: v for k, v in art("neuf").items() if k != "content"}
    assert blog.ecarter_suspects([art(texte=AR), sans], {"frank": AR}, JOUR) == [art(texte=AR), sans]


def test_pas_de_quoi_juger():
    assert blog.coherence({"title": "VeVe", "content": "x"}) == 1.0


class Onglet:
    def __init__(self, g): self.g = g; self.n = 0
    def get_all_values(self): return copy.deepcopy(self.g)
    def col_values(self, i): return [l[i - 1] for l in self.g]
    def batch_update(self, maj, value_input_option):
        for m in maj:
            self.n += 1
            self.g[int(m["range"][1:]) - 1][ord(m["range"][0]) - 65] = m["values"][0][0]


def onglet():
    def l(a): return [str(a.get(c, "")) for c in blog.BLOG_HEADER]
    return Onglet([list(blog.BLOG_HEADER), l(art(texte=AR, url="u1", reading_time="4 minutes")),
                   l(art("bon", url="u2"))])


PAGE = ('<meta name="twitter:label1" content="Time to read"><meta name="twitter:data1" '
        'content="5 minutes"><div class="spnc-entry-content">Remembering Frank Miller, creator, '
        'Sin City, long tribute</div>')


def test_relire_simulation_n_ecrit_rien():
    ws = onglet(); avant = copy.deepcopy(ws.g)
    assert blog_relire.relire(ws, ["frank"], False, lambda u: PAGE) == 0
    assert ws.g == avant


def test_relire_remplace_seulement_la_ligne():
    ws = onglet(); bon = list(ws.g[2])
    assert blog_relire.relire(ws, ["frank", "bon"], True, lambda u: PAGE) == 0
    assert "tribute" in ws.g[1][8] and ws.g[1][6] == "5 minutes" and ws.g[2] == bon and ws.n == 2


def test_relire_refuse_un_texte_encore_faux():
    ws = onglet(); avant = copy.deepcopy(ws.g)
    assert blog_relire.relire(ws, ["frank"], True,
                              lambda u: f'<div class="entry-content">{AR}</div>') == 1
    assert ws.g == avant
