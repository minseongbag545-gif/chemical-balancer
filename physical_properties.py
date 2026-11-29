"""Conservative OFFLINE physical property references for Chemical Balancer 9.5.

A chemical formula is not a unique compound identifier. These entries are
representative named compounds, NOT universal properties of every isomer.
Only list numbers where a reasonably traceable reference exists. Missing
properties are returned as missing rather than inferred from stoichiometry.
All density figures are for the material phase stated, at 25 C unless noted.
Boiling/melting points are approximately 1 atm unless otherwise stated.
"""
from dataclasses import dataclass
from typing import Optional

@dataclass(frozen=True)
class Property:
    name: str
    phase: str
    density: Optional[str] = None   # 25 C g/mL; solid density isn't for liquid volume
    mp: Optional[str] = None
    bp: Optional[str] = None
    source: str = ''
    caveat: str = ''

# Cite original data links in README. `phase` refers to pure substances.
PROPERTIES = {
    'H2O': Property('물', 'liquid', '0.997047', '0°C', '100°C',
                    'https://www.nist.gov/publications/nist-standard-reference-database-10-thermophysical-properties-fluid-systems',
                    '순수 물·약 1 atm; 녹는점과 끓는점은 압력에 따라 달라집니다.'),
    'H2O2': Property('과산화수소 (순수)', 'liquid', '1.4425', '−0.43°C', '약 150.2°C (분해 가능)',
                     'https://www.epfl.ch/labs/lsci/wp-content/uploads/2018/09/perxoide-property.pdf',
                     '시판 과산화수소수(예: 3%, 30%)의 밀도와는 다릅니다.'),
    'C6H8O6': Property('L-아스코르빈산 (추정)', 'solid', '1.65', '190–192°C (분해)', None,
                       'https://www.inchem.org/documents/icsc/icsc/eics0379.htm',
                       '분자식만으로 아스코르빈산을 확정할 수 없습니다. 밀도는 고체 밀도입니다.'),
    'C6H6O6': Property('데히드로아스코르빈산 (추정)', 'solid', None, '약 225°C (분해)', None,
                       'https://pubchem.ncbi.nlm.nih.gov/compound/dehydroascorbic_acid',
                       '분자식만으로 특정 이성질체를 확정할 수 없습니다.'),
    'NaCl': Property('염화나트륨', 'solid', '2.165', '801°C', '약 1465°C',
                     'https://pubchem.ncbi.nlm.nih.gov/compound/Sodium-chloride'),
    'CaCO3': Property('탄산칼슘', 'solid', None, '가열 시 분해 (온도·분압에 의존)', None,
                      'https://pubchem.ncbi.nlm.nih.gov/compound/Calcium-carbonate',
                      '분해 거동은 CO₂ 분압에 따라 달라집니다.'),
    'HCl': Property('염화수소 (순수 기체)', 'gas', None, '약 −114.2°C', '약 −85°C',
                    'https://pubchem.ncbi.nlm.nih.gov/compound/Hydrogen-chloride',
                    'HCl(aq) 수용액과 다릅니다.'),
    'CO2': Property('이산화탄소', 'gas', None, '1 atm에서는 액체상 없음', '−78.5°C (1 atm 승화)',
                    'https://pubchem.ncbi.nlm.nih.gov/compound/Carbon-dioxide',
                    '표의 −78.5°C는 끓는점이 아니라 승화점입니다.'),
    'O2': Property('산소', 'gas', None, '약 −218.8°C', '약 −183.0°C',
                   'https://pubchem.ncbi.nlm.nih.gov/compound/Oxygen'),
    'H2': Property('수소', 'gas', None, '약 −259.2°C', '약 −252.9°C',
                   'https://pubchem.ncbi.nlm.nih.gov/compound/Hydrogen'),
    'N2': Property('질소', 'gas', None, '약 −210.0°C', '약 −195.8°C',
                   'https://pubchem.ncbi.nlm.nih.gov/compound/Nitrogen'),
    'CO': Property('일산화탄소', 'gas', None, '약 −205°C', '약 −191.5°C',
                   'https://pubchem.ncbi.nlm.nih.gov/compound/Carbon-monoxide'),
    'CaCl2': Property('무수 염화칼슘', 'solid', None, '약 772°C', None,
                     'https://pubchem.ncbi.nlm.nih.gov/compound/Calcium-chloride',
                     '수화물과는 다른 물성입니다.'),
    'C6H12O6': Property('포도당 (예시 이성질체)', 'solid', None, None, None,
                       'https://pubchem.ncbi.nlm.nih.gov/compound/Glucose',
                       '분자식만으로 포도당과 과당 등 이성질체를 구분할 수 없습니다.'),
    'C2H5OH': Property('에탄올', 'liquid', '0.7852', '약 −114.1°C', '약 78.37°C',
                       'https://pubchem.ncbi.nlm.nih.gov/compound/Ethanol',
                       '25°C 순수 에탄올 밀도. 시판 알코올 혼합물은 다릅니다.'),
    'CH3CH2OH': Property('에탄올', 'liquid', '0.7852', '약 −114.1°C', '약 78.37°C',
                         'https://pubchem.ncbi.nlm.nih.gov/compound/Ethanol'),
    'CH3OH': Property('메탄올', 'liquid', '0.7865', '약 −97.6°C', '약 64.7°C',
                      'https://pubchem.ncbi.nlm.nih.gov/compound/Methanol'),
}

STATE_LABEL = {
    'solid':'고체', 'liquid':'액체', 'gas':'기체',
    'aqueous':'수용액', 'unknown':'미확인'
}


def get_property(species):
    """Only retrieve entries for formulas without isotope enrichment or charge."""
    if species.charge or species.isotope_labels:
        return None
    return PROPERTIES.get(species.formula)


def physical_summary(species, phase, molar_mass=None):
    """Conservative, human-readable display; do not invent unknown values."""
    prop = get_property(species)
    text = [f'25°C 상태: {STATE_LABEL.get(phase, "미확인")}']
    if prop is None:
        text.append('어는점/녹는점: 자료 미등록')
        text.append('끓는점: 자료 미등록')
        if phase == 'gas' and molar_mass is not None:
            import lab_units as u
            # Ideal gas approximation, 25°C 1 atm
            rho = molar_mass / (u.R_L_ATM_PER_MOL_K * u.T_25_K)
            text.append(f'기체 밀도: 약 {u.format_number(rho)} g/L (이상기체)')
        else:
            text.append('밀도: 자료 미등록')
        text.append('화학식만으로 특정 물질·상태를 확정하지 못할 수 있습니다.')
        return ' | '.join(text)
    text.insert(0, prop.name)
    text.append(f'어는점/녹는점: {prop.mp or "자료 미확인"}')
    text.append(f'끓는점: {prop.bp or "자료 미확인"}')
    if phase == 'gas' and molar_mass is not None:
        import lab_units as u
        rho = molar_mass / (u.R_L_ATM_PER_MOL_K * u.T_25_K)
        text.append(f'기체 밀도: 약 {u.format_number(rho)} g/L (25°C·1 atm 이상기체)')
    elif prop.density:
        text.append(f'{"고체" if prop.phase == "solid" else "순수 액체"} 밀도: 약 {prop.density} g/mL (25°C)')
    else:
        text.append('밀도: 자료 미확인')
    if prop.caveat:
        text.append('주의: '+prop.caveat)
    return ' | '.join(text)
