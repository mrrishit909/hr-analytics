"""Steps 2-4: audit the OPM files, then separations / tenure / retirement-eligibility / pay-progression / FEVS analysis.

    ./venv/bin/python analyze.py     -> results/*.csv   (aggregates only: no record, no person)

Data: OPM Federal Workforce Data (EHRI Dynamics = separations by effective month 2016-2026, EHRI Status = headcount on 31 December
2015..2025) and the FEVS public data files 2021-2024. See download.py.

Method.
  * A separation is counted in the year of its personnel-action effective date (about 10 % of records arrive in a later monthly file:
    all files are unioned, no record appears twice). Categories: QUIT (SC) | RETIRE (SD voluntary, SE early-out, SG other) |
    TRANSFER (SA individual, SB mass: the person stays in the federal service) | TERM (SJ expired appointment/other) | RIF (SH) |
    OTHER (SL).  "Permanent" = tenure group 1 or 2 (career / career-conditional); temporaries, term and seasonal staff are excluded
    from the rate tables because their exits are scheduled, not decisions.
  * Rate = separations in the year / exposure, exposure = mean of the two year-end headcounts of the same group (31 Dec Y-1 and Y),
    per 100. Groups are age band x whole years of service (LOS floor, capped at 40) x agency; cells are summed, never published
    below the 5,000-person occupation floor.
  * Tenure curve = synthetic cohort: hazard per year of service from pooled 2016-2024 rates, p = 1-exp(-rate), S(t+1) = S(t)(1-p).
    It is checked against the REAL headcount of the same service-year cohort five years later (Dec 2015 -> 2020, Dec 2019 -> 2024).
  * Retirement eligibility is a PROXY from 5-year age bands and years of service. "firm" = every member of the band is eligible
    (age 60+ with 20 years, or 65+ with 5 years); "possible" adds cells where only part of the band is (60-64 with 5-19 years: eligible
    from 62; 55-59 with 30+ years: eligible from the minimum retirement age, 55-57). "upper" share = firm + possible.
  * FEVS: weighted (POSTWT) percent positive (4 or 5 on a 5-point scale, "do not know" excluded) per agency and year; agency-level
    link to the agency's quit rate in the following calendar year (ecological, 3 waves x about 25 agencies), year fixed effects,
    leave-one-agency-out, agency-cluster bootstrap (seed 20261004), and the respondent-level gradient for contrast.
"""
import json
import math
import random
import re
import zipfile
from pathlib import Path

import duckdb
import openpyxl
import pandas as pd

HERE = Path(__file__).parent
R = HERE / "results"
D = HERE / "data"
con = duckdb.connect()
con.execute("set threads=4; set memory_limit='2GB'")
AGE = """case when age_bracket in ('LESS THAN 20','20-24') then '<25' when age_bracket='65 OR MORE' then '65+'
 when age_bracket='UNSPECIFIED' then null else age_bracket end"""
LOSF = "case when try_cast(length_of_service_years as double) is null then null else least(40, cast(floor(try_cast(length_of_service_years as double)) as int)) end"
CAT = """case separation_category_code when 'SC' then 'quit' when 'SD' then 'retire' when 'SE' then 'retire' when 'SG' then 'retire'
 when 'SA' then 'transfer' when 'SB' then 'transfer' when 'SJ' then 'term' when 'SH' then 'rif' when 'SL' then 'other' end"""
AGES = ["<25", "25-29", "30-34", "35-39", "40-44", "45-49", "50-54", "55-59", "60-64", "65+"]
YEARS = list(range(2016, 2026))
NORMAL = list(range(2016, 2025))
CATS = ["quit", "retire", "transfer", "term", "rif", "other"]
MIN_OCC = 5000          # occupation groups below this average permanent headcount are not ranked
MIN_RESP = 300          # FEVS agency-wave needs this many respondents
MIN_HEAD = 1000         # ... and this many permanent staff at the agency
SEED = 20261004
audit = []


def A(name, value):
    audit[:] = [a for a in audit if a["check"] != name] + [{"check": name, "value": value}]


def f(x):
    return float(x)


# ---------------------------------------------------------------- cells
emp = con.sql(f"""select cast(substr(snapshot_yyyymm,1,4) as int) y, agency_code ag, {AGE} age, {LOSF} los,
   tenure_code in ('1','2') perm, count(*) n from read_parquet('{D}/employment_*.parquet') group by all""").df()
sep = con.sql(f"""select cast(substr(personnel_action_effective_date_yyyymm,1,4) as int) y, agency_code ag, {AGE} age, {LOSF} los,
   tenure_code in ('1','2') perm, {CAT} cat, drp_indicator='Y' drp, count(*) n
   from read_parquet('{D}/separations_*.parquet') group by all""").df()
