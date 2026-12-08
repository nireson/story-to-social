"""Load the published story (URL, HTML, Markdown, text, DOCX) into numbered sentences and quotes.

For URLs: JSON-LD articleBody first (most news CMSs publish it),
then a built-in paragraph extractor. Paywalled or bot-blocked pages: save the text to a .txt
and pass that instead.
"""

from __future__ import annotations

import html
import json
import re
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlparse

from .textnorm import fold, split_sentences
from .transcript import docx_text
from .util import S2SError, log

BOILER = re.compile(
    r"(subscribe|newsletter|sign up|advertis|all rights reserved|cookie|share this|"
    r"related stories|read more|follow us|click here|terms of (use|service)|privacy policy|"
    r"discover more|keep exploring|more topics from)",
    re.I,
)
# press-office contact lines ("Jane Doe Headquarters, Washington 202-358-1600 jane.doe@agency.gov"): not story
# sentences, and no reason to copy someone's phone number or email address into a job folder
CONTACT = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|\(?\b\d{3}\)?[-. ]\d{3}[-. ]\d{4}\b")
# containers of other articles: "related-article-title", "recommended", "promo" cards
RELATED_CLASS = re.compile(r"related|recommend|promo|teaser|card-title|more-stories", re.I)


class _Extractor(HTMLParser):
    SKIP = {"script", "style", "nav", "footer", "aside", "header", "form", "noscript", "figure", "svg", "button"}
    KEEP = {"p", "h1", "h2", "h3", "li", "blockquote"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip_depth = 0
        self.in_article = 0
        self.cur: list[str] | None = None
        self.cur_tag = ""
        self.blocks: list[tuple[str, str, bool]] = []
        self.title = ""
        self._in_title = False
        self.og_title = ""
        self.site_name = ""
        self.ld: list[str] = []
        self._in_ld = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and a.get("property") in ("og:title",) and a.get("content"):
            self.og_title = a["content"]
        if tag == "meta" and a.get("property") == "og:site_name" and a.get("content"):
            self.site_name = a["content"]
        if tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
            self._in_ld = True
            self.ld.append("")
            return
        if tag in self.SKIP:
            self.skip_depth += 1
        if tag == "article" or (a.get("itemprop") == "articleBody"):
            self.in_article += 1
        if tag == "title":
            self._in_title = True
        if tag in self.KEEP and not self.skip_depth and not RELATED_CLASS.search(a.get("class") or ""):
            self.cur, self.cur_tag = [], tag
        if tag == "br" and self.cur is not None:
            self.cur.append(" ")

    def handle_endtag(self, tag):
        if tag == "script" and self._in_ld:
            self._in_ld = False
            return
        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1
        if tag == "article" and self.in_article:
            self.in_article -= 1
        if tag == "title":
            self._in_title = False
        if tag == self.cur_tag and self.cur is not None:
            txt = re.sub(r"\s+", " ", "".join(self.cur)).strip()
            if txt:
                self.blocks.append((tag, txt, self.in_article > 0))
            self.cur, self.cur_tag = None, ""

    def handle_data(self, data):
        if self._in_ld:
            self.ld[-1] += data
            return
        if self._in_title:
            self.title += data
        if self.cur is not None and not self.skip_depth:
            self.cur.append(data)


def _ld_article(ld_blobs: list[str]) -> tuple[str, str]:
    def walk(o):
        if isinstance(o, dict):
            yield o
            for v in o.values():
                yield from walk(v)
        elif isinstance(o, list):
            for v in o:
                yield from walk(v)

    for blob in ld_blobs:
        try:
            data = json.loads(blob)
        except json.JSONDecodeError:
            continue
        for o in walk(data):
            body = o.get("articleBody") if isinstance(o, dict) else None
            if isinstance(body, str) and len(body) > 400:
                return o.get("headline", ""), html.unescape(body)
    return "", ""


def clean_title(title: str, site_name: str = "", host: str = "") -> str:
    """Drop the site suffix a CMS adds to page titles ("... - NASA", "... | NASA Science") so the end card
    and the review page show the headline only. The suffix must name the site (og:site_name or the
    domain), so a real headline with a dash in it is left alone."""
    t = html.unescape(re.sub(r"\s+", " ", title or "")).strip()
    m = re.match(r"^(.{12,}?)\s+[-|\u2013\u2014:]\s+([^-|\u2013\u2014]{2,40})$", t)
    if not m:
        return t
    suffix = m.group(2).strip().lower()
    names = {n.lower() for n in (site_name,) if n}
    stem = re.sub(r"^www\.", "", host or "").split(".")
    names |= {x for x in stem[:-1] if len(x) >= 3}
    if any(n and (suffix == n or suffix.startswith(n + " ") or suffix.split()[0] == n) for n in names):
        return m.group(1).strip()
    return t


def extract_html(raw: str, host: str = "") -> tuple[str, str]:
    p = _Extractor()
    p.feed(raw)
    if not host:
        mm = re.search(r'<meta[^>]+property=["\']og:url["\'][^>]+content=["\']https?://([^/"\']+)', raw)
        host = mm.group(1) if mm else ""
    title = clean_title((p.og_title or p.title).strip(), p.site_name, host)
    t2, body = _ld_article(p.ld)
    if body:
        return clean_title(t2, p.site_name, host) or title, body
    blocks = p.blocks
    if any(a for _, _, a in blocks):
        blocks = [b for b in blocks if b[2]]
    paras = [t for tag, t, _ in blocks if (len(t) > 60 or tag in ("h2", "h3", "blockquote")) and not BOILER.search(t)]
    return title, "\n\n".join(paras)


def fetch_url(url: str, cfg: dict) -> str:
    req = urllib.request.Request(
        url, headers={"User-Agent": cfg["story"]["user_agent"], "Accept": "text/html,application/xhtml+xml"}
    )
    try:
        with urllib.request.urlopen(req, timeout=cfg["story"]["fetch_timeout_s"]) as r:
            charset = r.headers.get_content_charset() or "utf-8"
            return r.read().decode(charset, errors="replace")
    except Exception as e:
        raise S2SError(
            f"could not fetch {url} ({e}). Save the article text to a .txt file and pass that with --story instead."
        ) from e


def _strip_markdown(t: str) -> str:
    t = re.sub(r"<!--.*?-->", "", t, flags=re.S)  # notes for people (source, retrieval date), not story text
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", t)
    t = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"^#{1,6}\s*", "", t, flags=re.M)
    t = re.sub(r"[*_`]{1,3}", "", t)
    t = re.sub(r"^\s*[-*+]\s+", "", t, flags=re.M)
    return t


