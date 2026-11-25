"""Stage 3b: full texts.

Order of preference for a study with record id <rid> (the PMID whenever the record has one):
  1. a PDF you supplied        <run_dir>/fulltext/<rid>.pdf       (converted to text, page-marked)
  2. a text file you supplied  <run_dir>/fulltext/<rid>.txt
  3. Europe PMC open-access full text (JATS XML)
  4. a legal open-access PDF found through Unpaywall / OpenAlex
  5. the abstract (fallback)

`needed_pdfs.csv` in the same folder lists exactly which files would help, with the expected file
name, title, PMID and DOI, so PDFs can be collected in one go. Files added later are found by their content
(added_files) and read and screened at Full-text screening; a file whose first page does not carry the study's
title is not used (title_on_page).
"""
from __future__ import annotations

import csv
import re
import time
from functools import lru_cache
from pathlib import Path

from .. import provenance
from ..context import Ctx
from ..sources import europepmc
from .. import selection


def fulltext_dir(ctx: Ctx) -> Path:
    o = (ctx.cfg.get("pipeline") or {}).get("fulltext_dir")
    d = Path(o) if o else ctx.run_dir / "fulltext"
    if not d.is_dir():
        d.mkdir(parents=True, exist_ok=True)
    readme = d / "README.txt"
    if not readme.exists():
        readme.write_text(
            "Put full-text PDFs here, named by record id:  <rid>.pdf   (rid = PMID when the record has one)\n"
            "Example: 30157389.pdf\n"
            "The exact file names that would help are listed in needed_pdfs.csv (column 'filename').\n"
            "Plain-text files (<rid>.txt) are accepted too. They are read and screened when Full-text screening runs\n"
            "(`sragent run --config ... --until eligibility`, or Run on the Full-text screening page).\n")
    return d


def local_file(ctx: Ctx, rid: str) -> Path | None:
    d = fulltext_dir(ctx)
    rec = (ctx.store.get(f"rec:{rid}") or {}).get("data", {})
    names = [rid]
    if rec.get("pmid") and rec["pmid"] != rid:
        names.append(rec["pmid"])
    for n in names:
        for ext in (".pdf", ".PDF", ".txt"):
            p = d / f"{n}{ext}"
            if p.exists() and p.stat().st_size > 0:
                return p
    return None


def secrets(ctx: Ctx) -> dict:
    from ..config import load_secrets
    return load_secrets(ctx.cfg["llm_defaults"].get("api_env"), ctx.cfg.get("_config_dir"))


def contact_email(ctx: Ctx) -> str:
    return ctx.cfg.get("contact_email") or secrets(ctx).get("contact_email") or ""


def _download_oa(ctx: Ctx, rid: str, locs: list[dict]) -> Path | None:
    """Try the legal open-access copies. Publisher sites often refuse scripts; then the URLs are listed in the PDF
    request so a person can download them in a browser. The copy downloaded is marked with its final address."""
    import requests
    d = fulltext_dir(ctx) / "auto"
    for l in locs:
        for url in [l.get("pdf"), l.get("url") if str(l.get("url", "")).lower().endswith(".pdf") else None]:
            if not url:
                continue
            try:
                r = requests.get(url, timeout=60, allow_redirects=True,
                                 headers={"User-Agent": f"sragent/0.2 (systematic review research; mailto:{contact_email(ctx)})"})
            except requests.RequestException:
                continue
            if r.status_code == 200 and r.content[:5] == b"%PDF-":
                d.mkdir(parents=True, exist_ok=True)
                p = d / f"{rid}.pdf"
                p.write_bytes(r.content)
                l.update(downloaded=True, used_url=r.url or url)
                return p
            l["download_status"] = r.status_code
    return None


PMC_PDF_URLS = ("https://europepmc.org/articles/{pmcid}?pdf=render", "https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/pdf/")


