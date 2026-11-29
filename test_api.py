"""End-to-end API contract tests with deterministic offline property data."""
from fastapi.testclient import TestClient
from app import app
c=TestClient(app)

def post(path, data, code=200):
    r=c.post('/api/'+path,json=data)
    assert r.status_code==code,(r.status_code,r.text)
    return r.json()

assert c.get('/').status_code==200
assert c.get('/static/app.js').status_code==200
assert c.get('/docs').status_code==200
for i in range(21):
    r=post('inspect',{'equation':'H2 + O2 -> H2O','max_edits':i})
    assert r['coefficients']==[2,1,2]
for n in (-1,21,1.5):post('inspect',{'equation':'H2 + O2 -> H2O','max_edits':n},422)
r=post('inspect',{'equation':'CaCO3(s) -> CaO(s) + CO2(g)','max_edits':0})
a=post('lab',{'token':r['token'],'live':False})
b=post('batch',{'token':a['token'],'reactants':[{'value':'100.086','unit':'g'}],'measured':[{'value':'0.8','unit':'mol'},{'value':'','unit':'mol'}]})
assert b['limiting']==['CaCO3'] and b['products'][0]['yield_percent']=='80'
r=post('inspect',{'equation':'CO2 + H2O + O2 -> C6H12O6 + CO'})
assert r['kind']=='consent'
post('lab',{'token':r['token'],'live':False},409)
assert not post('decision',{'token':r['token'],'accept':False})['accepted']
r=post('decision',{'token':r['token'],'accept':True})
a=post('lab',{'token':r['token'],'live':False})
b=post('ratio',{'token':a['token'],'reference':'2'})
assert '2' in b['labels']
r=post('inspect',{'equation':'CaCO3(s) + HCl(aq) -> CaCl2(aq) + H2O(l) + CO2(g)'})
a=post('lab',{'token':r['token'],'live':False,'solutions':{'HCl':{'aqueous':True,'percent':'10'}}})
assert 'mL' in a['rows'][1]['units']
assert a['rows'][2]['units']==['mol']
post('lab',{'token':'expired','live':False},409)
print('FASTAPI contract tests passed')