assert sep.cat.notna().all()
A("employment_records_dec_2015_2025", int(emp.n.sum()))
A("separation_records_all_files", int(sep.n.sum()))
A("separation_records_effective_before_2016", int(sep[sep.y < 2016].n.sum()))
A("separation_records_effective_2026", int(sep[sep.y > 2025].n.sum()))
A("employment_records_missing_age_or_los", int(emp[emp.age.isna() | emp.los.isna()].n.sum()))
A("separation_records_missing_age_or_los_2016_2025", int(sep[(sep.y.between(2016, 2025)) & (sep.age.isna() | sep.los.isna())].n.sum()))
tot_emp = emp.groupby("y").n.sum()
tot_perm = emp[emp.perm].groupby("y").n.sum()
for y in (2015, 2019, 2024, 2025):
    A(f"headcount_dec_{y}", int(tot_emp[y]))
A("permanent_share_dec_2024_pct", 100 * f(tot_perm[2024]) / f(tot_emp[2024]))
# timing: how many records reach OPM in a later monthly file than their effective month
late = con.sql(f"""select cast(substr(regexp_extract(filename,'separations_(\\d{{6}})',1),1,4) as int) fy,
   cast(substr(personnel_action_effective_date_yyyymm,1,4) as int) ey,
   (regexp_extract(filename,'separations_(\\d{{6}})',1) <> personnel_action_effective_date_yyyymm)::int late, count(*) n
   from read_parquet('{D}/separations_*.parquet', filename=true) group by all""").df()
byfile = late[late.fy.between(2016, 2025)]
A("separation_records_in_later_file_than_effective_month_pct", 100 * byfile[byfile.late == 1].n.sum() / byfile.n.sum())
afterwards = late[(late.ey.between(2016, 2024))]
A("effective_2016_2024_records_filed_in_a_later_calendar_year_pct", 100 * afterwards[afterwards.fy > afterwards.ey].n.sum() / afterwards.n.sum())
A("effective_2025_records_filed_in_2026_n", int(late[(late.ey == 2025) & (late.fy == 2026)].n.sum()))
red = con.sql(f"""select cast(substr(snapshot_yyyymm,1,4) as int) y, sum(coalesce(annualized_adjusted_basic_pay='REDACTED', false)::int)*100.0/count(*) p
   from read_parquet('{D}/employment_*.parquet') group by 1 order by 1""").df()
A("pay_redacted_pct_dec_2015", f(red.p[red.y == 2015].iloc[0]))
A("pay_redacted_pct_dec_2025", f(red.p[red.y == 2025].iloc[0]))
A("agencies_in_dec_2025_employment_file", int(emp[emp.y == 2025].ag.nunique()))

# ---------------------------------------------------------------- exposures and rates
ecells = emp.dropna(subset=["age", "los"]).copy()
ecells["los"] = ecells.los.astype(int)
scells = sep[sep.y.between(2016, 2025)].dropna(subset=["age", "los"]).copy()
scells["los"] = scells.los.astype(int)


def exposure(dims, perm=True):
    e = ecells if perm is None else ecells[ecells.perm == perm]
    p = e.groupby(["y"] + dims).n.sum().unstack("y").fillna(0)
    out = {}
    for y in YEARS:
        out[y] = 0.5 * (p[y - 1] + p[y])
    return pd.DataFrame(out)  # index = dims, columns = years


def counts(dims, perm=True):
    s = scells if perm is None else scells[scells.perm == perm]
    return s.groupby(["y", "cat"] + dims).n.sum().unstack("cat").reindex(columns=CATS).fillna(0)


def pooled(dims, years, perm=True):
    """DataFrame indexed by dims: exposure (person-years) and events by category summed over years."""
    ex = exposure(dims, perm)[years].sum(axis=1).rename("exposure")
    c = counts(dims, perm)
    c = c[c.index.get_level_values("y").isin(years)].groupby(level=dims).sum() if dims else c[c.index.isin(years)].sum()
    out = pd.concat([ex, c], axis=1).fillna(0)
    out["other_exit"] = out.term + out.rif + out.other
    return out


def rates(df, cols=("quit", "retire", "transfer", "other_exit")):
    for c in cols:
        df[f"rate_{c}"] = 100 * df[c] / df.exposure
    return df


# 1. overall by year (all employees, permanent or not)
rows = []
for y in YEARS:
    ex = 0.5 * (f(tot_emp[y - 1]) + f(tot_emp[y]))
    s = sep[sep.y == y]
    r = {"year": y, "headcount_dec": int(tot_emp[y]), "exposure": ex, "sep_total": int(s.n.sum())}
    for c in CATS:
        r[c] = int(s[s.cat == c].n.sum())
    r["drp"] = int(s[s.drp].n.sum())
    for c in ("quit", "retire", "transfer"):
        r[f"rate_{c}"] = 100 * r[c] / ex
    r["rate_term_rif_other"] = 100 * (r["term"] + r["rif"] + r["other"]) / ex
    r["rate_total"] = 100 * r["sep_total"] / ex
    rows.append(r)
ov = pd.DataFrame(rows)
ov.to_csv(R / "overall_year.csv", index=False)

# 1b. what the 2025 deferred-resignation flag (drp_indicator) sits on
s25 = sep[(sep.y == 2025)]
drp = s25.groupby(["cat", "drp"]).n.sum().unstack("drp").reindex(CATS).fillna(0)
drp.columns = ["not_drp", "drp"]
drp.reset_index().to_csv(R / "drp_2025.csv", index=False)