def keep_fetched_files(ctx: Ctx, rid: str, pmcid: str | None, text: str, data: dict) -> None:
    """What the agent fetched is kept as files beside the user's PDFs, in fulltext/auto/: the parsed text always
    (<rid>.txt) and, for an article with a PMC id, the publisher's PDF from Europe PMC or NCBI (<rid>.pdf; best
    effort, publishers sometimes refuse scripts). pipeline.keep_fetched_files turns this off."""
    if not ctx.cfg["pipeline"].get("keep_fetched_files", True):
        return
    import requests
    d = fulltext_dir(ctx) / "auto"
    d.mkdir(parents=True, exist_ok=True)
    if text and text.strip():
        (d / f"{rid}.txt").write_text(text)
        data["auto_text"] = f"auto/{rid}.txt"
    pdf = d / f"{rid}.pdf"
    if pdf.exists():
        data["auto_pdf"] = f"auto/{rid}.pdf"
        return
    if not pmcid:
        return
    for url in PMC_PDF_URLS:
        try:
            r = requests.get(url.format(pmcid=pmcid), timeout=60, allow_redirects=True,
                             headers={"User-Agent": f"sragent/0.2 (systematic review research; mailto:{contact_email(ctx)})"})
        except requests.RequestException:
            continue
        if r.status_code == 200 and r.content[:5] == b"%PDF-":
            pdf.write_bytes(r.content)
            data["auto_pdf"] = f"auto/{rid}.pdf"
            return
    data["auto_pdf_status"] = "PMC refused the PDF download from this machine; the text was kept and the study page links to the PDF for your browser"


def backfill_fetched_files(ctx: Ctx) -> dict:
    """For an existing review: keep the agent-fetched texts and PDFs of every full text that has none yet."""
    st = ctx.store
    done, pdfs = 0, 0
    for n in st.by_type("fulltext"):
        f = n["data"]
        if f.get("kind") != "fulltext" or f.get("local_file") or f.get("auto_pdf"):
            continue
        rid = n["id"].split(":", 1)[1]
        keep_fetched_files(ctx, rid, f.get("pmcid"), f.get("text", ""), f)
        done += 1
        pdfs += bool(f.get("auto_pdf"))
    ctx.save()
    ctx.log(f"[fulltext] fetched files kept for {done} studies ({pdfs} PDFs downloaded) in {fulltext_dir(ctx) / 'auto'}")
    return {"studies": done, "pdfs": pdfs}


def _parse(ctx: Ctx, path: Path) -> tuple[str, str]:
    from ..docparse import parse_file
    from ..llm import BudgetExceeded
    try:
        return parse_file(path, ctx.cfg, secrets(ctx), llm=ctx.writer if ctx.cfg["pipeline"].get("vision_pages") else None,
                          log=ctx.log)
    except BudgetExceeded:  # a limit reached while a model read the pages: the job stops, the paper is not unreadable
        raise
    except Exception as e:  # unreadable / scanned PDF
        ctx.log(f"[fulltext] {rid_of(path)}: could not read {path.name}: {str(e)[:120]}")
        return "", "failed"


WRONG_PAPER_BELOW = 0.25   # share of the title's word triples found on the first pages; checked on 610 PDFs of one review


def title_on_page(title: str, text: str) -> float | None:
    """How much of the record's title is on the first pages of a file: the share of its word triples found there,
    with spaces, hyphens and line breaks ignored. None when it cannot tell: a short title, or a translated one (in
    brackets, so the paper carries another title). The paper's own title is almost always found whole; another paper
    on the same topic shares a few phrases at most."""
    t = title.strip()
    if t.startswith("["):
        return None
    w = re.findall(r"[a-z0-9]+", t.lower())
    grams = [g for g in (w[i] + w[i + 1] + w[i + 2] for i in range(len(w) - 2)) if len(g) >= 10]
    if len(grams) < 2:
        return None
    head = re.sub(r"[^a-z0-9]", "", text[:8000].lower())
    return sum(1 for g in grams if g in head) / len(grams)


def wrong_paper(rec: dict, text: str, path: Path | None = None) -> bool:
    """A PDF that is another paper (checked on PDFs only: a text file a person wrote need not carry the title): the
    title is neither on its first pages nor in the PDF's own title (a journal's page range can begin with the end of
    the article before it)."""
    f = title_on_page(rec.get("title", ""), text)
    if f is None or f >= WRONG_PAPER_BELOW:
        return False
    if path is not None:
        from ..pdf import pdf_title
        m = title_on_page(rec.get("title", ""), pdf_title(path))
        if m is not None and m >= 0.5:
            return False
    return True


def rid_of(p: Path) -> str:
    return p.stem.split("_supp")[0]


