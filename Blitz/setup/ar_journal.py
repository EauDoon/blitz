"""Local immutable batch journal. A no-replace hard link is the commit point."""
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import tempfile

from ar_events import apply, empty
from company import KIT, MAX_INPUT_BYTES, destination, read_local, valid_label
from receivables import day, fields, reconcile, unique
from verify_archive import LIVE_PARTS, guard_local_path, publish_directory, require

FORMAT = "blitz-ar-workspace.v2"
ZERO = "0" * 64
MAX_BATCHES = 2000
MAX_EVENTS = 25000
MAX_BYTES = 32 * 1024 * 1024
ENTRY = re.compile(r"[0-9]{6}\.json")


def encode(obj):
    return json.dumps(obj, ensure_ascii=True, separators=(",", ":"), sort_keys=True, allow_nan=False).encode()


def decode(raw):
    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    except RecursionError as exc:
        raise ValueError("JSON nesting too deep") from exc


def digest(raw):
    return sha256(raw).hexdigest()


def workspace(raw):
    folder = guard_local_path(raw)
    require(folder.is_dir() and folder != KIT and KIT not in folder.parents and folder not in KIT.parents,
            "expected separate AR workspace")
    require(folder != Path.home() and folder != Path(folder.anchor)
            and not any(part.casefold() in LIVE_PARTS | {".git", ".baseline"} for part in folder.parts),
            "protected workspace location")
    require(read_local(folder / "format") == FORMAT.encode(), "unrecognized AR workspace")
    return folder


def file_name(rev):
    return f"{rev:06d}.json"


def snapshot(folder):
    # Revisions only append. Reading a prefix represents a consistent snapshot.
    names = []
    for entry in folder.iterdir():
        if entry.name == "format" or re.fullmatch(r"\.pending-[A-Za-z0-9_-]+", entry.name):
            continue
        require(ENTRY.fullmatch(entry.name), "unexpected workspace member")
        names.append(entry.name)
        require(len(names) <= MAX_BATCHES, "workspace revision limit")
    return sorted(names)


def journal(folder, cutoff=None):
    if cutoff is not None:
        day(cutoff)
    head, events, size = ZERO, 0, 0
    state = empty()
    view = empty() if cutoff is not None else state
    requests, history = {}, []
    names = snapshot(folder)
    for rev, name in enumerate(names, 1):
        require(name == file_name(rev), "journal revision gap")
        raw = read_local(folder / name)
        size += len(raw)
        require(size <= MAX_BYTES, "workspace size limit")
        entry = decode(raw)
        fields(entry, "format revision previous request actor evidence source_sha256 events sha256")
        claimed = entry.pop("sha256")
        require(entry["format"] == FORMAT and type(entry["revision"]) is int and entry["revision"] == rev
                and entry["previous"] == head and claimed == digest(encode(entry)), "journal integrity mismatch")
        for key in ("request", "actor", "evidence"):
            valid_label(entry[key], key)
        require(entry["request"] not in requests, "duplicate request")
        source = entry["source_sha256"]
        require(source is None or (rev == 1 and isinstance(source, str) and re.fullmatch("[0-9a-f]{64}", source)),
                "invalid migration provenance")
        require(isinstance(entry["events"], list) and (entry["events"] or source is not None), "empty or malformed batch")
        events += len(entry["events"])
        require(events <= MAX_EVENTS, "workspace event limit")
        state["batch_basis"] = view["batch_basis"] = (head, len(entry["events"]))
        for event in entry["events"]:
            apply(state, event)
            if cutoff is not None and event["date"] <= cutoff:
                apply(view, event)
        head = claimed
        entry["sha256"] = head
        history.append(entry)
        requests[entry["request"]] = entry
    return {"revision": len(history), "head": head, "events": events, "bytes": size,
            "view": view, "requests": requests, "history": history,
            "latest_date": state.get("last_date", ""), "closed_through": state.get("closed_through", "")}


def status(data):
    return {k: data[k] for k in ("revision", "head", "events")}


