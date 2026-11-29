from decimal import Decimal
from fractions import Fraction
import approval_flow_v9_6 as gate
import lab_experiment as exp
import lab_batch as b
import lab_units as u


def setup(equation,**kwargs):
    r=gate.inspect_equation(equation,max_edits=0)
    assert r.kind=='original',r.reason
    s=r.assessment.balanced
    return s,exp.calculate(s,equation,live=False,**kwargs).rows

# CaCO3 decomposition: 100.086 g pure solid -> 1 mol CaO, 1 mol CO2.
s,rows=setup('CaCO3(s) -> CaO(s) + CO2(g)')
assert rows[0].batch_mass_g==Decimal('100.086')
r=b.calculate(s,rows,[('100.086','g')],[('0.8','mol'),('','mol')])
assert r.extent==1 and r.products==(1,1) and r.yields==(80,None)
assert r.limiting_indices==(0,) and r.remaining==(0,)
print('[PASS] mass input, theoretical product, 80% yield')
# Two reactants; actual solution mass 72.922 g solute at 10 wt% = 729.22 g solution.
s,rows=setup('CaCO3(s) + HCl(aq) -> CaCl2(aq) + H2O(l) + CO2(g)',solutions={'HCl':{'aqueous':True,'percent':'10'}})
assert rows[1].batch_mass_g==Decimal('729.220') and rows[1].batch_volume_ml is not None
r=b.calculate(s,rows,[('200.172','g'),('729.22','g')])
assert r.extent==1 and r.limiting_indices==(1,) and r.remaining==(1,0)
assert r.products==(1,1,1)
assert b.to_moles(rows[1],str(rows[1].batch_volume_ml),'mL')==2
assert b.available_units(rows[2])==['mol'] # final aqueous mixture composition unknown
r=b.calculate(s,rows,[('100.086','g'),(str(rows[1].batch_volume_ml),'mL')])
assert r.limiting_indices==(0,1)
print('[PASS] solution mass & auto-density volume, excess reactant, tied limiting reagents')
# Temperature/pressure snapshot is used, rather than fixed 25 C converter.
s,rows=setup('H2(g) + O2(g) -> H2O(l)',temperature_c='35',pressure_atm='2')
assert rows[0].batch_volume_ml==Decimal(2)*u.R_L_ATM_PER_MOL_K*Decimal('308.15')/2*1000
r=b.calculate(s,rows,[(str(rows[0].batch_volume_ml),'mL'),('2','mol')],[('1.5','mol')])
assert r.extent==1 and r.yields==(75,) and r.remaining==(0,1)
print('[PASS] custom temperature/pressure volume, yield')
# Zero amount, optional measurement, over 100%, and invalid input.
r=b.calculate(s,rows,[('0','g'),('1','mol')],[('1','mol')]);assert r.extent==0 and r.yields==(None,)
r=b.calculate(s,rows,[('2','mol'),('1','mol')],[('3','mol')]);assert r.yields==(150,)
for bad in ('','-1','NaN','Infinity'):
    try:b.calculate(s,rows,[(bad,'mol'),('1','mol')])
    except ValueError:pass
    else:raise AssertionError(bad)
print('[PASS] zero extent, above-100% yield, invalid input')
# Missing solution data: mol only; no silent pure-solute fallback.
s,rows=setup('HCl(aq) + NaOH(aq) -> NaCl(aq) + H2O(l)')
assert b.available_units(rows[0])==['mol']
try:b.calculate(s,rows,[('1','mL'),('1','mol')])
except ValueError:pass
else:raise AssertionError('unavailable volume accepted')
print('[PASS] unavailable concentration blocks unsupported conversions')
# Ions never treated as weighed independent reagents.
s,rows=setup('H^+ + OH^- -> H2O')
assert b.available_units(rows[0])==['mol']
r=b.calculate(s,rows,[('1','mol'),('1','mol')]);assert r.products==(1,)
print('[PASS] ionic mol only')
print('ALL BATCH ENGINE TESTS PASS')
