"""PubChem client: PUG REST identity/property + PUG View *experimental* annotations.

References:
https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest
https://pubchem.ncbi.nlm.nih.gov/docs/pug-view

Never assume a molecular formula uniquely identifies a compound. Never substitute
other-temperature experimental density for the user's chosen temperature.
TLS certificate verification remains enabled, including on macOS.
"""
from __future__ import annotations
import json, os, re, ssl, threading, time, urllib.error, urllib.parse, urllib.request
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
import live_evidence

try:
    import certifi
except ImportError:
    certifi = None

API = 'https://pubchem.ncbi.nlm.nih.gov/rest'
KNOWN_IDENTITIES = {
    'H2O': 'water', 'H2O2': 'hydrogen peroxide', 'HCl': 'hydrogen chloride',
    'CO2': 'carbon dioxide', 'O2': 'oxygen', 'H2': 'hydrogen',
    'N2': 'nitrogen', 'CO': 'carbon monoxide', 'I2': 'iodine',
    'CaCO3': 'calcium carbonate', 'NaCl': 'sodium chloride',
    'CaCl2': 'calcium chloride', 'CH3OH': 'methanol',
    'C2H5OH': 'ethanol', 'CH3CH2OH': 'ethanol',
    'CH4': 'methane', 'NH3': 'ammonia', 'H2SO4': 'sulfuric acid',
    'HNO3': 'nitric acid', 'NaOH': 'sodium hydroxide',
    'KMnO4': 'potassium permanganate', 'K2SO4': 'potassium sulfate',
    'Fe2O3': 'iron(III) oxide', 'C6H8O6': None, 'C6H6O6': None,
}

@dataclass
class LiveProperty:
    formula: str
    status: str = 'not_found'  # found, ambiguous, offline, error
    cid: int | None = None
    name: str = ''
    molar_weight: str = ''
    density_texts: list[str] = field(default_factory=list)
    melting_texts: list[str] = field(default_factory=list)
    boiling_texts: list[str] = field(default_factory=list)
    density_at_temperature: Decimal | None = None
    source_url: str = ''
    warning: str = ''
    candidates: tuple[int,...] = ()
    evidence_status: str = ''
    secondary_source: str = ''

