#!/usr/bin/env python3
"""Actual OCR + parser + reviewed inventory smoke test on one synthetic image."""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import tempfile
from food_tracker import Catalog, Inventory, ROOT, parse_receipt
from ocr import recognize

def main():
    image=ROOT/'data/synthetic_receipt.png'
    result=recognize(image)
    items=parse_receipt(result['text'])
    catalog=Catalog.load()
    predictions=[(catalog.rank(i.description,1)[0]['id'],i.price_cents) for i in items]
    expected=[('milk',379),('eggs',319),('spinach',299)]
    assert predictions==expected, (predictions,expected)
    with tempfile.TemporaryDirectory() as folder:
        inventory=Inventory(Path(folder)/'smoke.sqlite3')
        rows=[dict(name=catalog.rank(i.description,1)[0]['name'],raw_description=i.description,
                   quantity=i.quantity,price_cents=i.price_cents,line_number=i.line_number,use_by=None)
              for i in items]
        inventory.import_reviewed(rows,'synthetic OCR fixture',hashlib.sha256(image.read_bytes()).hexdigest())
        assert len(inventory.list())==3
        assert inventory.search('spinach')[0]['name']=='baby spinach'
        inventory.close()
    report=dict(provenance='One programmatically rendered synthetic receipt; NOT real-world accuracy evaluation.',
                image_sha256=hashlib.sha256(image.read_bytes()).hexdigest(),engine=result['engine'],
                recognized_text=result['text'],expected=expected,predictions=predictions,
                parsed_items=[asdict(i) for i in items],result='PASS: actual OCR, parsing, matching, SQLite import, search')
    (ROOT/'results/ocr-smoke-test.json').write_text(json.dumps(report,indent=2)+'\n')
    print(report['result'])

if __name__=='__main__':main()
