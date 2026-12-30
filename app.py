"""Local FastAPI interface to the existing exact chemical balancing engine."""
import os
from html import escape
from dataclasses import asdict
from pathlib import Path
from threading import RLock
from time import monotonic
from uuid import uuid4
from decimal import Decimal
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response, JSONResponse
from fastapi import Request
from threading import BoundedSemaphore
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import approval_flow_v9_6 as gate
import balancer_engine_v9_6 as core
import lab_experiment as exp
import lab_batch as batch
import lab_units as units
import repair_settings as settings
import localization as locales

app = FastAPI(title='Chemical Balancer', version='11.1')
ROOT = Path(__file__).resolve().parent
app.mount('/static', StaticFiles(directory=ROOT/'static'), name='static')
_lock = RLock()
_store = {}
TTL = 3600

def put(value):
    with _lock:
        for k in list(_store):
            if monotonic()-_store[k][0]>TTL: del _store[k]
        while len(_store)>=64: del _store[next(iter(_store))]
        key=uuid4().hex
        _store[key]=(monotonic(),value)
        return key

def get(key,kind):
    with _lock:
        record=_store.get(key)
        if not record or monotonic()-record[0]>TTL or record[1]['type']!=kind:
            raise HTTPException(409,'계산 정보가 만료되었습니다. 반응식을 다시 검증하세요.')
        return record[1]

def fail(exc):
    return HTTPException(400,str(exc))

class Inspect(BaseModel):
    equation: str=Field(min_length=1,max_length=2500)
    max_edits: int=Field(default=settings.DEFAULT_EDITS,ge=settings.MIN_EDITS,le=settings.MAX_EDITS,strict=True)
    allow_electron: bool=False

class Decision(BaseModel):
    token: str
    accept: bool

class Stock(BaseModel):
    aqueous: bool=False
    percent: str=''

class Lab(BaseModel):
    token: str
    temperature_c: str='25'
    pressure_atm: str='1'
    solutions: dict[str,Stock]=Field(default_factory=dict)
    cid_choices: dict[str,int]=Field(default_factory=dict)
    live: bool=True

class Amount(BaseModel):
    value: str
    unit: str

class Batch(BaseModel):
    token: str
    reactants: list[Amount]
    measured: list[Amount] | None=None

class Ratio(BaseModel):
    token: str
    reference: str='1'

def public_url():
    return (os.getenv('RENDER_EXTERNAL_URL') or os.getenv('PUBLIC_SITE_URL') or '').rstrip('/')

@app.get('/')
def home():
    return language_page('ko')

def language_page(lang):
    return HTMLResponse(locales.render_page(lang,public_url(),os.getenv('GOOGLE_SITE_VERIFICATION',''),os.getenv('DISABLE_OLLAMA')=='1'))

# Register only the known locale paths; never intercept API or static routes.
for _lang in locales.LANGS:
    if _lang=='ko': continue
    def _endpoint(lang):
        def page(): return language_page(lang)
        return page
    app.add_api_route(locales.LANGS[_lang][1],_endpoint(_lang),methods=['GET'],include_in_schema=False)

@app.get('/robots.txt',response_class=PlainTextResponse,include_in_schema=False)
def robots():
    return 'User-agent: *\nAllow: /\nDisallow: /api/\n'+('Sitemap: '+public_url()+'/sitemap.xml\n' if public_url() else '')

@app.get('/sitemap.xml',include_in_schema=False)
def sitemap():
    if not public_url(): raise HTTPException(503,'Public URL is not configured')
    return Response(locales.sitemap_xml(public_url()),media_type='application/xml')

@app.get('/healthz',include_in_schema=False)
def healthz(): return {'status':'ok'}

_public_slots=BoundedSemaphore(2)
@app.middleware('http')
async def public_guard(request:Request, call_next):
    # A simple resource guard for this small public demo, not a full abuse-prevention system.
    if os.getenv('DISABLE_OLLAMA')!='1' or not request.url.path.startswith('/api/') or request.method!='POST':
        return await call_next(request)
    try: length=int(request.headers.get('content-length','0'))
    except ValueError: return JSONResponse({'detail':'잘못된 요청 길이'},status_code=400)
    if length>65536: return JSONResponse({'detail':'요청이 너무 큽니다.'},status_code=413)
    if not _public_slots.acquire(blocking=False): return JSONResponse({'detail':'서버가 사용 중입니다. 잠시 후 다시 시도하세요.'},status_code=503)
    try: return await call_next(request)
    finally: _public_slots.release()

@app.get('/api/settings')
def config(): return {'min_edits':settings.MIN_EDITS,'max_edits':settings.MAX_EDITS,'default_edits':settings.DEFAULT_EDITS}

