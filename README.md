# Food Tracker

A local CS410 prototype for **receipt images → reviewed grocery items → searchable inventory**. Python handles parsing, character n-gram TF-IDF retrieval, SQLite storage, and a browser interface. Apple Vision supplies OCR on macOS. Developed with AI assistance on December 6, 2026.

## Start

Requires Python 3.10+ (verified on 3.14.7). The Python application has no third-party package dependencies.

```sh
python3 server.py --open
```

Open **http://127.0.0.1:8410** in Safari or another browser. Keep the terminal open. Ctrl+C stops the server. On this Mac, double-click `Start Food Tracker.command` as an alternative. If port 8410 is busy, use `python3 server.py --port 8411 --open`.

The default database is `inventory.sqlite3` beside the source. To keep demonstrations separate from personal inventory:

```sh
python3 server.py --port 8411 --db demo-inventory.sqlite3
```

### Image recognition requirements

- **macOS:** Swift command-line tools and the system Vision framework. The first image compiles `ocr_vision.swift` into `.cache/receipt-ocr`; later images reuse it. Tested on the current Mac with English text and PNG input.
- **Other systems:** install Tesseract plus English language data, available on `PATH`. This fallback is implemented but has not been executed in this environment.
- Pasted receipt text works without either OCR engine. No cloud OCR account or API key is used.
- The file picker accepts PNG/JPEG/HEIC; decoder support depends on the chosen OCR engine. Only PNG was tested here. The UI limits images to 10 MB; the Vision helper also rejects images over 40 megapixels.

## Use

1. Upload a clear, upright receipt image, paste text, or select **Try a sample**. The included sample is synthetic.
2. Check or correct the recognized text. Select **Review items**.
3. Review suggested grocery names, quantities, and prices. Uncheck non-food or unwanted lines. Add a missed item if necessary. Optional use-by dates are entered by you, never inferred.
4. Select **Save selected items**. The complete reviewed batch is saved atomically.
5. Search active inventory. Mark an item used/discarded, or expand its editor to change its name/date. Select **Include used and discarded items** to restore an item.

Inventory defaults to dated items first, in ascending date order, then undated items. Search returns up to five active items ordered by lexical similarity. It is not semantic search: a concept such as “dairy” is not guaranteed to retrieve milk.

Web import deduplicates the receipt text after case-folding and whitespace normalization. Duplicate detection persists in SQLite. Different OCR text from a second photo may evade it; two genuinely different purchases with identical text may be rejected. This is exact receipt-text deduplication, not image matching. CLI imports do not use the web review/deduplication workflow.

Prices are **total line prices**, not per-unit prices. The app assumes a two-decimal currency and does not convert currencies. Quantities default to one unless an explicit `2 x ITEM` pattern appears. Common weight-and-price rows use the preceding item name and final line price, but weight itself is not stored as a quantity. Complex quantity/discount layouts still need manual correction.

## Implementation

- `ocr_vision.swift`: accurate English OCR with language correction disabled. Returns text, bounding boxes, and engine confidence. `ocr.py` groups fragments by vertical alignment, sorts left-to-right, and joins rows top-to-bottom. These simple geometric rules may fail on skewed/multi-column layouts.
- `food_tracker.py`: description/price parsing, common totals/payment/fee filters, adjacent description plus price-only or barcode/price rows, several currency symbols and tax codes, and common weighted-price layouts, fixed 26-item grocery catalog, SQLite inventory, and CLI.
- Retrieval: character 3–5 grams; log TF; IDF `log((1+N)/(1+df))+1`; L2-normalized vectors and cosine similarity. Catalog variants are indexed separately and aggregated by maximum score per item. Only the fixed catalog fits the suggestion index.
- The review UI retains raw descriptions when top similarity is below 0.30. This is a heuristic review threshold, not a calibrated probability or a reliable out-of-catalog detector. Users can override every suggestion.
- `server.py`: standard-library HTTP server, loopback-only binding, Host/Origin and per-process mutation-token checks, bounded requests, temporary upload cleanup, expiring review drafts.
- `web/`: plain HTML/CSS/JavaScript, editable import review and inventory workflow. Receipt strings are rendered with DOM text/value APIs instead of interpreted HTML.