# 2. age bands, permanent workforce: normal years vs 2025
rows = []
for per, yrs in (("2016-24", NORMAL), ("2025", [2025])):
    p = rates(pooled(["age"], yrs)).reindex(AGES).reset_index()
    p.insert(0, "period", per)
    rows.append(p)
pd.concat(rows)[["period", "age", "exposure", "quit", "retire", "transfer", "other_exit", "rate_quit", "rate_retire", "rate_transfer", "rate_other_exit"]].to_csv(R / "age_rates.csv", index=False)

# 3. tenure hazard and synthetic-cohort survival (permanent, 2016-24)
h = rates(pooled(["los"], NORMAL)).reindex(range(0, 41)).reset_index()
h["rate_exit_fed"] = (h.quit + h.retire + h.other_exit) / h.exposure
h["rate_exit_agency"] = (h.quit + h.retire + h.other_exit + h.transfer) / h.exposure
h["p_fed"] = 1 - (-h.rate_exit_fed).apply(math.exp)
h["p_agency"] = 1 - (-h.rate_exit_agency).apply(math.exp)
sf, sa = [1.0], [1.0]
for i in range(0, 40):
    sf.append(sf[-1] * (1 - h.p_fed[i]))
    sa.append(sa[-1] * (1 - h.p_agency[i]))
h["surv_fed_at_start"] = sf[:41]
h["surv_agency_at_start"] = sa[:41]
h[["los", "exposure", "quit", "retire", "transfer", "other_exit", "rate_quit", "rate_retire", "rate_transfer", "rate_other_exit", "p_fed", "p_agency", "surv_fed_at_start", "surv_agency_at_start"]].to_csv(R / "los_hazard.csv", index=False)
S = dict(zip(h.los, h.surv_fed_at_start))
# real cohort headcounts (government-wide, so transfers do not matter) vs the synthetic curve
Ep = ecells[ecells.perm].groupby(["y", "los"]).n.sum()
rows = []
for y0 in (2015, 2019):
    for s0 in (1, 2, 5, 10, 15, 20, 25):
        real = Ep[(y0 + 5, s0 + 5)] / Ep[(y0, s0)]
        rows.append({"start_dec": y0, "start_los": s0, "end_dec": y0 + 5, "real_ratio": real, "synthetic_ratio": S[s0 + 5] / S[s0]})
pd.DataFrame(rows).to_csv(R / "cohort_check.csv", index=False)

# 4. occupations (permanent), 2016-24
occe = con.sql(f"""select cast(substr(snapshot_yyyymm,1,4) as int) y, occupational_group og, count(*) n
   from read_parquet('{D}/employment_*.parquet') where tenure_code in ('1','2') group by all""").df()
occs = con.sql(f"""select cast(substr(personnel_action_effective_date_yyyymm,1,4) as int) y, occupational_group og, {CAT} cat, count(*) n
   from read_parquet('{D}/separations_*.parquet') where tenure_code in ('1','2') group by all""").df()
po = occe.pivot_table(index="og", columns="y", values="n", aggfunc="sum").fillna(0)
ex = sum(0.5 * (po[y - 1] + po[y]) for y in NORMAL)
sc_ = occs[occs.y.isin(NORMAL)].pivot_table(index="og", columns="cat", values="n", aggfunc="sum").reindex(columns=CATS).fillna(0)
oc = pd.concat([ex.rename("exposure"), sc_], axis=1).fillna(0)
oc["other_exit"] = oc.term + oc.rif + oc.other
A("separations_in_occupation_groups_with_no_year_end_headcount_2016_24", int(oc[oc.exposure <= 0][CATS].sum().sum()))
oc = oc[oc.exposure > 0]
oc = rates(oc)
oc["avg_headcount"] = oc.exposure / len(NORMAL)
oc["ranked"] = oc.avg_headcount >= MIN_OCC
oc.assign(_r=oc.rate_quit.round(6)).reset_index().sort_values(["_r", "og"], ascending=[False, True])[["og", "avg_headcount", "quit", "retire", "rate_quit", "rate_retire", "rate_other_exit", "ranked"]].to_csv(R / "occupation.csv", index=False)

# 5. agency x year (permanent)
names = con.sql(f"select agency_code ag, max(agency) nm from read_parquet('{D}/employment_202512_3.parquet') group by 1").df().set_index("ag").nm
nm2 = con.sql(f"select agency_code ag, max(agency) nm from read_parquet('{D}/employment_201512_3.parquet') group by 1").df().set_index("ag").nm
exa = exposure(["ag"])
ca = counts(["ag"])
rows = []
for y in YEARS:
    cy = ca.xs(y, level="y")
    for ag in exa.index:
        e = exa.at[ag, y]
        if e <= 0:
            continue
        c = cy.loc[ag] if ag in cy.index else pd.Series(0, index=CATS)
        rows.append({"agency": ag, "name": names.get(ag, nm2.get(ag, "")), "year": y, "exposure": e, "quit": int(c.quit), "retire": int(c.retire), "transfer": int(c.transfer),
                     "rate_quit": 100 * c.quit / e, "rate_retire": 100 * c.retire / e, "rate_transfer": 100 * c.transfer / e})
