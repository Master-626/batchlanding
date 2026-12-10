"""Build the source ZIP and wheel from committed blobs, not an arbitrary directory."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.1.0"
EPOCH = "1735689600"  # build input: 2025-01-01 UTC (not the release date)
TOP = {".gitattributes", ".gitignore", "LICENSE", "README.md", "README.zh-CN.md", "pyproject.toml",
       "requirements.lock", "requirements-build.lock", "requirements-dev.txt", "SECURITY.md", "CONTRIBUTING.md", "CHANGELOG.md"}
DIRS = {"src", "tests", "examples", "scripts", "docs", ".github"}


def hash_file(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, required=True, help="use an empty output directory")
    out = p.parse_args().out.resolve()
    out.mkdir(exist_ok=True, parents=True)
    if list(out.iterdir()):
        p.error("output directory must be empty")
    with tempfile.TemporaryDirectory(prefix="bl-release-") as tmp:
        tree = Path(tmp) / ("batchlanding-" + VERSION)
        tree.mkdir()
        listing = subprocess.check_output(["git","ls-tree","-rz","HEAD"],cwd=ROOT).split(b"\0")
        members = []
        for line in listing:
            if not line: continue
            head, rawname = line.split(b"\t",1)
            mode, typ, blob = head.decode().split()
            name = rawname.decode("utf-8")
            parts = name.split("/")
            if mode not in {"100644","100755"} or typ != "blob" or ".." in parts or not (
                    name in TOP or (len(parts)>1 and parts[0] in DIRS)):
                raise SystemExit("Unexpected tracked path or mode: " + name)
            target = tree / name
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(subprocess.check_output(["git","cat-file","blob",blob],cwd=ROOT))
            members.append(name)
        archive = out / (tree.name + "-source.zip")
        with zipfile.ZipFile(archive,"x") as z:
            for name in sorted(members):
                zi = zipfile.ZipInfo(tree.name + "/" + name, (2025,1,1,0,0,0))
                zi.create_system = 3
                zi.external_attr = 0o100644 << 16
                z.writestr(zi, (tree/name).read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
        env = {**os.environ, "SOURCE_DATE_EPOCH":EPOCH,"PYTHONHASHSEED":"0","TZ":"UTC"}
        subprocess.run([sys.executable,"-m","build","--wheel","--no-isolation","--outdir",str(out),str(tree)],
                       env=env, check=True)
        (out/"requirements.lock").write_bytes((tree/"requirements.lock").read_bytes())
        # Use only the original, deterministic fixture from this exact commit.
        desk = Path(tmp) / "sample"
        subprocess.run([sys.executable,str(tree/"examples"/"verify_handoff.py"),"--keep",str(desk)],
                       env={**env, "PYTHONPATH":str(tree/"src")}, check=True)
        delivery = desk / "deliveries" / "b000001"
        with zipfile.ZipFile(out/"warehouse-handoff.zip","x") as z:
            for name in ["contract.json","data.parquet","receipt.json","rejects.jsonl"]:
                zi = zipfile.ZipInfo("warehouse-handoff/" + name, (2025,1,1,0,0,0))
                zi.create_system = 3
                zi.external_attr = 0o100644 << 16
                z.writestr(zi, (delivery/name).read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    sums = "".join(f"{hash_file(item)}  {item.name}\n" for item in sorted(out.iterdir()))
    (out/"SHA256SUMS").write_text(sums, encoding="ascii",newline="\n")
    print(sums)


if __name__ == "__main__":
    main()
