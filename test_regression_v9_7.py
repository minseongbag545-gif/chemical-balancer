"""v9.6 deterministic tests. Offline fixtures; no external network and no native GUI."""
from __future__ import annotations
from decimal import Decimal as D
from pathlib import Path

import balancer_engine_v9_6 as core
import approval_flow_v9_6 as gate
import lab_experiment as lab
import pubchem_live as pub
import aqueous_density as densities

class MockClient:
    def lookup(self, sp, temperature_c='25', selected_cid=None):
        data=pub.LiveProperty(sp.formula,status='found',cid=784,name='Hydrogen peroxide')
        if sp.formula=='H2O2':
            data.melting_texts=['-0.43 °C'];data.boiling_texts=['150.2 °C (decomposes)']
            if D(temperature_c)==25:data.density_at_temperature=D('1.4425')
        return data

class MockAPI(pub.PubChemClient):
    def __init__(self):pass
    def _get(self,url):
        if '/name/hydrogen%20peroxide/' in url or '/cid/784/property/' in url:
            return {'PropertyTable':{'Properties':[{'CID':784,'MolecularFormula':'H2O2',
                  'MolecularWeight':'34.0147','IUPACName':'hydrogen peroxide'}]}}
        if '/pug_view/' in url:
            return {'Record':{'Section':[{'TOCHeading':'Experimental Properties','Section':[
                {'TOCHeading':'Density','Information':[{'Value':{'StringWithMarkup':[{'String':'1.4425 g/cm3 at 25 °C'}]}}]},
                {'TOCHeading':'Melting Point','Information':[{'Value':{'StringWithMarkup':[{'String':'-0.43 °C'}]}}]},
                {'TOCHeading':'Boiling Point','Information':[{'Value':{'StringWithMarkup':[{'String':'150.2 °C (decomposes)'}]}}]}
            ]}]}}
        if '/fastformula/' in url:
            return {'IdentifierList':{'CID':[111,222]}}
        return {}


