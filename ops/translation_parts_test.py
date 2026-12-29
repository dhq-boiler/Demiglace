"""Offline contract for ordered translation of multiple fields or chapters."""
import json
from pathlib import Path
from unittest.mock import patch
from translation_agent import translate

def main():
    task=dict(available=True,requestId='synthetic-request',language='en',originals=['件名','## 要件'])
    answer=["Title","## Requirements"]
    def model(args,**options):
        prompt=options["input"].decode()
        assert 'synthetic-request' not in prompt and '## 要件' in prompt
        assert 'requirement IDs' in prompt and 'issue for 課題' in prompt
        assert json.loads(prompt.splitlines()[-1])==dict(target='en',original=task['originals'])
        assert '--sandbox' in args and 'read-only' in args and 'web_search="disabled"' in args
        schema=json.loads(Path(args[args.index("--output-schema")+1]).read_text("utf8"))
        assert schema['properties']['translation']['maxItems']==len(task['originals'])
        Path(args[args.index("-o")+1]).write_text(json.dumps(dict(translation=answer)),encoding="utf8")
    with patch("translation_agent.subprocess.run",side_effect=model):
        assert translate(task,'mock')==dict(language='en',requestId='synthetic-request',translations=answer)
        answer.pop()
        try:translate(task,'mock')
        except ValueError:pass
        else:raise AssertionError("accepted missing fields")
    print('PASS model input isolation, order and rejection of incomplete translation')

if __name__=='__main__':main()