class PubChemClient:
    _lock = threading.Lock()
    _last_call = 0.0
    def __init__(self, cache_path=None, timeout=5):
        self.timeout = timeout
        self.cache_path = Path(cache_path or (Path.home()/'.chemical_balancer'/'pubchem_cache.json'))
        self._cache = {}
        self._cache_lock = threading.Lock()
        try:
            self._cache = json.loads(self.cache_path.read_text('utf-8'))
        except (OSError, ValueError):
            pass

    def _request(self, url):
        # Use the system trust store or certifi; NEVER use verify=False.
        ctx = ssl.create_default_context(cafile=certifi.where()) if certifi else ssl.create_default_context()
        with self._lock:
            dt = time.monotonic() - PubChemClient._last_call
            if dt < .27: time.sleep(.27-dt)  # under PubChem's 5/sec request limit
            PubChemClient._last_call = time.monotonic()
        req = urllib.request.Request(url, headers={'User-Agent':'ChemicalBalancer/9.8 (educational; PubChem API)', 'Accept':'application/json'})
        with urllib.request.urlopen(req, timeout=self.timeout, context=ctx) as response:
            return json.loads(response.read(2_000_000).decode('utf-8'))

    def _get(self, url):
        cached = self._cache.get(url)
        if cached and time.time() - cached.get('time',0) < 7*86400:
            return cached['data']
        try:
            obj = self._request(url)
        except urllib.error.HTTPError as exc:
            if exc.code in (400, 404):
                return {}
            raise
        with self._cache_lock:
            self._cache[url] = {'time':time.time(), 'data':obj}
            try:
                self.cache_path.parent.mkdir(parents=True,exist_ok=True)
                tmp=self.cache_path.with_suffix(f'.{os.getpid()}.tmp')
                tmp.write_text(json.dumps(self._cache,ensure_ascii=False),encoding='utf-8')
                tmp.replace(self.cache_path)
            except OSError:
                pass
        return obj

    def lookup(self, species, temperature_c='25', selected_cid=None):
        formula=species.formula
        out=LiveProperty(formula)
        if species.charge or species.isotope_labels or re.search(r'\d+\.\d+',formula):
            out.warning='전하·동위원소·비정수 조성이 있는 물질은 자동으로 일반 CID와 동일시하지 않습니다.'
            return out
        try:
            if selected_cid and str(selected_cid).isdigit():
                cid=int(selected_cid)
            elif selected_cid or KNOWN_IDENTITIES.get(formula):
                name=str(selected_cid or KNOWN_IDENTITIES[formula])
                url=f'{API}/pug/compound/name/{urllib.parse.quote(name,safe="")}/property/MolecularFormula,MolecularWeight,IUPACName,InChIKey/JSON'
                d=self._get(url)
                props=d.get('PropertyTable',{}).get('Properties',[])
                if not props: return out
                if len(props)!=1:
                    out.status="ambiguous";out.warning="물질명에 여러 CID가 일치합니다. CID를 선택하세요.";return out
                cid=int(props[0]['CID'])
                out.molar_weight=str(props[0].get('MolecularWeight',''))
                out.name=name
            else:
                # fastformula may return MANY isomers. Never choose CID #1 automatically.
                url=f'{API}/pug/compound/fastformula/{urllib.parse.quote(formula,safe="")}/cids/JSON?MaxRecords=12'
                d=self._get(url)
                cids=d.get('IdentifierList',{}).get('CID',[])
                if len(cids)!=1:
                    out.status='ambiguous' if len(cids)>1 else 'not_found'
                    out.candidates=tuple(int(x) for x in cids[:12])
                    out.warning=('분자식에 여러 PubChem CID가 일치합니다. CID를 직접 지정해야 합니다. 후보: '+', '.join(map(str,out.candidates))
                                 if cids else '이 분자식에 일치하는 PubChem CID를 확인하지 못했습니다.')
                    return out
                cid=int(cids[0])
            out.cid=cid
            out.source_url=f'https://pubchem.ncbi.nlm.nih.gov/compound/{cid}'
            purl=f'{API}/pug/compound/cid/{cid}/property/MolecularFormula,MolecularWeight,IUPACName,InChIKey/JSON'
            p=self._get(purl).get('PropertyTable',{}).get('Properties',[])
            if not p:
                out.warning='CID 물성 정보가 없습니다.'
                return out
            formula_from_pubchem=str(p[0].get('MolecularFormula',''))
            if formula_from_pubchem != formula:
                # Common salt structures can have a canonical atom order differing
                # from input. Compare parsed element composition, not strings.
                try:
                    import balancer_engine_v9_6 as eng
                    if eng.parse_species(formula_from_pubchem).atoms != species.atoms:
                        out.warning='PubChem CID의 분자식과 입력식의 원소 구성이 달라 조회를 거부했습니다.'
                        return out
                except Exception:
                    out.warning='PubChem 분자식의 동일성을 검증하지 못했습니다.'
                    return out
            out.molar_weight=str(p[0].get('MolecularWeight',''))
            out.name=out.name or str(p[0].get('IUPACName',''))
            # Query each exact heading when the broad response is missing or too large.
            groups={}
            issues=[]
            try:
                sections=self._get(f'{API}/pug_view/data/compound/{cid}/JSON?heading=Experimental+Properties')
            except Exception as exc:
                sections={};issues.append('통합 조회 실패: '+type(exc).__name__)
            for k,title in [('density','Density'),('melting','Melting Point'),('boiling','Boiling Point')]:
                vals=extract_sections(sections,title)
                if not vals:
                    try:
                        url=f'{API}/pug_view/data/compound/{cid}/JSON?'+urllib.parse.urlencode({'heading':title})
                        vals=extract_sections(self._get(url),title)
                    except Exception as exc:issues.append(title+' 조회 실패: '+type(exc).__name__)
                groups[k]=vals
            # NIST fallback uses exact InChIKey identity, not just formula.
            if not groups['melting'] or not groups['boiling']:
                try:
                    mp,bp,src=live_evidence.nist_lookup(out.name,str(p[0].get('InChIKey','')))
                    if not groups['melting']:groups['melting']=mp
                    if not groups['boiling']:groups['boiling']=bp
                    out.secondary_source=src
                except Exception as exc:issues.append('NIST 조회 실패: '+type(exc).__name__)
            # Numerical density decisions are computed from ALL retrieved evidence, independently of AI.
            out.density_at_temperature=select_density(groups['density'],temperature_c)
            groups,out.evidence_status=live_evidence.rank_evidence(formula,temperature_c,groups)
            out.density_texts=groups['density']
            out.melting_texts=groups['melting']
            out.boiling_texts=groups['boiling']
            out.status='found'
            if not any(groups.values()):issues.append('식별 성공, 실험 물성 자료 없음')
            out.warning=' | '.join(issues)
            return out
        except Exception as exc:
            out.status='error'
            out.warning=f'실시간 조회 실패 ({type(exc).__name__}: {str(exc)[:120]}). 오프라인 자료가 있으면 사용합니다.'
            return out

