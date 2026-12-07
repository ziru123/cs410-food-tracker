#!/usr/bin/env python3
"""Exploratory real-scan item-and-price recovery. See data/public-receipts/protocol.json."""
import argparse
from dataclasses import asdict
from difflib import SequenceMatcher
import hashlib
import json
from pathlib import Path
import subprocess
import time
from food_tracker import ROOT,normalize,parse_receipt
from ocr import recognize
DATA=ROOT/'data/public-receipts'

def pair_items(expected,predicted):
    candidates=[]
    for i,gold in enumerate(expected):
        for j,pred in enumerate(predicted):
            if gold['price_cents']!=pred['price_cents']:continue
            a,b=normalize(gold['description']),normalize(pred['description'])
            score=SequenceMatcher(None,a,b).ratio()
            if score>=.65 or (min(len(a),len(b))>=5 and (a in b or b in a)):
                candidates.append((score,i,j))
    matches=[];used_gold=set();used_pred=set()
    for score,i,j in sorted(candidates,key=lambda p:(-p[0],p[1],p[2])):
        if i not in used_gold and j not in used_pred:
            matches.append({'expected_index':i,'prediction_index':j,'description_similarity':round(score,4)})
            used_gold.add(i);used_pred.add(j)
    return matches

def summarize(details):
    tp=sum(d['tp'] for d in details);fp=sum(d['fp'] for d in details);fn=sum(d['fn'] for d in details)
    return dict(receipts=len(details),expected_items=tp+fn,extracted_items=tp+fp,tp=tp,fp=fp,fn=fn,
                precision=tp/(tp+fp) if tp+fp else 0,recall=tp/(tp+fn) if tp+fn else 0,
                completely_correct_receipts=sum(d['fp']==0 and d['fn']==0 for d in details))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--images',type=Path,required=True)
    parser.add_argument('--download',action='store_true',help='Download pinned CC0 PDFs and render their first pages; requires curl and pdftoppm')
    parser.add_argument('--raw-output',type=Path,help='Optional local OCR cache; may contain receipt identifiers. Do not publish it.')
    args=parser.parse_args();args.images.mkdir(parents=True,exist_ok=True)
    manifest=json.loads((DATA/'manifest.json').read_text())
    labels={r['id']:r['items'] for r in json.loads((DATA/'annotations.json').read_text())['receipts']}
    details=[];raw=[]
    for receipt in manifest['receipts']:
        rid=receipt['id'];path=args.images/(rid+'.png')
        if args.download:
            pdf=args.images/(rid+'.pdf')
            if not pdf.exists():subprocess.run(['curl','-fLsS','--retry','2','--max-time','60',receipt['url'],'-o',str(pdf)],check=True)
            if hashlib.sha256(pdf.read_bytes()).hexdigest()!=receipt['pdf_sha256']:raise ValueError('Source hash mismatch: '+rid)
            if not path.exists():subprocess.run(['pdftoppm','-f','1','-singlefile','-scale-to','1800','-png',str(pdf),str(args.images/rid)],check=True)
        started=time.monotonic();error=None
        try:
            result=recognize(path);predicted=[asdict(i) for i in parse_receipt(result['text'])]
        except (ValueError,OSError) as exc:
            result={'text':'','engine':None};predicted=[];error=str(exc)
        expected=labels[rid];matches=pair_items(expected,predicted)
        gold_hit={m['expected_index'] for m in matches};pred_hit={m['prediction_index'] for m in matches}
        detail=dict(id=rid,category=receipt['category'],language=receipt['language'],currency=receipt['currency'],
                    scored=receipt['scored'],engine=result['engine'],ocr_error=error,
                    seconds=round(time.monotonic()-started,3),expected_count=len(expected),predicted_count=len(predicted),
                    tp=len(matches),fp=len(predicted)-len(matches),fn=len(expected)-len(matches),matches=matches,
                    missed_items=[g for i,g in enumerate(expected) if i not in gold_hit],
                    false_positive_lines=[{'line_number':p['line_number'],'price_cents':p['price_cents']} for i,p in enumerate(predicted) if i not in pred_hit])
        details.append(detail);raw.append(dict(id=rid,ocr=result,predictions=predicted))
        print(rid,'scored' if receipt['scored'] else 'unscored',f'TP {detail["tp"]}, FP {detail["fp"]}, FN {detail["fn"]}',flush=True)
    scored=[d for d in details if d['scored']]
    protocol=json.loads((DATA/'protocol.json').read_text())
    current_hash=hashlib.sha256((ROOT/'food_tracker.py').read_bytes()).hexdigest()
    report=dict(source=manifest['source'],source_commit=manifest['commit'],
                evaluation_phase='Pre-tuning exploratory baseline' if current_hash==protocol['parser_sha256'] else 'Post-hoc regression after inspecting public receipt failures; NOT held-out evaluation',
                method=json.loads((DATA/'protocol.json').read_text()),
                evaluated_parser_sha256=hashlib.sha256((ROOT/'food_tracker.py').read_bytes()).hexdigest(),
                scope='Item-and-line-price recovery against AI visual annotations. NOT OCR character accuracy, catalog mapping accuracy, human validation, or household user study.',
                excluded_before_predictions=manifest['exclusions_before_ocr'],
                overall=summarize(scored),retail=summarize([d for d in scored if d['category']=='retail']),
                restaurant=summarize([d for d in scored if d['category']=='restaurant']),
                english=summarize([d for d in scored if d['language']=='English']),
                french=summarize([d for d in scored if d['language']=='French']),details=details)
    out=ROOT/'results/public-receipts-evaluation.json';out.write_text(json.dumps(report,indent=2)+'\n')
    if args.raw_output:args.raw_output.write_text(json.dumps(raw,indent=2)+'\n')
    print(json.dumps({key:report[key] for key in ['overall','retail','restaurant','english','french']},indent=2))

if __name__=='__main__':main()
