"""Step 5: independent recount of every number in results/*.csv in plain Python (loops, dicts, csv, zipfile, math, random).

    ./venv/bin/python check.py          (about 5-10 minutes: it re-reads 23.6 million employment rows and 2.7 million separations)

No pandas, numpy, scipy or duckdb. The ONLY library used is pyarrow.parquet, and only as a file READER (the way openpyxl reads xlsx):
OPM publishes the EHRI files as parquet, which the standard library cannot open. Every count, group, rate, median, regression, rank and
bootstrap draw below is plain Python and is written independently of analyze.py (analyze.py uses duckdb + pandas).
Prints "check.py: N recomputed numbers agree with results/" or stops at the first disagreement (integers and strings exact, floats 1e-8 relative).
"""
import csv
import io
import json
import math
import os
import random
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

import openpyxl
import pyarrow.parquet as pq

HERE = Path(__file__).parent
D, R = HERE / "data", HERE / "results"
YEARS = list(range(2016, 2026))
NORMAL = list(range(2016, 2025))
AGES = ["<25", "25-29", "30-34", "35-39", "40-44", "45-49", "50-54", "55-59", "60-64", "65+"]
CATS = ["quit", "retire", "transfer", "term", "rif", "other"]
CATMAP = {"SC": "quit", "SD": "retire", "SE": "retire", "SG": "retire", "SA": "transfer", "SB": "transfer", "SJ": "term", "SH": "rif", "SL": "other"}
SEED = 20261004
N = [0]


def same(name, got, exp):
    N[0] += 1
    if isinstance(exp, str):
        ok = str(got) == str(exp)
    else:
        g, e = float(got), float(exp)
        ok = g == e or abs(g - e) <= 1e-8 * max(abs(g), abs(e)) + 1e-12
    if not ok:
        sys.exit(f"MISMATCH {name}: results has {got!r}, recomputed {exp!r}")


def table(fn):
    with open(R / fn, newline="") as fh:
        return list(csv.DictReader(fh))


def num(s):
    return None if s in ("", "nan") else float(s)


def keyed(rows, *keys):
    return {tuple(r[k] for k in keys): r for r in rows}


def cmp_rows(fn, rows_exp, keys, ncols=None):
    """rows_exp: dict key-tuple -> dict col -> value. Every column present in expectation is compared; row sets must match."""
    got = keyed(table(fn), *keys)
    same(f"{fn} row count", len(got), len(rows_exp))
    for k, exp in rows_exp.items():
        key = tuple(str(x) for x in k)
        assert key in got, (fn, key)
        for c, v in exp.items():
            g = got[key][c]
            if v is None:
                continue
            same(f"{fn} {key} {c}", g if isinstance(v, str) else float(g), v)


# ------------------------------------------------------------------ read the parquet files once
def agelabel(a):
    if a is None or a == "UNSPECIFIED":
        return None
    if a in ("LESS THAN 20", "20-24"):
        return "<25"
    return "65+" if a == "65 OR MORE" else a


def losfloor(s):
    try:
        x = float(s)
    except (TypeError, ValueError):
        return None
    if x != x:
        return None
    return min(40, math.floor(x))


def batches(path, cols):
    for b in pq.ParquetFile(path).iter_batches(batch_size=200000, columns=cols):
        d = b.to_pydict()
        yield zip(*[d[c] for c in cols])


GS_OK = {f"{i:02d}" for i in range(1, 16)}
BANDS = ["0-1", "2-4", "5-9", "10-14", "15-19", "20-24", "25-29", "30+"]


def band(x):
    return "0-1" if x < 2 else "2-4" if x < 5 else "5-9" if x < 10 else "10-14" if x < 15 else "15-19" if x < 20 else "20-24" if x < 25 else "25-29" if x < 30 else "30+"