def extract_sections(doc, title):
    """Extract text ONLY from matching PUG View nested TOCHeading/Information."""
    result=[]
    def strings(node):
        if isinstance(node,dict):
            # Accepted format: Information[].Value.StringWithMarkup[].String
            if 'StringWithMarkup' in node:
                for part in node['StringWithMarkup']:
                    if isinstance(part,dict) and 'String' in part:
                        result.append(str(part['String']).strip())
            if 'Number' in node and 'Unit' in node:
                number=node.get('Number')
                if isinstance(number,list) and len(number)==1:
                    result.append(f'{number[0]} {node["Unit"]}')
            for k,v in node.items():
                if k not in ('StringWithMarkup',): strings(v)
        elif isinstance(node,list):
            for x in node: strings(x)
    def walk(node):
        if isinstance(node,dict):
            if node.get('TOCHeading','').strip().lower()==title.lower():
                for obj in node.get('Information',[]):
                    strings(obj.get('Value',{}))
            for s in node.get('Section',[]):walk(s)
        elif isinstance(node,list):
            for s in node:walk(s)
    walk(doc.get('Record',{}).get('Section',[]))
    # Dedupe while retaining original source wording.
    return list(dict.fromkeys(s for s in result if s))

def select_density(texts, temperature_c):
    """Exact-temperature pure-material density, with explicit units and no conflicts."""
    T=Decimal(str(temperature_c));values=[]
    for s in texts:
        if re.search(r'\b(?:solution|aqueous|wt\s*%|water\s*solution|specific gravity|relative density|vapor|vapour|bulk|apparent)\b|%',s,re.I):continue
        temps=re.findall(r'(?<![\d.])(-?\d+(?:\.\d+)?)\s*(?:°\s*|deg(?:rees)?\.?\s*)?([CFK])\b',s,re.I)
        if not temps or re.search(r'\d\s*[-–—]\s*\d',s):continue
        ts=[]
        for v,u in temps:
            v=Decimal(v);u=u.upper()
            ts.append((v-32)*5/9 if u=='F' else v-Decimal('273.15') if u=='K' else v)
        if any(abs(t-T)>Decimal('0.05') for t in ts):continue
        m=re.findall(r'(?<![\w.\-])(\d+(?:\.\d+)?)\s*(g\s*/\s*(?:mL|cc|cm\s*(?:\^\s*3|3|³))|kg\s*/\s*m\s*(?:\^\s*3|3|³))',s,re.I)
        if len(m)!=1:continue
        v=Decimal(m[0][0]);u=m[0][1].lower()
        if u.startswith('kg'):v/=1000
        if v>0:values.append(v)
    if not values:return None
    if max(values)-min(values)>min(values)*Decimal('0.02'):return None
    return sorted(values)[len(values)//2]

def numeric_transition(texts):
    """Conservative single temperature with no conflicting source values."""
    values=[]
    for s in texts:
        if re.search(r'decompos|sublim|triple|under pressure|at\s+\d+(?:\.\d+)?\s*(?:mm|bar|atm|kPa|Pa)|boils with|\d\s*[-–—]\s*\d',s,re.I):continue
        nums=re.findall(r'(?<![\d.])(-?\d+(?:\.\d+)?)\s*(?:°\s*|deg(?:rees)?\.?\s*)C\b',s,re.I)
        if len(nums)==1:values.append(Decimal(nums[0]))
    if not values or max(values)-min(values)>Decimal('2'):return None
    return sorted(values)[len(values)//2]
