"""
VeVe blog scraper — article catalogue with FULL article content.

Source
------
The VeVe blog (https://www.veve.me/blog/) is a classic server-rendered WordPress
site (Yoast SEO). Two levels are scraped:

1. Listing pages (/blog/page/N/) — one card per article gives the title, its
   permalink, the primary category, the tags, the excerpt, the date and the
   cover image. No JavaScript rendering needed.
2. Each article page — for the FULL body text (div.entry-content) plus the
   author, reading time, precise excerpt and cover image, all exposed cleanly in
   the page's <meta> tags (article:published_time, twitter "Written by" /
   "Time to read", og:description, og:image).

Discretion / volume: article pages are only fetched for articles NOT already in
the sheet (or whose content cell is empty). So the first run does a full backfill
(~1 request per article, ~1000 total), and every later run only fetches the
handful of brand-new posts.

WordPress permalinks are the stable anchors we parse the listing against:
    - category links   ->  href contains  /blog/category/
    - tag links        ->  href contains  /blog/tag/
    - the date link    ->  title="date-time"  (href like /2026/07)
    - the article link ->  /blog/<cat-path>/<slug>/  (not category/tag/page)

Rows are upserted by slug and never deleted (a source hiccup can't wipe the tab).

Runs on demand (scraper/blog_run.py). Env: GOOGLE_SERVICE_ACCOUNT_JSON, SHEET_ID,
BLOG_MAX_PAGES (0 = all listing pages), BLOG_WITH_CONTENT (default true),
BLOG_MAX_NEW (0 = no cap on article fetches per run).
"""

from __future__ import annotations

import datetime as _dt
import re
import os
import csv
import time
from typing import Any, Dict, List, Optional, Set

import requests
from bs4 import BeautifulSoup

from scraper import sheets
from scraper.ecriture_sure import reecrire

BLOG_BASE = "https://www.veve.me/blog"
BLOG_TAB = "📝C-BLOG"
BLOG_HEADER = [
    "slug", "date", "title", "category", "tags", "author", "reading_time",
    "excerpt", "content", "url", "image_url", "first_seen", "last_seen",
]
KEY = "slug"
CONTENT_COL = "content"

REQUEST_TIMEOUT = 60
MAX_RETRIES = 4
RETRY_BACKOFF = 3            # seconds * attempt
PAUSE_BETWEEN_PAGES = 0.5    # between listing pages
PAUSE_BETWEEN_ARTICLES = 0.25  # between article-page fetches
SAFETY_PAGE_CAP = 200        # never loop forever
CONTENT_MAX_CHARS = 45000    # Google Sheets cell limit is 50k; keep a margin

USER_AGENT = "veve-blog-sync/1.0 (personal catalogue export)"

_CAT_RE = re.compile(r"/blog/category/", re.I)
_TAG_RE = re.compile(r"/blog/tag/", re.I)
_PAGE_RE = re.compile(r"/blog/page/\d+", re.I)
_DATE_HREF_RE = re.compile(r"/20\d\d/\d\d", re.I)
_AUTHOR_RE = re.compile(r"/author/", re.I)
# an article permalink: /blog/<something>/…/<slug>/  (excludes category/tag/page)
_ARTICLE_RE = re.compile(r"/blog/(?!category/|tag/|page/)[^?#]+/[^?#]+/?$", re.I)
_NOISE_CLASS_RE = re.compile(
    r"(related|share|social|post-navigation|comments?|author-box|newsletter)", re.I)


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
    })
    return s


def _get(session: requests.Session, url: str) -> Optional[str]:
    """GET a page. Returns HTML, or None on a 404 (past the last page / gone)."""
    last_err: Optional[Exception] = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            r = session.get(url, timeout=REQUEST_TIMEOUT)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.text
        except Exception as e:
            last_err = e
            wait = RETRY_BACKOFF * attempt
            print(f"    request failed (attempt {attempt}/{MAX_RETRIES}): {e} "
                  f"— retrying in {wait}s", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"Gave up fetching {url}: {last_err}")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _slug_from_url(url: str) -> str:
    path = re.sub(r"[?#].*$", "", url or "").rstrip("/")
    return path.rsplit("/", 1)[-1] if path else ""


