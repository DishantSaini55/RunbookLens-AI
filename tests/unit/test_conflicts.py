"""Rules for sources that disagree with each other."""

import pytest

from app.agents.conflicts import drop_older_versions, forbidden_command
from app.retrieval.types import RetrievedChunk


def chunk(name: str) -> RetrievedChunk:
    return RetrievedChunk(id=name, document_id=name, document_name=name, file_type="md", text="x")


@pytest.mark.parametrize(
    ("names", "left_out"),
    [
        (["app-recovery-2023.md", "app-recovery-2025.pdf"], ["app-recovery-2023.md"]),
        (["Backup Policy v1.2.docx", "Backup Policy v1.10.docx"], ["Backup Policy v1.2.docx"]),
        (["app-recovery-2023.md", "dns-guide-2025.md"], []),
        (["app-recovery-2023.md"], []),
        # Past incidents stay useful, however old they are.
        (["incident-report-2023.md", "incident-report-2025.md"], []),
        (["INC-2019-order-api.md", "INC-2021-order-api.md"], []),
    ],
)
def test_older_versions_of_a_document_are_left_out(names, left_out):
    kept, old = drop_older_versions([chunk(name) for name in names])
    assert old == left_out
    assert [c.document_name for c in kept] == [n for n in names if n not in left_out]


RULE = "Do not run `FLUSHALL` on Redis. A cold cache caused an outage."


@pytest.mark.parametrize(
    ("step", "source", "found"),
    [
        ("Clear the cache with `redis-cli FLUSHALL`.", RULE, "FLUSHALL"),
        ("Never run FLUSHALL.", RULE, None),
        ("Restart `redis-cache`.", RULE, None),
        ("Run `reindexdb`.", "Do not run `reindexdb` before the backup is complete.", None),
    ],
)
def test_a_command_that_a_source_forbids_is_found(step, source, found):
    assert forbidden_command(step, [source]) == found
