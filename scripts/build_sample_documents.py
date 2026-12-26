"""Creates the binary sample documents (DOCX, PDF, XLSX). All content is synthetic."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from docx import Document
from fpdf import FPDF
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1] / "sample_data"
FIXED_DATE = datetime(2025, 9, 1)

AUTH_RUNBOOK = [
    ("h0", "Authentication and Single Sign-On"),
    (
        "p",
        "Synthetic sample document. Applies to the identity provider sso.halvorsen.example and all "
        "SAML and OIDC applications. Owner: Identity team.",
    ),
    ("h1", "Users cannot sign in"),
    ("n", "Check whether one user or all users are affected."),
    ("n", "For one user, open the sign-in log and read the AUTH error code."),
    ("n", "For all users, check the TLS certificate of the identity provider and its status page."),
    (
        "n",
        "If the identity provider is down, use the break-glass accounts for urgent work.",
    ),
    ("h1", "Clock skew (AUTH-5001)"),
    (
        "p",
        "SAML assertions are rejected when the clocks of the application server and the identity "
        "provider differ by more than 5 minutes. Run chronyc tracking on the application server. "
        "If the offset is large, run chronyc makestep and restart the application.",
    ),
    ("h1", "Unknown signing certificate (AUTH-5002)"),
    (
        "p",
        "The identity provider rotates its signing certificate every 12 months. Applications that "
        "do not refresh the metadata reject all sign-ins after the rotation. Import the new "
        "metadata from /saml/metadata and restart the application. Announce the rotation 14 "
        "days before.",
    ),
    ("h1", "Token lifetime"),
    (
        "t",
        [
            ["Token", "Lifetime"],
            ["Access token", "15 minutes"],
            ["Refresh token", "12 hours"],
            ["Remembered device", "30 days"],
        ],
    ),
    ("h1", "Account is locked"),
    (
        "p",
        "The service desk may unlock an account after it has verified the identity of the caller "
        "with a video call. Reset the multi-factor device only when the user reports it as lost.",
    ),
]

INCIDENT_POLICY = [
    (
        "1. Purpose",
        "Synthetic sample document. This policy (POL-01) defines how Halvorsen Freight "
        "handles incidents in IT services. It is valid from April 2025.",
    ),
    (
        "2. Severity levels",
        "SEV1: a tier 1 service is down for all customers or data is at risk. "
        "Response within 5 minutes, at any time.\n"
        "SEV2: a tier 1 service is degraded, or an internal service is down for all "
        "employees. Response within 15 minutes, at any time.\n"
        "SEV3: a limited fault with a workaround. Response within 4 working hours.\n"
        "SEV4: a cosmetic fault or a question. Response within 2 working days.",
    ),
    (
        "3. Roles",
        "The incident commander leads the response and takes the decisions. The commander does "
        "not work on the technical fix.\nThe communications lead informs customers and "
        "management.\nThe operations lead coordinates the technical work.",
    ),
    (
        "4. Escalation",
        "If a page is not acknowledged within 10 minutes, PagerDuty calls the secondary "
        "on-call engineer. After 20 minutes it calls the engineering manager.\n"
        "A SEV1 incident that lasts longer than 60 minutes is escalated to the chief "
        "technology officer.",
    ),
    (
        "5. Communication",
        "For SEV1 the public status page is updated every 30 minutes. For SEV2 it is "
        "updated every 60 minutes.\nCustomers receive a summary within 2 working days "
        "after a SEV1 incident.",
    ),
    (
        "6. Post-incident review",
        "A review is required for each SEV1 and SEV2 incident and takes place "
        "within 5 working days. Reviews are blameless. Each follow-up action "
        "has an owner and a due date.",
    ),
    (
        "7. On-call duty",
        "An on-call shift lasts 7 days and starts on Tuesday at 10:00 CET. The handover "
        "covers open incidents, silenced alerts and planned changes.",
    ),
]

SERVICES = [
    ["Service", "Tier", "Owner", "Depends on", "Site", "On-call channel"],
    [
        "order-api",
        1,
        "Order team",
        "orders-db, redis-cache, auth-service",
        "RTM + GDN",
        "#oncall-orders",
    ],
    ["web-frontend", 1, "Web team", "order-api", "RTM + GDN", "#oncall-web"],
    ["auth-service", 1, "Identity team", "sso, orders-db", "RTM + GDN", "#oncall-identity"],
    [
        "billing-worker",
        2,
        "Billing team",
        "billing-db, events-mq, tax-service",
        "RTM",
        "#oncall-billing",
    ],
    ["tax-service", 2, "Billing team", "external tax provider", "RTM", "#oncall-billing"],
    ["redis-cache", 1, "Platform Engineering", "none", "RTM + GDN", "#oncall-platform"],
    ["events-mq", 1, "Platform Engineering", "none", "RTM", "#oncall-platform"],
    ["report-batch", 3, "Data Platform team", "orders-db replica", "RTM", "#data-platform"],
]
CONTRACTS = [
    ["Vendor", "Contract number", "Hotline hours", "Covers"],
    ["NordCarrier", "NC-88213", "24x7", "Inter-site links RTM-GDN-A and RTM-GDN-B"],
    ["PulseWatch", "PW-4471", "08:00-18:00 CET", "Monitoring agent"],
    ["DB Partners", "DBP-1090", "24x7", "PostgreSQL support"],
]


def build_docx(path: Path) -> None:
    document = Document()
    for kind, content in AUTH_RUNBOOK:
        if kind.startswith("h"):
            document.add_heading(content, int(kind[1]))
        elif kind == "n":
            document.add_paragraph(content, style="List Number")
        elif kind == "t":
            table = document.add_table(rows=0, cols=len(content[0]), style="Table Grid")
            for row in content:
                for cell, value in zip(table.add_row().cells, row, strict=True):
                    cell.text = value
        else:
            document.add_paragraph(content)
    document.core_properties.created = document.core_properties.modified = FIXED_DATE
    document.save(path)


def build_pdf(path: Path) -> None:
    pdf = FPDF(format="A4")
    pdf.set_creation_date(FIXED_DATE)
    pdf.set_title("Incident Management Policy")
    pdf.set_margins(20, 20)
    pdf.set_auto_page_break(True, 20)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.cell(0, 12, "Incident Management Policy", new_x="LMARGIN", new_y="NEXT")
    for index, (heading, body) in enumerate(INCIDENT_POLICY):
        if index in (3, 5):  # spread the sections over pages, to exercise page citations
            pdf.add_page()
        pdf.ln(4)
        pdf.set_font("Helvetica", "B", 13)
        pdf.cell(0, 9, heading, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Helvetica", size=11)
        for paragraph in body.split("\n"):
            pdf.multi_cell(0, 6, paragraph, align="L", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(1.5)
    pdf.output(str(path))


def build_xlsx(path: Path) -> None:
    workbook = Workbook()
    services = workbook.active
    services.title = "Services"
    for row in SERVICES:
        services.append(row)
    contracts = workbook.create_sheet("Vendor contracts")
    for row in CONTRACTS:
        contracts.append(row)
    workbook.properties.created = workbook.properties.modified = FIXED_DATE
    workbook.save(path)


if __name__ == "__main__":
    build_docx(ROOT / "runbooks" / "authentication-and-sso.docx")
    build_pdf(ROOT / "policies" / "incident-management-policy.pdf")
    build_xlsx(ROOT / "reference" / "service-inventory.xlsx")
    print("Sample documents created in", ROOT)