def sync_dir(folder):
    if os.name != "nt":
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def save(path, raw):
    with path.open("xb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def require_outside_workspace(out):
    """A new subdirectory would prevent replay of the containing journal."""
    for ancestor in out.parents:
        marker = ancestor / "format"
        # Only read files with the exact marker length; unrelated files named format
        # and device paths do not make a parent a workspace.
        if not marker.is_symlink() and marker.is_file() and marker.stat().st_size == len(FORMAT):
            require(read_local(marker) != FORMAT.encode(), "destination inside an existing AR workspace")


def publish_copy(target, entries):
    out = destination(target, KIT)
    require_outside_workspace(out)
    with tempfile.TemporaryDirectory(prefix=".blitz-ar-", dir=out.parent) as temp:
        stage = Path(temp) / "ready"
        stage.mkdir(mode=0o700)
        save(stage / "format", FORMAT.encode())
        for entry in entries:
            save(stage / file_name(entry["revision"]), encode(entry))
        sync_dir(stage)
        saved = journal(stage)
        publish_directory(stage, out)
        sync_dir(out.parent)
    return {"result": "complete", "workspace": str(out), **status(saved)}


def matches(entry, content):
    return all(encode(entry[key]) == encode(value) for key, value in content.items())


def post(raw_folder, expected, request, actor, evidence, operations, source=None):
    for value, key in [(request, "request"), (actor, "actor"), (evidence, "evidence")]:
        valid_label(value, key)
    require(type(expected) is int and expected >= 0, "invalid expected revision")
    require(source is None or isinstance(source, str) and re.fullmatch("[0-9a-f]{64}", source),
            "invalid migration provenance")
    require(isinstance(operations, list) and (operations or source is not None), "expected a nonempty events array")
    folder = workspace(raw_folder)
    content = {"request": request, "actor": actor, "evidence": evidence, "events": operations, "source_sha256": source}
    # One retry reconciles a competing publisher under the same request.
    for attempt in range(2):
        old = journal(folder)
        previous = old["requests"].get(request)
        if previous is not None:
            require(matches(previous, content), "request ID reused for different content")
            return {"result": "replayed", "committed_revision": previous["revision"], **status(old)}
        require(expected == old["revision"], "revision changed; review latest state before retry")
        require(source is None or expected == 0, "migration requires an empty workspace")
        require(expected < MAX_BATCHES and old["events"] + len(operations) <= MAX_EVENTS, "workspace capacity reached")
        old["view"]["batch_basis"] = (old["head"], len(operations))
        for event in operations:
            apply(old["view"], event)
        entry = dict(content, format=FORMAT, revision=expected + 1, previous=old["head"])
        head = digest(encode(entry))
        raw = encode(dict(entry, sha256=head))
        require(len(raw) <= MAX_INPUT_BYTES and old["bytes"] + len(raw) <= MAX_BYTES, "journal byte limit")
        stream = tempfile.NamedTemporaryFile(prefix=".pending-", dir=folder, delete=False)
        pending = Path(stream.name)
        try:
            with stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            try:
                os.link(pending, folder / file_name(expected + 1))
            except FileExistsError:
                continue
            sync_dir(folder)
            return {"result": "committed", "revision": expected + 1, "head": head,
                    "committed_revision": expected + 1, "events": old["events"] + len(operations)}
        finally:
            pending.unlink(missing_ok=True)
    raise ValueError("simultaneous publication; inspect journal before retry")


def legacy(raw):
    # The existing verifier checks every supplied row, including future dates.
    reconcile(raw, "9999-12-31")
    data = decode(raw)
    operations = []
    ids = {row["id"] for row in data["invoices"] + data["settlements"]}
    for row in data["invoices"]:
        doc = dict(row, type="invoice")
        doc["date"] = doc.pop("issued")
        operations.append(doc)
    serial = 0
    for row in data["settlements"]:
        doc = dict(row, type="receipt")
        allocations = doc.pop("allocations")
        operations.append(doc)
        for invoice, value in sorted(allocations.items()):
            serial += 1
            while f"v1-allocation-{serial}" in ids:
                serial += 1
            operations.append({"type": "apply", "date": row["date"], "id": f"v1-allocation-{serial}",
                               "settlement": row["id"], "invoice": invoice, "amount": value})
    priority = {"invoice": 0, "receipt": 1, "apply": 2}
    return sorted(operations, key=lambda e: (e["date"], priority[e["type"]], e["id"]))


def copy_workspace(source, out, head):
    folder = workspace(source)
    target = destination(out, KIT)
    require(folder not in target.parents, "backup or restore destination must be outside the source")
    saved = journal(folder)
    require(head == saved["head"], "expected head differs; source changed or is incomplete")
    return publish_copy(target, saved["history"])
