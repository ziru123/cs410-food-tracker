import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from food_tracker import Catalog, Inventory, ReceiptItem, parse_receipt

ROOT = Path(__file__).resolve().parents[1]


class ReceiptTests(unittest.TestCase):
    def test_totals_payments_and_discounts_are_not_inventory(self):
        items = parse_receipt("SHOP\nMILK 3.49\nSUB TOTAL 3.49\nTAX 0.20\nTOTAL 3.69\nVISA 3.69\nCOUPON -0.50\nCASH 10.00\nCHANGE 6.31")
        self.assertEqual([(x.description,x.line_number,x.price_cents) for x in items],[("MILK",2,349)])

    def test_quantity_product_code_and_currency(self):
        items = parse_receipt("012345678901 2 x CUCUMBER $2.18 F\nTOFU 2,99\nREFUND -1.00")
        self.assertEqual([(x.description,x.quantity,x.price_cents) for x in items],[("CUCUMBER",2,218),("TOFU",1,299)])

    def test_malformed_and_blank_lines(self):
        self.assertEqual(parse_receipt("\nTOTAL\n12345\nMILK abc\n0 x EGGS 1.00\n3.99"),[])

    def test_unknown_item_is_kept_for_review(self):
        self.assertEqual(parse_receipt("MYSTERY VEGETABLE 2.00")[0].description,"MYSTERY VEGETABLE")


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.catalog = Catalog.load()

    def test_exact_and_similarity_match(self):
        self.assertEqual(self.catalog.exact("Greek yogurt"),"yogurt")
        self.assertEqual(self.catalog.rank("WHL MILK GAL",1)[0]["id"],"whole_milk")
        self.assertIsNone(self.catalog.exact("WHL MILK GAL"))

    def test_out_of_vocabulary_query_is_zero(self):
        self.assertTrue(all(r["score"]==0 for r in self.catalog.rank("zzzzzzzz")))


class InventoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name)/"inventory.sqlite3"
        self.inv = Inventory(self.path)

    def tearDown(self):
        self.inv.close()
        self.tmp.cleanup()

    def add(self,name="MILK", use_by=None):
        return self.inv.add(ReceiptItem(1,name,name,1,349),"test fixture",use_by=use_by)

    def test_persistence_and_date_sorting(self):
        undated = self.add()
        later = self.add("EGGS","2026-12-12")
        earlier = self.add("YOGURT","2026-12-08")
        self.inv.close()
        self.inv = Inventory(self.path)
        self.assertEqual([r["id"] for r in self.inv.list()],[earlier,later,undated])

    def test_correction_date_and_status_workflow(self):
        key = self.add("WHL MLK")
        self.inv.update(key,name="whole milk",use_by="2026-12-10")
        self.assertEqual(self.inv.search("whole milk")[0]["id"],key)
        self.inv.update(key,status="used")
        self.assertEqual(self.inv.search("milk"),[])
        self.assertEqual(self.inv.list(True)[0]["status"],"used")
        self.inv.update(key,status="active",clear_date=True)
        self.assertIsNone(self.inv.list()[0]["use_by"])
        self.inv.update(key,status="discarded")
        self.assertEqual(self.inv.list(),[])

    def test_invalid_changes_do_not_modify_inventory(self):
        key = self.add()
        for change in ({"use_by":"2026-02-30"},{"status":"deleted"},{"name":" "}):
            with self.assertRaises(ValueError):
                self.inv.update(key,**change)
        self.assertEqual(self.inv.list()[0]["name"],"MILK")
        with self.assertRaises(ValueError):
            self.inv.update(999,status="used")

    def test_search_empty_or_unknown_has_no_hits(self):
        self.add()
        self.assertEqual(self.inv.search(""),[])
        self.assertEqual(self.inv.search("zzzzzzzz"),[])


class CommandLineTests(unittest.TestCase):
    def test_preview_then_import_search_and_correct(self):
        with tempfile.TemporaryDirectory() as td:
            db = Path(td)/"inventory.sqlite3"
            receipt = Path(td)/"receipt.txt"
            receipt.write_text("DEMO\nMILK 3.49\nBABY SPINACH 2.49\nTOTAL 5.98")

            def run(*args):
                result = subprocess.run([sys.executable,str(ROOT/"food_tracker.py"),"--db",str(db),*args],
                                        check=True,text=True,capture_output=True)
                return json.loads(result.stdout)

            preview = run("import",str(receipt))
            self.assertFalse(preview["saved"])
            self.assertFalse(db.exists())
            saved = run("import",str(receipt),"--accept")
            self.assertTrue(saved["saved"])
            self.assertEqual(len(run("list")),2)
            key = run("search","milk")[0]["id"]
            run("update",str(key),"--name","whole milk","--use-by","2026-12-12")
            self.assertEqual(run("search","whole milk")[0]["name"],"whole milk")
            run("update",str(key),"--status","used")
            self.assertEqual(len(run("list")),1)
            self.assertEqual(len(run("list","--all")),2)

    def test_invalid_import_date_leaves_no_database(self):
        with tempfile.TemporaryDirectory() as td:
            receipt = Path(td)/"r.txt"
            receipt.write_text("MILK 3.49")
            db = Path(td)/"inv.sqlite3"
            result = subprocess.run([sys.executable,str(ROOT/"food_tracker.py"),"--db",str(db),
                                     "import",str(receipt),"--accept","--use-by","not-a-date"],
                                    capture_output=True,text=True)
            self.assertEqual(result.returncode,2)
            self.assertFalse(db.exists())


if __name__ == "__main__":
    unittest.main()
