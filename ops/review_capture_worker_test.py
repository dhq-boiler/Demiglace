"""Replaying a receipt never sends a screenshot to the model or starts the suite twice."""
import json
import tempfile
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import justice_ai as ai
import justice_runner as runner


def roundtrip(folder, reject):
    root=folder/'suite'
    root.mkdir()
    key='#109 check1'
    row=dict(key=key,label='Note')
    job=dict(available=True,number=109,issue=str(uuid4()),revision=5,sequence=1,requestId=str(uuid4()),
             criteria=[row,dict(key='assessment',label='Assessment')])
    config=dict(versions={job['issue']:[109,5]},sha256=ai.fingerprint(root))
    captures=[dict(key=key,image=dict(masked=True,width=2,height=1,pixels='Qf0='))]
    answers=[]
    locations=[]

    def run(args,cwd,seconds,env,**_):
        path=Path(env['DG_CAPTURE_OUTPUT'])
        assert not path.is_relative_to(root) and not path.exists()
        locations.append(path)
        path.write_text(json.dumps(captures),encoding='utf8')
        return 0,'PASS #109 check1: Synthetic screen\nPASS review scope 109\n'

    def post(body):
        if body['action']=='claim':
            return job
        if body['action']=='check':
            assert 'captures' not in body
            return dict(active=True)
        answers.append(body)
        if len(answers)==1:
            if reject:
                raise runner.CaptureRejected()
            raise InterruptedError()
        return dict(id=body['requestId'])

    with (patch.dict(ai.CATALOG,{109:dict(mode='development',checks=[row])}),
          patch.dict(ai.SUITES,{109:('Synthetic scope',[key])}),patch.object(ai,'PROJECT_REVIEWS',(109,)),
          patch.object(ai,'preflight'),patch.object(ai,'cleanup_review'),patch.object(ai,'run',side_effect=run) as suite,
          patch.object(ai,'codex',return_value={'outcome':'pass','summary':'Checked'}) as model):
        if not reject:
            try:
                runner.once(post,root,config)
            except InterruptedError:
                pass
            else:
                raise AssertionError('No interruption')
            assert (folder/'evidence/pending.json').exists()
        result=runner.once(post,root,config)
        assert result==('inconclusive' if reject else 'pass')
        assert not (folder/'evidence/pending.json').exists()
        assert len(answers)==2 and answers[0]['captures']==dict(synthetic=True,revision=5,sequence=1,items=captures)
        if reject:
            assert 'captures' not in answers[1] and all(f['status']=='inconclusive' for f in answers[1]['findings'])
        else:
            assert answers[0]==answers[1]
        assert len(locations)==1 and not locations[0].exists()
        suite.assert_called_once()
        model.assert_called_once()
        assert not any(x in str(model.call_args) for x in ('pixels','Qf0=','captures.json'))
        assert all(b'Qf0=' not in f.read_bytes() for f in (folder/'evidence').iterdir())


if __name__=='__main__':
    for reject in (False, True):
        with tempfile.TemporaryDirectory() as tmp:
            roundtrip(Path(tmp),reject)
    print('PASS G6 capture only in bound answer, model and text log exclude pixels, same receipt on restart, definitive rejection cannot pass')
