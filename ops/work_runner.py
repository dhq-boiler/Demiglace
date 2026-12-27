"""Run one previously authorised work attempt. Never re-send an uncertain operation."""
import json
from urllib.error import HTTPError
import time
from urllib.request import Request, build_opener, HTTPSHandler, HTTPRedirectHandler, ProxyHandler
from urllib.parse import urlsplit
from uuid import UUID

from work_sandbox import run_work, WorkRejected


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args):
        return None


def work_api(origin,token,tls):
    host=urlsplit(origin)
    if host.scheme!='https' or not host.hostname or host.username or host.path or host.query or host.fragment:
        raise ValueError('Expected an HTTPS origin')
    opener=build_opener(ProxyHandler({}),HTTPSHandler(context=tls),NoRedirect())
    def request(issue,action,**data):
        body=json.dumps(dict(issue=str(UUID(issue)),action=action,**data)).encode()
        req=Request(origin+'/api/integration/work',body,
                    {'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        with opener.open(req,timeout=5) as response:
            return json.load(response)
    return request


def execute(request, planned, sources, argv, *, tokens, yen, self_test):
    """The trusted caller chooses the command and input files, never the text of a ticket."""
    issue=planned['issue']
    active=request(issue,'claim',order=planned['id'],version=planned['version'])
    if active['state']!='active' or active['id']!=planned['id']:
        raise WorkRejected('Unexpected work assignment')
    ref=dict(order=active['id'],version=active['version'])
    poll_at=0
    def cancelled():
        nonlocal poll_at
        now=time.monotonic()
        if now<poll_at:
            return False
        poll_at=now+1
        status=request(issue,'status')
        return (status['id'],status['version'],status['state'])!=(active['id'],active['version'],'active')
    def report(action,**fields):
        try:
            return request(issue,action,**ref,tokens=tokens,yen=yen,**fields)
        except HTTPError as error:
            if error.code in (403,409,413,429):
                latest=request(issue,'status')
                if latest['id']==active['id'] and latest['state']=='stopping':
                    request(issue,'stopped',order=active['id'],version=latest['version'])
            raise
    try:
        files=run_work(active,sources,argv,cancelled)
        if not files:
            raise WorkRejected('No changes')
    except WorkRejected:
        latest=request(issue,'status')
        if latest['id']==active['id']:
            if latest['state']=='stopping':
                request(issue,'stopped',order=active['id'],version=latest['version'])
            elif latest['state']=='active' and latest['version']==active['version']:
                report('fail',reason='sandbox_rejected')
        raise
    return report('submit',files=files,done=len(active['tasks']),selfTest=self_test)