ay = pd.DataFrame(rows)
ay.to_csv(R / "agency_year.csv", index=False)
agy = ay.set_index(["agency", "year"])

# 6. retirement eligibility proxy ----------------------------------------------------
# age bands start at (<25 -> 0, 25, ..., 60, 65). FIRM (lower bound): the band's youngest member is eligible:
#   band start >= 62 (65+) with LOS >= 5, or band start >= 60 with LOS >= 20, or band start >= 55 with LOS >= 30 (CSRS 55/30)
# POSSIBLE (extra for the upper bound): 55-59 with LOS >= 30 is firm only for CSRS, so firm here needs start >= 56: none ->
#   it is "possible"; 60-64 with LOS 5..19 (62/5 holds for ages 62-64 only); 55-59 with LOS 30+.
START = dict(zip(AGES, [0, 25, 30, 35, 40, 45, 50, 55, 60, 65]))


def elig(age, los):
    a = START[age]
    if (a >= 65 and los >= 5) or (a >= 60 and los >= 20):
        return "firm"
    if (a >= 60 and los >= 5) or (a >= 55 and los >= 30):
        return "possible"
    return "not"


ecp = ecells[ecells.perm].copy()
ecp["cls"] = [elig(a, l) for a, l in zip(ecp.age, ecp.los)]
rows = []
for y in range(2015, 2026):
    e = ecp[ecp.y == y]
    tot = e.n.sum()
    fm = e[e.cls == "firm"].n.sum()
    ps = e[e.cls == "possible"].n.sum()
    rows.append({"year": y, "perm_headcount": int(tot), "firm_share": 100 * fm / tot, "upper_share": 100 * (fm + ps) / tot})
pd.DataFrame(rows).to_csv(R / "elig_year.csv", index=False)
# retirement rate by class (cells of the separating employee's age x LOS; exposure by class of the year-end headcounts)
scp = scells[scells.perm].copy()
scp["cls"] = [elig(a, l) for a, l in zip(scp.age, scp.los)]
ecp_ = ecp.groupby(["y", "cls"]).n.sum().unstack("y").fillna(0)
rows = []
for cls in ("firm", "possible", "not"):
    exp_ = sum(0.5 * (ecp_.loc[cls, y - 1] + ecp_.loc[cls, y]) for y in NORMAL)
    s = scp[(scp.cls == cls) & scp.y.isin(NORMAL)].groupby("cat").n.sum()
    rows.append({"class": cls, "exposure": exp_, "retire": int(s.get("retire", 0)), "quit": int(s.get("quit", 0)),
                 "rate_retire": 100 * s.get("retire", 0) / exp_, "rate_quit": 100 * s.get("quit", 0) / exp_})
pd.DataFrame(rows).to_csv(R / "elig_class_rates.csv", index=False)
# the mechanical wave: age every Dec-2025 permanent employee 5 years (next band, LOS + 5), no exits, no hires = a ceiling
nxt = dict(zip(AGES, AGES[1:] + ["65+"]))
e25 = ecp[ecp.y == 2025]
rows = []
for ag, g in e25.groupby("ag"):
    tot = g.n.sum()
    if tot < 5000:
        continue
    now = g[g.cls == "firm"].n.sum()
    now_u = now + g[g.cls == "possible"].n.sum()
    f5 = f5u = 0
    for a, l, n in zip(g.age, g.los, g.n):
        c = elig(nxt[a], l + 5)
        f5 += n if c == "firm" else 0
        f5u += n if c in ("firm", "possible") else 0
    ra = ay[(ay.agency == ag) & ay.year.isin(NORMAL)]
    rows.append({"agency": ag, "name": names.get(ag, ""), "perm_headcount": int(tot), "firm_now": 100 * now / tot, "upper_now": 100 * now_u / tot,
                 "firm_in5": 100 * f5 / tot, "upper_in5": 100 * f5u / tot})
ea = pd.DataFrame(rows).assign(_r=lambda d: d.firm_in5.round(6)).sort_values(["_r", "agency"], ascending=[False, True]).drop(columns="_r")
ea.to_csv(R / "elig_agency.csv", index=False)
# does the eligible share predict the agency's retirement rate in the following five years? (Dec 2019 -> 2020-24)
rows = []
for ag, g in ecp[ecp.y == 2019].groupby("ag"):
    tot = g.n.sum()
    if tot < 2000:
        continue
    ra = ay[(ay.agency == ag) & ay.year.between(2020, 2024)]
    rows.append((ag, 100 * g[g.cls == "firm"].n.sum() / tot, 100 * g[g.cls.isin(["firm", "possible"])].n.sum() / tot, 100 * ra.retire.sum() / ra.exposure.sum()))
el = pd.DataFrame(rows, columns=["ag", "firm", "upper", "ret"])