This is a single-user local application, not a shared household service or a production deployment. Do not expose it on a public interface. Receipt images are temporary; names, raw descriptions, source filenames, prices, dates, and statuses persist in the local database. The browser retains editable OCR text while the page is open. The server retains only a fingerprint and source label for each preview draft, for up to one hour or until restart.

## Verification

Run from this directory:

```sh
python3 -m unittest discover -s tests -v
python3 evaluate.py
python3 verify_ocr.py
python3 demo.py
```

- **29 functional tests passed**, including HTTP preview, correction/import, persistence/search/status changes, duplicate rejection, atomic rollback, origin/token rejection, upload cleanup, and parser regressions. The HTTP upload lifecycle test uses a mock OCR function and is labeled accordingly.
- **Actual OCR smoke test passed** separately: one generated 1000×750 receipt PNG → real Apple Vision → three correct catalog suggestions and prices → SQLite → search. This is one clean synthetic image, not a real-receipt accuracy study.
- Safari was used to exercise the browser interface; the session record and screenshots are in `results/`.
- `demo.py` exercises the command-line workflow using a temporary database.

### Evaluation and limitations

| Evaluation | Result | Interpretation |
|---|---:|---|
| Original progress milestone, 8 synthetic test receipts | Extraction P/R 28/29 = 96.55%; TF-IDF 28/28 vs exact 3/28 | Historical result before fixes |
| Current former test split, 8 receipts / 29 labeled items | Extraction P/R 29/29; TF-IDF 29/29 vs exact 3/29 | **Regression result after inspecting and fixing its failures** |
| Current development split, 8 receipts / 26 items | Extraction and TF-IDF 26/26 | Authored development fixtures |
| 20 authored search queries, 26 canonical inventory items | Mean P@5 0.25, R@5 1.00 | Mean attainable P@5 is only 0.25 on this fixture |
| One synthetic receipt image | 3/3 item names and prices correct | OCR integration smoke test only |

`results/progress-milestone/` preserves the earlier evaluation. The current “test” key and fixture split names are retained for comparability, but these data have now informed parser changes and are **not an independent held-out test**. Labels do not fit the catalog TF-IDF index. Matching metrics use the top-ranked result before the 0.30 review threshold. Query evaluation uses canonical names rather than noisy OCR inventory and does not validate real household behavior.

### Public real-receipt study

A separate exploratory study now evaluates 30 public real receipt scans against **AI visual annotations**. These are not the student's own purchases and have not been independently human-validated. The source is [JensWalter/my-receipts](https://github.com/JensWalter/my-receipts), released under CC0. The manifest pins source revision `0b875ba0d5e50b9dda57c33dceb253a3503b9241` and PDF hashes.

The initial 30-file selection was fixed before OCR. Visual review found two scans of duplicate purchases and one source with unreadable product descriptions. The next three indexed restaurant receipts were appended before reading OCR predictions. All 33 scans were processed, and 30 distinct legible receipts were scored: 17 grocery/pharmacy retail, 13 restaurant, including 2 French receipts. Nine second pages were visually checked and contain advertising, so OCR uses only page 1. Exclusions are explicit in the manifest. This convenience sample and source-quality exclusions limit generalization.

The 127 labels describe positive-priced food/drink lines. A recovered item must have the exact line price and a normalized-description similarity of at least 0.65, or a qualifying substring match. Matching is one-to-one; see the protocol and evaluator for details. This is **item-and-price recovery**, not OCR character accuracy, quantity accuracy, or catalog mapping accuracy. Catalog coverage on these largely prepared-food receipts was not evaluated.

| Public-scan result | Before parser fixes | After parser fixes |
|---|---:|---:|
| Correct / expected item rows | 91 / 127 | 117 / 127 |
| False positives / false negatives | 53 / 36 | 18 / 10 |
| Precision / recall | 63.19% / 71.65% | 86.67% / 92.13% |
| Entirely correct receipts | 3 / 30 | 17 / 30 |

