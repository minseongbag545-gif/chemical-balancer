"""Server-rendered language pages. Calculation code is deliberately untouched."""
import csv, json, re
from pathlib import Path
from html import escape
from xml.sax.saxutils import escape as xml_escape
ROOT=Path(__file__).resolve().parent
LANGS={'ko':('한국어','/'),'en':('English','/en'),'ja':('日本語','/ja'),'zh':('简体中文','/zh'),'de':('Deutsch','/de'),'fr':('Français','/fr'),'es':('Español','/es')}
HREFLANG={'zh':'zh-Hans'}
with (ROOT/'translations.tsv').open(encoding='utf-8',newline='') as f:
    _rows=list(csv.DictReader(f,delimiter='\t'))
assert all(all(r.get(k) for k in LANGS) for r in _rows)
MESSAGES={k:{r['ko']:r[k] for r in _rows} for k in LANGS}
# Keep the Google verification tag already supplied by the site owner.
VERIFICATION='R5UCzD6EPxqMorMBLD01x0L5pViUuGvqvpg6te-Zfho'
def render_page(lang,base,verification='',public=True):
    tr=MESSAGES[lang]
    html=(ROOT/'static'/'index.html').read_text(encoding='utf-8')
    html=html.replace('lang="ko"',f'lang="{HREFLANG.get(lang,lang)}"',1)
    # Replace only the fixed text in the template, not equations or user input.
    pattern=re.compile('|'.join(re.escape(x) for x in sorted(tr,key=len,reverse=True)))
    html=pattern.sub(lambda m:escape(tr[m[0]],quote=True),html)
    html=html.replace('<span>10.0</span>','<span>11.1.2</span>').replace('Local AI','Public data lookup' if public else 'Local AI')
    tags=''
    if base:
        tags+=f'<link rel="canonical" href="{escape(base+LANGS[lang][1],quote=True)}">'
        for k,(_,path) in LANGS.items():
            tags+=f'<link rel="alternate" hreflang="{HREFLANG.get(k,k)}" href="{escape(base+path,quote=True)}">'
        tags+=f'<link rel="alternate" hreflang="x-default" href="{escape(base+"/en",quote=True)}">'
    html=re.sub(r'<meta\s+name="google-site-verification"[^>]*>', '', html, flags=re.I)
    tags+=f'<meta name="google-site-verification" content="{escape(verification or VERIFICATION,quote=True)}">'
    # JSON is inline data only; escape '<' to prevent accidental closing tags.
    tags+='<script id="locale-data" type="application/json">'+json.dumps({'lang':lang,'messages':tr},ensure_ascii=False).replace('<','\\u003c')+'</script>'
    links=' '.join(f'<a href="{path}" lang="{HREFLANG.get(k,k)}" hreflang="{HREFLANG.get(k,k)}"'+(' aria-current="page"' if k==lang else '')+f'>{escape(name)}</a>' for k,(name,path) in LANGS.items())
    html=html.replace('<header>','<header><div class="language-links" role="navigation" aria-label="'+escape(tr['언어'],quote=True)+'">'+links+'</div>',1)
    if lang!='ko':html=html.replace('</footer>','<p>'+escape(tr['한국어 원문 포함 (일부 전문 자료는 번역되지 않음)'])+'</p></footer>')
    return html.replace('</head>',tags+'</head>',1)
def sitemap_xml(base):
    links=''.join(f'<xhtml:link rel="alternate" hreflang="{HREFLANG.get(k,k)}" href="{xml_escape(base+path)}"/>' for k,(_,path) in LANGS.items())
    links+=f'<xhtml:link rel="alternate" hreflang="x-default" href="{xml_escape(base+"/en")}"/>'
    return '<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">'+''.join(f'<url><loc>{xml_escape(base+path)}</loc>{links}</url>' for _,path in LANGS.values())+'</urlset>'