def with_phases(review):
    # Keep explicit original phase labels for unique species, even if moved.
    labels={}
    for (_,formula),phase in exp._explicit_phases(review.original).items():
        labels.setdefault(formula,set()).add(phase)
    codes={'solid':'s','liquid':'l','gas':'g','aqueous':'aq'}
    sol=review.assessment.balanced
    def side(seq):
        return ' + '.join(s.formula+('('+codes[next(iter(labels[s.formula]))]+')' if len(labels.get(s.formula,()))==1 else '') for s in seq)
    return side(sol.left)+' -> '+side(sol.right)

def review_payload(review,token):
    a=review.assessment; s=a.balanced; partial=a.partial_solution
    data={'token':token,'kind':review.kind,'status':a.status,'reason':review.reason,'changes':list(review.changes),'original':review.original,'proposal':with_phases(review) if s else '', 'balanced':s.formatted if s else '', 'coefficients':s.coefficients if s else [],'verification':core.validation_lines(s) if s else [],'partial':partial.formatted if partial else '', 'partial_coefficients':partial.coefficients if partial else [],'complete_search':a.complete_search}
    if s:
        phases=exp._explicit_phases(data['proposal'])
        data['reactants']=[{'formula':x.formula,'charge':x.charge,'aqueous':phases.get(('반응물',x.formula))=='aqueous' or x.formula=='H2O2','explicit_aq':phases.get(('반응물',x.formula))=='aqueous'} for x in s.left]
    return data

@app.post('/api/inspect')
def inspect(q:Inspect):
    try:
        review=gate.inspect_equation(q.equation,max_edits=q.max_edits,allow_electron=q.allow_electron)
        token=put({'type':'review','review':review,'approved':review.kind=='original'})
        return review_payload(review,token)
    except ValueError as exc: raise fail(exc) from exc

@app.post('/api/decision')
def decision(q:Decision):
    rec=get(q.token,'review'); review=rec['review']
    if review.kind!='consent': raise HTTPException(409,'동의가 필요한 수정안이 아닙니다.')
    if not q.accept: return {'accepted':False,'reason':gate.rejection_reason(review)}
    # Issue a fresh approval token, tied to the exact verified solution.
    token=put({'type':'review','review':review,'approved':True})
    return {'accepted':True,**review_payload(review,token)}

def row_payload(row):
    return {**asdict(row),'units':batch.available_units(row),'default_unit':batch.default_unit(row)}

@app.post('/api/lab')
def laboratory(q:Lab):
    record=get(q.token,'review'); review=record['review']
    if not record['approved'] or review.assessment.balanced is None: raise HTTPException(409,'검증된 원본 또는 승인된 수정안만 계산할 수 있습니다.')
    sol=review.assessment.balanced
    try:
        data=exp.calculate(sol,with_phases(review) if review.kind=='consent' else review.original,temperature_c=q.temperature_c,pressure_atm=q.pressure_atm,solutions={k:v.model_dump() for k,v in q.solutions.items()},cid_choices=q.cid_choices,live=q.live)
        token=put({'type':'lab','solution':sol,'rows':data.rows})
        return {'token':token,'balanced':data.balanced,'rows':[row_payload(r) for r in data.rows],'ratio_complete':data.ratio_complete,'notices':data.notices}
    except ValueError as exc: raise fail(exc) from exc

@app.post('/api/ratio')
def ratio(q:Ratio):
    rows=get(q.token,'lab')['rows']
    try:
        labels,_,base=exp.scaled_ratios(rows,q.reference)
        return {'labels':[exp.display_ratio_with_converted_unit(x,r.basis_unit) for x,r in zip(labels,rows)],'base':base}
    except ValueError as exc: raise fail(exc) from exc

@app.post('/api/batch')
def calculate_batch(q:Batch):
    rec=get(q.token,'lab'); rows=rec['rows']; sol=rec['solution']
    try:
        out=batch.calculate(sol,rows,[(x.value,x.unit) for x in q.reactants],None if q.measured is None else [(x.value,x.unit) for x in q.measured])
        n=len(sol.left)
        return {'extent':batch.show_mol(out.extent),'limiting':[rows[i].formula for i in out.limiting_indices], 'reactants':[{'formula':r.formula,'input':batch.show_amount(r,a),'consumed':batch.show_amount(r,b),'remaining':batch.show_amount(r,c)} for r,a,b,c in zip(rows[:n],out.inputs,out.consumed,out.remaining)],'products':[{'formula':r.formula,'theory':batch.show_amount(r,a),'theory_mol':batch.show_mol(a),'measured':batch.show_amount(r,b),'yield_percent':None if y is None else units.format_number(units.fraction_decimal(y))} for r,a,b,y in zip(rows[n:],out.products,out.measured,out.yields)]}
    except ValueError as exc: raise fail(exc) from exc

import tutor

@app.get('/api/tutor')
def tutor_mode():
    return {'mode':tutor.provider()}

@app.post('/api/tutor')
def tutor_answer(q:tutor.Question):
    return tutor.ask(q)
