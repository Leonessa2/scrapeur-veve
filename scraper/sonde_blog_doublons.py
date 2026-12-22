"""Sonde SANS ECRITURE (22/12/2026) : textes identiques dans 📝C-BLOG.

Liste chaque groupe de lignes qui partagent le meme `content`, avec de quoi
comprendre d'ou vient le texte. N'ecrit rien, ne poste rien."""
import os
import sys
from collections import defaultdict

from scraper import blog, sheets


def main() -> int:
    ws = sheets._client().open_by_key(os.environ["SHEET_ID"]).worksheet(blog.BLOG_TAB)
    lignes = ws.get_all_records()
    groupes = defaultdict(list)
    for r in lignes:
        t = " ".join(str(r.get("content", "")).split())
        if t:
            groupes[t].append(r)
    doubles = [(t, g) for t, g in groupes.items() if len(g) > 1]
    print(f"[doublons] lignes={len(lignes)} groupes={len(doubles)}")
    for t, g in sorted(doubles, key=lambda x: -len(x[1])):
        print(f"[doublons] --- {len(g)} lignes, {len(t)} car. : {t[:160]!r} ... {t[-160:]!r}")
        for r in g:
            print("[doublons]   " + " | ".join(str(r.get(k, ""))[:110] for k in (
                "slug", "date", "first_seen", "last_seen", "title", "author",
                "reading_time", "excerpt", "url")))
    notes = sorted((blog.coherence(r), str(r.get("slug")), str(r.get("first_seen")),
                    str(r.get("title"))[:70]) for r in lignes
                   if "veve.me" in str(r.get("url")))
    for seuil in (0.05, 0.1, 0.15, 0.2, 0.25, 0.3, 0.4):
        print(f"[coherence] sous {seuil:.2f} : {sum(n[0] < seuil for n in notes)} / {len(notes)}")
    for n in notes[:45]:
        print(f"[coherence] {n[0]:.2f} | {n[1]} | {n[2]} | {n[3]}")
    print("[doublons] --- lignes vues depuis le 01/12")
    for r in lignes:
        if str(r.get("first_seen", "")) >= "2026-12" and str(r.get("first_seen", ""))[:2] == "20":
            c = str(r.get("content", ""))
            print(f"[recent] {r['first_seen']} {r['slug']} | {r['title'][:60]} | {len(c)} | {c[:90]!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