E = defaultdict(int)          # (y, ag, age, los) permanent, age and los known
TOT = defaultdict(int)        # y -> all employees
ALLH = defaultdict(int)       # (y, ag) -> all employees
OCCP = defaultdict(int)       # (y, og) permanent
PERMTOT = defaultdict(int)
REDACT = defaultdict(int)
EMP_MISSING = 0
NAMES = {}
GS = {}                       # year -> dict
for y in range(2015, 2026):
    path = D / f"employment_{y}12_3.parquet"
    gsd = {"band_grades": defaultdict(list), "band_pay": defaultdict(list), "lf": []}
    nm = {}
    cols = ["agency_code", "agency", "age_bracket", "length_of_service_years", "tenure_code", "occupational_group", "pay_plan_code", "grade", "annualized_adjusted_basic_pay"]
    for rows in batches(path, cols):
        for ag, agn, age, los, ten, og, plan, grade, pay in rows:
            TOT[y] += 1
            ALLH[(y, ag)] += 1
            if pay == "REDACTED":
                REDACT[y] += 1
            a = agelabel(age)
            l = losfloor(los)
            if a is None or l is None:
                EMP_MISSING += 1
            perm = ten in ("1", "2")
            if perm:
                PERMTOT[y] += 1
                if og is not None:
                    OCCP[(y, og)] += 1
                if a is not None and l is not None:
                    E[(y, ag, a, l)] += 1
            if y in (2015, 2025):
                if agn is not None and (ag not in nm or agn > nm[ag]):
                    nm[ag] = agn
                if plan == "GS" and grade in GS_OK:
                    try:
                        x = float(los)
                    except (TypeError, ValueError):
                        continue
                    try:
                        p = float(pay)
                    except (TypeError, ValueError):
                        p = None
                    if p is not None and p != p:
                        p = None
                    gsd["lf"].append((math.floor(x), int(grade)))
                    gsd["band_grades"][band(x)].append(int(grade))
                    if p is not None:
                        gsd["band_pay"][band(x)].append(p)
    if y in (2015, 2025):
        GS[y] = gsd
        NAMES[y] = nm
print("employment read", flush=True)

SEP_PERM = defaultdict(int)   # (y, cat, ag, age, los) permanent, cells known
SEP_ALL = defaultdict(int)    # (y, cat) every record
SEP_DRP = defaultdict(int)    # (cat, drp) 2025
SEP_OCC = defaultdict(int)    # (y, og, cat) permanent
SEP_TOTAL = 0
SEP_PRE = SEP_2026 = SEP_MISS = 0
LATE_N = LATE_ALL = AFT_N = AFT_ALL = FILED26 = 0
DRPN = defaultdict(int)
for fn in sorted(os.listdir(D)):
    m = re.match(r"separations_(\d{6})_\d+\.parquet$", fn)
    if not m:
        continue
    fm = m.group(1)
    fy = int(fm[:4])
    cols = ["personnel_action_effective_date_yyyymm", "agency_code", "age_bracket", "length_of_service_years", "tenure_code", "separation_category_code", "drp_indicator", "occupational_group"]
    for rows in batches(D / fn, cols):
        for em, ag, age, los, ten, sc, drp, og in rows:
            SEP_TOTAL += 1
            y = int(em[:4])
            cat = CATMAP[sc]
            if 2016 <= fy <= 2025:
                LATE_ALL += 1
                LATE_N += fm != em
            if 2016 <= y <= 2024:
                AFT_ALL += 1
                AFT_N += fy > y
            if y == 2025 and fy == 2026:
                FILED26 += 1
            if y < 2016:
                SEP_PRE += 1
            if y > 2025:
                SEP_2026 += 1
            if not (2016 <= y <= 2025):
                continue
            SEP_ALL[(y, cat)] += 1
            if drp == "Y":
                DRPN[y] += 1
            if y == 2025:
                SEP_DRP[(cat, drp == "Y")] += 1
            a, l = agelabel(age), losfloor(los)
            if a is None or l is None:
                SEP_MISS += 1
            perm = ten in ("1", "2")
            if perm:
                if og is not None:
                    SEP_OCC[(y, og, cat)] += 1
                if a is not None and l is not None:
                    SEP_PERM[(y, cat, ag, a, l)] += 1
print("separations read", flush=True)

# ------------------------------------------------------------------ helpers over the cells
def Esum(y, pred=lambda ag, a, l: True):
    return sum(n for (yy, ag, a, l), n in E.items() if yy == y and pred(ag, a, l))


# aggregate E by several dims once
E_age = defaultdict(int); E_los = defaultdict(int); E_ag = defaultdict(int); E_cell = defaultdict(int); E_agcell = defaultdict(int)
for (y, ag, a, l), n in E.items():
    E_age[(y, a)] += n; E_los[(y, l)] += n; E_ag[(y, ag)] += n; E_cell[(y, a, l)] += n; E_agcell[(y, ag, a, l)] = n
S_age = defaultdict(int); S_los = defaultdict(int); S_ag = defaultdict(int); S_cell = defaultdict(int)
for (y, cat, ag, a, l), n in SEP_PERM.items():
    S_age[(y, cat, a)] += n; S_los[(y, cat, l)] += n; S_ag[(y, cat, ag)] += n; S_cell[(y, cat, a, l)] += n


def expo(Ed, y, key):
    return 0.5 * (Ed.get((y - 1,) + key, 0) + Ed.get((y,) + key, 0))


def expo_sum(Ed, years, key):
    return sum(expo(Ed, y, key) for y in years)


def ev(Sd, years, cats, key):
    return sum(Sd.get((y, c) + key, 0) for y in years for c in cats)