The baseline is in `results/public-baseline/`, including the exact old parser. The improved result is **post-hoc regression performance**: those failures informed the fixes. Neither result is a representative household study, and the improved result must not be presented as held-out evidence. The current retail subset recovers 47/52 rows (82.46% precision, 90.38% recall); restaurants recover 70/75 (89.74%, 93.33%). Residual failures include damaged OCR, mixed currency layouts, and metadata misidentified as items.

Reproduce the public evaluation using curl and Poppler's `pdftoppm`, in addition to the image OCR requirements:

```sh
python3 evaluate_public.py --images ./local-scans --download
```

The first run downloads the pinned PDFs and renders page 1. Source PDFs are hash-checked. The optional `--raw-output local-ocr.json` contains full OCR text and should remain local. Source scans, local databases, and full OCR text are not included in the public code package. Public results contain per-receipt counts, missed food descriptions, matching indices, and false-positive line numbers/prices. The `data/public-receipts/` folder contains the source manifest, AI annotations, protocol, and source license.

The original proposal's independently human-annotated study and user testing are still incomplete. The public study is an explicitly documented change of scope. Further limitations include weight quantities, multiple receipt columns, unknown products, mixed currencies, and robust receipt deduplication.

## Command-line interface

```sh
python3 food_tracker.py import data/demo_receipt.txt
python3 food_tracker.py --db my-inventory.sqlite3 import data/demo_receipt.txt --accept
python3 food_tracker.py --db my-inventory.sqlite3 search milk
python3 food_tracker.py --db my-inventory.sqlite3 update 1 --name 'whole milk' --use-by 2026-12-12
python3 food_tracker.py --db my-inventory.sqlite3 update 1 --status used
python3 food_tracker.py --db my-inventory.sqlite3 list --all
python3 ocr.py data/synthetic_receipt.png
```

## Public source

Repository: https://github.com/ziru123/cs410-food-tracker

A fresh clone was checked on December 7, 2026: all 47 source-package files matched and all 29 functional tests passed. The tutorial video and captions are included in `presentation/`. The final Coursera assignment instructions allow a presentation file or video link in GitHub. The [replacement-account TextData report](https://textdata.org/submissions/6b16150105a9aea9650a83b4) now contains the verified links and account-continuity note. The original old-account proposal cannot be edited from the replacement account. The final Coursera acknowledgment/submission and course-staff account association remain outstanding.

## Course materials

- `docs/final-project-report.txt`: current implementation, evaluation, limitations, and account-continuity note.
- `docs/tutorial-transcript.txt`: narration used in the completed MP4 walkthrough.
- `docs/demo-script.txt`: optional script for a separate live recording.
- [Watch/download the tutorial](presentation/food-tracker-tutorial.mp4) (4 minutes 40 seconds) and [SRT captions](presentation/food-tracker-tutorial.srt). The video uses actual application screenshots and synthesized English narration.
- `docs/submission-status.txt`: completed deliverables and outstanding course steps.
- `docs/real-receipt-evaluation.txt`: public study methodology, results, and remaining human review.
- `progress-report.txt`: historical milestone report already posted; not rewritten retroactively.

Source code and fixtures were created with AI assistance. The recorded results come from executed code. Review the implementation and explain it in your own words before submitting. A narrated MP4 using actual application screenshots and explanatory graphics has been produced with synthesized English narration. It is not a continuous screen recording or the student’s recorded voice. The source repository and tutorial file are published on GitHub. Publication alone does not complete the course submission.

## Reference

Apple's [VNRecognizeTextRequest documentation](https://developer.apple.com/documentation/vision/vnrecognizetextrequest) describes the OCR API used by the Swift helper. The image recognition model itself is supplied by macOS, not trained by this project.

Local downloaded evaluation images are ignored by Git. Keep full OCR caches outside the repository.
