"""Step 6: charts.   ./venv/bin/python charts.py -> charts/00_cover.png, 01_2025.png, 02_tenure_pay.png, 03_survival.png, 04_eligibility.png, 05_survey.png"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

HERE = Path(__file__).parent
R = HERE / "results"
INK, DIM, GRID, BG, BLUE, ORANGE, GRAY, GREEN = "#f2f2f0", "#8a8a87", "#1d1d1d", "#0b0b0b", "#3987e5", "#d95926", "#9a9a96", "#3aa876"
plt.rcParams.update({"figure.facecolor": BG, "axes.facecolor": BG, "savefig.facecolor": BG, "text.color": INK,
                     "axes.edgecolor": "#3a3a3a", "axes.labelcolor": DIM, "xtick.color": DIM, "ytick.color": DIM,
                     "axes.grid": True, "axes.axisbelow": True, "grid.color": GRID, "grid.linewidth": 1,
                     "axes.spines.top": False, "axes.spines.right": False,
                     "font.family": ["Helvetica Neue", "Arial", "DejaVu Sans"], "font.size": 11, "axes.titlesize": 13,
                     "axes.titlelocation": "left", "axes.titlepad": 12})
OV = pd.read_csv(R / "overall_year.csv"); DR = pd.read_csv(R / "drp_2025.csv"); AG = pd.read_csv(R / "age_rates.csv"); LH = pd.read_csv(R / "los_hazard.csv")
PL = pd.read_csv(R / "pay_los.csv"); CC = pd.read_csv(R / "cohort_check.csv"); EY = pd.read_csv(R / "elig_year.csv"); EA = pd.read_csv(R / "elig_agency.csv")
EC = pd.read_csv(R / "eco_summary.csv"); PN = pd.read_csv(R / "eco_panel.csv"); SM = pd.read_csv(R / "summary.csv").set_index("name")["value"]
SHORT = {"DEPARTMENT OF": "Dept.", "ADMINISTRATION": "Admin."}


def save(fig, name):
    fig.tight_layout(); fig.savefig(HERE / "charts" / name, dpi=150); plt.close(fig)


def stacked(ax, fs=9):
    x = OV.year.values; bottom = np.zeros(len(x))
    for col, lab, c in (("rate_quit", "quits", BLUE), ("rate_retire", "retirements", ORANGE), ("rate_transfer", "transfers out", GRAY), ("rate_term_rif_other", "expired / RIF / other", "#4a4a48")):
        ax.bar(x, OV[col], bottom=bottom, color=c, width=0.7, label=lab); bottom += OV[col].values
    for xi, t in zip(x, OV.rate_total):
        ax.text(xi, t + 0.3, f"{t:.1f}", ha="center", fontsize=fs, color=INK)
    ax.set_xticks(x); ax.set_xticklabels([str(v)[2:] if v != 2025 else "2025" for v in x], fontsize=9); ax.set_ylim(0, 20.5); ax.grid(axis="x", visible=False)
    ax.set_ylabel("separations per 100 employees"); ax.legend(frameon=False, labelcolor=INK, fontsize=fs, loc="upper left", ncol=2)


def hazard(ax):
    h = LH[LH.los <= 40]
    ax.plot(h.los, h.rate_quit, color=BLUE, linewidth=2.6, label="quit"); ax.plot(h.los, h.rate_retire, color=ORANGE, linewidth=2.6, label="retire")
    ax.set_xlabel("years of service (40 = 40 or more)"); ax.set_ylabel("per 100 permanent employees a year"); ax.set_xlim(0, 40); ax.set_ylim(0, 30)
    ax.legend(frameon=False, labelcolor=INK, fontsize=10, loc="upper center")


def main():
    # cover
    fig = plt.figure(figsize=(14, 8)); g = fig.add_gridspec(1, 2, width_ratios=[1.15, 1]); a = fig.add_subplot(g[0]); b = fig.add_subplot(g[1])
    stacked(a, fs=10); a.set_title("All separations, per 100 employees (2025: data to July 2026 release)", fontsize=14); hazard(b); b.set_title("Permanent staff, 2016-24: who leaves when", fontsize=14)
    o25, lo = OV[OV.year == 2025].iloc[0], OV[OV.year < 2025]
    fig.suptitle(f"Separations hit {o25.rate_total:.1f} per 100 in 2025 (earlier high {lo.rate_total.max():.1f}); early careers quit, late careers retire", x=0.01, ha="left", fontsize=18, color=INK, y=0.98)
    fig.tight_layout(rect=(0, 0, 1, 0.94)); fig.savefig(HERE / "charts" / "00_cover.png", dpi=100); plt.close(fig)

    # 01: 2025 and age
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.9)); ax = axes[0]
    d = DR.set_index("cat").loc[["quit", "retire", "transfer", "term", "rif", "other"]]; x = np.arange(len(d))
    ax.bar(x, d.not_drp / 1000, color=GRAY, width=0.62, label="not flagged"); ax.bar(x, d.drp / 1000, bottom=d.not_drp / 1000, color=ORANGE, width=0.62, label="deferred-resignation flag")
    for xi, (a_, b_) in enumerate(zip(d.not_drp, d.drp)):
        ax.text(xi, (a_ + b_) / 1000 + 2, f"{(a_ + b_) / 1000:.0f}k", ha="center", fontsize=9, color=INK)
    ax.set_xticks(x); ax.set_xticklabels(["quit", "retire", "transfer\nout", "expired\nappt.", "RIF", "other"], fontsize=9); ax.set_ylim(0, 190); ax.set_ylabel("separations in 2025 (thousands)"); ax.grid(axis="x", visible=False)
    ax.legend(frameon=False, labelcolor=INK, fontsize=9, loc="upper right"); ax.set_title("2025 separations by type", fontsize=12)
    ax = axes[1]; n = AG[AG.period == "2016-24"].set_index("age"); m = AG[AG.period == "2025"].set_index("age"); ages = list(n.index); x = np.arange(len(ages)); w = 0.2
    ax.bar(x - 1.5 * w, n.rate_quit, width=w * 0.92, color=BLUE, label="quit 2016-24"); ax.bar(x - 0.5 * w, m.rate_quit, width=w * 0.92, color="#1f4a80", label="quit 2025")
    ax.bar(x + 0.5 * w, n.rate_retire, width=w * 0.92, color=ORANGE, label="retire 2016-24"); ax.bar(x + 1.5 * w, m.rate_retire, width=w * 0.92, color="#8a3414", label="retire 2025")
    ax.set_xticks(x); ax.set_xticklabels(ages, fontsize=8, rotation=45, ha="right"); ax.set_ylabel("per 100 permanent employees"); ax.grid(axis="x", visible=False); ax.legend(frameon=False, labelcolor=INK, fontsize=8, loc="upper left"); ax.set_title("By age band", fontsize=12)
    save(fig, "01_2025.png")

    # 02: tenure hazard + grade
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.8)); hazard(axes[0]); axes[0].set_title("Quit early, retire late", fontsize=12)
    ax = axes[1]; x = np.arange(len(PL)); ax.bar(x, PL.share_13plus, color=BLUE, width=0.62)
    for xi, v, g_ in zip(x, PL.share_13plus, PL.median_grade):
        ax.text(xi, v + 1, f"{v:.0f}%", ha="center", fontsize=9, color=INK); ax.text(xi, 1.5, f"{g_:.0f}", ha="center", fontsize=10, color=BG, fontweight="bold")
    ax.set_xticks(x); ax.set_xticklabels(PL.band, fontsize=9); ax.set_xlabel("years of service"); ax.set_ylabel("share of GS staff at GS-13 or above (%)"); ax.set_ylim(0, 62); ax.grid(axis="x", visible=False)
    ax.set_title("Grade climbs, then flattens (number in bar: median GS grade)", fontsize=11); save(fig, "02_tenure_pay.png")

    # 03: survival
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.8)); ax = axes[0]
    ax.plot(LH.los, 100 * LH.surv_fed_at_start, color=BLUE, linewidth=2.6, label="still in federal service"); ax.plot(LH.los, 100 * LH.surv_agency_at_start, color=GRAY, linewidth=2.2, linestyle="--", label="still at the same agency")
    for t in (5, 10, 20):
        v = 100 * LH.surv_fed_at_start[t]; ax.scatter([t], [v], color=BLUE, zorder=3); ax.text(t + 0.8, v + 3, f"{v:.0f}%", fontsize=9, color=INK)
    ax.set_xlim(0, 40); ax.set_ylim(0, 100); ax.set_xlabel("years of service"); ax.set_ylabel("% of an entering group still serving"); ax.legend(frameon=False, labelcolor=INK, fontsize=9, loc="upper right"); ax.set_title("A tenure curve from 2016-24 hazards", fontsize=12)
    ax = axes[1]; x = np.arange(7); w = 0.38; c15 = CC[CC.start_dec == 2015].set_index("start_los"); c19 = CC[CC.start_dec == 2019].set_index("start_los")
    ax.bar(x - w / 2, 100 * c15.real_ratio, width=w * 0.92, color=BLUE, label="real, Dec 2015 to 2020"); ax.bar(x + w / 2, 100 * c19.real_ratio, width=w * 0.92, color="#1f4a80", label="real, Dec 2019 to 2024")
    ax.scatter(x, 100 * c15.synthetic_ratio, color=ORANGE, zorder=3, s=40, marker="D", label="synthetic curve"); ax.set_xticks(x); ax.set_xticklabels([str(s) for s in c15.index], fontsize=9)
    ax.set_xlabel("years of service at the start"); ax.set_ylabel("% still counted five years later"); ax.set_ylim(0, 128); ax.set_yticks([0, 20, 40, 60, 80, 100]); ax.grid(axis="x", visible=False); ax.legend(frameon=False, labelcolor=INK, fontsize=7.5, loc="upper center", ncol=3, columnspacing=1.0, handlelength=1.2); ax.set_title("Check against real headcounts", fontsize=12)
    save(fig, "03_survival.png")

    # 04: eligibility
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.9)); ax = axes[0]
    ax.plot(EY.year, EY.upper_share, color=ORANGE, linewidth=2.4, label="firm + possible (upper bound)"); ax.plot(EY.year, EY.firm_share, color=BLUE, linewidth=2.4, label="firm (lower bound)")
    ax.set_ylim(0, 20); ax.set_xticks(range(2015, 2026, 2)); ax.set_ylabel("% of permanent staff retirement-eligible (proxy)"); ax.legend(frameon=False, labelcolor=INK, fontsize=9, loc="lower left"); ax.set_title("Proxy eligible share, 31 December", fontsize=12)
    ax = axes[1]; d = EA.sort_values("firm_in5", ascending=True).tail(12); y = np.arange(len(d))
    for yi, a_, b_ in zip(y, d.firm_now, d.firm_in5):
        ax.plot([a_, b_], [yi, yi], color="#3a3a3a", linewidth=1.4, zorder=1)
    ax.scatter(d.firm_now, y, color=BLUE, s=40, zorder=3, label="Dec 2025"); ax.scatter(d.firm_in5, y, color=ORANGE, s=40, zorder=3, label="+5 years, nobody leaves")
    LAB = {"NN": "NASA", "GS": "GSA", "HU": "HUD", "DL": "Labor", "FD": "FDIC", "EP": "EPA", "DN": "Energy", "CM": "Commerce", "DD": "Defense (agencies)", "HE": "HHS", "TR": "Treasury", "AR": "Army", "IN": "Interior", "AF": "Air Force", "TD": "Transportation", "VA": "Veterans Affairs", "SZ": "Social Security", "NV": "Navy", "ST": "State", "AG": "Agriculture", "HS": "Homeland Security", "DJ": "Justice"}
    ax.set_yticks(y); ax.set_yticklabels([LAB.get(a_, a_) for a_ in d.agency], fontsize=9)
    ax.set_xlabel("% firm-eligible (lower bound)"); ax.set_xlim(0, 38); ax.grid(axis="y", visible=False); ax.legend(frameon=False, labelcolor=INK, fontsize=8, loc="lower right"); ax.set_title("Agencies with the biggest wave ahead", fontsize=12)
    save(fig, "04_eligibility.png")

    # 05: survey
    fig, axes = plt.subplots(1, 2, figsize=(10, 3.9)); ax = axes[0]
    p = PN.copy(); p["xd"] = p.intent - p.groupby("year").intent.transform("mean"); p["yd"] = p.rate_quit - p.groupby("year").rate_quit.transform("mean")
    ax.scatter(p.xd, p.yd, s=np.clip(p.exposure / 4000, 8, 140), color=BLUE, alpha=0.75, edgecolor="none")
    s = EC[(EC.x == "intent") & (EC.y == "rate_quit") & (EC.spec == "year_fe")].iloc[0]; xs = np.array([p.xd.min(), p.xd.max()]); ax.plot(xs, s.slope * xs, color=ORANGE, linewidth=2.2)
    ax.axhline(0, color=DIM, linewidth=0.8); ax.axvline(0, color=DIM, linewidth=0.8)
    ax.set_xlabel("agency's % considering leaving, minus that year's mean (points)"); ax.set_ylabel("quits per 100 next year, minus mean"); ax.set_title(f"{len(p)} agency-years, dot size = headcount; r = {s.r:.2f}", fontsize=11)
    ax = axes[1]; specs = [("rate_quit", "year_fe", "equal weights"), ("quit_adj", "year_fe", "age/service mix removed"), ("rate_quit", "year_fe_wls", "weighted by headcount"), ("quit_adj", "year_fe_wls", "mix removed + weighted")]
    cols = [BLUE, "#1f4a80", GRAY, "#5a5a58"]; w = 0.2
    for i, (yk, sp, lab) in enumerate(specs):
        v = [EC[(EC.x == xk) & (EC.y == yk) & (EC.spec == sp)].r.iloc[0] for xk in ("intent", "gsi")]
        ax.bar(np.arange(2) + (i - 1.5) * w, v, width=w * 0.92, color=cols[i], label=lab)
        for xi, vi in zip(np.arange(2) + (i - 1.5) * w, v):
            ax.text(xi, vi + (0.02 if vi >= 0 else -0.02), f"{vi:.2f}", ha="center", va="bottom" if vi >= 0 else "top", fontsize=8, color=INK)
    ax.axhline(0, color=DIM, linewidth=0.9); ax.set_xticks([0, 1]); ax.set_xticklabels(["considering leaving", "global satisfaction"], fontsize=9); ax.set_ylim(-0.55, 0.78); ax.set_ylabel("correlation with next year's quit rate"); ax.grid(axis="x", visible=False)
    ax.legend(frameon=False, labelcolor=INK, fontsize=8, loc="upper right"); ax.set_title("Fades when big agencies count for more", fontsize=12)
    save(fig, "05_survey.png")


if __name__ == "__main__":
    main()
