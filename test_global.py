import os,re,json
from xml.etree import ElementTree as ET
from fastapi.testclient import TestClient
from app import app
from localization import LANGS,HREFLANG,MESSAGES,VERIFICATION
os.environ['PUBLIC_SITE_URL']='https://chemical-balancer-8hdv.onrender.com'
os.environ['DISABLE_OLLAMA']='1'
base=os.environ['PUBLIC_SITE_URL'];c=TestClient(app)
for lang,(_,path) in LANGS.items():
    r=c.get(path);assert r.status_code==200
    html=r.text
    assert f'lang="{HREFLANG.get(lang,lang)}"' in html
    assert f'<link rel="canonical" href="{base+path}">' in html
    assert html.count('rel="canonical"')==1
    assert html.count('rel="alternate"')==8
    assert VERIFICATION in html
    assert MESSAGES[lang]['일반 계수 맞추기'] in html
    assert MESSAGES[lang]['무료 화학반응식 계수 계산기 · 실험량 환산'] in html or lang=='en'
    data=json.loads(re.search(r'<script id="locale-data" type="application/json">(.*?)</script>',html).group(1))
    assert data['lang']==lang
    for k,(_,alt) in LANGS.items():
        assert f'hreflang="{HREFLANG.get(k,k)}" href="{base+alt}"' in html
    assert 'Public data lookup' in html
    for i in ('general','lab','inspect','equation','max','batch','accept','reject'):
        assert f'id="{i}"' in html
ns={'s':'http://www.sitemaps.org/schemas/sitemap/0.9','x':'http://www.w3.org/1999/xhtml'}
root=ET.fromstring(c.get('/sitemap.xml').content)
urls=root.findall('s:url',ns);assert len(urls)==7
assert {u.find('s:loc',ns).text for u in urls}=={base+p for _,p in LANGS.values()}
assert all(len(u.findall('x:link',ns))==8 for u in urls)
assert c.get('/robots.txt').text.endswith(base+'/sitemap.xml\n')
assert c.get('/healthz').json()=={'status':'ok'}
assert c.get('/docs').status_code==200
assert c.get('/nonsense').status_code==404
print('7 locale pages, reciprocal hreflang, canonical, verification, sitemap, routing: PASS')