def fetch_one(ctx: Ctx, rid: str) -> dict:
    """Full text for one record: your file > Europe PMC open access (JATS) > a legal open-access PDF
    (Unpaywall / OpenAlex) > the abstract. The whole text is stored; prompts select from it (evidence.packed)."""
    from ..docparse import supplement_files
    st = ctx.store
    rec = st.get(f"rec:{rid}")["data"]
    maxc = int(ctx.cfg["pipeline"].get("max_stored_chars", 400000))
    local = local_file(ctx, rid)
    text, kind, pmcid, origin, parser = "", "abstract", rec.get("pmcid", ""), "abstract", ""
    parse_failed = False
    fetch_error = None          # Europe PMC and NCBI failed (server errors, no connection): tried again next time
    oa_locs: list[dict] = []
    oa_used = None
    listed_supp: list[dict] = []
    mismatch = None
    if local is not None:
        dig = provenance.file_digest(local)
        if not any(e.get("sha256") == dig["sha256"] for e in provenance.events(ctx.run_dir)):
            provenance.record(ctx, "pdf_provision", "supplied", rid=rid, **dig)
        raw, parser = _parse(ctx, local)
        if len(raw) > 1500 and local.suffix.lower() == ".pdf" and wrong_paper(rec, raw, local):
            mismatch = {"file": local.name, "sha256": dig["sha256"],
                        "why": f"{local.name} doesn't look like this study: its title is not on the file's first page"}
            parser = ""
            ctx.log(f"[fulltext] {rid}: {mismatch['why']}; the file is not used")
        elif len(raw) > 1500:
            text, kind, origin = raw, "fulltext", f"user file {local.name}"
        else:
            parse_failed = True
            ctx.log(f"[fulltext] {rid}: {local.name} has almost no extractable text (scanned PDF?)")
    if kind != "fulltext" and ctx.cfg["pipeline"].get("fulltext", True):
        try:
            if not pmcid:
                pmcid = europepmc.pmcid_for(rec.get("pmid", ""), rec.get("doi", ""))
            t = europepmc.fulltext(pmcid, maxc) if pmcid else ""
            if len(t) > 2000:
                text, kind, parser = t, "fulltext", "JATS XML"
                origin = f"{europepmc.LAST_SOURCE.get(pmcid, 'Europe PMC')} {pmcid}"
                listed_supp = europepmc.LAST_SUPPLEMENTS.get(pmcid, [])
        except RuntimeError as e:
            fetch_error = "Europe PMC and NCBI did not answer"     # the same words each time: a failure again is no new version
            ctx.log(f"[fulltext] {rid}: full text not obtained from Europe PMC or NCBI ({str(e)[:160]}); tried again at "
                    "the next Full texts run")
    if kind != "fulltext" and ctx.cfg["pipeline"].get("fulltext", True) and ctx.cfg["pipeline"].get("open_access_lookup", True):
        from ..sources import openalex, unpaywall
        email = contact_email(ctx)
        finders = (lambda: unpaywall.locations(rec.get("doi", ""), email) if email else [],   # the next one if none of these works
                   lambda: openalex.oa_locations(openalex.work(rec.get("pmid", ""), rec.get("doi", ""))))
        seen: set = set()
        for find in finders:
            found = [l for l in sorted(find(), key=lambda x: (x["host"] != "repository", not x["pdf"]))   # repositories usually allow download
                     if (l.get("pdf") or l.get("url")) not in seen]
            seen |= {l.get("pdf") or l.get("url") for l in found}
            oa_locs += found
            got = _download_oa(ctx, rid, found) if found else None
            if got is None:
                continue
            raw, parser = _parse(ctx, got)
            if len(raw) > 1500:
                used = next(l for l in found if l.get("downloaded"))
                text, kind, origin = raw, "fulltext", f"open-access copy ({used['host']})"
                oa_used = {**{k: used.get(k) for k in ("used_url", "host", "version", "license", "source")},
                           "retrieved": time.strftime("%Y-%m-%d %H:%M")}
                break
    supp_used = []
    if kind == "fulltext":
        for sp in supplement_files(fulltext_dir(ctx), rid):
            raw, _ = _parse(ctx, sp)
            if raw.strip():
                text += f"\n\n## Supplement: {sp.name}\n" + raw
                supp_used.append(sp.name)
    if kind != "fulltext":
        text = f"{rec.get('title', '')}\n\n{rec.get('abstract', '')}"
    data = {"kind": kind, "origin": origin, "parser": parser, "pmcid": pmcid, "chars": len(text), "text": text[:maxc],
            "truncated": len(text) > maxc,
            "parse_failed": parse_failed and kind != "fulltext",
            "oa_used": oa_used,
            "oa_locations": [{k: l.get(k) for k in ("url", "pdf", "host", "version", "license", "source", "download_status", "downloaded")}
                             for l in oa_locs][:10],
            "supplements_listed": listed_supp[:10], "supplements_used": supp_used,
            "local_file": local.name if local and not mismatch else None, "file_mismatch": mismatch,
            "fetch_error": fetch_error if kind != "fulltext" else None}
    if kind == "fulltext" and local is None:        # fetched by the agent: kept as files beside the user's PDFs
        keep_fetched_files(ctx, rid, pmcid, text, data)
    st.write(f"ft:{rid}", "fulltext", data, depends_on=[f"rec:{rid}"], reason=f"retrieved ({origin}; {parser or 'abstract'})")
    return data