# ------------------------------------------------------------------ audit.csv
aud = {r["check"]: r["value"] for r in table("audit.csv")}
tot_rows = sum(TOT.values())
exp_aud = {
    "employment_records_dec_2015_2025": tot_rows, "separation_records_all_files": SEP_TOTAL, "separation_records_effective_before_2016": SEP_PRE,
    "separation_records_effective_2026": SEP_2026, "employment_records_missing_age_or_los": EMP_MISSING, "separation_records_missing_age_or_los_2016_2025": SEP_MISS,
    "headcount_dec_2015": TOT[2015], "headcount_dec_2019": TOT[2019], "headcount_dec_2024": TOT[2024], "headcount_dec_2025": TOT[2025],
    "permanent_share_dec_2024_pct": 100 * PERMTOT[2024] / TOT[2024],
    "separation_records_in_later_file_than_effective_month_pct": 100 * LATE_N / LATE_ALL,
    "effective_2016_2024_records_filed_in_a_later_calendar_year_pct": 100 * AFT_N / AFT_ALL, "effective_2025_records_filed_in_2026_n": FILED26,
    "pay_redacted_pct_dec_2015": 100 * REDACT[2015] / TOT[2015], "pay_redacted_pct_dec_2025": 100 * REDACT[2025] / TOT[2025],
    "separations_in_occupation_groups_with_no_year_end_headcount_2016_24": sum(n for (y, og, c), n in SEP_OCC.items() if y in NORMAL and not any(k[1] == og for k in OCCP)),
    "agencies_in_dec_2025_employment_file": len({ag for (y, ag) in ALLH if y == 2025}),
}
for k, v in exp_aud.items():
    same("audit " + k, aud[k], v)

# ------------------------------------------------------------------ overall_year, drp_2025
exp = {}
for y in YEARS:
    ex = 0.5 * (TOT[y - 1] + TOT[y])
    c = {k: SEP_ALL.get((y, k), 0) for k in CATS}
    tot = sum(c.values())
    exp[(y,)] = {"headcount_dec": TOT[y], "exposure": ex, "sep_total": tot, **c, "drp": DRPN[y], "rate_quit": 100 * c["quit"] / ex, "rate_retire": 100 * c["retire"] / ex,
                 "rate_transfer": 100 * c["transfer"] / ex, "rate_term_rif_other": 100 * (c["term"] + c["rif"] + c["other"]) / ex, "rate_total": 100 * tot / ex}
cmp_rows("overall_year.csv", exp, ["year"])
cmp_rows("drp_2025.csv", {(k,): {"not_drp": SEP_DRP.get((k, False), 0), "drp": SEP_DRP.get((k, True), 0)} for k in CATS}, ["cat"])

# ------------------------------------------------------------------ age_rates
exp = {}
for per, yrs in (("2016-24", NORMAL), ("2025", [2025])):
    for a in AGES:
        ex = expo_sum(E_age, yrs, (a,))
        q, r, t = (ev(S_age, yrs, [c], (a,)) for c in ("quit", "retire", "transfer"))
        o = ev(S_age, yrs, ["term", "rif", "other"], (a,))
        exp[(per, a)] = {"exposure": ex, "quit": q, "retire": r, "transfer": t, "other_exit": o, "rate_quit": 100 * q / ex, "rate_retire": 100 * r / ex, "rate_transfer": 100 * t / ex, "rate_other_exit": 100 * o / ex}
cmp_rows("age_rates.csv", exp, ["period", "age"])

# ------------------------------------------------------------------ los hazard and survival
exp = {}
Sf = Sa = 1.0
hz = {}
for l in range(0, 41):
    ex = expo_sum(E_los, NORMAL, (l,))
    q, r, t = (ev(S_los, NORMAL, [c], (l,)) for c in ("quit", "retire", "transfer"))
    o = ev(S_los, NORMAL, ["term", "rif", "other"], (l,))
    pf = 1 - math.exp(-(q + r + o) / ex)
    pa = 1 - math.exp(-(q + r + o + t) / ex)
    exp[(l,)] = {"exposure": ex, "quit": q, "retire": r, "transfer": t, "other_exit": o, "rate_quit": 100 * q / ex, "rate_retire": 100 * r / ex, "rate_transfer": 100 * t / ex,
                 "rate_other_exit": 100 * o / ex, "p_fed": pf, "p_agency": pa, "surv_fed_at_start": Sf, "surv_agency_at_start": Sa}
    hz[l] = Sf
    Sf *= 1 - pf
    Sa *= 1 - pa
cmp_rows("los_hazard.csv", exp, ["los"])
exp = {}
for y0 in (2015, 2019):
    for s0 in (1, 2, 5, 10, 15, 20, 25):
        exp[(y0, s0)] = {"end_dec": y0 + 5, "real_ratio": E_los[(y0 + 5, s0 + 5)] / E_los[(y0, s0)], "synthetic_ratio": hz[s0 + 5] / hz[s0]}
cmp_rows("cohort_check.csv", exp, ["start_dec", "start_los"])