def corr(x, y, w=None):
    n = len(x)
    w = w or [1.0] * n
    sw = sum(w)
    mx = sum(a * b for a, b in zip(x, w)) / sw
    my = sum(a * b for a, b in zip(y, w)) / sw
    sxy = sum(wi * (a - mx) * (b - my) for a, b, wi in zip(x, y, w))
    sxx = sum(wi * (a - mx) ** 2 for a, wi in zip(x, w))
    syy = sum(wi * (b - my) ** 2 for b, wi in zip(y, w))
    return sxy / math.sqrt(sxx * syy), sxy / sxx


summ = {}
summ["elig_vs_retire_n"] = len(el)
summ["elig_firm_vs_retire_r"] = corr(list(el.firm), list(el.ret))[0]
summ["elig_upper_vs_retire_r"] = corr(list(el.upper), list(el.ret))[0]

# 7. pay and grade progression, GS employees, 31 Dec 2025 and a pseudo-cohort slice -----------------
LOSBAND = """case when los<2 then '0-1' when los<5 then '2-4' when los<10 then '5-9' when los<15 then '10-14' when los<20 then '15-19'
   when los<25 then '20-24' when los<30 then '25-29' else '30+' end"""


def gs(year):
    return con.sql(f"""select {LOSBAND} band, cast(floor(los) as int) lf, cast(grade as int) g, try_cast(annualized_adjusted_basic_pay as double) pay
      from (select try_cast(length_of_service_years as double) los, grade, annualized_adjusted_basic_pay
            from read_parquet('{D}/employment_{year}12_3.parquet') where pay_plan_code='GS' and grade between '01' and '15')
      where los is not null""").df()


g25 = gs(2025)
rows = []
for b in ["0-1", "2-4", "5-9", "10-14", "15-19", "20-24", "25-29", "30+"]:
    x = g25[g25.band == b]
    rows.append({"band": b, "n_gs": len(x), "median_grade": f(x.g.median()), "share_13plus": 100 * (x.g >= 13).mean(), "n_pay_visible": int(x.pay.notna().sum()), "median_pay": f(x.pay.median())})
pd.DataFrame(rows).to_csv(R / "pay_los.csv", index=False)
rows = []
for y0, lo, hi in ((2015, 0, 1), (2015, 5, 6)):
    for y, a, b in ((y0, lo, hi), (y0 + 10, lo + 10, hi + 10)):
        x = gs(y)
        x = x[(x.lf >= a) & (x.lf <= b)]
        rows.append({"cohort": f"LOS {lo}-{hi} in Dec {y0}", "dec": y, "los_floor": f"{a}-{b}", "n_gs": len(x), "median_grade": f(x.g.median()), "share_13plus": 100 * (x.g >= 13).mean()})
pd.DataFrame(rows).to_csv(R / "pay_cohort.csv", index=False)

# ---------------------------------------------------------------- FEVS
con.execute("set threads=1")   # one thread: weighted sums are then added in file order and the CSVs are byte-identical on every run
FZ = {y: zipfile.ZipFile(D / f"fevs_{y}.zip") for y in (2021, 2022, 2023, 2024)}


def members(y):
    names_ = FZ[y].namelist()
    csv_ = [n for n in names_ if n.lower().endswith(".csv")][0]
    book = [n for n in names_ if n.lower().endswith(".xlsx") and "codebook" in n.lower()][0]
    return csv_, book


def extract(y):
    """unzip the respondent file; the 2024 CSV is padded with NUL bytes after row 87,320, so cut at the last complete line before the first NUL"""
    csv_, _ = members(y)
    p = D / f"fevs_{y}.csv"
    data = FZ[y].read(csv_)
    A(f"fevs_{y}_csv_bytes", len(data))
    A(f"fevs_{y}_nul_bytes", data.count(b"\0"))
    i = data.find(b"\0")
    if i >= 0:
        data = data[: data.rfind(b"\n", 0, i) + 1]
    p.write_bytes(data)
    return p


def item_texts(y):
    _, book = members(y)
    tmp = D / f"codebook_{y}.xlsx"
    tmp.write_bytes(FZ[y].read(book))
    ws = openpyxl.load_workbook(tmp, read_only=True).worksheets[0]
    d = {}
    for r in ws.iter_rows(values_only=True):
        if r[0] and r[1] and re.match(r"^Q\d+$", str(r[0])):
            d[str(r[0])] = re.sub(r"\W+", " ", str(r[1]).lower()).strip()
    return d


texts = {y: item_texts(y) for y in FZ}
inv = {y: {t: k for k, t in d.items()} for y, d in texts.items()}
common = sorted(set.intersection(*[set(i) for i in inv.values()]), key=lambda t: int(inv[2024][t][1:]))
GSI = ["i recommend my organization as a good place to work", "considering everything how satisfied are you with your job",
       "considering everything how satisfied are you with your pay", "considering everything how satisfied are you with your organization"]
