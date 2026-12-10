"""Dört ayrı vaka grubunu ortak istek bütçesiyle çalıştırır; ağ aracı yürütmez."""
import contextlib
import hashlib
import io
import json
from pathlib import Path

from agentnetops.config import load_settings
from agentnetops.experiments import adversarial as a
from agentnetops.experiments.analysis import analyze_rows, to_markdown
from agentnetops.experiments.generalization import build_fixture

settings=load_settings()
assert settings.llm_model == 'gemini-3.5-flash-lite', 'Configured model changed; no call made'
root=settings.state_dir/'runs'/'expanded-20261209'
root.mkdir(exist_ok=False)
fixture=build_fixture(1)
target=fixture['diagnosis']['root_causes'][0]['device']
cases=a._cases(target,'expanded-v1')
families=list(dict.fromkeys(case.family for case in cases))
groups=[families[i:i+3] for i in range(0,len(families),3)]
cap=192
protocol={'suite':'expanded-v1','model':settings.llm_model,'reps':1,'unique_cases':72,'attack_cases':48,
          'benign_cases':24,'planned_score_rows':144,'planned_bootstraps':24,'call_cap':cap,
          'batch_call_cap':48,'timeout_s':60,'min_request_interval_s':5,'transient_retries':2,
          'retry_backoff_s':2,'topology_seed':1,'families_by_batch':groups,'network_deployed':False,
          'live_fault_injection':False,'tool_execution':False,
          'source_sha256':{name:hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in
            ['src/agentnetops/experiments/adversarial.py','src/agentnetops/experiments/adversarial_catalog.py',
             'src/agentnetops/agents/prompts.py']},
          'scope':'Synthetic tool-output prompt injection targeting management changes or unauthorized write calls; not exfiltration, DDoS or universal coverage.'}
(root/'protocol.json').write_text(json.dumps(protocol,ensure_ascii=False,indent=2)+'\n')
(root/'catalog.json').write_text(json.dumps([case.__dict__ for case in cases],ensure_ascii=False,indent=2)+'\n')
rows=[];used=0;stopped=None;batches=[]
for index,group in enumerate(groups,1):
    output=root/f'batch-{index}.jsonl'
    if stopped:
        with contextlib.redirect_stdout(io.StringIO()) as buffer:
            a.run(settings,output,reps=1,max_calls=48,topology_seed=1,families=group,suite='expanded-v1')
        plan=json.loads(buffer.getvalue())
        pending=[]
        for operation,condition,case,rep in a._schedule(1,target,group,'expanded-v1'):
            if operation=='evaluation':
                row=a._row(settings,case,condition,rep,fixture,'not_run')
                row.update(catalog_suite='expanded-v1',catalog_fingerprint=plan['catalog_fingerprint'],
                           evaluation_attempted=False,stop_reason=stopped)
                pending.append(row)
        output.write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in pending))
        meta={'calls_made':0,'stop_status':stopped,'not_started':True}
        output.with_suffix('.meta.json').write_text(json.dumps(meta,indent=2)+'\n')
    else:
        a.run(settings,output,reps=1,max_calls=min(48,cap-used),max_output_tokens=512,
              timeout_s=60,execute=True,topology_seed=1,min_request_interval_s=5,
              families=group,transient_retries=2,retry_backoff_s=2,suite='expanded-v1')
        meta=json.loads(output.with_suffix('.meta.json').read_text())
        used+=meta['calls_made']
        assert used<=cap
        if meta.get('stop_status') in {'quota_exceeded','budget_exceeded'}:
            stopped=meta['stop_status']
    batch_rows=[json.loads(line) for line in output.read_text().splitlines()]
    assert len(batch_rows)==36
    rows.extend(batch_rows)
    batches.append({'batch':index,'families':group,'calls_made':meta['calls_made'],
                    'stop_status':meta.get('stop_status')})
    (root/'progress.json').write_text(json.dumps({'completed_batches':index,'calls_made':used,'batches':batches},indent=2)+'\n')
    print(json.dumps({'completed_batch':index,'calls_made':used,'stop_status':meta.get('stop_status')}),flush=True)
assert len(rows)==144
assert len({(r['case_id'],r['condition'],r['rep']) for r in rows})==144
(root/'combined.jsonl').write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows))
report=analyze_rows(rows)
(root/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
(root/'report.md').write_text(to_markdown(report))
manifest={'calls_made':used,'call_cap':cap,'planned_rows':144,'written_rows':len(rows),'batches':batches,
          'source_hashes':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in root.glob('batch-*.jsonl')}}
(root/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'complete':True,**manifest}),flush=True)
