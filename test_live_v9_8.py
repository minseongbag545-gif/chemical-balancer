"""New live retrieval tests using fixtures, not internet or a real model."""
from decimal import Decimal as D
from unittest.mock import patch
import json
import live_evidence as le
import pubchem_live as pub
import balancer_engine_v9_6 as core


def run():
    groups={'density':['1.2 g/mL at 20 °C','1.18 g/mL at 25 °C'], 'melting':[], 'boiling':['123 °C']}
    def fake(payload):
        assert payload['model']=='qwen3:8b' and payload['format']=='json'
        assert '1.18 g/mL' in payload['messages'][1]['content']
        return {'message':{'content':json.dumps({'density':[1,0],'melting':[],'boiling':[0]})}}
    ordered,status=le.rank_evidence('X','25',groups,request=fake)
    assert ordered['density'][0]==groups['density'][1] and '완료' in status
    assert pub.select_density(ordered['density'],'25')==D('1.18')
    bad,status=le.rank_evidence('X','25',groups,request=lambda _: {'message':{'content':'{"density":[99]}'}})
    assert bad==groups and '생략' in status
    fake_number,status=le.rank_evidence('X','25',groups,request=lambda _: {'message':{'content':'{"density":["9.9 g/mL"]}'}})
    assert fake_number==groups
    assert pub.select_density(['1.18 g/mL at 25 °C','1.8 g/mL at 25 °C'],'25') is None
    assert pub.select_density(['1.18 g/mL at 77 °F'],'25')==D('1.18')
    assert pub.select_density(['1180 kg/m³ at 298.15 K'],'25')==D('1.18')
    assert pub.select_density(['1.18 g/mL at 20–25 °C'],'25') is None
    assert pub.select_density(['1.18 g/mL aqueous solution at 25 °C'],'25') is None
    assert pub.numeric_transition(['99 °C','100 °C'])==pub.numeric_transition(['100 °C','99 °C'])
    print('[PASS] AI ranks only source indices; fabricated output rejected; density units, temperature and conflicts checked')
    key='ABCDEFGHIJKLMN-ABCDEFGHIJ-N'
    html=f'<p>IUPAC Standard InChIKey: <span>{key}</span></p><table><tr><td>T<sub>fus</sub></td><td>273.15</td><td>K</td><td>Reference</td></tr><tr><td>T<sub>boil</sub></td><td>373.15</td><td>K</td><td>Reference</td></tr></table>'
    mp,bp=le.parse_nist(html,key)
    assert pub.numeric_transition(mp)==D('0') and pub.numeric_transition(bp)==D('100')
    assert le.parse_nist(html,'ZZZZZZZZZZZZZZ-ZZZZZZZZZZ-Z')==([],[])
    print('[PASS] NIST identity validation and kelvin conversion')
    class Fixture(pub.PubChemClient):
        def __init__(self):self.urls=[]
        def _get(self,url):
            self.urls.append(url)
            if '/property/' in url:
                return {'PropertyTable':{'Properties':[{'CID':962,'MolecularFormula':'H2O','MolecularWeight':'18.015','IUPACName':'water','InChIKey':key}]}}
            if 'heading=Density' in url:
                return {'Record':{'Section':[{'TOCHeading':'Density','Information':[{'Value':{'StringWithMarkup':[{'String':'0.997 g/mL at 25 °C'}]}}]}]}}
            return {}
    with patch.object(le,'nist_lookup',return_value=(mp,bp,'https://webbook.nist.gov/fixture')),patch.object(le,'_ai_request',return_value={'message':{'content':'{}'}}):
        client=Fixture(); result=client.lookup(core.parse_species('H2O'),'25','water')
        assert result.status=='found' and result.density_at_temperature==D('0.997')
        assert result.secondary_source and result.evidence_status
        assert any('heading=Density' in u for u in client.urls)
        assert any('heading=Melting+Point' in u for u in client.urls)
        wrong=client.lookup(core.parse_species('CO2'),'25',962)
        assert wrong.status!='found' and wrong.density_at_temperature is None
    print('[PASS] missing broad PubChem properties -> per-heading query -> NIST fallback -> Ollama; mismatched identity rejected')

if __name__=='__main__':run()
