import base64
import http.client
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from food_tracker import parse_receipt
from ocr import group_fragments
from server import TrackerServer

class ExtendedParserTests(unittest.TestCase):
    def test_split_price_and_service_fee_regression(self):
        items=parse_receipt('SHOP\nCHK BRST\n7.99\nSERVICE FEE 0.30\nTOTAL\n8.29')
        self.assertEqual([(i.line_number,i.description,i.price_cents) for i in items],[(2,'CHK BRST',799)])
    def test_split_quantity_and_tax_suffix(self):
        items=parse_receipt('2 x EGGS\n$6.20 F\nTOTAL 6.20')
        self.assertEqual([(i.description,i.quantity,i.price_cents) for i in items],[('EGGS',2,620)])
    def test_ocr_columns_are_grouped_by_geometry(self):
        fragments=[dict(text='3.79',x=.8,y=.8,height=.04),dict(text='EGGS',x=.1,y=.7,height=.04),dict(text='MILK',x=.1,y=.801,height=.04),dict(text='3.19',x=.8,y=.701,height=.04)]
        self.assertEqual(group_fragments(fragments),'MILK 3.79\nEGGS 3.19')

class WebTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.db=Path(self.folder.name)/'inventory.sqlite3'
        self.server=TrackerServer(('127.0.0.1',0),self.db)
        self.worker=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.worker.start()
        self.token=self.server.token
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.worker.join();self.folder.cleanup()
    def request(self,path,payload=None,headers=None):
        conn=http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=10)
        h={'Content-Type':'application/json','X-Tracker-Token':self.token};h.update(headers or {})
        conn.request('GET' if payload is None else 'POST',path,body=None if payload is None else json.dumps(payload),headers=h)
        response=conn.getresponse();body=response.read()
        result=json.loads(body) if response.getheader('Content-Type').startswith('application/json') else body
        conn.close();return response.status,result
    def draft(self,text='MILK 3.49\nEGGS 3.19\nTOTAL 6.68'):
        status,data=self.request('/api/preview',{'text':text,'source':'test fixture'})
        self.assertEqual(status,200)
        rows=[dict(name=r['name'],raw_description=r['description'],quantity=r['quantity'],price_cents=r['price_cents'],line_number=r['line_number'],use_by=None) for r in data['items']]
        return {'draft_id':data['draft_id'],'items':rows}
    def test_home_session_and_preview_without_persistence(self):
        self.assertEqual(self.request('/')[0],200)
        self.assertEqual(self.request('/api/session')[1]['token'],self.token)
        self.assertEqual(len(self.draft()['items']),2)
        self.assertFalse(self.db.exists())
    def test_review_import_search_edit_status_restore(self):
        draft=self.draft();draft['items']=draft['items'][:1]
        draft['items'][0].update(name='Whole milk',use_by='2026-12-12')
        status,saved=self.request('/api/import',draft)
        self.assertEqual((status,saved['saved']),(200,1))
        item=self.request('/api/items?q=milk')[1]['items'][0]
        self.assertEqual((item['name'],item['use_by'],item['line_price_cents']),('Whole milk','2026-12-12',349))
        self.assertEqual(self.request('/api/update',{'id':item['id'],'status':'used'})[0],200)
        self.assertEqual(self.request('/api/items')[1]['items'],[])
        self.assertEqual(self.request('/api/items?all=1')[1]['items'][0]['status'],'used')
        self.assertEqual(self.request('/api/update',{'id':item['id'],'status':'active','clear_date':True})[0],200)
        self.assertIsNone(self.request('/api/items')[1]['items'][0]['use_by'])
    def test_duplicate_receipt_after_new_preview_is_rejected(self):
        self.assertEqual(self.request('/api/import',self.draft())[0],200)
        code,result=self.request('/api/import',self.draft(' milk  3.49\nEGGS 3.19\nTOTAL 6.68 '))
        self.assertEqual(code,400);self.assertIn('already saved',result['error'])
        self.assertEqual(len(self.request('/api/items')[1]['items']),2)
    def test_invalid_second_row_rolls_back_entire_import(self):
        draft=self.draft();draft['items'][1]['use_by']='2026-02-30'
        self.assertEqual(self.request('/api/import',draft)[0],400)
        self.assertEqual(self.request('/api/items')[1]['items'],[])
        draft['items'][1]['use_by']=None
        self.assertEqual(self.request('/api/import',draft)[0],200)
    def test_manual_item_and_reject_empty_import(self):
        draft=self.draft('NO PRICED ROWS')
        self.assertEqual(self.request('/api/import',draft)[0],400)
        draft['items']=[dict(name='Tofu',quantity=1,price_cents=299,line_number=0,use_by=None)]
        self.assertEqual(self.request('/api/import',draft)[0],200)
    def test_expired_draft_and_invalid_quantity(self):
        self.assertEqual(self.request('/api/import',{'draft_id':'missing','items':[]})[0],400)
        draft=self.draft();draft['items'][0]['quantity']=1.2
        self.assertEqual(self.request('/api/import',draft)[0],400)
    def test_local_host_origin_and_token_checks(self):
        self.assertEqual(self.request('/api/session',headers={'Host':'evil.example'})[0],403)
        self.assertEqual(self.request('/api/preview',{'text':'MILK 3.49'},headers={'Origin':'http://evil.example'})[0],403)
        self.assertEqual(self.request('/api/preview',{'text':'MILK 3.49'},headers={'X-Tracker-Token':'wrong'})[0],403)
    def test_ocr_endpoint_deletes_upload_after_recognition(self):
        paths=[]
        def recognize(path):
            self.assertEqual(path.read_bytes(),b'image bytes');paths.append(path)
            return dict(text='MILK 3.49',engine='mock for HTTP lifecycle test',fragments=[])
        with patch('server.recognize',recognize):
            status,result=self.request('/api/ocr',{'image':base64.b64encode(b'image bytes').decode()})
        self.assertEqual(status,200);self.assertEqual(result['text'],'MILK 3.49');self.assertFalse(paths[0].exists())
    def test_invalid_upload_and_unknown_endpoint(self):
        self.assertEqual(self.request('/api/ocr',{'image':'not base64!'})[0],400)
        self.assertEqual(self.request('/api/unknown',{})[0],404)