def needed_pdfs(ctx: Ctx) -> list[dict]:
    """Only the records whose full-text review is blocked: no full text obtained, or the supplied file
    could not be parsed (plus, in human-in-the-loop mode, undecided studies a person asked a PDF for)."""
    st = ctx.store
    out = []
    from .. import state
    unavailable, wanted = state.unavailable(st), state.wanted(st)
    for n in selection.study_nodes(st):
        rid = n["id"].split(":", 1)[1]
        dec = n["data"]["decision"]
        if dec == "fulltext_unavailable":
            why, prio = "needed for the full-text eligibility review; no open-access copy was found", 1
        elif dec == "parse_failed":
            why, prio = "the supplied file has no usable text (scanned PDF?); please add a text PDF or a .txt", 1
        elif dec == "awaiting" and rid in wanted:
            why, prio = "a reviewer asked for another copy to decide eligibility", 2
        else:
            continue
        rec = st.get(f"rec:{rid}")["data"]
        ft = (st.get(f"ft:{rid}") or {}).get("data", {})
        oa = ft.get("oa_locations") or []
        mism = ft.get("file_mismatch")
        f = local_file(ctx, rid)
        if mism and dec == "fulltext_unavailable":
            why = mism["why"] + "; please add the right PDF"
        out.append({"rid": rid, "filename": f"{rid}.pdf", "priority": prio, "why": why, "status": dec,
                    "open_access_url": next((l.get("pdf") or l.get("url") for l in oa if l.get("pdf") or l.get("url")), ""),
                    "pmid": rec.get("pmid", ""), "doi": rec.get("doi", ""), "title": rec.get("title", ""),
                    "year": rec.get("year", ""), "journal": rec.get("journal", ""),
                    "present": f is not None and not (mism and f.name == mism["file"] and content_sha(f) == mism["sha256"]),
                    "declared_not_obtainable": rid in unavailable})
    return sorted(out, key=lambda r: (r["priority"], r["rid"]))


def waiting_for_pdfs(ctx: Ctx) -> int:
    """pipeline.wait_for_pdfs: how many requested full texts the first synthesis waits for (0: it does not wait).
    Derived each time from the full-text requests; a synthesis that exists is never held back."""
    st = ctx.store
    if not ctx.cfg["pipeline"].get("wait_for_pdfs") or st.by_type("synthesis", active_only=True):
        return 0
    return sum(1 for x in needed_pdfs(ctx) if not x["present"] and not x["declared_not_obtainable"])


def write_needed_pdfs(ctx: Ctx) -> Path:
    rows = needed_pdfs(ctx)
    p = fulltext_dir(ctx) / "needed_pdfs.csv"
    with open(p, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["filename", "rid", "pmid", "doi", "status", "why", "open_access_url", "title", "year",
                                          "journal", "present", "declared_not_obtainable"])
        w.writeheader()
        for r in rows:
            w.writerow({k: r[k] for k in w.fieldnames})
    return p


@lru_cache(maxsize=4096)
def _sha(path: str, size: int, mtime_ns: int) -> str:
    return provenance.file_sha(Path(path))