def _parse_date(text: str) -> str:
    """'July 6, 2026' -> '2026-07-06' (empty string if unparseable)."""
    t = (text or "").strip()
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
        try:
            return _dt.datetime.strptime(t, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return ""


def _img_src(img) -> str:
    if img is None:
        return ""
    for attr in ("data-src", "data-lazy-src", "src"):
        v = img.get(attr)
        if v and not v.startswith("data:"):
            return v.strip()
    srcset = img.get("srcset") or img.get("data-srcset")
    if srcset:
        return srcset.split(",")[0].strip().split(" ")[0]
    return ""


# ---------------------------------------------------------------------------
# Listing parsing
# ---------------------------------------------------------------------------

def _card_containers(soup: BeautifulSoup) -> List[Any]:
    """One container element per article card. Primary: WordPress <article>.
    Fallback: the parent of each article-title heading."""
    articles = soup.find_all("article")
    if articles:
        return articles
    seen: List[str] = []
    containers: List[Any] = []
    for h in soup.find_all(re.compile(r"^h[1-4]$")):
        a = h.find("a", href=True)
        if a and _ARTICLE_RE.search(a["href"]) and a["href"] not in seen:
            seen.append(a["href"])
            containers.append(h.parent or h)
    return containers


def _extract_card(card) -> Optional[Dict[str, Any]]:
    anchors = card.find_all("a", href=True)
    if not anchors:
        return None

    category = ""
    tags: List[str] = []
    date = ""
    title = ""
    url = ""

    for a in anchors:
        href = a["href"]
        txt = a.get_text(" ", strip=True)
        if _CAT_RE.search(href):
            if not category:
                category = txt
        elif _TAG_RE.search(href):
            if txt:
                tags.append(txt)
        elif a.get("title") == "date-time" or _DATE_HREF_RE.search(href):
            if not date:
                date = _parse_date(txt)
        elif _ARTICLE_RE.search(href) and _PAGE_RE.search(href) is None:
            if txt and txt.lower() != "read more" and len(txt) > len(title):
                title, url = txt, href
            elif not url:
                url = href

    if not url:
        return None

    heading = card.find(re.compile(r"^h[1-4]$"))
    if heading:
        h_txt = heading.get_text(" ", strip=True)
        if h_txt:
            title = h_txt

    excerpt = ""
    for p in card.find_all("p"):
        t = p.get_text(" ", strip=True)
        if t and t.lower() != "read more" and t != title:
            excerpt = t
            break

    image_url = _img_src(card.find("img"))

    return {
        "slug": _slug_from_url(url),
        "date": date,
        "title": title,
        "category": category,
        "tags": ", ".join(dict.fromkeys(tags)),
        "excerpt": excerpt,
        "url": re.sub(r"[?#].*$", "", url),
        "image_url": image_url,
    }


def parse_listing(html: str) -> List[Dict[str, Any]]:
    """All article cards on one listing page."""
    soup = BeautifulSoup(html, "html.parser")
    out: List[Dict[str, Any]] = []
    for card in _card_containers(soup):
        rec = _extract_card(card)
        if rec and rec.get("slug"):
            out.append(rec)
    return out


def scrape_blog(max_pages: int = 0) -> List[Dict[str, Any]]:
    """Walk the blog listing pages and return one row per article (deduped by slug)."""
    session = _session()
    by_slug: Dict[str, Dict[str, Any]] = {}
    page = 1
    cap = max_pages if max_pages > 0 else SAFETY_PAGE_CAP
    while page <= cap:
        url = f"{BLOG_BASE}/" if page == 1 else f"{BLOG_BASE}/page/{page}/"
        try:
            html = _get(session, url)
        except RuntimeError as e:
            if page == 1:
                raise
            # 29/11/2026 : veve.me bloque parfois les pages 2+ depuis GitHub
            # (boucle de redirections puis 403). La page 1 porte les nouveaux
            # articles : on garde ce qui est lu au lieu de tout faire échouer.
            print(f"    page {page} bloquee, arret de la liste ici : {e}", flush=True)
            break
        if html is None:
            break
        cards = parse_listing(html)
        if not cards:
            break
        new = 0
        for c in cards:
            if c["slug"] not in by_slug:
                new += 1
            by_slug[c["slug"]] = c
        print(f"    page {page}: {len(cards)} cards ({len(by_slug)} unique so far)",
              flush=True)
        if new == 0 and page > 1:
            break
        page += 1
        time.sleep(PAUSE_BETWEEN_PAGES)

    articles = list(by_slug.values())
    articles.sort(key=lambda r: (r.get("date", ""), r.get("slug", "")), reverse=True)
    print(f"TOTAL blog articles listed: {len(articles)} (scanned {page - 1} page(s))",
          flush=True)
    return articles


# ---------------------------------------------------------------------------
# Article-page parsing (full content + author + reading time via meta tags)
# ---------------------------------------------------------------------------

def _meta_map(soup: BeautifulSoup) -> Dict[str, str]:
    metas: Dict[str, str] = {}
    for m in soup.find_all("meta"):
        key = m.get("property") or m.get("name")
        val = m.get("content")
        if key and val is not None and key not in metas:
            metas[key] = val
    return metas


def _meta_by_label(metas: Dict[str, str], label: str) -> str:
    """Twitter card label/data pairs: return the data whose label matches."""
    for i in ("1", "2", "3", "4"):
        if (metas.get(f"twitter:label{i}") or "").strip().lower() == label.lower():
            return (metas.get(f"twitter:data{i}") or "").strip()
    return ""


def _extract_content(soup: BeautifulSoup, metas: Dict[str, str]) -> str:
    node = (soup.select_one("div.entry-content")
            or soup.select_one("article .entry-content")
            or soup.select_one("[class*=entry-content]")
            or soup.find("article"))
    if node is None:
        return (metas.get("og:description") or metas.get("description") or "").strip()

    for bad in node.select("script, style, noscript"):
        bad.decompose()
    for bad in node.find_all(class_=_NOISE_CLASS_RE):
        bad.decompose()

    text = node.get_text("\n", strip=True)
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > CONTENT_MAX_CHARS:
        text = text[:CONTENT_MAX_CHARS].rstrip() + "…"
    return text


def parse_article(html: str) -> Dict[str, Any]:
    """Full-content fields from one article page."""
    soup = BeautifulSoup(html, "html.parser")
    metas = _meta_map(soup)

    author = _meta_by_label(metas, "Written by")
    if not author:
        a = soup.find("a", href=_AUTHOR_RE)
        if a:
            author = a.get_text(" ", strip=True)

    published = metas.get("article:published_time", "")
    date = published[:10] if re.match(r"^\d{4}-\d{2}-\d{2}", published or "") else ""

    return {
        "author": author,
        "reading_time": _meta_by_label(metas, "Time to read"),
        "excerpt": (metas.get("og:description") or metas.get("description") or "").strip(),
        "image_url": (metas.get("og:image") or "").strip(),
        "category": (metas.get("article:section") or "").strip(),
        "date": date,
        "content": _extract_content(soup, metas),
    }


# ---------------------------------------------------------------------------
# Le texte est-il bien celui de l'article ? (22/12/2026)
# ---------------------------------------------------------------------------
# Du 06 au 09/12/2026, veve.me a servi pour 4 articles neufs une page au bon
# titre et au bon resume, mais au CORPS d'une vieille annonce (« Comic Bubbles
# AR Quest »). Le texte n'etant lu qu'une fois, le faux restait pour toujours.
# Parade : un article NEUF dont le texte ne parle pas de son propre titre /
# resume, ou qui recopie mot pour mot un autre article, n'est pas enregistre ;
# il est relu au passage suivant. Passe ATTENTE_MAX_JOURS on le prend quand
# meme, avec un avertissement (vraie copie, article tout en images...).

ATTENTE_MAX_JOURS = 7
COHERENCE_MIN = 0.2
_MOTS_VIDES = set("""veve about after also arrives article before book books collectible
collectibles collection comic comics cover created digital drop drops editorial
every from have here into latest make more only over piece release series their
them these they this time update updates what when which will with your""".split())


def _mots(texte: str) -> Set[str]:
    return {m for m in re.findall(r"[^\W\d_]{4,}", str(texte or "").lower())
            if m not in _MOTS_VIDES}


def coherence(art: Dict[str, Any]) -> float:
    """Part des mots du titre et du resume qu'on retrouve dans le texte (0 a 1).
    1.0 s'il n'y a pas de quoi juger."""
    cles = _mots(art.get("title")) | _mots(art.get("excerpt"))
    if len(cles) < 3:
        return 1.0
    return len(cles & _mots(art.get(CONTENT_COL))) / len(cles)


def _empreinte(texte: Any) -> str:
    return " ".join(str(texte or "").split()).lower()


def raison_suspecte(art: Dict[str, Any], textes_connus: Dict[str, str]) -> str:
    """'' si le texte semble etre le bon. textes_connus : empreinte -> slug."""
    jumeau = textes_connus.get(_empreinte(art.get(CONTENT_COL)))
    if jumeau and jumeau != art.get(KEY):
        return f"texte identique a celui de « {jumeau} »"
    c = coherence(art)
    if c < COHERENCE_MIN:
        return f"le texte ne parle pas du titre ni du resume ({c:.0%} des mots)"
    return ""


def ecarter_suspects(articles: List[Dict[str, Any]], textes: Dict[str, str],
                     aujourd_hui: Optional[_dt.date] = None) -> List[Dict[str, Any]]:
    """Retire les articles NEUFS au texte suspect (relus au passage suivant).

    textes : slug -> texte deja dans l'onglet. Un article deja recupere n'est
    jamais juge ici : CONTRAT.md, son texte ne bouge plus."""
    aujourd_hui = aujourd_hui or _dt.datetime.now(_dt.timezone.utc).date()
    connus = {_empreinte(t): sid for sid, t in textes.items() if _empreinte(t)}
    gardes: List[Dict[str, Any]] = []
    for art in articles:
        sid = art.get(KEY)
        if sid in textes or not str(art.get(CONTENT_COL) or "").strip():
            gardes.append(art)
            continue
        raison = raison_suspecte(art, connus)
        if raison:
            try:
                age = (aujourd_hui - _dt.date.fromisoformat(_date_iso(art.get("date")))).days
            except ValueError:
                age = 0
            if age < ATTENTE_MAX_JOURS:
                print(f"::warning::blog : {sid} pas enregistre, {raison} ; "
                      f"relu au prochain passage", flush=True)
                continue
            print(f"::warning::blog : {sid} enregistre malgre un doute apres "
                  f"{age} jours, {raison}", flush=True)
        connus.setdefault(_empreinte(art[CONTENT_COL]), sid)
        gardes.append(art)
    return gardes


def enrich_with_content(articles: List[Dict[str, Any]], skip_slugs: Set[str],
                        max_new: int = 0, checkpoint_every: int = 0,
                        on_checkpoint=None) -> int:
    """Fetch each article page (skipping slugs that already have content) and add
    the full-content fields in place. Returns how many pages were fetched.

    checkpoint_every / on_checkpoint: if set, on_checkpoint(articles) is called
    every `checkpoint_every` fetched articles so progress can be persisted before
    a long backfill risks hitting the job timeout (the run stays resumable — a
    later run skips articles that already carry content)."""
    session = _session()
    todo = [a for a in articles if a.get("slug") and a["slug"] not in skip_slugs]
    print(f"Fetching full content for {len(todo)} article(s) "
          f"({len(skip_slugs)} already have content)...", flush=True)
    fetched = 0
    for art in todo:
        if max_new and fetched >= max_new:
            print(f"    reached BLOG_MAX_NEW={max_new} — stopping content fetch.",
                  flush=True)
            break
        try:
            html = _get(session, art["url"])
        except Exception as e:
            print(f"    skip {art['slug']}: {e}", flush=True)
            continue
        if html is None:
            continue
        extra = parse_article(html)
        # Only overwrite listing fields when the article page has a value.
        for k, v in extra.items():
            if v not in (None, ""):
                art[k] = v
        fetched += 1
        if fetched % 25 == 0:
            print(f"    ... {fetched}/{len(todo)} articles fetched", flush=True)
        if checkpoint_every and on_checkpoint and fetched % checkpoint_every == 0:
            try:
                on_checkpoint(articles)
                print(f"    checkpoint saved at {fetched}/{len(todo)}.", flush=True)
            except Exception as e:
                print(f"    checkpoint warning: {e}", flush=True)
        time.sleep(PAUSE_BETWEEN_ARTICLES)
    print(f"Content fetched for {fetched} article(s).", flush=True)
    return fetched


# ---------------------------------------------------------------------------
# Sheet sync (upsert by slug — rows are never deleted)
# ---------------------------------------------------------------------------

def _open(spreadsheet_id: str):
    gc = sheets._client()
    sh = gc.open_by_key(spreadsheet_id)
    ws = sheets._open_worksheet(sh, BLOG_TAB, cols=len(BLOG_HEADER))
    return sh, ws


def _date_iso(v: Any) -> str:
    """Ramene une date a 'AAAA-MM-JJ', quelle que soit sa forme dans le Sheet.

    ⭐⭐ POURQUOI (incident du 28/07/2026). `sync_blog` triait sur `str(date)`.
    Or le Sheet ne rend PAS toutes les lignes de la meme facon : certaines
    reviennent en ISO ('2026-07-24'), d'autres au format FR ('31/10/2022'), et
    une cellule formatee en date peut revenir en NOMBRE DE SERIE (45016).
    Trier ces chaines revient a trier '31/10/2022' AVANT '2026-07-24' — c'est a
    dire par JOUR d'abord. Symptome vu par Preda : des articles de 2022 en tete
    de l'onglet, tous datant d'un 31 ou d'un 30.

    Tant que l'onglet n'avait qu'une seule source, les chaines etaient
    homogenes et le tri semblait juste : le defaut existait deja, il ne se
    VOYAIT pas. Verser une 2e source l'a revele.

    ⚠️ Le format FR est JJ/MM/AAAA. C'est la locale du Sheet, pas une
    supposition : blog.py n'ecrit QUE de l'ISO, donc toute forme a slashs qui
    revient est un rendu du Sheet.
    """
    if v in (None, ""):
        return ""
    if isinstance(v, _dt.datetime):
        return v.date().isoformat()
    if isinstance(v, _dt.date):
        return v.isoformat()
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        # numero de serie Sheets : le jour 0 est le 30/12/1899
        try:
            return (_dt.date(1899, 12, 30)
                    + _dt.timedelta(days=int(v))).isoformat()
        except (ValueError, OverflowError):
            return ""
    t = str(v).strip()
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", t):
        return t
    m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", t)
    if m:
        j, mo, a = (int(x) for x in m.groups())
        try:
            return _dt.date(a, mo, j).isoformat()
        except ValueError:
            return ""
    if re.fullmatch(r"\d{4,6}(\.\d+)?", t):          # serie arrivee en texte
        return _date_iso(float(t))
    return t[:10]                                     # ISO avec une heure collee


DATES_CORRIGEES = "data/blog_dates_corrigees.csv"


def _dates_corrigees() -> Dict[str, str]:
    """slug -> vraie date de parution, pour les articles REIMPORTES sur veve.me.

    ⭐⭐ CE QUE CE FICHIER REPARE (mesure le 28/07/2026). 341 articles de
    veve.me — 33 % du blog — portent tous la meme date : 2024-03-03. Ce n'est
    pas leur parution, c'est le jour ou VeVe a reimporte son archive sur son
    site. `blog.py` recopiait fidelement ce faux, puisqu'il lit ce que la page
    affiche. L'archive Medium, elle, porte la vraie date.

    ⛔ 62 lignes seulement sont corrigees : celles datees EXACTEMENT du
    2024-03-03 et dont le titre correspond a un article Medium. 7 autres
    articles existent aussi des deux cotes mais portent deja une date propre —
    parfois ANTERIEURE a celle de Medium — donc on n'y touche pas. Corriger sur
    la seule correspondance de titre aurait ecrase 7 dates justes.

    Fichier absent = aucune correction, et le module tourne normalement.
    Supprimer le fichier suffit a tout annuler au run suivant.
    """
    out: Dict[str, str] = {}
    if not os.path.exists(DATES_CORRIGEES):
        return out
    with open(DATES_CORRIGEES, encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            sid = str(row.get("slug", "")).strip()
            d = _date_iso(str(row.get("date", "")).strip())
            if sid and d:
                out[sid] = d
    return out


def _read_existing(ws) -> Dict[str, Dict[str, Any]]:
    existing: Dict[str, Dict[str, Any]] = {}
    if ws.row_count > 1:
        for r in ws.get_all_records():
            sid = str(r.get(KEY, "")).strip()
            if sid:
                existing[sid] = dict(r)
    return existing


def textes_existants(spreadsheet_id: str) -> Dict[str, str]:
    """slug -> texte, pour les lignes deja remplies (on ne les relit pas)."""
    try:
        _, ws = _open(spreadsheet_id)
    except Exception as e:
        print(f"    could not read existing blog tab: {e}", flush=True)
        return {}
    return {sid: str(rec[CONTENT_COL]) for sid, rec in _read_existing(ws).items()
            if str(rec.get(CONTENT_COL, "")).strip()}


def slugs_with_content(spreadsheet_id: str) -> Set[str]:
    """Slugs already carrying a non-empty content cell (skip re-fetching those)."""
    return set(textes_existants(spreadsheet_id))


def sync_blog(articles: List[Dict[str, Any]], spreadsheet_id: str) -> Dict[str, Any]:
    """Merge scraped articles into the "📝C-BLOG" tab.

    Guard-rail: if nothing was harvested we abort without touching the tab, so a
    fetch failure can never wipe the existing rows.
    """
    if not articles:
        return {"status": "FAILED_NO_DATA",
                "note": "no blog articles harvested — tab left untouched."}

    sh, ws = _open(spreadsheet_id)
    existing = _read_existing(ws)

    now = sheets._now()
    added, updated = 0, 0
    new_titles: List[str] = []
    merged: Dict[str, Dict[str, Any]] = dict(existing)

    for art in articles:
        sid = str(art.get(KEY, "")).strip()
        if not sid:
            continue
        if sid in merged:
            old = merged[sid]
            rec = {**old, **{k: v for k, v in art.items() if v not in (None, "")}}
            rec["first_seen"] = old.get("first_seen") or now
            # ⭐ CONTRAT.md (27/11/2026) : `url` = l'adresse d'origine, ecrite une
            #    fois et jamais changee. VeVe France s'en sert pour reperer les
            #    articles deja adaptes ; si VeVe deplace un article, on garde la
            #    premiere adresse (mesure du 27/11 : aucun cas sur 1 617).
            if str(old.get("url", "")).strip():
                rec["url"] = old["url"]
            rec["last_seen"] = now
            merged[sid] = rec
            updated += 1
        else:
            rec = dict(art)
            rec["first_seen"] = now
            rec["last_seen"] = now
            merged[sid] = rec
            added += 1
            new_titles.append(art.get("title", "") or sid)

    # ⭐ On NORMALISE la date avant de trier, et on ecrit la forme normalisee :
    #    l'onglet se repare donc tout seul au premier passage, et il reste
    #    homogene ensuite. Trier sur le rendu d'une cellule, c'est trier sur ce
    #    que le Sheet a bien voulu afficher — pas sur la donnee.
    for rec in merged.values():
        rec["date"] = _date_iso(rec.get("date"))

    # ⭐⭐ Les dates de REIMPORT, corrigees depuis l'archive Medium.
    #    Pourquoi ici et pas une retouche ponctuelle du Sheet : ce module
    #    re-aspire veve.me tous les jours et ECRASE toute valeur non vide. Une
    #    correction faite a la main dans l'onglet serait defaite au run suivant,
    #    en silence. Appliquee ici, elle est idempotente et survit a tout.
    corrections = _dates_corrigees()
    n_corr = sum(1 for sid, rec in merged.items()
                 if sid in corrections and rec.get("date") != corrections[sid]
                 and not rec.update({"date": corrections[sid]}))
    if corrections:
        print(f"    dates corrigees depuis {DATES_CORRIGEES} : {n_corr}", flush=True)

    ordered = sorted(merged.values(),
                     key=lambda r: (str(r.get("date", "")), str(r.get("slug", ""))),
                     reverse=True)
    grid = [BLOG_HEADER] + [[rec.get(col, "") for col in BLOG_HEADER]
                            for rec in ordered]

    reecrire(ws, grid, pas=len(grid))      # jamais de clear : 24/12/2026
    try:
        ws.freeze(rows=1)
        ws.format("1:1", {"textFormat": {"bold": True}})
    except Exception as e:
        print(f"    formatting warning: {e}", flush=True)

    cats = {str(r.get("category", "")).strip() for r in merged.values()
            if str(r.get("category", "")).strip()}
    with_content = sum(1 for r in merged.values()
                       if str(r.get(CONTENT_COL, "")).strip())

    return {
        "status": "OK",
        "total_rows": len(merged),
        "new_articles": added,
        "updated_articles": updated,
        "with_content": with_content,
        "categories": len(cats),
        "new_titles": new_titles[:30],
    }


if __name__ == "__main__":
    import sys
    lim = 2 if "--test" in sys.argv else 0
    items = scrape_blog(max_pages=lim)
    if items and "--content" in sys.argv:
        enrich_with_content(items[:3], skip_slugs=set())
    print(f"Got {len(items)} articles.")
    if items:
        print("Columns:", ", ".join(items[0].keys()))
        print("Sample:", {k: (v[:80] + "…" if isinstance(v, str) and len(v) > 80 else v)
                           for k, v in items[0].items()})
