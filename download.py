"""Step 1: US federal workforce separations + employment snapshots (OPM) and the FEVS public data files.

    ./venv/bin/python download.py   -> data/*  and results/pull.json

Sources, all login-free:
  * OPM Federal Workforce Data (FWD, https://data.opm.gov), EHRI "Dynamics" (separations, every month 2016-2026 so late-filed 2025 actions are caught) and "Status"
    (employment snapshot on 31 December 2015..2025). Open API https://data.opm.gov/api/v1/files, "No authentication required".
    The files are record-level parquet WITHOUT personally identifying information (OPM redacts sensitive fields); this project only
    aggregates them and publishes no record. OPM is a US federal agency: its data are US government works (no copyright, 17 USC 105)
    released under OPM's Data Release Policy (December 2024). Cite: U.S. Office of Personnel Management, Federal Workforce Data (EHRI).
  * OPM Federal Employee Viewpoint Survey (FEVS) Public Release Data Files 2021-2024, https://www.opm.gov/fevs/public-data-file/
    (respondent-level, anonymised, weighted by POSTWT, agency code present, small agencies collapsed into XX). Cite: OPM, FEVS PRDF.
Raw files are fetched and never committed (data/ is gitignored); results/pull.json holds URLs, sizes and checksums.
"""
import hashlib
import json
import ssl
import time
import urllib.request
from datetime import date
from pathlib import Path

import certifi

HERE = Path(__file__).parent
CTX = ssl.create_default_context(cafile=certifi.where())
UA = {"User-Agent": "research-portfolio (Rishit Raj Mathur)"}
API = "https://data.opm.gov/api/v1/files"
FEVS = {2024: "xywc4uyy", 2023: "knpbcml4", 2022: "wiohpimz", 2021: "os4dqz0g"}


def get(url, tries=4):
    for k in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), context=CTX, timeout=300).read()
        except OSError:
            if k == tries - 1:
                raise
            time.sleep(5 * (k + 1))


def current(kind):
    """filename -> (year, month, version) of the current version of every monthly file of one dataset"""
    rows = json.loads(get(f"{API}/{kind}?current=true"))
    return {r["filename"]: (r["year"], r["month"], r["version"]) for r in rows}


def main():
    (HERE / "data").mkdir(exist_ok=True)
    (HERE / "results").mkdir(exist_ok=True)
    jobs = {}
    sep = current("separations")
    for name, (y, m, v) in sep.items():
        if "2016" <= y <= "2026":
            jobs[f"{name}.parquet"] = f"{API}/separations/{y}/{m}/{v}/download"
    emp = current("employment")
    for name, (y, m, v) in emp.items():
        if m == "12" and "2015" <= y <= "2025":
            jobs[f"{name}.parquet"] = f"{API}/employment/{y}/{m}/{v}/download"
    for y, k in FEVS.items():
        jobs[f"fevs_{y}.zip"] = f"https://www.opm.gov/media/{k}/{y}_opm_fevs_prdf_revised.zip"
    info = {"pulled": date.today().isoformat(), "files": {}}
    for name, url in sorted(jobs.items()):
        path = HERE / "data" / name
        raw = path.read_bytes() if path.exists() else get(url)
        path.write_bytes(raw)
        info["files"][name] = {"url": url, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
    (HERE / "results" / "pull.json").write_text(json.dumps(info, indent=1) + "\n")
    print(len(info["files"]), "files,", sum(v["bytes"] for v in info["files"].values()) // 2**20, "MiB")


if __name__ == "__main__":
    main()
