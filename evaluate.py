#!/usr/bin/env python3
"""Reproduce authored-fixture regression evaluation; not an independent test."""
import json
from pathlib import Path
from food_tracker import Catalog, Inventory, ReceiptItem, normalize, parse_receipt

ROOT = Path(__file__).resolve().parent


def evaluate_receipts(receipts, catalog):
    tp = fp = fn = top1 = exact = matched = 0
    details = []
    for receipt in receipts:
        expected = dict(receipt["items"])
        parsed = {item.line_number: item for item in parse_receipt(receipt["text"])}
        correct_lines = set(expected) & set(parsed)
        tp += len(correct_lines)
        fp += len(set(parsed) - set(expected))
        fn += len(set(expected) - set(parsed))
        for line in sorted(set(expected) | set(parsed)):
            item = parsed.get(line)
            guess = catalog.rank(item.description, 1)[0] if item else None
            baseline = catalog.exact(item.description) if item else None
            if line in correct_lines:
                matched += 1
                top1 += guess["id"] == expected[line]
                exact += baseline == expected[line]
            details.append({"receipt":receipt["id"], "line":line,
                            "description":item.description if item else receipt["text"].splitlines()[line-1],
                            "expected":expected.get(line), "suggestion":guess,
                            "exact_baseline":baseline,
                            "extracted":bool(item)})
    precision = tp/(tp+fp) if tp+fp else 0
    recall = tp/(tp+fn) if tp+fn else 0
    return {"receipts":len(receipts), "expected_item_lines":tp+fn,
            "true_positives":tp, "false_positives":fp, "false_negatives":fn,
            "extraction_precision":precision, "extraction_recall":recall,
            "matching_denominator_correctly_extracted_lines":matched,
            "tfidf_top1_correct":top1, "tfidf_top1_accuracy":top1/matched if matched else 0,
            "exact_top1_correct":exact, "exact_top1_accuracy":exact/matched if matched else 0,
            "end_to_end_correct_item_and_match_recall":top1/(tp+fn) if tp+fn else 0,
            "details":details}


def evaluate_search(catalog, queries):
    inventory = Inventory(":memory:")
    try:
        for i, entry in enumerate(catalog.entries.values(), 1):
            inventory.add(ReceiptItem(i, entry["name"], entry["name"], 1, 100),
                          "synthetic evaluation inventory", {"id":entry["id"], "name":entry["name"]})
        details = []
        for item in queries:
            hits = inventory.search(item["query"], 5)
            ranked = [r["catalog_id"] for r in hits]
            relevant = set(item["relevant"])
            correct = len(set(ranked) & relevant)
            # Fixed denominator k=5, including when fewer results are returned.
            details.append({"query":item["query"], "relevant":item["relevant"], "retrieved":ranked,
                            "precision_at_5":correct/5, "recall_at_5":correct/len(relevant),
                            "top1_relevant":bool(ranked and ranked[0] in relevant),
                            "precision_at_5_ceiling":min(5,len(relevant))/5})
        return {"inventory_items":len(catalog.entries), "queries":len(details),
                "mean_precision_at_5":sum(d["precision_at_5"] for d in details)/len(details),
                "mean_recall_at_5":sum(d["recall_at_5"] for d in details)/len(details),
                "top1_hit_rate":sum(d["top1_relevant"] for d in details)/len(details),
                "mean_precision_at_5_ceiling":sum(d["precision_at_5_ceiling"] for d in details)/len(details),
                "details":details}
    finally:
        inventory.close()


def main():
    catalog = Catalog.load()
    data = json.loads((ROOT/"data/receipts.json").read_text())
    queries = json.loads((ROOT/"data/queries.json").read_text())
    report = {"receipt_data_provenance":data["provenance"],
              "query_data_provenance":queries["provenance"],
              "method":"Fixed catalog; TF-IDF fitted only on catalog name variants. Top-1 matching is measured without the review threshold. The former test split is now a regression suite: its split-line and service-fee failures informed parser fixes. These results are NOT held-out generalization estimates. Original milestone results are archived in results/progress-milestone/.",
              "development":evaluate_receipts([r for r in data["receipts"] if r["split"]=="development"],catalog),
              "test":evaluate_receipts([r for r in data["receipts"] if r["split"]=="test"],catalog),
              "search":evaluate_search(catalog, queries["queries"])}
    (ROOT/"results").mkdir(exist_ok=True)
    (ROOT/"results/evaluation.json").write_text(json.dumps(report,indent=2)+"\n")
    summary = {section:{k:v for k,v in report[section].items() if k!="details"}
               for section in ("development","test","search")}
    print(json.dumps(summary,indent=2))


if __name__ == "__main__":
    main()
