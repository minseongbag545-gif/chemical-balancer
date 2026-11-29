"""Mass balance and volume for a user-characterized 25 C aqueous solution.

Reaction formula alone NEVER fixes aqueous concentration, density or solvent ratio.
The user selects mass percent or molarity and optionally supplies measured
solution density. Solvent is assumed pure water and no other solute is present.
"""
from dataclasses import dataclass
from decimal import Decimal
import lab_units as u

WATER_DENSITY_G_ML_25C = Decimal('0.997047')

@dataclass(frozen=True)
class AqueousResult:
    solute_mass_g: Decimal
    solute_fraction: Decimal | None
    solution_mass_g: Decimal | None
    water_mass_g: Decimal | None
    solution_volume_l: Decimal | None
    water_volume_l: Decimal | None
    annotation: str


def calculate(moles, molar_mass, *, method='mass_percent', concentration='', solution_density=''):
    n = u.number(moles, '용질 몰수')
    if molar_mass is None:
        raise u.UnitError('용질 몰질량을 확인할 수 없어 수용액 비율을 계산할 수 없습니다.')
    molar_mass = Decimal(str(molar_mass))
    solute = n * molar_mass
    raw_density = str(solution_density or '').strip()
    rho = u.number(raw_density,'용액 밀도(g/mL)',allow_zero=False) if raw_density else None
    if method == 'mass_percent':
        percent = u.number(concentration,'질량백분율(%)',allow_zero=False)
        if percent >= 100:
            raise u.UnitError('수용액에는 물이 포함되므로 질량백분율은 100% 미만이어야 합니다.')
        fraction = percent/Decimal(100)
        total_mass = solute / fraction
        water_mass = total_mass - solute
        total_volume = (total_mass / rho / Decimal(1000)) if rho is not None else None
        water_volume = water_mass / WATER_DENSITY_G_ML_25C / Decimal(1000)
        annotation = ('실제 용액 밀도가 없으므로 용액 L는 표시하지 않습니다.'
                      if total_volume is None else
                      '용액 전체 부피는 입력된 용액 밀도 기준입니다.')
    elif method == 'molarity':
        concentration_M = u.number(concentration,'몰농도(mol/L)',allow_zero=False)
        total_volume = n/concentration_M
        total_mass = total_volume * rho * Decimal(1000) if rho is not None else None
        water_mass = (total_mass-solute) if total_mass is not None else None
        if water_mass is not None and water_mass < 0:
            raise u.UnitError('입력한 몰농도와 용액 밀도로는 용질 질량이 용액 총질량보다 큽니다.')
        fraction = solute/total_mass if total_mass and total_mass>0 else None
        water_volume = water_mass/WATER_DENSITY_G_ML_25C/Decimal(1000) if water_mass is not None else None
        annotation = ('용액 밀도가 없어 물 질량·용매/용액 비율은 알 수 없습니다.'
                      if rho is None else
                      '용액 총질량·물 질량은 입력된 용액 밀도에 근거합니다.')
    else:
        raise u.UnitError('농도 입력 방식은 질량% 또는 mol/L만 지원합니다.')
    return AqueousResult(solute, fraction, total_mass, water_mass, total_volume, water_volume, annotation)


def render(result):
    fmt = lambda n, unit: '미확인' if n is None else u.automatic_display(n, unit)
    parts = [f'용질 {fmt(result.solute_mass_g,"g")}',
             f'수용액 총질량 {fmt(result.solution_mass_g,"g")}',
             f'물(용매) 질량 {fmt(result.water_mass_g,"g")}',
             f'수용액 전체부피 {fmt(result.solution_volume_l,"L")}',
             f'물 자체 부피(근사) {fmt(result.water_volume_l,"L")}']
    if result.solute_fraction is not None:
        parts.append(f'질량비 용질:물 = {u.format_number(result.solute_fraction*100)}:{u.format_number((1-result.solute_fraction)*100)}')
    return ' | '.join(parts)+'\n'+result.annotation