# ------------------------------------------------------------------ occupation
ogs = {og for (y, og) in OCCP}
exp = {}
for og in ogs:
    ex = sum(0.5 * (OCCP.get((y - 1, og), 0) + OCCP.get((y, og), 0)) for y in NORMAL)
    q = sum(SEP_OCC.get((y, og, "quit"), 0) for y in NORMAL)
    r = sum(SEP_OCC.get((y, og, "retire"), 0) for y in NORMAL)
    o = sum(SEP_OCC.get((y, og, c), 0) for y in NORMAL for c in ("term", "rif", "other"))
    exp[(og,)] = {"avg_headcount": ex / len(NORMAL), "quit": q, "retire": r, "rate_quit": 100 * q / ex, "rate_retire": 100 * r / ex, "rate_other_exit": 100 * o / ex,
                  "ranked": str(ex / len(NORMAL) >= 5000)}
cmp_rows("occupation.csv", exp, ["og"])
order = [r["og"] for r in table("occupation.csv")]
want = sorted(exp, key=lambda k: (-round(exp[k]["rate_quit"], 6), k[0]))
same("occupation sort order", order == [k[0] for k in want], True)

# ------------------------------------------------------------------ agency x year
ag_all = sorted({ag for (y, ag) in E_ag})
exp = {}
for y in YEARS:
    for ag in ag_all:
        ex = expo(E_ag, y, (ag,))
        if ex <= 0:
            continue
        q, r, t = (S_ag.get((y, c, ag), 0) for c in ("quit", "retire", "transfer"))
        nm = NAMES[2025].get(ag, NAMES[2015].get(ag, ""))
        exp[(ag, y)] = {"name": nm, "exposure": ex, "quit": q, "retire": r, "transfer": t, "rate_quit": 100 * q / ex, "rate_retire": 100 * r / ex, "rate_transfer": 100 * t / ex}
cmp_rows("agency_year.csv", exp, ["agency", "year"])
AY = {k: v for k, v in exp.items()}

# ------------------------------------------------------------------ retirement-eligibility proxy
START = dict(zip(AGES, [0, 25, 30, 35, 40, 45, 50, 55, 60, 65]))


def klass(a, l):
    s = START[a]
    if (s >= 65 and l >= 5) or (s >= 60 and l >= 20):
        return "firm"
    if (s >= 60 and l >= 5) or (s >= 55 and l >= 30):
        return "possible"
    return "not"


CLS = defaultdict(int)       # (y, class) headcount
CLS_AG = defaultdict(int)    # (y, ag, class)
for (y, ag, a, l), n in E.items():
    c = klass(a, l)
    CLS[(y, c)] += n
    CLS_AG[(y, ag, c)] += n
exp = {}
for y in range(2015, 2026):
    tot = sum(CLS[(y, c)] for c in ("firm", "possible", "not"))
    exp[(y,)] = {"perm_headcount": tot, "firm_share": 100 * CLS[(y, "firm")] / tot, "upper_share": 100 * (CLS[(y, "firm")] + CLS[(y, "possible")]) / tot}
cmp_rows("elig_year.csv", exp, ["year"])
SC_CLS = defaultdict(int)
for (y, cat, ag, a, l), n in SEP_PERM.items():
    if y in NORMAL:
        SC_CLS[(klass(a, l), cat)] += n
exp = {}
for c in ("firm", "possible", "not"):
    ex = sum(0.5 * (CLS[(y - 1, c)] + CLS[(y, c)]) for y in NORMAL)
    exp[(c,)] = {"exposure": ex, "retire": SC_CLS[(c, "retire")], "quit": SC_CLS[(c, "quit")], "rate_retire": 100 * SC_CLS[(c, "retire")] / ex, "rate_quit": 100 * SC_CLS[(c, "quit")] / ex}
cmp_rows("elig_class_rates.csv", exp, ["class"])
NXT = dict(zip(AGES, AGES[1:] + ["65+"]))
exp = {}
cells25 = defaultdict(list)
for (y, ag, a, l), n in E.items():
    if y == 2025:
        cells25[ag].append((a, l, n))
for ag, lst in cells25.items():
    tot = sum(n for _, _, n in lst)
    if tot < 5000:
        continue
    now = sum(n for a, l, n in lst if klass(a, l) == "firm")
    nowu = sum(n for a, l, n in lst if klass(a, l) != "not")
    f5 = sum(n for a, l, n in lst if klass(NXT[a], l + 5) == "firm")
    f5u = sum(n for a, l, n in lst if klass(NXT[a], l + 5) != "not")
    exp[(ag,)] = {"name": NAMES[2025].get(ag, ""), "perm_headcount": tot, "firm_now": 100 * now / tot, "upper_now": 100 * nowu / tot, "firm_in5": 100 * f5 / tot, "upper_in5": 100 * f5u / tot}