assert all(g in common for g in GSI)
A("fevs_items_with_same_text_in_2021_2024", len(common))
for y in FZ:
    p = extract(y)
    A(f"fevs_{y}_respondents", int(con.sql(f"select count(*) from read_csv('{p}', all_varchar=true)").fetchone()[0]))
    A(f"fevs_{y}_agencies_in_file", int(con.sql(f"select count(distinct agency) from read_csv('{p}', all_varchar=true)").fetchone()[0]))
    A(f"fevs_{y}_missing_weight", int(con.sql(f"select count(*) from read_csv('{p}', all_varchar=true) where try_cast(POSTWT as double) is null").fetchone()[0]))
    A(f"fevs_{y}_dleaving_blank_pct", float(con.sql(f"select avg((DLEAVING is null)::int)*100 from read_csv('{p}', all_varchar=true)").fetchone()[0]))

fev_rows, tenure_rows, grad_rows, year_rows = [], [], [], []
for y in FZ:
    p = extract(y)
    col = lambda t: inv[y][t]
    sels = []
    for i, t in enumerate(common):
        c = col(t)
        sels.append(f"sum(case when try_cast({c} as int) between 1 and 5 then w end) v{i}, sum(case when try_cast({c} as int) in (4,5) then w end) p{i}")
    q = f"""select agency, count(*) n, sum(w) sumw,
        sum(case when DLEAVING in ('A','B','C','D') then w end) iv, sum(case when DLEAVING in ('B','C','D') then w end) ip,
        sum(case when DLEAVING = 'D' then w end) op, {", ".join(sels)}
        from (select *, try_cast(POSTWT as double) w from read_csv('{p}', all_varchar=true)) group by agency"""
    df = con.sql(q).df()
    for _, r in df.iterrows():
        row = {"year": y, "agency": r.agency, "n": int(r.n), "sumw": r.sumw, "intent": 100 * r.ip / r.iv, "outside": 100 * r.op / r.iv}
        for i, t in enumerate(common):
            row[f"i{i}"] = 100 * r[f"p{i}"] / r[f"v{i}"]
        row["gsi"] = sum(row[f"i{common.index(g)}"] for g in GSI) / 4
        fev_rows.append(row)
    # government-wide (all respondents in the file) and by tenure group
    tot = con.sql(f"""select count(*) n, sum(case when DLEAVING in ('A','B','C','D') then w end) iv, sum(case when DLEAVING in ('B','C','D') then w end) ip,
        sum(case when DLEAVING = 'B' then w end) pb, sum(case when DLEAVING = 'C' then w end) pc, sum(case when DLEAVING = 'D' then w end) pd
        from (select *, try_cast(POSTWT as double) w from read_csv('{p}', all_varchar=true))""").df().iloc[0]
    year_rows.append({"year": y, "n": int(tot.n), "intent": 100 * tot.ip / tot.iv, "other": 100 * tot.pb / tot.iv, "fed_job": 100 * tot.pc / tot.iv, "outside_job": 100 * tot.pd / tot.iv})
    tn = con.sql(f"""select DFEDTEN t, count(*) n, sum(w) iv, sum(case when DLEAVING in ('B','C','D') then w end) ip, sum(case when DLEAVING = 'D' then w end) op
        from (select *, try_cast(POSTWT as double) w from read_csv('{p}', all_varchar=true)) where DLEAVING in ('A','B','C','D') and DFEDTEN in ('A','B','C') group by 1 order by 1""").df()
    for r in tn.itertuples():
        tenure_rows.append({"year": y, "tenure": r.t, "n": int(r.n), "intent": 100 * r.ip / r.iv, "outside": 100 * r.op / r.iv})
    # respondent-level gradient: number of the four global-satisfaction items answered positively
    pos = " + ".join(f"(try_cast({col(g)} as int) in (4,5))::int" for g in GSI)
    ok = " and ".join(f"try_cast({col(g)} as int) between 1 and 5" for g in GSI)
    gr = con.sql(f"""select k, count(*) n, sum(w) iv, sum(case when DLEAVING in ('B','C','D') then w end) ip
        from (select ({pos}) k, try_cast(POSTWT as double) w, DLEAVING from read_csv('{p}', all_varchar=true) where {ok}) where DLEAVING in ('A','B','C','D') group by 1 order by 1""").df()
    for r in gr.itertuples():
        grad_rows.append({"year": y, "k_positive": int(r.k), "n": int(r.n), "intent": 100 * r.ip / r.iv})
fe = pd.DataFrame(fev_rows).sort_values(["year", "agency"]).reset_index(drop=True)
fe.to_csv(R / "fevs_agency.csv", index=False, columns=["year", "agency", "n", "sumw", "intent", "outside", "gsi"])
pd.DataFrame(year_rows).to_csv(R / "fevs_year.csv", index=False)
pd.DataFrame(tenure_rows).to_csv(R / "fevs_tenure.csv", index=False)
pd.DataFrame(grad_rows).to_csv(R / "fevs_gradient.csv", index=False)
pd.DataFrame({"item": range(len(common)), "text": common}).to_csv(R / "fevs_items.csv", index=False)

