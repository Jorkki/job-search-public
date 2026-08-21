"""
Seed script for the demo database.

Creates ~12 realistic Finnish job applications across all pipeline stages,
with AI scores, keywords, CV suggestions, notes and dates.

Usage:
    python demo/seed_demo.py           # creates data/demo_tracker.db
    python demo/seed_demo.py --reset   # wipe and re-seed
"""

import json
import os
import sys
import sqlite3
from datetime import date, timedelta
from pathlib import Path

# Point at the demo DB before importing the tracker module
os.environ["TRACKER_DB"] = "data/demo_tracker.db"

# Ensure project root is on path when run as a script
sys.path.insert(0, str(Path(__file__).parent.parent))
import app.db.tracker as db


# ---------------------------------------------------------------------------
# Demo data
# ---------------------------------------------------------------------------

JOBS = [
    # (title, company, location, work_type, url, status, score,
    #  keywords, cv_suggestions, summary, notes,
    #  days_ago_added, days_ago_applied, days_ago_replied, date_deadline)
    (
        "Data Manager",
        "Neste",
        "Espoo",
        "hybrid",
        "https://neste.com/careers/data-manager",
        "interviewing",
        83,
        ["Master data management", "Data mesh", "Supplier collaboration"],
        ["Add 'master data' to the most recent analyst role", "Mention data mesh architecture in summary", "Add supplier/vendor data context to a reporting bullet"],
        ["Excellent fit — energy sector data ownership aligns with regulatory reporting background", "Strong leadership requirements match cross-functional experience", "MDM background needed — partial match via BI/reporting work"],
        "[2026-06-01] Applied. [2026-06-10] Phone screen went well — technical interview scheduled for next week.",
        22, 18, 9, None,
    ),
    (
        "Solution Owner, Data Platform",
        "Nokia",
        "Espoo",
        "hybrid",
        "https://nokia.com/careers/solution-owner-data",
        "applied",
        74,
        ["Agile at scale", "SAFe PI planning", "Platform product ownership"],
        ["Highlight SAFe certification prominently", "Add platform-thinking angle to solution owner bullets", "Mention agile-at-scale experience from most recent role"],
        ["Good fit for solution ownership scope", "Requires experience with large-scale agile — SAFe cert is a strong differentiator", "More engineering-facing than ideal, but ownership scope is right"],
        "[2026-06-08] Applied. Role is more technical than ideal but worth pursuing.",
        15, 11, None, None,
    ),
    (
        "Head of Data",
        "Finnair",
        "Vantaa",
        "hybrid",
        "https://finnair.com/careers/head-of-data",
        "offer",
        89,
        ["Data strategy", "Cloud data platform", "Executive stakeholder management"],
        ["Lead with data strategy framing in summary", "Add cloud migration experience from most recent role", "Highlight board-level reporting experience"],
        ["Outstanding fit — aviation data ownership mirrors prior industry complexity", "Direct report to CDO — highest strategic scope seen so far", "Strong cultural and role alignment across all criteria"],
        "[2026-05-20] Applied. [2026-05-28] First interview. [2026-06-05] Final interview. [2026-06-12] Offer received. Deadline to respond: 2026-06-20.",
        28, 25, 10, "2026-06-20",
    ),
    (
        "Data Lead",
        "Elisa",
        "Helsinki",
        "hybrid",
        "https://elisa.fi/careers/data-lead",
        "bookmarked",
        71,
        ["Telecom data", "Network analytics", "Python automation"],
        ["Emphasise telecom domain expertise", "Add network data context from prior systems work", "Mention Python automation projects in BI developer role"],
        ["Domain fit is excellent — telecom data is familiar territory", "Role is more hands-on than ideal — some IC work expected", "Could be a step down in seniority from target roles"],
        None,
        5, None, None, "2026-06-25",
    ),
    (
        "Analytics Manager",
        "Wärtsilä",
        "Helsinki",
        "hybrid",
        "https://wartsila.com/careers/analytics-manager",
        "bookmarked",
        64,
        ["Manufacturing analytics", "IoT data", "Predictive maintenance"],
        ["Add any industrial/operational data context", "Mention SSIS ETL pipelines as a bridge to IoT data", "Highlight cross-functional stakeholder work"],
        ["Industrial analytics is a stretch from telco/financial background", "Leadership scope is right — team of 4 analysts", "Domain knowledge gap would need to be addressed in application"],
        None,
        3, None, None, None,
    ),
    (
        "Data Strategy Lead",
        "Fortum",
        "Espoo",
        "remote",
        "https://fortum.com/careers/data-strategy-lead",
        "bookmarked",
        60,
        ["Energy transition data", "ESG reporting", "Data monetisation"],
        ["Add sustainability reporting angle if possible", "Highlight strategic roadmap ownership", "ESG data is a new domain — flag honest learning curve"],
        ["High seniority scope — reports to C-suite", "Energy sector pivot requires credible domain story", "Remote working model is an attractive differentiator"],
        None,
        2, None, None, None,
    ),
    (
        "Data Architect",
        "Tietoevry",
        "Helsinki",
        "hybrid",
        "https://tietoevry.com/careers/data-architect",
        "rejected",
        55,
        ["Data vault", "Lakehouse architecture", "dbt"],
        ["Add data vault modelling context", "Mention DWH schema design in BI developer role", "dbt is a gap — acknowledge learning curve"],
        ["Architecture role requires deeper hands-on engineering than profile shows", "Consulting delivery model is different from in-house ownership", "Data vault expertise is listed as mandatory — significant gap"],
        "[2026-05-15] Applied. [2026-05-28] Rejected after CV screen — too ownership-focused for architecture IC role.",
        32, 30, 18, None,
    ),
    (
        "Data Lead",
        "Kesko",
        "Helsinki",
        "hybrid",
        "https://kesko.fi/careers/data-lead",
        "applied",
        76,
        ["Retail data strategy", "Loyalty analytics", "Category management data"],
        ["Add customer/loyalty data angle from any CRM work", "Highlight cross-functional reporting projects", "Retail analytics is adjacent — focus on data ownership model"],
        ["Solid fit for data ownership scope in retail context", "Team leadership requirements match exactly", "Retail domain knowledge is a gap but data fundamentals transfer well"],
        "[2026-06-13] Applied. Interesting role — retail analytics pivot could be compelling.",
        6, 2, None, "2026-06-28",
    ),
    (
        "Analytics Lead",
        "Sanoma",
        "Helsinki",
        "remote",
        "https://sanoma.com/careers/analytics-lead",
        "bookmarked",
        68,
        ["Media analytics", "Audience data", "Subscription analytics"],
        ["Media/subscription analytics is a new domain", "Audience data and DWH overlap in reporting model", "Remote-first culture — highlight async work experience"],
        ["Interesting media pivot with strong analytics ownership scope", "Subscription data model is transferable from telco churn analytics", "Fully remote is a bonus"],
        None,
        4, None, None, None,
    ),
    (
        "Data Manager",
        "YIT",
        "Helsinki",
        "on-site",
        "https://yit.fi/careers/data-manager",
        "rejected",
        48,
        ["Construction data", "BIM data", "Project analytics"],
        ["Construction is a significant domain pivot", "BIM data expertise required — not in profile", "Project analytics is adjacent but narrow"],
        ["Poor domain fit — construction data requires industry-specific expertise", "On-site requirement limits flexibility", "Role is outside target seniority band"],
        "[2026-05-25] Applied speculatively. [2026-06-05] Rejected — domain expertise too niche.",
        28, 25, 15, None,
    ),
    (
        "Digital Analytics Manager",
        "Posti",
        "Helsinki",
        "hybrid",
        "https://posti.fi/careers/digital-analytics-manager",
        "withdrawn",
        62,
        ["Logistics analytics", "Last-mile data", "E-commerce analytics"],
        ["Logistics data is a new domain", "E-commerce analytics overlap with retail focus", "Last-mile delivery data is very niche"],
        ["Interesting logistics pivot with growing data maturity", "Role scope is narrower than target — more individual contributor", "Strong team culture based on job description"],
        "[2026-06-02] Applied. [2026-06-09] Withdrew — role scope clarified as IC with limited leadership, not aligned with goals.",
        20, 17, 7, None,
    ),
    (
        "Data Architect",
        "Kela",
        "Helsinki",
        "on-site",
        "https://kela.fi/careers/data-architect",
        "interviewing",
        77,
        ["Public sector data", "Data governance framework", "GDPR data architecture"],
        ["Add public sector/compliance data handling experience", "GDPR data architecture is a differentiator from prior reporting work", "Governance framework design is mentioned in the most recent role — add it"],
        ["Strong governance and architecture scope in public sector context", "GDPR expertise from prior work is a real differentiator here", "Mission-driven work with long-term stability"],
        "[2026-06-04] Applied. [2026-06-11] First interview — went well. Technical panel next week.",
        20, 17, 8, None,
    ),
]


