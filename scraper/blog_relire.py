"""Relit des articles precis et remplace leur texte FAUX dans 📝C-BLOG.

Outil de reparation, lance a la main (blog.yml, champ « relire »). Ecrit
UNIQUEMENT les cellules `content` et `reading_time` des slugs demandes : ni
effacement, ni tri, ni autre ligne touchee. Refuse si le nouveau texte est
lui-meme suspect, ou si le texte en place semble deja bon (CONTRAT.md : un
texte juste ne bouge plus).

Env : BLOG_RELIRE (slugs separes par des virgules), BLOG_ECRIRE (true/false).
"""
from __future__ import annotations

import os
import sys

from scraper import blog


def relire(ws, slugs, ecrire: bool, lire_page) -> int:
    grille = ws.get_all_values()
    entete = grille[0]
    col = {c: entete.index(c) for c in ("slug", "url", "title", "excerpt",
                                        "content", "reading_time")}
    lignes = {l[col["slug"]]: i for i, l in enumerate(grille[1:], start=2)}
    textes = {l[col["slug"]]: l[col["content"]] for l in grille[1:]}
    maj, refus = [], 0
    for slug in slugs:
        n = lignes.get(slug)
        if n is None:
            print(f"::error::{slug} : absent de l'onglet"); refus += 1; continue
        rec = {c: grille[n - 1][i] for c, i in col.items()}
        autres = {blog._empreinte(t): s for s, t in textes.items() if s != slug}
        avant = blog.raison_suspecte(rec, autres)
        if not avant:
            print(f"{slug} : texte en place juge bon, rien a faire"); continue
        html = lire_page(rec["url"])
        neuf = blog.parse_article(html) if html else {}
        cand = {**rec, "content": neuf.get("content", "")}
        raison = ("page ou texte vide" if not cand["content"].strip()
                  else blog.raison_suspecte(cand, autres))
        if raison:
            print(f"::error::{slug} : nouveau texte refuse, {raison}"); refus += 1; continue
        textes[slug] = cand["content"]
        temps = neuf.get("reading_time") or rec["reading_time"]
        print(f"{slug} (ligne {n}) : {avant}\n    {len(rec['content'])} -> "
              f"{len(cand['content'])} car., {rec['reading_time']} -> {temps}, "
              f"coherence {blog.coherence(rec):.0%} -> {blog.coherence(cand):.0%}\n"
              f"    debut : {cand['content'][:120]!r}")
        for c, v in (("content", cand["content"]), ("reading_time", temps)):
            maj.append({"range": f"{chr(65 + col[c])}{n}", "values": [[v]]})
    if maj and ecrire:
        # Un autre travail a-t-il retrie l'onglet entre-temps ? On relit les slugs.
        if ws.col_values(col["slug"] + 1) != [l[col["slug"]] for l in grille]:
            print("::error::onglet modifie pendant la lecture, rien ecrit"); return 1
        ws.batch_update(maj, value_input_option="RAW")
        relu = ws.get_all_values()
        ok = all(relu[lignes[s] - 1][col["content"]] == textes[s]
                 for s in slugs if s in lignes)
        intact = all(a == b for i, (a, b) in enumerate(zip(grille, relu), start=1)
                     if i not in {lignes.get(s) for s in slugs})
        print(f"ecrit : {len(maj)} cellules ; relecture {'OK' if ok else 'KO'} ; "
              f"autres lignes {'intactes' if intact else 'MODIFIEES'}")
        if not (ok and intact and len(grille) == len(relu)):
            return 1
    elif maj:
        print(f"simulation : {len(maj)} cellules seraient ecrites")
    return 1 if refus else 0


def main() -> int:
    slugs = [s.strip() for s in os.environ.get("BLOG_RELIRE", "").split(",") if s.strip()]
    _, ws = blog._open(os.environ["SHEET_ID"])
    session = blog._session()
    return relire(ws, slugs, os.environ.get("BLOG_ECRIRE", "").lower() == "true",
                  lambda u: blog._get(session, u))


if __name__ == "__main__":
    sys.exit(main())
