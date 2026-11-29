"""Charge-aware interpretation for stoichiometric lab *equivalents*.

Uses the exact v9.0 species parser.  Never assigns a density or an intrinsic
boiling point to a free ion, and never claims ions can be weighed as bottles of
independent reagents.  Relative numeric ratios are informational only.
"""
from decimal import Decimal

# CODATA electron mass, approximately 0.000548579909 g per mol of electrons.
# Neutral-atom standard weights in lab_units already include bound electrons.
ELECTRON_MOLAR_MASS_G = Decimal('0.000548579909')


def classify_ion(species):
    """'electron', 'ion' or None; species is parsed by balancer_engine_v9_6."""
    if species.formula == 'e^-':
        return 'electron'
    if species.charge:
        return 'ion'
    return None


def ion_molar_mass(neutral_atom_mass, charge):
    """Approximate ion mass in g/mol, from neutral atomic masses.

    Bound-electron energies are neglected; estimates use rounded atomic weights.
    """
    if neutral_atom_mass is None:
        return None
    return neutral_atom_mass - Decimal(charge) * ELECTRON_MOLAR_MASS_G


def charge_text(charge):
    if not charge:return '0'
    return ('+' if charge>0 else '-') + str(abs(charge))


def physical_summary(species, molar_mass):
    if classify_ion(species)=='electron':
        return ('입력 종류: 전자 e^- | 전하: -1 | 원소 원자 수: 0 | '
                '반응식의 전자·전하 보존에만 사용 | 독립적인 시약의 밀도·녹는점·끓는점은 해당 없음')
    text=(f'입력 종류: 전하를 띤 화학종(이온) | 전하: {charge_text(species.charge)} | '
          '25°C 상태: 단독 물질로 확정 불가 (보통 용액/염의 구성 성분) | '
          '독립 이온의 밀도·녹는점·끓는점은 적용 불가')
    if molar_mass is not None:
        text+=f' | 이온 상당 몰질량(근사): {molar_mass.normalize()} g/mol'
    return text