def _seed(con: sqlite3.Connection):
    today = date.today()

    for (title, company, location, work_type, url, status, score,
         keywords, cv_suggestions, summary, notes,
         days_added, days_applied, days_replied, deadline) in JOBS:

        date_added = (today - timedelta(days=days_added)).isoformat()

        cur = con.execute(
            """INSERT INTO applications
               (title, company, location, url, work_type, status, score,
                date_added, notes, date_deadline,
                ai_summary, ai_keywords, ai_cv_suggestions,
                is_active)
               VALUES (?, ?, ?, ?, ?, ?, ?,
                       ?, ?, ?,
                       ?, ?, ?,
                       1)""",
            (
                title, company, location, url, work_type, status, score,
                date_added, notes, deadline,
                json.dumps(summary),
                json.dumps(keywords),
                json.dumps(cv_suggestions),
            ),
        )
        app_id = cur.lastrowid

        if days_applied is not None:
            date_applied = (today - timedelta(days=days_applied)).isoformat()
            con.execute("UPDATE applications SET date_applied = ? WHERE id = ?",
                        (date_applied, app_id))

        if days_replied is not None:
            date_replied = (today - timedelta(days=days_replied)).isoformat()
            con.execute("UPDATE applications SET date_replied = ? WHERE id = ?",
                        (date_replied, app_id))


def main():
    reset = "--reset" in sys.argv
    db_path = Path(os.environ["TRACKER_DB"])
    db_path.parent.mkdir(exist_ok=True)

    if db_path.exists():
        if reset:
            db_path.unlink()
            print(f"Removed existing demo DB.")
        else:
            print(f"Demo DB already exists at {db_path}.")
            print("Run with --reset to wipe and re-seed.")
            return

    # Bootstrap the schema via the tracker module, then seed directly
    db.list_all()  # triggers schema creation

    con = sqlite3.connect(db_path)
    try:
        _seed(con)
        con.commit()
    finally:
        con.close()

    print(f"Seeded {len(JOBS)} demo jobs into {db_path}")
    print()
    print("Run the demo app:")
    print(f"  TRACKER_DB={db_path} tracker-web")
    print("  open http://localhost:8000")


if __name__ == "__main__":
    main()
