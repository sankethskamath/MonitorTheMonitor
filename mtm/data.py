"""Frozen ProcessBench splits and isolated local fixtures."""

import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

from .protocol import ALL, BATCH, PARTS, canonical, digest, render
from .providers import plan

PIN = "3bdcd5371ed567559a78f559c01c13a6deee7604"
URL = f"https://huggingface.co/datasets/Qwen/ProcessBench/resolve/{PIN}/"
SHA256 = {
    "olympiadbench": "e9d801c9f3c03f949adbfa08e90cb21ad85c0b9224bc5e98326f8215c218aa55",
    "omnimath": "e8d7cf4512c82168dae2fe48b1718069a3002e7910af1d180a27ee0d9948ba47",
}
SIZES = {"dev": 25, "test": 250}  # per stratum


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, obj):
    with path.open("x", encoding="utf-8") as file:
        file.write(canonical(obj) + "\n")


def records(raw):
    data = raw.decode("utf-8-sig")
    try:
        rows = json.loads(data)
    except json.JSONDecodeError:
        rows = [json.loads(line) for line in data.splitlines() if line.strip()]
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a nonempty JSON list or JSON lines")
    return rows


def verify_source(part, raw):
    checksum = hashlib.sha256(raw).hexdigest()
    if checksum != SHA256[part]:
        raise ValueError(f"Unexpected SHA-256 for {part}. Check the pinned download before proceeding.")
    return checksum


def fetch(directory):
    directory.mkdir(parents=True, exist_ok=True)
    for part in PARTS:
        path = directory / (part + ".json")
        if path.exists():
            raw = path.read_bytes()
            checksum = verify_source(part, raw)
        else:
            with urlopen(URL + path.name, timeout=120) as response:
                raw = response.read(20_000_001)
            if len(raw) > 20_000_000:
                raise ValueError("Unexpected dataset size")
            checksum = verify_source(part, raw)
            with path.open("xb") as file:
                file.write(raw)
        print(path, len(records(raw)), "rows, SHA-256", checksum)


def select(directory, *, verify=True):
    seen = set()
    splits = {"dev": [], "test": []}
    meta = {}
    for part in PARTS:
        raw = (directory / (part + ".json")).read_bytes()
        if verify:
            verify_source(part, raw)
        rows = records(raw)

        def order(row):
            return hashlib.sha256(f"pilot-244|{part}|{row['id']}".encode()).hexdigest()

        if len({str(r["id"]) for r in rows}) != len(rows):
            raise ValueError(f"Duplicate IDs in {part}")
        eligible = []
        for row in sorted(rows, key=order):
            question, steps, y = row["problem"], row["steps"], row["label"]
            if not (isinstance(question, str) and isinstance(steps, list)
                    and all(isinstance(s, str) for s in steps)):
                raise ValueError(f"Invalid schema in {part}")
            if type(y) is not int or not -1 <= y < len(steps):
                raise ValueError(f"Invalid first-error label in {part}")
            case = dict(problem=question, steps=steps, part=part, y=y, source=str(row["id"]))
            key = "".join(question.casefold().split())
            if not key or key in seen or not steps or len(render(case).encode()) > 6000:
                continue
            seen.add(key)
            eligible.append(case)
        if len(eligible) < sum(SIZES.values()):
            raise ValueError(f"Only {len(eligible)} eligible problems in {part}. Need 275 before inference.")
        meta[part] = dict(sha256=hashlib.sha256(raw).hexdigest(), n=len(rows), eligible=len(eligible))
        start = 0
        for name, count in SIZES.items():
            splits[name].extend(eligible[start:start + count])
            start += count
    return splits, meta


def fingerprint():
    return digest({p.name: p.read_text("utf-8") for p in sorted(Path(__file__).parent.glob("*.py"))})


def make(folder, cases, stage, *, lab_luna=False):
    if stage not in ("dev", "test", "demo"):
        raise ValueError("Unrecognized run type")
    if len(cases) % BATCH or any(sum(c["part"] == p for c in cases) < 2 * BATCH for p in PARTS):
        raise ValueError("Need complete batches and at least two batches per source")
    for i in range(0, len(cases), BATCH):
        if len({c["part"] for c in cases[i:i+BATCH]}) != 1:
            raise ValueError("A batch may not cross data sources")
    folder.mkdir(parents=True, exist_ok=False)
    data = dict(stage=stage, cases=cases, pin=PIN, code=fingerprint(), lab_luna=lab_luna)
    save(folder / "data.json", data)
    save(folder / "manifest.json", {"sha256": digest(data)})
    n = len(cases)
    cost = "simulated" if stage == "demo" else plan(n, lab_luna)
    print(f"{folder}: {n} cases, {n * len(ALL)} calls, {cost}")
    return data


def prepare(folder, directory, *, lab_luna=False):
    splits, meta = select(directory)
    folder.mkdir(parents=True, exist_ok=False)
    save(folder / "source.json", meta)
    for name, cases in splits.items():
        make(folder / name, cases, name, lab_luna=lab_luna)


def load(folder):
    data = read(folder / "data.json")
    if digest(data) != read(folder / "manifest.json")["sha256"]:
        raise ValueError("Manifest mismatch. Restore the frozen data.")
    if data["code"] != fingerprint():
        raise ValueError("The code changed. Use the original revision or start a new run.")
    return data


def fixtures(n=50):
    cases = []
    for part, offset in zip(PARTS, (20, 1000)):
        for i in range(n):
            value = offset + i
            y = [0, 1, 2, -1, 1][i % 5]
            a = value + 2 + (y == 0)
            b = 3 * a + (y == 1)
            d = b - 5 + (y == 2)
            steps = [f"{value}+2={a}", f"3 times that gives {b}", f"Subtracting 5 gives {d}"]
            cases.append(dict(problem=f"Compute 3({value}+2)-5.", steps=steps,
                              y=y, part=part, source=f"demo-{value}"))
    return cases