def run():
    # Both engine copies now deliberately share the same limits and code.
    root=Path(__file__).parent
    assert (root/'balancer_v9_0.py').read_bytes()==(root/'balancer_engine_v9_6.py').read_bytes()
    for value in ('0','2','5','20'):
        assert lab.parse_max_edits(value)==int(value)
    for bad in ('-1','1.5','21',''):
        try:lab.parse_max_edits(bad)
        except lab.LabError:pass
        else:raise AssertionError('invalid max_edits accepted')
    assert lab._ratio_text(D('1.2345'))=='1.235'
    assert lab._ratio_text(D('12.0004'))=='12'
    print('[PASS] user-entered integers, max 20, default 2; precise ratio rounding')

    import live_evidence
    from unittest.mock import patch
    # Only fixtures; no real Ollama or NIST network in startup tests.
    original_rank=live_evidence.rank_evidence
    live_evidence.rank_evidence=lambda formula,temp,groups: original_rank(formula,temp,groups,request=lambda payload:{'message':{'content':'{}'}})
    c=MockAPI();sp=core.parse_species('H2O2')
    prop=c.lookup(sp,'25')
    assert prop.status=='found' and prop.cid==784 and prop.density_at_temperature==D('1.4425')
    assert c.lookup(sp,'40').density_at_temperature is None
    ambiguity=c.lookup(core.parse_species('C6H12O6'),'25')
    assert ambiguity.status=='ambiguous' and len(ambiguity.candidates)==2
    assert pub.numeric_transition(['150.2 °C (decomposes)']) is None
    print('[PASS] PubChem REST / PUG View offline mock, exact-temperature density; multiple CID safety')

    eq='CaCO3 + 2HCl -> CaCl2 + H2O + CO2'
    review=gate.inspect_equation(eq,max_edits=5)
    assert review.kind=='original'
    r=lab.calculate(review.assessment.balanced,eq,temperature_c='25',live=False)
    assert r.ratio_complete and len(r.rows)==5
    assert r.rows[3].ratio=='1' and r.rows[0].ratio=='5.539'
    assert r.rows[4].ratio=='1354.047'
    assert r.rows[1].display.endswith(' L')
    print('[PASS] 5-species quantities normalized by minimum, kg/L to ×1000 g/mL numbers')
    assert lab.display_ratio_with_converted_unit('1250','g') == '1250 (1.25 kg)'
    assert lab.display_ratio_with_converted_unit('1354.047','mL') == '1354.047 (1.354 L)'
    assert lab.display_ratio_with_converted_unit('2708.094','g') == '2708.094 (2.708 kg)'
    assert lab.display_ratio_with_converted_unit('1000','mL') == '1000 (1 L)'
    assert lab.display_ratio_with_converted_unit('999.999','g') == '999.999'
    assert lab.display_ratio_with_converted_unit('?', 'mL') == '?'
    assert lab.display_ratio_with_converted_unit('2000','') == '2000'
    sample, _, _ = lab.scaled_ratios(r.rows,'2')
    assert lab.display_ratio_with_converted_unit(sample[4],r.rows[4].basis_unit).endswith(' L)')
    print('[PASS] g/mL relative ratio >=1000 adds kg/L parenthesis, after user multiplier')


    # Published source grid and strict bounds; no user-supplied density.
    d=densities.automatic_density('H2O2','3','25',allow_network=False)
    assert d.density_g_ml is not None and D('1')<d.density_g_ml<D('1.02')
    assert '0~5%' in d.warning
    assert densities.automatic_density('H2O2','35','25',allow_network=False).density_g_ml==D('1.1296')
    assert densities.automatic_density('HCl','20','25',allow_network=False).density_g_ml==D('1.0953')
    assert densities.automatic_density('H2SO4','50','25',allow_network=False).density_g_ml==D('1.3925')
    assert densities.automatic_density('HCl','36','25',allow_network=False).density_g_ml is None
    assert densities.automatic_density('NaCl','20','25',allow_network=False).density_g_ml is None
    print('[PASS] temperature x concentration automatic aqueous density, ranges and sources')

    eq='H2O2 -> H2O + O2'
    review=gate.inspect_equation(eq)
    opts={'H2O2':{'aqueous':True,'percent':'3'}}
    out=lab.calculate(review.assessment.balanced,eq,solutions=opts,client=MockClient())
    assert out.ratio_complete and out.rows[0].basis_unit=='mL'
    assert '자동 계산' in out.rows[0].note
    assert '물(용매)' in out.rows[0].aqueous_text
    assert '밀도' in out.rows[0].note
    doubled,summary,smallest=lab.scaled_ratios(out.rows,'2')
    assert smallest=='H2O' and doubled[1]=='2'
    assert doubled[0]==lab._ratio_text(D(out.rows[0].ratio)*2)
    assert doubled[2]==lab._ratio_text(D(out.rows[2].ratio)*2)
    assert lab.scaled_ratios(out.rows,'1')[1]==out.ratio_text
    try:lab.scaled_ratios(out.rows,'-1')
    except Exception:pass
    else:raise AssertionError('negative ratio reference accepted')
    print('[PASS] 3% H2O2 automatic mL ratio; user reference multiplier 1->2')

    opts['H2O2']['percent']=''
    out=lab.calculate(review.assessment.balanced,eq,solutions=opts,client=MockClient())
    assert not out.ratio_complete and '?' in out.ratio_text
    print('[PASS] missing percentage not fabricated')

    eq='H2 + O2 -> H2O'
    review=gate.inspect_equation(eq)
    a=lab.calculate(review.assessment.balanced,eq,temperature_c='25',live=False)
    b=lab.calculate(review.assessment.balanced,eq,temperature_c='50',live=False)
    assert b.rows[0].ratio_basis>a.rows[0].ratio_basis
    assert b.rows[-1].ratio_basis is None  # water density >40 C not fabricated
    print('[PASS] adjustable temperature changes ideal-gas L; absent density not fabricated')

    review=gate.inspect_equation('CO2 + H2O + O2 -> C6H12O6 + CO')
    assert review.kind=='consent' and review.assessment.balanced is not None
    print('[PASS] original v9.0 repairs remain consent-gated')
    print('ALL DETERMINISTIC TESTS PASS')

if __name__=='__main__':run()