# FEVS tenure group vs what happened to the real workforce the next calendar year (permanent, 2022-2024)
band = lambda lo, hi: pooled(["los"], [2022, 2023, 2024]).loc[lo:hi].sum()
rows = []
for t, lo, hi in (("A", 0, 9), ("B", 10, 19), ("C", 20, 40)):
    b = band(lo, hi)
    tn = [r for r in tenure_rows if r["tenure"] == t and r["year"] in (2021, 2022, 2023)]
    iv = sum(r["n"] * r["intent"] for r in tn) / sum(r["n"] for r in tn)
    rows.append({"tenure": t, "intent_pct_unweighted_mean_2021_23": iv, "rate_quit": 100 * b.quit / b.exposure, "rate_retire": 100 * b.retire / b.exposure, "rate_transfer": 100 * b.transfer / b.exposure})
pd.DataFrame(rows).to_csv(R / "fevs_vs_actual.csv", index=False)

# coverage sanity: do FEVS weights and EHRI headcounts describe the same agencies?
rows = []
allhead = emp.groupby(["y", "ag"]).n.sum()
for r in fe[fe.agency != "XX"].itertuples():
    rows.append({"year": r.year, "agency": r.agency, "fevs_weight_sum": r.sumw, "ehri_headcount": int(allhead.get((r.year, r.agency), 0)) if r.year <= 2025 else 0})
cov = pd.DataFrame(rows)
cov["ratio"] = cov.fevs_weight_sum / cov.ehri_headcount.where(cov.ehri_headcount > 0)
cov.to_csv(R / "fevs_coverage.csv", index=False)

# ---------------------------------------------------------------- ecological panel: FEVS wave t -> quit rate in t+1
COV_LO, COV_HI = 0.5, 1.5   # FEVS weight total / EHRI headcount of the same agency (Dec of the survey year): same population?
panel = []
for r in fe[(fe.agency != "XX") & fe.year.isin([2021, 2022, 2023])].itertuples():
    if r.n < MIN_RESP or (r.agency, r.year + 1) not in agy.index:
        continue
    o = agy.loc[(r.agency, r.year + 1)]
    if o.exposure < MIN_HEAD:
        continue
    ratio = r.sumw / allhead[(r.year, r.agency)]
    panel.append({"agency": r.agency, "year": r.year, "n": r.n, "coverage": ratio, "intent": r.intent, "outside": r.outside, "gsi": r.gsi, "exposure": o.exposure,
                  "rate_quit": o.rate_quit, "rate_transfer": o.rate_transfer, "rate_retire": o.rate_retire,
                  **{f"i{i}": getattr(r, f"i{i}") for i in range(len(common))}})
# what the agency's age x service-year mix alone would predict: government-wide 2016-24 quit rate of each (age, LOS) cell
cellrate = rates(pooled(["age", "los"], NORMAL))["rate_quit"]
exc = exposure(["ag", "age", "los"])
expected = {}
for (ag, age, los), row in exc.iterrows():
    expected.setdefault(ag, {})[(age, los)] = row
def expected_rate(ag, y):
    tot = sum(r[y] for r in expected[ag].values())
    return sum(r[y] * cellrate.get(k, 0.0) for k, r in expected[ag].items()) / tot
for r in panel:
    r["expected_quit"] = expected_rate(r["agency"], r["year"] + 1)
    r["quit_adj"] = r["rate_quit"] - r["expected_quit"]
pn_all = pd.DataFrame(panel)
pn = pn_all[(pn_all.coverage >= COV_LO) & (pn_all.coverage <= COV_HI)].reset_index(drop=True)
pn.to_csv(R / "eco_panel.csv", index=False)


def within(rows, xk, yk, weighted=False, fe_=True):
    """slope, r of y on x; fe_ = year fixed effects (within-year demeaning), weighted = by exposure"""
    xs = [r[xk] for r in rows]
    ys = [r[yk] for r in rows]
    ws = [r["exposure"] if weighted else 1.0 for r in rows]
    groups = {}
    for i, r in enumerate(rows):
        groups.setdefault(r["year"] if fe_ else 0, []).append(i)
    for idx in groups.values():
        sw = sum(ws[i] for i in idx)
        mx = sum(xs[i] * ws[i] for i in idx) / sw
        my = sum(ys[i] * ws[i] for i in idx) / sw
        for i in idx:
            xs[i] -= mx
            ys[i] -= my
    sxy = sum(w * a * b for a, b, w in zip(xs, ys, ws))
    sxx = sum(w * a * a for a, w in zip(xs, ws))
    syy = sum(w * b * b for b, w in zip(ys, ws))
    return sxy / sxx, sxy / math.sqrt(sxx * syy)


