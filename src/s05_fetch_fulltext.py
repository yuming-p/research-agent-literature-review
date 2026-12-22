"""S5: fetch legal open-access full text for unsure papers (free; no Claude calls).

1. Look up the DOI in OpenAlex (and Unpaywall if an email is set in config).
2. Download the PDF, extract text with PyMuPDF to data/fulltext/P0123.txt.
3. Record source URL and version in data/interim/s05_fulltext_index.csv.
Only open-access locations reported by these services are used.
Usage: python src/s05_fetch_fulltext.py [--limit N] [--force]
"""
import argparse
import sys
import time
from pathlib import Path

import pymupdf
import httpx
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from common.config import config, path  # noqa: E402
from common.selection import unsure_by_rank  # noqa: E402

UA = {"User-Agent": "lit-screening/0.1 (research script)"}


def oa_locations(doi: str, client: httpx.Client) -> list[dict]:
    ft = config()["fulltext"]
    locs = []
    params = {"mailto": ft["openalex_mailto"]} if ft["openalex_mailto"] else {}
    r = client.get(f"https://api.openalex.org/works/doi:{doi}", params=params)
    if r.status_code == 200:
        for loc in r.json().get("locations", []):
            if loc.get("is_oa") and loc.get("pdf_url"):
                locs.append({"url": loc["pdf_url"], "version": loc.get("version") or "",
                             "via": "openalex"})
    if ft["unpaywall_email"]:
        r = client.get(f"https://api.unpaywall.org/v2/{doi}",
                       params={"email": ft["unpaywall_email"]})
        if r.status_code == 200:
            for loc in r.json().get("oa_locations", []) or []:
                if loc.get("url_for_pdf"):
                    locs.append({"url": loc["url_for_pdf"], "version": loc.get("version") or "",
                                 "via": "unpaywall"})
    order = {"publishedVersion": 0, "acceptedVersion": 1, "submittedVersion": 2}
    return sorted(locs, key=lambda l: order.get(l["version"], 3))


def fetch_pdf(url: str, client: httpx.Client) -> str | None:
    r = client.get(url, follow_redirects=True, timeout=60)
    if r.status_code != 200 or not r.content.startswith(b"%PDF"):
        return None
    with pymupdf.open(stream=r.content, filetype="pdf") as doc:
        return "\n".join(page.get_text() for page in doc)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--force", action="store_true", help="run even if fulltext.enabled is false")
    a = ap.parse_args()
    if not (config()["fulltext"]["enabled"] or a.force):
        print("fulltext.enabled is false in config.yaml: skipping S5.")
        return

    meta = pd.read_csv(path("interim") / "s01_cleaned.csv", encoding="utf-8-sig")
    order = unsure_by_rank()  # highest-ranked unsure papers first
    todo = meta[meta["paper_id"].isin(order)].set_index("paper_id").loc[order].reset_index()
    idx_file = path("interim") / "s05_fulltext_index.csv"
    done = pd.read_csv(idx_file) if idx_file.exists() else pd.DataFrame(columns=["paper_id"])
    todo = todo[~todo["paper_id"].isin(done["paper_id"])].head(a.limit)

    rows = []
    with httpx.Client(headers=UA, timeout=30) as client:
        for r in todo.to_dict("records"):
            row = {"paper_id": r["paper_id"], "status": "no DOI", "url": "", "version": "", "via": ""}
            if isinstance(r["DOI"], str):
                row["status"] = "no open-access PDF"
                for loc in oa_locations(r["DOI"], client):
                    try:
                        text = fetch_pdf(loc["url"], client)
                    except httpx.HTTPError:
                        text = None
                    if text and len(text) > 5000:
                        (path("fulltext") / f"{r['paper_id']}.txt").write_text(text)
                        row.update(status="ok", **loc)
                        break
                time.sleep(0.2)  # be polite to the APIs
            print(r["paper_id"], row["status"], row["url"][:80])
            rows.append(row)

    pd.concat([done, pd.DataFrame(rows)]).to_csv(idx_file, index=False)
    print(f"{sum(x['status'] == 'ok' for x in rows)} of {len(rows)} found -> {idx_file.name}")


if __name__ == "__main__":
    main()
