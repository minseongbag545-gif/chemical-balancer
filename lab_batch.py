"""Actual measured quantities -> limiting reactant and theoretical/observed yield.
Uses verified equation + the same property snapshot as numerical ratio mode.
No new network calls, no density guessing, no treating mixed g/mL ratios as molar ratios.
"""
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
import lab_units as u

UNIT_ORDER=('g','kg','mg','mL','L','mol')


def available_units(row):
    out=['mol']
    if row.batch_mass_g is not None and row.batch_mass_g>0:
        out += ['g','kg','mg']
    if row.batch_volume_ml is not None and row.batch_volume_ml>0:
        out += ['mL','L']
    return [x for x in UNIT_ORDER if x in out]


def default_unit(row):
    opts=available_units(row)
    if row.basis_unit in opts: return row.basis_unit
    return 'g' if 'g' in opts else 'mol'


def per_mole(row, unit):
    if unit not in available_units(row):
        raise u.UnitError(f'{row.formula}: {unit} 환산에 필요한 물성 또는 농도가 없습니다.')
    if unit=='mol': return Fraction(1)
    if unit in ('g','kg','mg'):
        x=Fraction(row.batch_mass_g)/Fraction(row.moles)
        return x*{'g':1,'kg':Fraction(1,1000),'mg':1000}[unit]
    x=Fraction(row.batch_volume_ml)/Fraction(row.moles)
    return x if unit=='mL' else x/1000


def to_moles(row, value, unit):
    # Parse decimal or fraction without converting through a binary float.
    raw=str(value).strip()
    u.number(raw, f'{row.formula} 실제량')
    try: amount=Fraction(raw.replace(',',''))
    except (ValueError,ZeroDivisionError):
        raise u.UnitError(f'{row.formula}: 정확한 수치 형식이 아닙니다.')
    return amount/per_mole(row,unit)


def show_mol(n): return u.format_number(u.fraction_decimal(n))+' mol'


def show_amount(row,n):
    if n is None:return '—'
    base=default_unit(row)
    if base=='mol':return show_mol(n)
    if base=='g':return u.automatic_display(u.fraction_decimal(n*per_mole(row,'g')),'g')
    return u.automatic_display(u.fraction_decimal(n*per_mole(row,'mL')/1000),'L')

@dataclass(frozen=True)
class BatchResult:
    extent: Fraction
    limiting_indices: tuple
    inputs: tuple
    consumed: tuple
    remaining: tuple
    products: tuple
    measured: tuple
    yields: tuple


def calculate(solution, property_rows, reactant_inputs, measured_products=None):
    rows=list(property_rows)
    nleft=len(solution.left)
    species=solution.left+solution.right
    if len(rows)!=len(species) or any(r.formula!=sp.formula or r.coefficient!=int(c) for r,sp,c in zip(rows,species,solution.coefficients)):
        raise u.UnitError('물성 정보와 승인된 균형식이 일치하지 않습니다. 다시 검증하세요.')
    if any(r.phase=='electron' for r in rows):
        raise u.UnitError('전자 반쪽 반응식은 실제 시약 투입량을 결정할 수 없습니다. 완전한 산화환원 반응식을 입력하세요.')
    if len(reactant_inputs)!=nleft:
        raise u.UnitError('모든 반응물의 실제 투입량을 입력하세요.')
    inputs=[to_moles(r,v,un) for r,(v,un) in zip(rows[:nleft],reactant_inputs)]
    ans=u.calculate_batch(solution,[{'mol':x} for x in inputs]+[{} for _ in solution.right],convert_quantities=False)
    actual=[]; yields=[]
    measures=measured_products if measured_products is not None else [('', 'mol')]*len(solution.right)
    if len(measures)!=len(solution.right):raise u.UnitError('생성물 수와 측정량 행 수가 일치하지 않습니다.')
    for row,theory,(value,unit) in zip(rows[nleft:],ans['exact_products'],measures):
        if not str(value).strip():
            actual.append(None);yields.append(None);continue
        n=to_moles(row,value,unit)
        actual.append(n)
        yields.append(n/theory*100 if theory>0 else None)
    return BatchResult(ans['exact_extent'],tuple(ans['limiting_indices']),tuple(ans['exact_inputs']),tuple(ans['exact_used']),tuple(ans['exact_remaining']),tuple(ans['exact_products']),tuple(actual),tuple(yields))
