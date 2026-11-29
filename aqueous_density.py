"""Automatic density of *aqueous mixtures* at user temperature and wt%.

Temperature + concentration BOTH required. Source: licensed CC BY 4.0 grid
(https://github.com/processconvert/substance-property-data), based on
Laliberté 2009 correlation, with independent checks against reference tables.
Density grids are kg/m3; returned density in g/mL. Bilinear interpolation
ONLY inside the source's tabulated domain. Never extrapolate silently.

Small subset of offline grids are shipped so common recipes work without net.
Other tabulated points may be fetched through verified HTTPS URLs and cached.
For 0 < H2O2 < 5 wt%, a dilute solution is approximated by linear
interpolation between pure water and 5 wt% data and explicitly labeled.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from bisect import bisect_left
import json, os, ssl, time, urllib.request

try:
    import certifi
except ImportError:
    certifi=None

SOURCE='https://github.com/processconvert/substance-property-data'
URL_BASE='https://raw.githubusercontent.com/processconvert/substance-property-data/main/data/'
SOURCE_PAGES={
 'H2O2':'https://www.processconvert.com/substances/hydrogen-peroxide',
 'HCl':'https://www.processconvert.com/substances/hydrochloric-acid',
 'H2SO4':'https://www.processconvert.com/substances/sulfuric-acid',
}
SLUGS={'H2O2':'hydrogen-peroxide','HCl':'hydrochloric-acid','H2SO4':'sulfuric-acid',
       'HNO3':'nitric-acid','NaOH':'sodium-hydroxide','NaCl':'sodium-chloride',
       'NH3':'ammonia','KOH':'potassium-hydroxide'}

# (temperatures, wt %, density table kg/m³) copied from published source tables.
# The source terms require attribution; see README and above URL.
H2O2_5_TO_50 = [
 [1019.7,1039.6,1059.8,1080.3,1101.0,1122.0,1143.4,1165.3,1187.5,1210.3],
 [1019.4,1039.1,1058.9,1079.0,1099.4,1120.1,1141.2,1162.7,1184.6,1207.0],
 [1018.8,1038.1,1057.6,1077.4,1097.5,1117.9,1138.6,1159.8,1181.4,1203.5],
 [1017.9,1036.8,1056.0,1075.5,1095.3,1115.3,1135.8,1156.7,1178.0,1199.8],
 [1016.7,1035.3,1054.2,1073.3,1092.8,1112.6,1132.8,1153.4,1174.4,1196.0],
 [1015.2,1033.5,1052.1,1071.0,1090.2,1109.7,1129.6,1149.9,1170.7,1192.0],
 [1013.5,1031.5,1049.8,1068.4,1087.3,1106.6,1126.2,1146.3,1166.9,1187.9],
 [1011.6,1029.3,1047.3,1065.7,1084.3,1103.3,1122.8,1142.6,1162.9,1183.8],
 [1009.4,1026.9,1044.7,1062.8,1081.2,1100.0,1119.2,1138.8,1158.9,1179.5],
]
# Other offline samples: 20,25,30 C; 5,10,.. w/w% from the same publisher.
LOCAL={
 'H2O2': {'axes':{'temp_C':list(range(0,41,5)),'conc_pct':list(range(5,51,5))}, 'grid':{'rho':H2O2_5_TO_50}},
 'HCl': {'axes':{'temp_C':[20,25,30],'conc_pct':[5,10,15,20,25,30,35]}, 'grid':{'rho':[
     [1022.6,1047.3,1072.3,1097.5,1122.9,1148.6,1174.3],
     [1021.3,1045.7,1070.4,1095.3,1120.3,1145.4,1170.6],
     [1019.7,1044.0,1068.4,1093.0,1117.6,1142.3,1166.8]]}},
 'H2SO4': {'axes':{'temp_C':[20,25,30], 'conc_pct':[5,10,15,20,25,30,35,40,45,50,55,60,65,70,75]}, 'grid':{'rho':[
     [1032.0,1066.9,1103.0,1140.4,1179.1,1219.2,1260.9,1304.3,1349.5,1396.7,1446.0,1497.6,1551.6,1608.4,1668.1],
     [1030.5,1065.0,1100.7,1137.7,1176.1,1215.9,1257.4,1300.5,1345.5,1392.5,1441.6,1493.1,1547.1,1604.0,1663.8],
     [1028.7,1062.9,1098.3,1134.9,1173.0,1212.5,1253.7,1296.6,1341.4,1388.2,1437.3,1488.7,1542.8,1599.7,1659.8]]}},
}

def water_density_kg_m3(t):
    # Kell-type near-atmospheric water density equation, 0..40 °C.
    temp=float(t)
    return Decimal(str(1000*(1-((temp+288.9414)/(508929.2*(temp+68.12963)))*(temp-3.9863)**2)))

@dataclass(frozen=True)
class DensityResult:
    density_g_ml: Decimal | None
    source: str
    method: str
    warning: str=''


def _axis_neighbours(values,target):
    a=[Decimal(str(x)) for x in values]
    if not a or target<a[0] or target>a[-1]:return None
    j=bisect_left(a,target)
    if j<len(a) and a[j]==target:return (j,j,Decimal(0))
    if j==0 or j>=len(a):return None
    return (j-1,j,(target-a[j-1])/(a[j]-a[j-1]))


def density_from_grid(grid,percent,temp):
    percent=Decimal(str(percent));temp=Decimal(str(temp))
    try:
        x=_axis_neighbours(grid['axes']['conc_pct'],percent)
        y=_axis_neighbours(grid['axes']['temp_C'],temp)
        if x is None or y is None:return None
        x0,x1,u=x;y0,y1,v=y
        q=grid['grid']['rho']
        v00=Decimal(str(q[y0][x0]));v10=Decimal(str(q[y0][x1]));
        v01=Decimal(str(q[y1][x0]));v11=Decimal(str(q[y1][x1]))
        z=(v00*(1-u)+v10*u)*(1-v)+(v01*(1-u)+v11*u)*v
        if z<=0:return None
        return z/Decimal(1000)
    except (IndexError,KeyError,TypeError,ValueError):return None


def _load_remote_grid(formula,*,timeout=3):
    slug=SLUGS.get(formula)
    if not slug:return None
    cache=Path.home()/'.chemical_balancer'/'aqueous_grids'/f'{slug}.json'
    try:
        if cache.exists() and time.time()-cache.stat().st_mtime<30*86400:
            return json.loads(cache.read_text('utf-8'))
    except (OSError,ValueError):pass
    try:
        ctx=ssl.create_default_context(cafile=certifi.where()) if certifi else ssl.create_default_context()
        req=urllib.request.Request(URL_BASE+slug+'.json',headers={'User-Agent':'ChemicalBalancer/9.7 (research / sourced tables)'})
        with urllib.request.urlopen(req,timeout=timeout,context=ctx) as response:
            raw=response.read(180_000)
            data=json.loads(raw)
        if data.get('formula')!=formula or 'rho' not in data.get('grid',{}):return None
        a=data.get('axes',{})
        rows=data['grid']['rho']
        if len(rows)!=len(a.get('temp_C',[])) or not all(len(row)==len(a.get('conc_pct',[])) for row in rows):return None
        try:
            cache.parent.mkdir(parents=True,exist_ok=True)
            temp_file=cache.with_suffix('.tmp')
            temp_file.write_text(json.dumps(data),encoding='utf-8')
            temp_file.replace(cache)
        except OSError:pass
        return data
    except Exception:return None


def automatic_density(formula,percent,temp,*,allow_network=True):
    pct=Decimal(str(percent));T=Decimal(str(temp))
    if not pct.is_finite() or not T.is_finite() or pct<=0 or pct>=100:
        return DensityResult(None,'','미조회','질량%는 0보다 크고 100보다 작아야 합니다.')
    # Prefer bundled, reproducible, cited experimental/model data to internet.
    grid=LOCAL.get(formula)
    if grid is not None:
        rho=density_from_grid(grid,pct,T)
        if rho is not None:
            return DensityResult(rho,SOURCE_PAGES[formula],'자료표 내 선형 보간 (Laliberté 2009 기반 모델)')
    # Dilute 3% hydrogen peroxide is very common: two documented endpoints
    # pure water and 5% table, interpolate with explicit uncertainty notice.
    if formula=='H2O2' and 0<pct<5 and 0<=T<=40:
        rho5=density_from_grid(LOCAL['H2O2'],Decimal(5),T)
        if rho5 is not None:
            rho0=water_density_kg_m3(T)/Decimal(1000)
            rho=rho0+(rho5-rho0)*pct/Decimal(5)
            return DensityResult(rho,SOURCE_PAGES[formula],
              '0~5% 희석구간 보간 (순수 물 + 5% 표 데이터)',
              '저농도(0~5%)는 원자료 밖의 0% 물 기준점까지 보간한 추정값입니다. 실측값이 아닙니다.')
    if allow_network:
        data=_load_remote_grid(formula)
        if data:
            rho=density_from_grid(data,pct,T)
            if rho is not None:
                return DensityResult(rho, URL_BASE+SLUGS[formula]+'.json',
                     'HTTPS 수집 자료의 온도·농도 2차원 선형 보간 (모델 자료)')
    region=''
    if grid:
        a=grid['axes']
        region=(f'오프라인 등록 범위: {min(a["temp_C"])}~{max(a["temp_C"])}°C, '
                f'{min(a["conc_pct"])}~{max(a["conc_pct"])} wt%. ')
    return DensityResult(None, SOURCE_PAGES.get(formula,''),'자료 없음',
           region+'해당 조합의 검증된 밀도를 얻지 못했습니다. 부피는 표시하지 않고 질량만 계산합니다.')