def content_sha(p: Path) -> str:
    """The file's SHA-256 (provenance.file_sha), cached while its size and modification time stay the same."""
    s = p.stat()
    return _sha(str(p), s.st_size, s.st_mtime_ns)


def processed_files(ctx: Ctx) -> set[str]:
    """The SHA-256 of every file read so far (provenance.jsonl records each one)."""
    return {e["sha256"] for e in provenance.events(ctx.run_dir) if e.get("sha256")}


def is_new_file(ctx: Ctx, rid: str, processed: set[str] | None = None) -> bool:
    """The study has a user file that has not been read: a new file name, or content whose SHA-256 is not in
    provenance.jsonl. Decided by content, not by the file's modification time, so copying or restoring the run
    folder does not make read files look new. A file found to be another paper counts as read."""
    f = local_file(ctx, rid)
    if f is None:
        return False
    ft = (ctx.store.get(f"ft:{rid}") or {}).get("data", {})
    seen = f.name in (ft.get("local_file"), (ft.get("file_mismatch") or {}).get("file"))
    return not seen or content_sha(f) not in (processed_files(ctx) if processed is None else processed)


def ocr_untried(ft: dict) -> bool:
    """A supplied file that could not be read, read before text recognition was tried on it (it is read again)."""
    from ..pdf import ocr_available
    return bool(ft.get("parse_failed") and str(ft.get("local_file", "")).lower().endswith(".pdf")
                and "OCR" not in (ft.get("parser") or "") and ocr_available())


def new_local_files(ctx: Ctx) -> list[str]:
    """Record ids with a user file that has not been read yet (is_new_file)."""
    processed = processed_files(ctx)
    return [n["id"].split(":", 1)[1] for n in ctx.store.by_type("record") if is_new_file(ctx, n["id"].split(":", 1)[1], processed)]


def added_files(ctx: Ctx) -> dict:
    """The files in the full-text folder, as the Overview and the Full texts page show them (no model calls):
      new       record ids of forwarded studies whose file is new (read and screened at Full-text screening)
      ignored   new files that no forwarded study uses: no record with that name, or a study excluded at
                title/abstract (or not screened yet), so a wrong name is easy to spot
      wrong     forwarded studies whose file is another paper (its title is not on the first page): not used, or in
                use when it was read before this check (full-text screening then reads it again, and stops using it)
    Supplements (<rid>_supp*) belong to their study and are not listed."""
    st = ctx.store
    processed = processed_files(ctx)
    names = {}
    for n in st.by_type("record"):
        rid = n["id"].split(":", 1)[1]
        names[rid] = rid
        pm = n["data"].get("pmid")
        if pm:
            names.setdefault(pm, rid)
    new, ignored, wrong = [], [], []
    d = fulltext_dir(ctx)
    for p in sorted(d.iterdir()):
        if not p.is_file() or p.suffix.lower() not in (".pdf", ".txt") or "_supp" in p.stem or p.name == "README.txt" \
                or not p.stat().st_size:
            continue
        rid = names.get(p.stem)
        if rid is None:
            if content_sha(p) not in processed:
                ignored.append({"file": p.name, "why": "no study in this review has that name"})
            continue
        if local_file(ctx, rid) != p or not is_new_file(ctx, rid, processed):
            continue
        if not selection.forwarded(st, rid):
            why = "the study was excluded at title/abstract" if st.get(f"screen:{rid}") else "the study is not screened yet"
            ignored.append({"file": p.name, "rid": rid, "why": why})
        else:
            new.append(rid)
    for n in st.by_type("fulltext"):
        f, rid = n["data"], n["id"].split(":", 1)[1]
        if rid in new or not selection.forwarded(st, rid):
            continue
        if f.get("file_mismatch"):
            wrong.append({"rid": rid, "file": f["file_mismatch"]["file"], "why": f["file_mismatch"]["why"], "used": False})
        elif str(f.get("local_file") or "").lower().endswith(".pdf") and \
                wrong_paper((st.get(f"rec:{rid}") or {}).get("data", {}), f.get("text", ""), d / f["local_file"]):
            wrong.append({"rid": rid, "file": f["local_file"], "used": True,     # read before this check existed
                          "why": f"{f['local_file']} doesn't look like this study: its title is not on the file's first page. "
                                 "It is in use; replace it with the right PDF"})
    return {"new": new, "ignored": ignored, "wrong": wrong}