cmp_rows("elig_agency.csv", exp, ["agency"])
order = [r["agency"] for r in table("elig_agency.csv")]
want = sorted(exp, key=lambda k: (-round(exp[k]["firm_in5"], 6), k[0]))
same("elig_agency sort order", order == [k[0] for k in want], True)


def pearson(x, y):
    n = len(x)
    mx, my = sum(x) / n, sum(y) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    return sxy / math.sqrt(sum((a - mx) ** 2 for a in x) * sum((b - my) ** 2 for b in y))


c19 = defaultdict(lambda: defaultdict(int))
for (y, ag, c), n in CLS_AG.items():
    if y == 2019:
        c19[ag][c] += n
xs_f, xs_u, ys_ = [], [], []
for ag in sorted(c19):
    tot = sum(c19[ag].values())
    if tot < 2000:
        continue
    rows_ = [AY[(ag, y)] for y in range(2020, 2025) if (ag, y) in AY]
    xs_f.append(100 * c19[ag]["firm"] / tot)
    xs_u.append(100 * (c19[ag]["firm"] + c19[ag]["possible"]) / tot)
    ys_.append(100 * sum(r["retire"] for r in rows_) / sum(r["exposure"] for r in rows_))
SUMMARY = {"elig_vs_retire_n": len(xs_f), "elig_firm_vs_retire_r": pearson(xs_f, ys_), "elig_upper_vs_retire_r": pearson(xs_u, ys_)}


