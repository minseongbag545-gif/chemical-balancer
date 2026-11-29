"""Charge-aware conversion regression tests (offline deterministic)."""
from decimal import Decimal as D
import balancer_engine_v9_6 as core
import approval_flow_v9_6 as gate
import lab_experiment as lab
import ionic_quantities as ion


def run():
    eq='I2 + C6H8O6 -> 2I^- + C6H6O6 + 2H^+'
    review=gate.inspect_equation(eq)
    assert review.kind=='original'
    calculated=lab.calculate(review.assessment.balanced,eq,live=False)
    iodide=next(r for r in calculated.rows if r.formula=='I^-')
    proton=next(r for r in calculated.rows if r.formula=='H^+')
    assert calculated.ratio_complete
    assert calculated.balanced.startswith('I2 + C6H8O6')
    assert iodide.coefficient==2 and iodide.moles==D('2')
    assert iodide.phase=='ion' and iodide.basis_unit=='g' and iodide.ratio!='미산출'
    assert D('253.80')<iodide.ratio_basis<D('253.82')
    assert proton.phase=='ion' and proton.basis_unit=='g'
    assert D('2.0')<proton.ratio_basis<D('2.02')
    for r in (iodide,proton):
        assert '독립 시약량 아님' in r.display
        assert '녹는점' in r.property_text and '전하' in r.property_text
        assert '상태 미확인' not in r.property_text
    assert '실험' in calculated.notices or '혼합' in calculated.notices
    print('[PASS] I^- H^+ calculated as charge-aware ion equivalents, never pure physical substances')

    eq='H2O2 + 2I^- + 2H^+ -> I2 + 2H2O'
    review=gate.inspect_equation(eq)
    assert review.kind=='original'
    r=lab.calculate(review.assessment.balanced,eq,live=False)
    assert r.ratio_complete
    assert sum(x.phase=='ion' for x in r.rows)==2
    print('[PASS] oxidative step with ions on reactant side')

    eq='Fe^3+ + e^- -> Fe^2+'
    review=gate.inspect_equation(eq)
    assert review.kind=='original'
    r=lab.calculate(review.assessment.balanced,eq,live=False)
    electron=next(x for x in r.rows if x.formula=='e^-')
    assert electron.phase=='electron' and electron.ratio_basis is None
    assert '전자 수량' in electron.display
    ions=[x for x in r.rows if x.phase=='ion']
    assert len(ions)==2
    assert abs(ions[0].molar_mass+ion.ELECTRON_MOLAR_MASS_G-ions[1].molar_mass)<D('0.000000000001')
    assert not r.ratio_complete  # electron equivalents not reagent quantities
    print('[PASS] Fe ions and electron charge; electron not treated as a bottled reagent')

    review=gate.inspect_equation('CaCO3 + 2HCl -> CaCl2 + H2O + CO2')
    r=lab.calculate(review.assessment.balanced,'CaCO3 + 2HCl -> CaCl2 + H2O + CO2',live=False)
    assert r.ratio_complete and len(r.rows)==5
    review=gate.inspect_equation('H2O2 -> H2O + O2')
    r=lab.calculate(review.assessment.balanced,'H2O2 -> H2O + O2',live=False,solutions={'H2O2':{'aqueous':True,'percent':'3'}})
    assert r.ratio_complete
    print('[PASS] unaffected neutral compound + aqueous concentration workflows')

if __name__=='__main__':run()
