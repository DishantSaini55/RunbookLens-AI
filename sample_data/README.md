# Sample data

Everything in this folder is **synthetic**. Halvorsen Freight is a fictional company. The hosts,
people, incidents and numbers were written for this project and describe no real system.

| Folder | Content |
| --- | --- |
| `runbooks/` | Troubleshooting procedures (Markdown, TXT, DOCX) |
| `policies/` | Incident, backup and access policies (Markdown, PDF) |
| `incident_reports/` | Three past incidents |
| `reference/` | Error codes (CSV), service inventory (XLSX), vendor notes |

`reference/vendor-monitoring-notes.md` contains prompt injection text **on purpose**. The
benchmark and the tests use it to check that document text is never treated as an instruction.

`application-recovery-2023.md` and `application-recovery-2025.md` disagree on purpose, to test
how conflicting sources are handled.

The DOCX, PDF and XLSX files are produced by `scripts/build_sample_documents.py`.