# ------------------------------------------------------------------ pay and grade
def median(v):
    v = sorted(v)
    k = len(v)
    return float(v[k // 2]) if k % 2 else (v[k // 2 - 1] + v[k // 2]) / 2


exp = {}
for b in BANDS:
    g = GS[2025]["band_grades"][b]
    p = GS[2025]["band_pay"][b]
    exp[(b,)] = {"n_gs": len(g), "median_grade": median(g), "share_13plus": 100 * sum(1 for x in g if x >= 13) / len(g), "n_pay_visible": len(p), "median_pay": median(p)}
cmp_rows("pay_los.csv", exp, ["band"])
exp = {}
for lo, hi in ((0, 1), (5, 6)):
    for y, a, b in ((2015, lo, hi), (2025, lo + 10, hi + 10)):
        g = [gr for lf, gr in GS[y]["lf"] if a <= lf <= b]
        exp[(f"LOS {lo}-{hi} in Dec 2015", y)] = {"los_floor": f"{a}-{b}", "n_gs": len(g), "median_grade": median(g), "share_13plus": 100 * sum(1 for x in g if x >= 13) / len(g)}
cmp_rows("pay_cohort.csv", exp, ["cohort", "dec"])
print("employment/separation tables agree:", N[0], flush=True)

# ------------------------------------------------------------------ FEVS
def zip_members(y):
    z = zipfile.ZipFile(D / f"fevs_{y}.zip")
    names = z.namelist()
    return z, [n for n in names if n.lower().endswith(".csv")][0], [n for n in names if n.lower().endswith(".xlsx") and "codebook" in n.lower()][0]


def texts(y):
    z, _, book = zip_members(y)
    ws = openpyxl.load_workbook(io.BytesIO(z.read(book)), read_only=True).worksheets[0]
    d = {}
    for r in ws.iter_rows(values_only=True):
        if r[0] and r[1] and re.match(r"^Q\d+$", str(r[0])):
            d[str(r[0])] = re.sub(r"[^a-z0-9]+", " ", str(r[1]).lower()).strip()
    return d


FY = (2021, 2022, 2023, 2024)
TX = {y: texts(y) for y in FY}
INV = {y: {t: k for k, t in TX[y].items()} for y in FY}
common = sorted(set(INV[2021]) & set(INV[2022]) & set(INV[2023]) & set(INV[2024]), key=lambda t: int(INV[2024][t][1:]))
GSI = ["i recommend my organization as a good place to work", "considering everything how satisfied are you with your job",
       "considering everything how satisfied are you with your pay", "considering everything how satisfied are you with your organization"]
gsi_idx = [common.index(g) for g in GSI]
same("fevs common items", len(common), float(aud["fevs_items_with_same_text_in_2021_2024"]))
rows_items = table("fevs_items.csv")
same("fevs_items rows", len(rows_items), len(common))
for i, t in enumerate(common):
    same("fevs_items text", rows_items[i]["text"], t)

AG_ = {}      # (year, agency) -> accumulators
YR = {}
TEN = {}
GRAD = {}
aud_f = {}
POS, VAL = ("4", "5"), ("1", "2", "3", "4", "5")
for y in FY:
    z, csvname, _ = zip_members(y)
    cols = [INV[y][t] for t in common]
    gcols = [INV[y][g] for g in GSI]
    n_rows = nw = blank = nagency = 0
    seen = set()
    yr = defaultdict(float)
    blob = z.read(csvname)
    aud_f[f"fevs_{y}_csv_bytes"] = len(blob)
    aud_f[f"fevs_{y}_nul_bytes"] = blob.count(b"\0")
    del blob

    def until_nul(lines):
        for ln in lines:
            if "\0" in ln:
                return
            yield ln
    with z.open(csvname) as raw:
        for r in csv.DictReader(until_nul(io.TextIOWrapper(raw, encoding="utf-8", newline=""))):
            n_rows += 1
            ag = r["agency"]
            seen.add(ag)
            try:
                w = float(r["POSTWT"])
            except ValueError:
                nw += 1
                continue
            dl = r["DLEAVING"]
            if dl == "":
                blank += 1
            acc = AG_.get((y, ag))
            if acc is None:
                acc = AG_[(y, ag)] = {"n": 0, "sumw": 0.0, "iv": 0.0, "ip": 0.0, "op": 0.0, "v": [0.0] * len(common), "p": [0.0] * len(common)}
            acc["n"] += 1
            acc["sumw"] += w
            if dl in ("A", "B", "C", "D"):
                acc["iv"] += w
                yr["iv"] += w
                if dl != "A":
                    acc["ip"] += w
                    yr["ip"] += w
                if dl == "B":
                    yr["pb"] += w
                if dl == "C":
                    yr["pc"] += w
                if dl == "D":
                    acc["op"] += w
                    yr["pd"] += w
            vv, pp = acc["v"], acc["p"]
            for i, c in enumerate(cols):
                x = r[c]
                if x in VAL:
                    vv[i] += w
                    if x in POS:
                        pp[i] += w
            ten = r["DFEDTEN"]
            if dl in ("A", "B", "C", "D") and ten in ("A", "B", "C"):
                t = TEN.setdefault((y, ten), {"n": 0, "iv": 0.0, "ip": 0.0, "op": 0.0})
                t["n"] += 1
                t["iv"] += w
                if dl != "A":
                    t["ip"] += w
                if dl == "D":
                    t["op"] += w
            gv = [r[c] for c in gcols]
            if all(x in VAL for x in gv) and dl in ("A", "B", "C", "D"):
                k = sum(1 for x in gv if x in POS)
                g = GRAD.setdefault((y, k), {"n": 0, "iv": 0.0, "ip": 0.0})
                g["n"] += 1
                g["iv"] += w
                if dl != "A":
                    g["ip"] += w
    YR[y] = (n_rows, yr)
    aud_f[f"fevs_{y}_respondents"] = n_rows
    aud_f[f"fevs_{y}_agencies_in_file"] = len(seen)
    aud_f[f"fevs_{y}_missing_weight"] = nw
    aud_f[f"fevs_{y}_dleaving_blank_pct"] = 100 * blank / n_rows
for k, v in aud_f.items():
    same("audit " + k, aud[k], v)

exp = {}
for (y, ag), a in AG_.items():
    pct = [100 * a["p"][i] / a["v"][i] for i in range(len(common))]
    exp[(y, ag)] = {"n": a["n"], "sumw": a["sumw"], "intent": 100 * a["ip"] / a["iv"], "outside": 100 * a["op"] / a["iv"], "gsi": sum(pct[i] for i in gsi_idx) / 4}
    a["pct"] = pct
    a["gsi"] = exp[(y, ag)]["gsi"]
    a["intent"] = exp[(y, ag)]["intent"]
    a["outside"] = exp[(y, ag)]["outside"]
cmp_rows("fevs_agency.csv", exp, ["year", "agency"])
exp = {(y,): {"n": YR[y][0], "intent": 100 * YR[y][1]["ip"] / YR[y][1]["iv"], "other": 100 * YR[y][1]["pb"] / YR[y][1]["iv"], "fed_job": 100 * YR[y][1]["pc"] / YR[y][1]["iv"],
              "outside_job": 100 * YR[y][1]["pd"] / YR[y][1]["iv"]} for y in FY}
cmp_rows("fevs_year.csv", exp, ["year"])
cmp_rows("fevs_tenure.csv", {(y, t): {"n": v["n"], "intent": 100 * v["ip"] / v["iv"], "outside": 100 * v["op"] / v["iv"]} for (y, t), v in TEN.items()}, ["year", "tenure"])
cmp_rows("fevs_gradient.csv", {(y, k): {"n": v["n"], "intent": 100 * v["ip"] / v["iv"]} for (y, k), v in GRAD.items()}, ["year", "k_positive"])
exp = {}
for t, lo, hi in (("A", 0, 9), ("B", 10, 19), ("C", 20, 40)):
    ex = sum(expo(E_los, y, (l,)) for y in (2022, 2023, 2024) for l in range(lo, hi + 1))
    q, r, tr = (sum(S_los.get((y, c, l), 0) for y in (2022, 2023, 2024) for l in range(lo, hi + 1)) for c in ("quit", "retire", "transfer"))
    ns = sum(TEN[(y, t)]["n"] for y in (2021, 2022, 2023))
    iv = sum(TEN[(y, t)]["n"] * 100 * TEN[(y, t)]["ip"] / TEN[(y, t)]["iv"] for y in (2021, 2022, 2023)) / ns
    exp[(t,)] = {"intent_pct_unweighted_mean_2021_23": iv, "rate_quit": 100 * q / ex, "rate_retire": 100 * r / ex, "rate_transfer": 100 * tr / ex}
cmp_rows("fevs_vs_actual.csv", exp, ["tenure"])
exp = {}
for (y, ag), a in AG_.items():
    if ag == "XX":
        continue
    h = ALLH.get((y, ag), 0) if y <= 2025 else 0
    exp[(y, ag)] = {"fevs_weight_sum": a["sumw"], "ehri_headcount": h}
    if h > 0:
        exp[(y, ag)]["ratio"] = a["sumw"] / h
cmp_rows("fevs_coverage.csv", exp, ["year", "agency"])

# ------------------------------------------------------------------ ecological panel
cellrate = {}
keys_ = {(a, l) for (y, a, l) in E_cell}
for k in keys_:
    ex = sum(0.5 * (E_cell.get((y - 1,) + k, 0) + E_cell.get((y,) + k, 0)) for y in NORMAL)
    if ex > 0:
        cellrate[k] = 100 * sum(S_cell.get((y, "quit") + k, 0) for y in NORMAL) / ex
agcells = defaultdict(set)
for (y, ag, a, l) in E_agcell:
    agcells[ag].add((a, l))


def expected(ag, y):
    tot = num_ = 0.0
    for k in agcells[ag]:
        e = 0.5 * (E_agcell.get((y - 1, ag) + k, 0) + E_agcell.get((y, ag) + k, 0))
        tot += e
        num_ += e * cellrate.get(k, 0.0)
    return num_ / tot


panel = []
for (y, ag) in sorted(AG_):
    a = AG_[(y, ag)]
    if ag == "XX" or y not in (2021, 2022, 2023) or a["n"] < 300 or (ag, y + 1) not in AY:
        continue
    o = AY[(ag, y + 1)]
    if o["exposure"] < 1000:
        continue
    row = {"agency": ag, "year": y, "n": a["n"], "coverage": a["sumw"] / ALLH[(y, ag)], "intent": a["intent"], "outside": a["outside"], "gsi": a["gsi"], "exposure": o["exposure"],
           "rate_quit": o["rate_quit"], "rate_transfer": o["rate_transfer"], "rate_retire": o["rate_retire"]}
    for i in range(len(common)):
        row[f"i{i}"] = a["pct"][i]
    row["expected_quit"] = expected(ag, y + 1)
    row["quit_adj"] = row["rate_quit"] - row["expected_quit"]
    panel.append(row)
all_panel = panel
panel = [r for r in all_panel if 0.5 <= r["coverage"] <= 1.5]
cmp_rows("eco_panel.csv", {(r["agency"], r["year"]): {k: v for k, v in r.items() if k not in ("agency", "year")} for r in panel}, ["agency", "year"])


def reg(rows, xk, yk, weighted=False, fe=True):
    """slope and correlation of y on x after removing (weighted) year means (fe) or the overall mean"""
    grp = defaultdict(list)
    for r in rows:
        grp[r["year"] if fe else None].append(r)
    sxx = syy = sxy = 0.0
    for g in grp.values():
        w = [r["exposure"] if weighted else 1.0 for r in g]
        sw = sum(w)
        mx = sum(wi * r[xk] for wi, r in zip(w, g)) / sw
        my = sum(wi * r[yk] for wi, r in zip(w, g)) / sw
        for wi, r in zip(w, g):
            dx, dy = r[xk] - mx, r[yk] - my
            sxx += wi * dx * dx
            syy += wi * dy * dy
            sxy += wi * dx * dy
    return sxy / sxx, sxy / math.sqrt(sxx * syy)


def avg_rank(v):
    order = sorted(range(len(v)), key=lambda i: v[i])
    out = [0.0] * len(v)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
            j += 1
        for k in range(i, j + 1):
            out[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return out


def spear(rows, xk, yk):
    pseudo = []
    for y in sorted({r["year"] for r in rows}):
        g = [r for r in rows if r["year"] == y]
        rx, ry = avg_rank([r[xk] for r in g]), avg_rank([r[yk] for r in g])
        pseudo += [{"year": y, "exposure": 1.0, "rx": a, "ry": b} for a, b in zip(rx, ry)]
    return reg(pseudo, "rx", "ry")[1]


eco = table("eco_summary.csv")
got = {(r["x"], r["y"], r["spec"]): r for r in eco}
same("eco_summary rows", len(eco), 3 * 3 * 3)
for xk in ("intent", "outside", "gsi"):
    for yk in ("rate_quit", "quit_adj", "rate_transfer"):
        for spec in ("pooled", "year_fe", "year_fe_wls"):
            sl, r = reg(panel, xk, yk, weighted=spec.endswith("wls"), fe=spec != "pooled")
            g = got[(xk, yk, spec)]
            same(f"eco {xk} {yk} {spec} n", g["n"], len(panel))
            same(f"eco {xk} {yk} {spec} slope", g["slope"], sl)
            same(f"eco {xk} {yk} {spec} r", g["r"], r)
            if spec == "year_fe":
                same(f"eco {xk} {yk} spearman", g["spearman_within_year"], spear(panel, xk, yk))
ags = sorted({r["agency"] for r in panel})
lo_rows = table("loao.csv")
same("loao rows", len(lo_rows), len(ags))
gl = {r["left_out"]: r for r in lo_rows}
sl_i, sl_g = [], []
for a in ags:
    sub = [r for r in panel if r["agency"] != a]
    si, ri = reg(sub, "intent", "rate_quit")
    sg, rg = reg(sub, "gsi", "rate_quit")
    g = gl[a]
    for nm_, v in (("n", len(sub)), ("slope_intent", si), ("r_intent", ri), ("slope_gsi", sg), ("r_gsi", rg)):
        same(f"loao {a} {nm_}", g[nm_], v)
    sl_i.append(si)
    sl_g.append(sg)


def boot(seed, yk):
    rng = random.Random(seed)
    by = {a: [r for r in panel if r["agency"] == a] for a in ags}
    bi, bg = [], []
    for _ in range(2000):
        picks = [ags[rng.randrange(len(ags))] for _ in ags]
        sub = [r for a in picks for r in by[a]]
        bi.append(reg(sub, "intent", yk)[0])
        bg.append(reg(sub, "gsi", yk)[0])
    pick = lambda v, p: sorted(v)[min(len(v) - 1, int(p * len(v)))]
    return pick(bi, 0.025), pick(bi, 0.975), pick(bg, 0.025), pick(bg, 0.975)


b1, b2 = boot(SEED, "rate_quit"), boot(SEED + 1, "quit_adj")
sa_i, ra_i = reg(panel, "intent", "quit_adj")
sa_g, ra_g = reg(panel, "gsi", "quit_adj")
ui, uri = reg(all_panel, "intent", "rate_quit")
ug, urg = reg(all_panel, "gsi", "rate_quit")
dropped = sorted(f"{r['agency']}{r['year']}" for r in all_panel if r not in panel)
items = []
for i in range(len(common)):
    sl, r = reg(panel, f"i{i}", "rate_quit")
    items.append((sl, r))
ic = table("items_corr.csv")
same("items_corr rows", len(ic), len(common))
for i, row in enumerate(ic):
    same("item slope", row["slope"], items[i][0])
    same("item r", row["r"], items[i][1])
SUMMARY.update({
    "eco_unfiltered_n": len(all_panel), "eco_unfiltered_slope_intent": ui, "eco_unfiltered_r_intent": uri, "eco_unfiltered_slope_gsi": ug, "eco_unfiltered_r_gsi": urg,
    "eco_dropped_by_coverage": ", ".join(dropped), "eco_n_rows": len(panel), "eco_n_agencies": len(ags),
    "adj_slope_intent": sa_i, "adj_r_intent": ra_i, "adj_slope_gsi": sa_g, "adj_r_gsi": ra_g,
    "boot_adj_intent_lo": b2[0], "boot_adj_intent_hi": b2[1], "boot_adj_gsi_lo": b2[2], "boot_adj_gsi_hi": b2[3],
    "boot_intent_lo": b1[0], "boot_intent_hi": b1[1], "boot_gsi_lo": b1[2], "boot_gsi_hi": b1[3], "boot_n_ok": 2000,
    "loao_intent_min": min(sl_i), "loao_intent_max": max(sl_i), "loao_gsi_min": min(sl_g), "loao_gsi_max": max(sl_g),
    "loao_intent_sign_flips": sum(1 for v in sl_i if v <= 0), "loao_gsi_sign_flips": sum(1 for v in sl_g if v >= 0),
    "items_n": len(items), "items_negative_r": sum(1 for _, r in items if r < 0), "items_abs_r_over_0p21": sum(1 for _, r in items if abs(r) > 0.21),
})
sm = {r["name"]: r["value"] for r in table("summary.csv")}
same("summary rows", len(sm), len(SUMMARY))
for k, v in SUMMARY.items():
    same("summary " + k, sm[k], v)
print(f"check.py: {N[0]} recomputed numbers agree with results/")