def load_story(src: str, cfg: dict) -> dict:
    """src: URL, file path, or literal text (prefixed with 'text:')."""
    url, title, body, kind = "", "", "", ""
    if src.startswith("text:"):
        body, kind = src[5:], "text"
    elif re.match(r"^https?://", src):
        url = src
        log(f"  fetching story {url}")
        title, body = extract_html(fetch_url(url, cfg), urlparse(url).netloc)
        kind = "url"
    else:
        p = Path(src).expanduser()
        if not p.exists():
            raise S2SError(f"story not found: {p}")
        ext = p.suffix.lower()
        if ext in (".html", ".htm"):
            title, body = extract_html(p.read_text(errors="replace"))
            kind = "html"
        elif ext == ".docx":
            body, kind = docx_text(p), "docx"
        elif ext in (".url", ".webloc"):
            m = re.search(r"https?://[^\s<\"]+", p.read_text(errors="replace"))
            if not m:
                raise S2SError(f"no URL inside {p.name}")
            return load_story(m.group(0), cfg)
        else:
            raw = p.read_text(errors="replace")
            first = raw.strip().splitlines()[0] if raw.strip() else ""
            if re.match(r"^https?://\S+$", first.strip()) and len(raw.strip().split()) == 1:
                return load_story(first.strip(), cfg)  # a .txt that only holds the link
            body, kind = (_strip_markdown(raw) if ext == ".md" else raw), ext.lstrip(".") or "txt"
            m = re.match(r"^\s*#\s+(.+)$", raw, flags=re.M)
            if m:
                title = m.group(1).strip()
    body = fold(body)
    if len(body.split()) < 40:
        n = len(body.split())
        if kind in ("url", "html"):
            hint = "extraction probably failed. Save the article text to a .txt file and pass that instead."
        elif n == 0:
            hint = f"the file {Path(src).name} is empty." if kind not in ("text",) else "the text is empty."
        else:
            hint = "pass the full article text (at least 40 words) so the tool can tell what it covered."
        raise S2SError(f"story text is too short ({n} words): {hint}")
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    if re.search(r"\n[ \t]*\n", body):  # blank-line paragraphs: single newlines are hard wraps
        paras = [re.sub(r"\s*\n\s*", " ", p).strip() for p in re.split(r"\n[ \t]*\n", body) if p.strip()]
    else:
        paras = [p.strip() for p in body.split("\n") if p.strip()]
    if not title and paras and len(paras[0].split()) <= 16 and not paras[0].rstrip().endswith((".", "!", "?", '"')):
        title = paras[0]

    def junk(p: str) -> bool:  # headline, byline, dateline/credit lines are not story sentences
        if title and fold(p).strip().rstrip(".") == fold(title).strip().rstrip("."):
            return True
        byline = re.match(r"^(by|written by|reporting by|photos? by|updated|published|posted)\b", p, re.I)
        if CONTACT.search(p) and len(p.split()) <= 30:
            return True  # a media-contact line
        if p.rstrip().endswith(("\u2026", "...")) and len(p.split()) <= 40 and pi_last(p):
            return True  # a teaser for another page, cut off with an ellipsis
        return bool(byline) and len(p.split()) <= 14

    def pi_last(p: str) -> bool:  # a teaser comes after the story, not inside it
        return paras.index(p) >= len(paras) - 3

    paras = [p for p in paras if not junk(p)]
    sents = []
    if title:  # the headline counts for coverage and can be cited (as s000)
        sents.append({"id": "s000", "text": fold(title).strip(), "para": -1, "headline": True})
    for pi, para in enumerate(paras):
        for s in split_sentences(para):
            if len(s.split()) >= 3:
                n = sum(1 for x in sents if not x.get("headline")) + 1
                sents.append({"id": f"s{n:03d}", "text": s, "para": pi})
    quotes = []
    for s in sents:
        for q in re.findall(r'"([^"]{12,400})"', s["text"]):
            quotes.append({"sid": s["id"], "text": q.strip()})
    host = urlparse(url).netloc.replace("www.", "") if url else ""
    return {
        "title": fold(title),
        "url": url,
        "url_host": host,
        "kind": kind,
        "words": len(body.split()),
        "sentences": sents,
        "quotes": quotes,
    }
