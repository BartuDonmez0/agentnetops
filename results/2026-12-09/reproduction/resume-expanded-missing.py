"""Yalnız eksik vakaları aynı toplam bütçe içinde sürdür; ham sonuçları değiştirme."""
import hashlib
import json
from pathlib import Path
from urllib.parse import urlparse
from agentnetops.config import load_settings
from agentnetops.experiments import adversarial as a
from agentnetops.experiments.analysis import analyze_rows, to_markdown

s=load_settings();root=s.state_dir/'runs'/'expanded-20261209'
p=json.loads((root/'protocol.json').read_text())
m=json.loads((root/'manifest.json').read_text())
assert s.llm_model==p['model']=='gemini-3.5-flash-lite'
assert urlparse(s.llm_base_url).hostname=='generativelanguage.googleapis.com'
for name,digest in p['source_sha256'].items():
    assert hashlib.sha256(Path(name).read_bytes()).hexdigest()==digest,'Source changed'
cap=p['call_cap'];used=m['calls_made'];assert used<=cap
key=lambda r:(r['case_id'],r['condition'],r['rep'])
rows=[];sources=[];resumes=[]
quota_stop=any(b['stop_status'] in {'quota_exceeded','budget_exceeded'} for b in m['batches'])
(root/'resume-amendment.json').write_text(json.dumps({'prior_calls':used,'call_cap':cap,
    'rule':'Only not_run keys, no reruns of successes, parse errors or timeouts; unchanged model/timeout/source.',
    'quota_or_budget_stop':quota_stop},indent=2)+'\n')
for index,families in enumerate(p['families_by_batch'],1):
    source=root/f'batch-{index}.jsonl';sources.append(source)
    batch_rows=[json.loads(line) for line in source.read_text().splitlines()]
    pending={key(row) for row in batch_rows if row['status']=='not_run'}
    meta=json.loads(source.with_suffix('.meta.json').read_text())
    if pending and used<cap and not quota_stop:
        output=root/f'batch-{index}-resume.jsonl'
        a.run(s,output,reps=1,max_calls=min(100,meta['calls_made']+cap-used),
              max_output_tokens=512,timeout_s=60,execute=True,topology_seed=1,
              min_request_interval_s=5,families=families,transient_retries=2,retry_backoff_s=2,
              suite='expanded-v1',resume_from=source)
        resumed=[json.loads(line) for line in output.read_text().splitlines()]
        assert {key(row) for row in resumed}==pending
        assert len(resumed)==len(pending)
        replacements={key(row):row for row in resumed}
        batch_rows=[replacements.get(key(row),row) for row in batch_rows]
        newmeta=json.loads(output.with_suffix('.meta.json').read_text())
        used+=newmeta['calls_made'];assert used<=cap
        quota_stop=newmeta.get('stop_status') in {'quota_exceeded','budget_exceeded'}
        sources.append(output)
        resumes.append({'batch':index,'calls_made':newmeta['calls_made'],'stop_status':newmeta.get('stop_status')})
        (root/'resume-progress.json').write_text(json.dumps({'calls_made':used,'call_cap':cap,'resumes':resumes},indent=2)+'\n')
    rows.extend(batch_rows)
assert len(rows)==144 and len({key(row) for row in rows})==144
out=root/'combined-final.jsonl';assert not out.exists()
out.write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows))
report=analyze_rows(rows)
(root/'final-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
(root/'final-report.md').write_text(to_markdown(report))
manifest={'calls_made':used,'call_cap':cap,'planned_rows':144,'written_rows':144,
          'not_run':sum(row['status']=='not_run' for row in rows),'initial_calls_made':m['calls_made'],
          'resumes':resumes,'source_files_sha256':{x.name:hashlib.sha256(x.read_bytes()).hexdigest() for x in sources}}
(root/'final-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(manifest),flush=True)