class RealLayoutRegressionTests(unittest.TestCase):
    def test_barcode_price_after_description_and_package_size(self):
        rows=parse_receipt('SANDWICH 8.50Z\n12345678901 4.99\nRETURN VALUE 4.99')
        self.assertEqual([(r.description,r.price_cents) for r in rows],[('SANDWICH 8.50Z',499)])
    def test_multichar_tax_codes_and_currency(self):
        rows=parse_receipt('BREAD £2.50 GC\nTOFU €3.20 FP\nJUICE $ 1.99 SALE')
        self.assertEqual([r.price_cents for r in rows],[250,320,199])
    def test_weighted_line_total_uses_preceding_name(self):
        rows=parse_receipt('BERRY MIX\n0.78 lb $8.99 /lb $7.01 F\nHOT BAR\n0.94 lb $9.99 /lb $9.39 T')
        self.assertEqual([(r.description,r.price_cents) for r in rows],[('BERRY MIX',701),('HOT BAR',939)])
    def test_payment_variants_and_tax_amounts_are_excluded(self):
        text='BREAD 2.50\n** Purchase ** $ 2.50\nNet Sales: 2.50\n5% GST 0.12\nVAT RATE TAX 0.12\nCurrent Total 2.62\nSHOPPING BAG FEE 0.10\nCA REDMP VAL 0.05'
        self.assertEqual([r.description for r in parse_receipt(text)],['BREAD'])
    def test_price_already_present_does_not_swallow_standalone_amount(self):
        rows=parse_receipt('MILK 3.49\n1.00')
        self.assertEqual([(r.description,r.price_cents) for r in rows],[('MILK',349)])


if __name__=='__main__':
    unittest.main()
