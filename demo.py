#!/usr/bin/env python3
"""Run the user workflow in a disposable database and save its transcript."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent


def main():
    transcript = ["Food Tracker reproducible demonstration", "Data: synthetic demo receipt; no real receipt or OCR.", ""]
    with tempfile.TemporaryDirectory(prefix="food-tracker-demo-") as directory:
        database = Path(directory)/"demo.sqlite3"

        def run(*args):
            command = [sys.executable, str(ROOT/"food_tracker.py"), "--db", str(database), *args]
            result = subprocess.run(command, check=True, capture_output=True, text=True)
            transcript.extend(["$ python3 food_tracker.py --db <temporary-db> " + " ".join(args),result.stdout.strip(),""])
            return json.loads(result.stdout)

        run("import",str(ROOT/"data/demo_receipt.txt"))
        if database.exists():
            raise RuntimeError("Preview unexpectedly wrote a database")
        saved = run("import",str(ROOT/"data/demo_receipt.txt"),"--accept")
        keys = [item["inventory_id"] for item in saved["items"]]
        run("update",str(keys[0]),"--name","2% milk, one gallon","--use-by","2026-12-12")
        run("update",str(keys[2]),"--use-by","2026-12-08")
        run("list")
        run("search","milk")
        run("search","spinach")
        run("update",str(keys[1]),"--status","used")
        run("update",str(keys[2]),"--status","discarded")
        active = run("list")
        all_rows = run("list","--all")
        if len(active) != 1 or len(all_rows) != 3:
            raise RuntimeError("Unexpected final inventory")
        transcript.append("PASS: preview made no database; import, correction, date ordering, search, and item status workflow completed.")
    result = "\n".join(transcript)+"\n"
    (ROOT/"results").mkdir(exist_ok=True)
    (ROOT/"results/demo-transcript.txt").write_text(result)
    print(result)


if __name__ == "__main__":
    main()
