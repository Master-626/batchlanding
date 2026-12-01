"""Prepare a NEW scratch workspace containing only original deterministic sample files."""
from pathlib import Path
import sys
from batchlanding.fixtures import make_fixture
root=Path(sys.argv[1])
root.mkdir(parents=True,exist_ok=False)
inbox=root/"inbox"
inbox.mkdir()
make_fixture(inbox/"dock-a")
make_fixture(inbox/"dock-b-fault",variant="mismatched_header")
make_fixture(inbox/"dock-b-corrected")
for name, search, replacement in [("batch-04.csv", b"pending",b"17"),("batch-09.csv",b"2025-02-30",b"2025-02-28")]:
    f=inbox/"dock-b-corrected"/name
    b=f.read_bytes()
    assert b.count(search)==1
    f.write_bytes(b.replace(search,replacement))
print("Prepared dock-a, dock-b-fault and dock-b-corrected.")
