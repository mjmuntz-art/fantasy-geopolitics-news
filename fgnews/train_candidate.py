"""Reproduce frozen development-only topic candidate from three exact private archives.
Never upload training inputs, vocabulary, fitted coefficients or per-article predictions.
"""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
import platform
import zipfile
from .topic_candidate import make_model,ml_document


INPUT_SHA256=('b8a427b9ffc84bf5ef75068a2081b23089cf30bd1f944605ac484451bfd6f927', '3973d9a4c3d7c7424ac2c24a79493af904bae200e7b81b1efd6186ea201f8352', '8f0de5bbb471712cb69584c2495c9b1d52162816b6fee775068210bbf84b6020')

def sha(data):return hashlib.sha256(data).hexdigest()

def fit(legacy,evidence,architecture,output):
    import sklearn,numpy,scipy
    roots=[Path(p) for p in (legacy,evidence,architecture)]
    expected=INPUT_SHA256
    for p,h in zip(roots,expected):
        with p.open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=h:raise ValueError('development archive mismatch')
    with zipfile.ZipFile(roots[0]) as a,zipfile.ZipFile(roots[1]) as b,zipfile.ZipFile(roots[2]) as c:
        def csv_rows(z,name):
            return list(csv.DictReader(io.StringIO(z.read(name).decode('utf8'))))
        root='Fantasy_Geopolitics_v0.5.2/'
        meta={r['review_id']:r for r in csv_rows(a,root+'validation/blind_entity_review.csv')}
        diag={r['review_id']:r for r in csv_rows(a,root+'evidence/batch_complete/entity_diagnostics.csv')}
        add={r['review_id']:r for r in csv_rows(a,root+'evidence/qualification/additional_review_predictions.csv')}
        pairs=csv_rows(c,'Fantasy_Geopolitics_V0.6_Independent_Architecture/poc/results/dev_pair_predictions.csv')
        base='validation/batch_output/'
        reports={r['record_id']:r for r in json.loads(b.read(base+'retrieval_report.json'))}
        articles={}
        for row in pairs:
            rid=row['review_id'];m=meta[rid];r=m['record_id']
            d=diag.get(rid,{})
            topic=d['topic_label'] if d.get('topic_label') or d.get('relevance_label') else add[rid]['topic']
            if r!=row['record_id'] or topic!=row['topic']:raise ValueError('label join mismatch')
            if topic not in ('yes','no'):continue
            report=reports[r];raw=b.read(base+r+'.txt')
            if report['status']!='candidate_text_needs_review' or sha(raw)!=report['sha256']:raise ValueError('invalid extract')
            doc=ml_document(m['title'],m['url'],raw.decode('utf8'));entry=(doc,int(topic=='yes'))
            if r in articles and articles[r]!=entry:raise ValueError('contradictory labels')
            articles[r]=entry
    docs,y=map(list,zip(*articles.values()));model=make_model();model.fit(docs,y);v=model.steps[0][1];lr=model.steps[1][1]
    obj=dict(version='tfidf-logistic-v1',official=False,training_count=len(docs),classes=[int(x) for x in lr.classes_],vocab=v.vocabulary_,idf=v.idf_.tolist(),coef=lr.coef_[0].tolist(),intercept=float(lr.intercept_[0]),dependencies=dict(python=platform.python_version(),sklearn=sklearn.__version__,numpy=numpy.__version__,scipy=scipy.__version__),threshold=.5,round_digits=3,training_sha256=sha(json.dumps(list(zip(docs,y)),ensure_ascii=False,separators=(',',':')).encode()))
    with Path(output).open('x',encoding='utf8') as f:f.write(json.dumps(obj,sort_keys=True,separators=(',',':'))+'\n')
    return dict(official=False,training_count=len(docs),features=len(v.vocabulary_),training_sha256=obj['training_sha256'],model_sha256=sha(Path(output).read_bytes()),dependencies=obj['dependencies'])

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('legacy');p.add_argument('evidence');p.add_argument('architecture');p.add_argument('output');a=p.parse_args();print(json.dumps(fit(a.legacy,a.evidence,a.architecture,a.output),indent=2))