def ranks(v):
    o = sorted(range(len(v)), key=lambda i: v[i])
    r = [0.0] * len(v)
    i = 0
    while i < len(o):
        j = i
        while j + 1 < len(o) and v[o[j + 1]] == v[o[i]]:
            j += 1
        for k in range(i, j + 1):
            r[o[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman_within(rows, xk, yk):
    out = []
    for yr in sorted({r["year"] for r in rows}):
        g = [r for r in rows if r["year"] == yr]
        rx, ry = ranks([r[xk] for r in g]), ranks([r[yk] for r in g])
        out += [{"year": yr, "exposure": 1.0, "rx": a, "ry": b} for a, b in zip(rx, ry)]
    return within(out, "rx", "ry")[1]


prow = pn.to_dict("records")
summ["eco_unfiltered_n"] = len(pn_all)
summ["eco_unfiltered_slope_intent"], summ["eco_unfiltered_r_intent"] = within(pn_all.to_dict("records"), "intent", "rate_quit")
summ["eco_unfiltered_slope_gsi"], summ["eco_unfiltered_r_gsi"] = within(pn_all.to_dict("records"), "gsi", "rate_quit")
summ["eco_dropped_by_coverage"] = ", ".join(sorted(f"{a}{y}" for a, y in zip(pn_all.agency, pn_all.year) if (a, y) not in set(zip(pn.agency, pn.year))))
summ["eco_n_rows"] = len(prow)
summ["eco_n_agencies"] = pn.agency.nunique()
rows = []
for xk in ("intent", "outside", "gsi"):
    for yk in ("rate_quit", "quit_adj", "rate_transfer"):
        for spec in ("pooled", "year_fe", "year_fe_wls"):
            sl, r = within(prow, xk, yk, weighted=spec.endswith("wls"), fe_=spec != "pooled")
            rows.append({"x": xk, "y": yk, "spec": spec, "n": len(prow), "slope": sl, "r": r, "spearman_within_year": spearman_within(prow, xk, yk) if spec == "year_fe" else None})
pd.DataFrame(rows).to_csv(R / "eco_summary.csv", index=False)
# leave one agency out, and agency-cluster bootstrap
ags = sorted(pn.agency.unique())
rows = []
for a in ags:
    sub = [r for r in prow if r["agency"] != a]
    si, ri = within(sub, "intent", "rate_quit")
    sg, rg = within(sub, "gsi", "rate_quit")
    rows.append({"left_out": a, "n": len(sub), "slope_intent": si, "r_intent": ri, "slope_gsi": sg, "r_gsi": rg})
lo_ = pd.DataFrame(rows)
lo_.to_csv(R / "loao.csv", index=False)
rng = random.Random(SEED)
by = {a: [r for r in prow if r["agency"] == a] for a in ags}
bi, bg = [], []
for _ in range(2000):
    pick = [by[ags[rng.randrange(len(ags))]] for _ in ags]
    sub = [r for g in pick for r in g]
    try:
        bi.append(within(sub, "intent", "rate_quit")[0]); bg.append(within(sub, "gsi", "rate_quit")[0])
    except (ZeroDivisionError, ValueError):
        pass
q = lambda v, p: sorted(v)[min(len(v) - 1, int(p * len(v)))]
si_a, ri_a = within(prow, "intent", "quit_adj"); sg_a, rg_a = within(prow, "gsi", "quit_adj")
summ["adj_slope_intent"], summ["adj_r_intent"], summ["adj_slope_gsi"], summ["adj_r_gsi"] = si_a, ri_a, sg_a, rg_a
bi2, bg2 = [], []
rng2 = random.Random(SEED + 1)
for _ in range(2000):
    sub = [r for g in [by[ags[rng2.randrange(len(ags))]] for _ in ags] for r in g]
    try:
        bi2.append(within(sub, "intent", "quit_adj")[0]); bg2.append(within(sub, "gsi", "quit_adj")[0])
    except (ZeroDivisionError, ValueError):
        pass
summ["boot_adj_intent_lo"], summ["boot_adj_intent_hi"] = q(bi2, 0.025), q(bi2, 0.975)
summ["boot_adj_gsi_lo"], summ["boot_adj_gsi_hi"] = q(bg2, 0.025), q(bg2, 0.975)
summ["boot_intent_lo"], summ["boot_intent_hi"] = q(bi, 0.025), q(bi, 0.975)
summ["boot_gsi_lo"], summ["boot_gsi_hi"] = q(bg, 0.025), q(bg, 0.975)
summ["boot_n_ok"] = len(bi)
summ["loao_intent_min"], summ["loao_intent_max"] = lo_.slope_intent.min(), lo_.slope_intent.max()
summ["loao_gsi_min"], summ["loao_gsi_max"] = lo_.slope_gsi.min(), lo_.slope_gsi.max()
summ["loao_intent_sign_flips"] = int((lo_.slope_intent <= 0).sum())
summ["loao_gsi_sign_flips"] = int((lo_.slope_gsi >= 0).sum())
# all 38 items, one look each (a multiple-comparison trap)
rows = []
for i, t in enumerate(common):
    sl, r = within(prow, f"i{i}", "rate_quit")
    rows.append({"item": i, "text": t, "slope": sl, "r": r})
ic = pd.DataFrame(rows)
ic.to_csv(R / "items_corr.csv", index=False)
summ["items_n"] = len(ic)
summ["items_negative_r"] = int((ic.r < 0).sum())
summ["items_abs_r_over_0p21"] = int((ic.r.abs() > 0.21).sum())
pd.DataFrame([{"name": k, "value": v} for k, v in summ.items()]).to_csv(R / "summary.csv", index=False)
pd.DataFrame(audit).to_csv(R / "audit.csv", index=False)
print("analyze.py done:", len(prow), "agency-waves;", len(list(R.glob("*.csv"))), "csv")
