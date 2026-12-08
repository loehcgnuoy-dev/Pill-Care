"""V9.7 deterministic tests; no network or external services."""
from __future__ import annotations
import argparse
from pathlib import Path
from ocr_document_v9_7 import parse_clova, parse_file


def payload(words):
    fields=[]
    for text,x,y,w,h in words:
        fields.append({'inferText':text,'inferConfidence':.99,'boundingPoly':{'vertices':[
            {'x':x,'y':y},{'x':x+w,'y':y},{'x':x+w,'y':y+h},{'x':x,'y':y+h}]}})
    return {'images':[{'inferResult':'SUCCESS','fields':fields}]}


def run():
    cases={
        'prescription': [('처',50,10,20,16),('방',73,10,20,16),('전',96,10,20,16),
                         ('처방의약품',50,75,100,13),('1회투약량',300,75,80,13)],
        'medicine_bag': [('조제약(복약안내)',50,10,150,18),
                         ('약제비',400,10,65,16),('계산서',470,10,65,16),
                         ('총수납금액',420,140,85,14)],
        'packaging': [('전문의약품',20,10,90,15),('원료약품및그분량',20,110,190,20),
                      ('유효성분',20,140,90,14)],
        'unknown': [('사과',50,50,90,16),('오늘의날씨',50,110,150,16)],
        'mixed': [('처방전',50,10,80,18),('처방의약품',50,50,110,16),
                  ('원료약품및그분량',50,110,180,18),('유효성분',50,150,80,14)]
    }
    for expected, rows in cases.items():
        result=parse_clova(payload(rows))
        found=result['document_type']
        assert found==expected,(expected,found,result['classification'])
        assert result['document_type']==result['detected_type']
        assert result['classification']['score_type']=='rule_weights_not_probabilities'
        if expected in ('unknown','mixed'):
            assert not result['medications']
            assert result['classification_requires_review']
        print('PASS synthetic', expected, 'scores',result['document_type_scores'])
    doc=payload([('처방전발행기관',50,30,130,18),('복약안내',50,50,70,18),('조제약',50,70,60,18)])
    parsed=parse_clova(doc)
    assert parsed['document_type']=='medicine_bag',parsed['classification']
    print('PASS bag label not mistaken for prescription title')
    all_evidence=parsed['classification']['evidence']
    assert all(all('source_field_ids' in signal for signal in signals) for signals in all_evidence.values())


def real_tests(folder:Path):
    cases=[('279981_1_ocr.json','prescription'),
           ('153242_87538_616_ocr.json','medicine_bag'),
           ('medicine_00016_ocr.json','packaging'),
           ('medicine_00017_ocr.json','packaging'),
           ('medicine_00021_ocr.json','packaging')]
    for name, expected in cases:
        file=folder/name
        if not file.exists():
            print('SKIP optional sample',name)
            continue
        actual=parse_file(file)
        assert actual['document_type']==expected,(name,actual['classification'])
        assert actual['field_count']>0
        print('PASS real',name,actual['document_type'],len(actual['medications']))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--samples',type=Path,default=Path(__file__).resolve().parent)
    opt=parser.parse_args()
    run()
    real_tests(opt.samples)
    print('V9.7 PASS')
