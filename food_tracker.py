#!/usr/bin/env python3
"""Local receipt-text inventory prototype. Python standard library only."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date
import json
import math
from pathlib import Path
import re
import sqlite3
import unicodedata

ROOT = Path(__file__).resolve().parent


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return " ".join(re.findall(r"[a-z0-9]+", text))


def grams(text: str) -> Counter:
    text = f" {normalize(text)} "
    return Counter(text[i:i+n] for n in (3, 4, 5) for i in range(len(text)-n+1))


class TfidfIndex:
    """Character 3–5 gram, smoothed IDF, log TF, L2 cosine similarity."""
    def __init__(self, documents: list[str]):
        counts = [grams(doc) for doc in documents]
        df = Counter(g for count in counts for g in count)
        self.idf = {g: math.log((1 + len(documents)) / (1 + n)) + 1 for g, n in df.items()}
        self.vectors = [self._vector(c) for c in counts]

    def _vector(self, count: Counter) -> dict[str, float]:
        v = {g: (1 + math.log(n)) * self.idf[g] for g, n in count.items() if g in self.idf}
        length = math.sqrt(sum(x*x for x in v.values()))
        return {g: x/length for g, x in v.items()} if length else {}

    def scores(self, query: str) -> list[float]:
        v = self._vector(grams(query))
        return [sum(w * doc.get(g, 0) for g, w in v.items()) for doc in self.vectors]


class Catalog:
    def __init__(self, entries: list[dict]):
        if not entries or len({e["id"] for e in entries}) != len(entries):
            raise ValueError("Catalog must have entries with unique IDs")
        self.entries = {e["id"]: e for e in entries}
        self.variants = [(e["id"], s) for e in entries for s in [e["name"], *e.get("aliases", [])]]
        self.index = TfidfIndex([s for _, s in self.variants])

    @classmethod
    def load(cls, path=ROOT / "data/catalog.json"):
        return cls(json.loads(Path(path).read_text()))

    def rank(self, query: str, limit=3) -> list[dict]:
        best = {}
        for (key, _), score in zip(self.variants, self.index.scores(query)):
            best[key] = max(score, best.get(key, 0))
        return [{"id": key, "name": self.entries[key]["name"], "score": round(score, 6)}
                for key, score in sorted(best.items(), key=lambda p: (-p[1], p[0]))[:limit]]

    def exact(self, query: str) -> str | None:
        q = normalize(query)
        return next((key for key, s in self.variants if normalize(s) == q), None)


@dataclass
class ReceiptItem:
    line_number: int
    raw_line: str
    description: str
    quantity: int
    price_cents: int


NON_ITEM = re.compile(
    r"^(?:sub\s*total|(?:check|grand|current|order|to\s+stay)\s+total|total|sales\s+tax|tax|"
    r"balance|remaining\s+balance|amount|sale\s+amount|net\s+sales|food\s+and\s+drink|mdse\s+st|"
    r"change|cash(?:\s+back)?|credit|cred\s+cards|debit|card|chip\s+card|mc|"
    r"visa|mastercard|amex|payment|tenders?|paid|charge|purchase|world\s+pay|"
    r"savings|your\s+(?:total\s+)?savings|you\s+saved|coupon|discounts?|refund|"
    r"return|loyalty|rewards|deposit|bottle\s+deposit|(?:shopping\s+)?bag\s+fee|"
    r"service\s+fee|ca\s+redmp|crv\s+prod|gst|vat|t\.?p\.?s\.?|t\.?v\.?q\.?|"
    r"c\.?\s*credit|foodtax\d*|gratuity|suggested\s+gratuity)\b", re.I)
PRICE = re.compile(r"^(.*?)\s+[$£€]?\s*(-?\d{1,5}[.,]\d{2})\s*(?:[A-Z]{1,3}|SALE)?\s*$")
PRICE_ONLY = re.compile(r"^(?:\d{5,14}\s+)?[$£€]?\s*\d{1,5}[.,]\d{2}\s*(?:[A-Z]{1,3}|SALE)?$")
WEIGHT = re.compile(r"^\d+[.,]\d+\s*(?:lb|1b|kg)\b", re.I)


def is_non_item(line: str) -> bool:
    clean = line.lstrip(" *-_:•")
    return bool(NON_ITEM.match(clean) or
                re.match(r"^\d+(?:[.,]\d+)?\s*%?\s*(?:gst|vat|t\.?p\.?s|t\.?v\.?q|net\b)", clean, re.I) or
                re.search(r"\bTOTAL\s*:\s*[$£€]?\d", clean, re.I))


def parse_receipt(text: str) -> list[ReceiptItem]:
    """Heuristic item rows; supports split barcode/price and common weight layouts."""
    result = []
    lines = text.splitlines()
    consumed = set()
    for index, raw in enumerate(lines):
        if index in consumed:
            continue
        number = index + 1
        line = raw.strip()
        if not line or is_non_item(line):
            continue
        candidate = line
        # Prefer an adjacent barcode+price to a package size that resembles a price.
        if re.search(r"[a-zA-Z]", line) and index + 1 < len(lines):
            following = lines[index+1].strip()
            next_price = PRICE.fullmatch(following)
            if PRICE_ONLY.fullmatch(following) and (not PRICE.fullmatch(line) or re.match(r"^\d{5,14}\s+", following)):
                tail = re.sub(r"^\d{5,14}\s+", "", following)
                candidate = line + " " + tail
                consumed.add(index+1)
                raw += "\n" + lines[index+1]
            elif WEIGHT.match(following) and next_price and not PRICE.fullmatch(line):
                candidate = line + " " + next_price[2]
                consumed.add(index+1)
                raw += "\n" + lines[index+1]
        m = PRICE.fullmatch(candidate)
        if not m:
            continue
        description, price = m.groups()
        if price.startswith("-") or not re.search(r"[a-zA-Z]", description):
            continue
        description = re.sub(r"^\d{5,14}\s+", "", description).strip()
        quantity = 1
        q = re.match(r"^(\d+)\s*[xX]\s+(.+)$", description)
        if q:
            quantity, description = int(q[1]), q[2]
        if quantity < 1 or is_non_item(description):
            continue
        whole, cents = re.split(r"[.,]", price)
        result.append(ReceiptItem(number, raw, description, quantity, int(whole)*100 + int(cents)))
    return result


def validate_date(value: str | None) -> str | None:
    if value is not None:
        date.fromisoformat(value)
    return value


class Inventory:
    def __init__(self, path: str | Path):
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.execute("""CREATE TABLE IF NOT EXISTS items (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, catalog_id TEXT,
            raw_description TEXT NOT NULL, quantity INTEGER NOT NULL CHECK(quantity > 0),
            line_price_cents INTEGER NOT NULL CHECK(line_price_cents >= 0),
            use_by TEXT, status TEXT NOT NULL DEFAULT 'active'
                CHECK(status IN ('active', 'used', 'discarded')),
            source TEXT NOT NULL, source_line INTEGER NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS imports (
            fingerprint TEXT PRIMARY KEY, source TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")

    def close(self):
        self.db.close()

    def add(self, item: ReceiptItem, source: str, match: dict | None = None,
            use_by: str | None = None) -> int:
        validate_date(use_by)
        with self.db:
            cur = self.db.execute("""INSERT INTO items
                (name,catalog_id,raw_description,quantity,line_price_cents,use_by,source,source_line)
                VALUES(?,?,?,?,?,?,?,?)""", (
                match["name"] if match else item.description,
                match["id"] if match else None, item.description, item.quantity,
                item.price_cents, use_by, source, item.line_number))
        return cur.lastrowid

    def list(self, include_inactive=False) -> list[dict]:
        sql = "SELECT * FROM items"
        if not include_inactive:
            sql += " WHERE status='active'"
        sql += " ORDER BY use_by IS NULL, use_by, id"
        return [dict(row) for row in self.db.execute(sql)]

    def import_reviewed(self, rows: list[dict], source: str, fingerprint: str) -> list[int]:
        """Atomically save reviewed rows once per normalized receipt fingerprint."""
        if not rows or len(rows) > 100:
            raise ValueError("Choose between 1 and 100 items")
        values = []
        for row in rows:
            name = row.get("name", "")
            if not isinstance(name, str) or not name.strip() or len(name) > 200:
                raise ValueError("Each item needs a name of 1–200 characters")
            for key, low, high in (("quantity", 1, 999), ("price_cents", 0, 9999999),
                                   ("line_number", 0, 10000)):
                if type(row.get(key)) is not int or not low <= row[key] <= high:
                    raise ValueError(f"Invalid {key}")
            use_by = validate_date(row.get("use_by") or None)
            values.append((name.strip(), row.get("raw_description", name)[:500],
                           row["quantity"], row["price_cents"], use_by, source, row["line_number"]))
        ids = []
        with self.db:
            if self.db.execute("SELECT 1 FROM imports WHERE fingerprint=?", (fingerprint,)).fetchone():
                raise ValueError("This receipt was already saved. Open your inventory to edit its items.")
            self.db.execute("INSERT INTO imports(fingerprint,source) VALUES(?,?)", (fingerprint,source))
            for value in values:
                cur = self.db.execute("""INSERT INTO items
                    (name,raw_description,quantity,line_price_cents,use_by,source,source_line)
                    VALUES(?,?,?,?,?,?,?)""", value)
                ids.append(cur.lastrowid)
        return ids

    def update(self, item_id: int, name=None, use_by=None, status=None, clear_date=False):
        updates = {}
        if name is not None:
            if not name.strip():
                raise ValueError("Item name cannot be empty")
            updates.update(name=name.strip(), catalog_id=None)
        if status is not None:
            if status not in ("active", "used", "discarded"):
                raise ValueError("Invalid item status")
            updates["status"] = status
        if use_by is not None:
            updates["use_by"] = validate_date(use_by)
        if clear_date:
            if use_by is not None:
                raise ValueError("Choose --use-by or --clear-date")
            updates["use_by"] = None
        if not updates:
            raise ValueError("Specify a change")
        with self.db:
            cur = self.db.execute("UPDATE items SET " + ",".join(k+"=?" for k in updates)
                                  + " WHERE id=?", [*updates.values(), item_id])
            if cur.rowcount != 1:
                raise ValueError("Item ID not found")

    def search(self, query: str, limit=5) -> list[dict]:
        if limit < 1:
            raise ValueError("Search limit must be positive")
        rows = self.list()
        index = TfidfIndex([r["name"] + " " + r["raw_description"] for r in rows])
        hits = [{**r, "score": round(s, 6)} for r, s in zip(rows, index.scores(query)) if s > 0]
        return sorted(hits, key=lambda r: (-r["score"], r["id"]))[:limit]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default="inventory.sqlite3", help="Local SQLite file")
    commands = parser.add_subparsers(dest="command", required=True)
    imp = commands.add_parser("import", help="Preview receipt items; --accept writes suggestions")
    imp.add_argument("receipt", type=Path)
    imp.add_argument("--accept", action="store_true", help="Accept the displayed matching algorithm's suggestions")
    imp.add_argument("--threshold", type=float, default=0.3)
    imp.add_argument("--use-by", help="Optional user-entered ISO date, applied to all imported lines")
    listing = commands.add_parser("list")
    listing.add_argument("--all", action="store_true", help="Include used/discarded items")
    search = commands.add_parser("search")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=5)
    update = commands.add_parser("update")
    update.add_argument("id", type=int)
    update.add_argument("--name")
    update.add_argument("--use-by")
    update.add_argument("--clear-date", action="store_true")
    update.add_argument("--status", choices=["active", "used", "discarded"])
    args = parser.parse_args()
    inventory = None
    try:
        if args.command == "import":
            if not 0 <= args.threshold <= 1:
                raise ValueError("Threshold must be between 0 and 1")
            validate_date(args.use_by)
            catalog = Catalog.load()
            items = parse_receipt(args.receipt.read_text())
            if args.accept:
                inventory = Inventory(args.db)
            output = []
            for item in items:
                matches = catalog.rank(item.description)
                match = matches[0] if matches and matches[0]["score"] >= args.threshold else None
                row = {**asdict(item), "suggested_name": match["name"] if match else item.description,
                       "needs_review": True, "candidates": matches}
                if inventory:
                    row["inventory_id"] = inventory.add(item, str(args.receipt), match, args.use_by)
                output.append(row)
            print(json.dumps({"saved": bool(args.accept), "items": output}, indent=2))
        else:
            inventory = Inventory(args.db)
            if args.command == "list":
                output = inventory.list(args.all)
            elif args.command == "search":
                output = inventory.search(args.query, args.limit)
            else:
                inventory.update(args.id, args.name, args.use_by, args.status, args.clear_date)
                output = {"updated_id": args.id}
            print(json.dumps(output, indent=2))
    except (ValueError, OSError, sqlite3.Error) as error:
        parser.exit(2, f"Error: {error}\n")
    finally:
        if inventory:
            inventory.close()


if __name__ == "__main__":
    main()
