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
        answer[:]=['名前🌐'*22000,'a'*64001]
        assert translate(task,'mock')['translations']==answer
        reply=dict(language='en',requestId=task['requestId'],translations=answer)
        answer[1]+='x'*(2*1024*1024-len(json.dumps(reply,ensure_ascii=False,separators=(",",":")).encode()))
        assert translate(task,'mock')==reply
        answer[1]+='x'
        try:translate(task,'mock')
        except ValueError:pass
        else:raise AssertionError("accepted an oversized public request")
        answer[:]=['Title','  ']
        try:translate(task,'mock')
        except ValueError:pass
        else:raise AssertionError("accepted a blank chapter")
        answer.pop()
        try:translate(task,'mock')
        except ValueError:pass
        else:raise AssertionError("accepted missing fields")
    print('PASS model input isolation, order and rejection of incomplete translation')
    print('PASS #165 G1-G2 long Unicode translations and 2 MiB UTF-8 request boundary')

if __name__=='__main__':main()
