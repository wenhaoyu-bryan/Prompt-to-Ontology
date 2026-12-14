"""Rebuildable line offsets into the original, hash-verified JSON snapshot."""

from hashlib import sha256
import json
import sqlite3


# A small snapshot is faster to validate directly. Large exports still use the full loader.
MIN_CHARS = 64 * 1024
MAX_LINES = 128
_DECODER = json.JSONDecoder()


def _positions(payload: str):
    """Visit top-level maps in the compact canonical JSON. Offsets count Unicode characters."""
    pos = 1
    while payload[pos] != "}":
        section, colon = _DECODER.raw_decode(payload, pos)
        start = colon + 1
        if section in ("events", "order_lines", "orders"):
            pos = start + 1
            while payload[pos] != "}":
                key, colon = _DECODER.raw_decode(payload, pos)
                record, pos = _DECODER.raw_decode(payload, colon + 1)
                yield section, key, record, colon + 1
                if payload[pos] == ",":
                    pos += 1
            pos += 1
        else:
            record, pos = _DECODER.raw_decode(payload, start)
            yield section, None, record, start
        if payload[pos] == ",":
            pos += 1


def _digest(snapshot_id, key, offsets):
    return sha256(json.dumps([snapshot_id, key, offsets], separators=(",", ":")).encode()).digest()


def rebuild(db: sqlite3.Connection, snapshot_id: str, payload: str):
    """Run in the same transaction as activation. No derived business facts are stored."""
    if len(payload) < MIN_CHARS:
        return
    orders, lines, deliveries = {}, {}, {}
    policy = None
    for section, key, record, start in _positions(payload):
        if section == "events" and record["event_type"] == "delivered":
            deliveries[record["order_line_id"]] = start
        elif section == "orders":
            orders[key] = start
        elif section == "order_lines":
            lines[key] = record["order_id"], start
        elif section == "policies":
            policy = start

    def rows():
        for key, (order_id, start) in lines.items():
            offsets = (orders[order_id], start, deliveries.get(key), policy)
            yield snapshot_id, key, *offsets, _digest(snapshot_id, key, offsets)

    db.execute("""CREATE TABLE IF NOT EXISTS return_offsets_v1 (
        snapshot_id TEXT NOT NULL REFERENCES snapshots(snapshot_id),
        line_id TEXT NOT NULL, order_pos INTEGER NOT NULL, line_pos INTEGER NOT NULL,
        delivery_pos INTEGER, policy_pos INTEGER NOT NULL, checksum BLOB NOT NULL,
        PRIMARY KEY(snapshot_id, line_id)
    ) WITHOUT ROWID""")
    db.execute("DELETE FROM return_offsets_v1 WHERE snapshot_id = ?", (snapshot_id,))
    db.executemany("INSERT INTO return_offsets_v1 VALUES (?, ?, ?, ?, ?, ?, ?)", rows())


def select(db: sqlite3.Connection, snapshot_id: str, payload: str, line_ids: tuple[str, ...]):
    """Return the inputs required by eligibility, or None to use full validation."""
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='return_offsets_v1'").fetchone():
        return None
    keys = tuple(dict.fromkeys(line_ids))
    marks = ",".join("?" for _ in keys)
    rows = db.execute(
        f"""SELECT line_id, order_pos, line_pos, delivery_pos, policy_pos, checksum
            FROM return_offsets_v1 WHERE snapshot_id = ? AND line_id IN ({marks})""",
        (snapshot_id, *keys),
    ).fetchall()
    if len(rows) != len(keys):
        return None
    orders, lines, events = {}, {}, {}
    policy = None
    for key, order_pos, line_pos, delivery_pos, policy_pos, checksum in rows:
        offsets = (order_pos, line_pos, delivery_pos, policy_pos)
        if any(pos is not None and (not isinstance(pos, int) or not 0 <= pos < len(payload)) for pos in offsets):
            return None
        if _digest(snapshot_id, key, offsets) != checksum:
            return None
        order, _ = _DECODER.raw_decode(payload, order_pos)
        line, _ = _DECODER.raw_decode(payload, line_pos)
        if line["order_line_id"] != key or line["order_id"] != order["order_id"]:
            return None
        orders[order["order_id"]] = order
        lines[key] = line
        if delivery_pos is not None:
            event, _ = _DECODER.raw_decode(payload, delivery_pos)
            if event["order_line_id"] != key or event["event_type"] != "delivered":
                return None
            events[event["event_id"]] = event
        if policy is None:
            policy, _ = _DECODER.raw_decode(payload, policy_pos)
    return {"orders": orders, "order_lines": lines, "events": events, "policies": policy}
