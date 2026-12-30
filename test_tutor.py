import os
from unittest.mock import patch
from fastapi.testclient import TestClient
from app import app
import tutor
c=TestClient(app)
with patch.dict(os.environ,CLOUDFLARE_ACCOUNT_ID='a'*32,CLOUDFLARE_API_TOKEN='',TUTOR_LOCAL='0'):
    assert c.post('/api/tutor',json={'text':'Fe + O2 -> Fe2O3'}).json()['result']['balanced']=='4Fe + 3O2 → 2Fe2O3'
    assert not tutor.verify('Fe -> O2')
with patch.dict(os.environ,CLOUDFLARE_ACCOUNT_ID='a'*32,CLOUDFLARE_API_TOKEN='mock',TUTOR_LOCAL='0'),patch.object(tutor,'complete',return_value=('H2 + O2 -> H2O','ok')) as model:
    for i in range(2):
        assert c.post('/api/tutor',json={'text':'water'}).json()['result']
    assert model.call_count==1
    assert c.post('/api/tutor',json={'text':'water','image':'bad'}).status_code==400
    model.return_value=('Fe -> O2','bad')
    assert not c.post('/api/tutor',json={'text':'invalid'}).json()['result']
    model.side_effect=ValueError()
    assert c.post('/api/tutor',json={'text':'error'}).status_code==503
print('Tutor OK')
import httpx
with patch.dict(os.environ,CLOUDFLARE_ACCOUNT_ID='b'*32,CLOUDFLARE_API_TOKEN='private-test',TUTOR_LOCAL='0'),patch.object(tutor.httpx,'post') as post:
    assert c.get('/api/tutor').json()=={'mode':'cloudflare'}
    post.return_value=httpx.Response(200,request=httpx.Request('POST','https://example.org'),json={'choices':[{'message':{'content':'{"answer":"ok","equation":"Fe + O2 -> Fe2O3"}'}}]})
    res=c.post('/api/tutor',json={'image':'data:image/jpeg;base64,/9j/'} )
    assert res.json()['result']['balanced']=='4Fe + 3O2 → 2Fe2O3' and 'private-test' not in res.text
    assert post.call_args.args[0].startswith('https://api.cloudflare.com/')
    assert post.call_args.kwargs['json']['messages'][1]['content'][1]['type']=='image_url'
    post.return_value=httpx.Response(429)
    assert c.post('/api/tutor',json={'text':'quota'}).status_code==429
print('Cloudflare mock OK')
