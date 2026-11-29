"""Offline chemical stoichiometry to practical 25 C units.

Converts moles -> grams (solid), liters (pure liquid using density),
liters (gas at temperature/pressure, ideal-gas approximation), or
liters (aqueous solution using solute molarity). Never estimates density,
concentration or state for unidentified substances.

Standard atomic weights are approximate representative values. Explicit
isotopes use the listed isotope masses instead of natural atomic weights.
Decimal is used for quantities; stoichiometric coefficients stay integers.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
from typing import Optional
from fractions import Fraction
import re

# Generated from RDKit periodic table (representative standard atomic masses),
# as representative approximate values. For high-accuracy work, compare with
# CIAAW/IUPAC standard atomic-weight intervals. Some values are rounded/older.
ATOMIC_WEIGHTS = dict(item.split(':') for item in """H:1.008 He:4.003 Li:6.941 Be:9.012 B:10.812 C:12.011 N:14.007 O:15.999 F:18.998 Ne:20.18 Na:22.99 Mg:24.305 Al:26.982 Si:28.086 P:30.974 S:32.067 Cl:35.453 Ar:39.948 K:39.098 Ca:40.078 Sc:44.956 Ti:47.867 V:50.944 Cr:51.996 Mn:54.938 Fe:55.845 Co:58.933 Ni:58.693 Cu:63.546 Zn:65.39 Ga:69.723 Ge:72.61 As:74.922 Se:78.96 Br:79.904 Kr:83.8 Rb:85.468 Sr:87.62 Y:88.906 Zr:91.224 Nb:92.906 Mo:95.94 Tc:98.0 Ru:101.07 Rh:102.906 Pd:106.42 Ag:107.868 Cd:112.412 In:114.818 Sn:118.711 Sb:121.76 Te:127.6 I:126.904 Xe:131.29 Cs:132.905 Ba:137.328 La:138.906 Ce:140.116 Pr:140.908 Nd:144.24 Pm:145.0 Sm:150.36 Eu:151.964 Gd:157.25 Tb:158.925 Dy:162.5 Ho:164.93 Er:167.26 Tm:168.934 Yb:173.04 Lu:174.967 Hf:178.49 Ta:180.948 W:183.84 Re:186.207 Os:190.23 Ir:192.217 Pt:195.078 Au:196.967 Hg:200.59 Tl:204.383 Pb:207.2 Bi:208.98 Po:209.0 At:210.0 Rn:222.0 Fr:223.0 Ra:226.0 Ac:227.0 Th:232.038 Pa:231.036 U:238.029 Np:237.0 Pu:244.0 Am:243.0 Cm:247.0 Bk:247.0 Cf:251.0 Es:252.0 Fm:257.0 Md:258.0 No:259.0 Lr:262.0 Rf:267.0 Db:268.0 Sg:269.0 Bh:270.0 Hs:269.0 Mt:278.0 Ds:281.0 Rg:281.0 Cn:285.0 Nh:284.0 Fl:289.0 Mc:288.0 Lv:293.0 Ts:292.0 Og:294.0""".split())
ISOTOPE_MASSES = dict(item.split(':') for item in """^1H:1.007825032 ^2H:2.014101778 ^3H:3.016049278 ^12C:12.0 ^13C:13.00335484 ^14C:14.00324199 ^14N:14.003074 ^15N:15.0001089 ^16O:15.99491462 ^17O:16.9991317 ^18O:17.999161 ^32S:31.972071 ^33S:32.97145876 ^34S:33.9678669 ^35Cl:34.96885268 ^37Cl:36.96590259 ^54Fe:53.9396105 ^56Fe:55.9349375 ^57Fe:56.935394 ^58Fe:57.9332756 ^63Cu:62.9295975 ^65Cu:64.9277895 ^107Ag:106.905097 ^109Ag:108.904752 ^194Pt:193.9626803 ^195Pt:194.9647911 ^196Pt:195.9649515""".split())

# Pure substance reference densities at 25 C, g/mL, NOT aqueous reagents.
# Water: NISTIR 7383 equation evaluated at 25 C ~0.997047 g/mL.
# Methanol/ethanol/acetone: 25 C observed values in J. Chem. Eng. Japan,
# 4 (1971), 311-313 (doi/pdf as in README).
# Reference density assumes composition/purity corresponding to the source.
PURE_LIQUID_25C_DENSITIES = {
    'H2O': '0.997047',
    'H2O2': '1.4425',
    'CH3OH': '0.7865',
    'C2H5OH': '0.7852',
    'CH3CH2OH': '0.7852',
    'CH3COCH3': '0.7847',
}

SOLIDS_25C = set('''NaCl KCl CaCO3 MgO Fe2O3 Fe3O4 FeO CuO Al2O3 ZnO
NaOH KOH NaHCO3 Na2CO3 K2CO3 KNO3 KMnO4 K2Cr2O7 AgNO3 NH4Cl
Fe Cu Zn Ag Al Mg Ca C S P I2 CuSO4 MgSO4 K2SO4 Na2SO4 CaSO4
BaSO4 Ca(OH)2 CaCl2 KBr KI C6H12O6 SiO2 NaF KClO3 NH4NO3
PbO2 Pt Au Sn Na2S FeSO4 C6H8O6 C6H6O6'''.split())
LIQUIDS_25C = set(PURE_LIQUID_25C_DENSITIES) | set('''H2O2 H2SO4 HNO3
CH3COOH C6H6 C7H8 Br2 Hg C3H8O3 C2H5OC2H5'''.split())
GASES_25C = set('''H2 O2 N2 CO2 CO CH4 C2H4 C2H6 NH3 Cl2 F2
HCl HBr HF SO2 NO NO2 N2O Ar He Ne Xe Kr O3 H2S'''.split())
PHASES = ('solid', 'liquid', 'gas', 'aqueous', 'unknown')
PHASE_LABELS = {'solid':'고체 (g)', 'liquid':'순수 액체 (L)',
                'gas':'기체 (L; 1 atm 기본)', 'aqueous':'수용액 (L; mol/L 필요)',
                'unknown':'상태 미확인 (mol만)'}
R_L_ATM_PER_MOL_K = Decimal('0.082057366080960')
T_25_K = Decimal('298.15')

@dataclass(frozen=True)
class Quantity:
    formula: str
    moles: Decimal
    molar_mass: Optional[Decimal]
    phase: str
    mass_g: Optional[Decimal]
    volume_l: Optional[Decimal]
    unit: str
    display: str
    comment: str = ''

class UnitError(ValueError):
    pass


def number(raw, label='수치', *, allow_zero=True):
    """Parse decimal/scientific/fraction as exact Decimal; no float input."""
    val = str(raw or '').strip().replace(',', '')
    if not val:
        raise UnitError(f'{label}을(를) 입력해 주세요.')
    try:
        if '/' in val:
            a, b = val.split('/')
            out = Decimal(a) / Decimal(b)
        else:
            out = Decimal(val)
    except (InvalidOperation, ZeroDivisionError, ValueError, ArithmeticError):
        raise UnitError(f'{label} 숫자 형식이 올바르지 않습니다: {val}')
    if not out.is_finite() or out < 0 or (out == 0 and not allow_zero) or out > Decimal('1e15'):
        raise UnitError(f'{label}은(는) {"0 이상" if allow_zero else "0 초과"} 10^15 이하의 유한한 수여야 합니다.')
    return out


def decimal_fraction(sympy_rational):
    """Exact rational -> high precision Decimal, for stoichiometric mol ratios."""
    with localcontext() as ctx:
        ctx.prec = 35
        return Decimal(int(sympy_rational.p)) / Decimal(int(sympy_rational.q))


def molar_mass(species):
    """g/mol of a parsed v9.x Species; None when isotope mass unknown."""
    keys = species.isotope_atoms or species.atoms
    total = Decimal(0)
    for symbol, count in keys.items():
        value = ISOTOPE_MASSES.get(symbol) if symbol.startswith('^') else ATOMIC_WEIGHTS.get(symbol)
        if value is None:
            return None
        total += Decimal(value) * decimal_fraction(count)
    return total


def phase_hint(species):
    """Physical state of a small known exact-formula library, else unknown."""
    if species.formula == 'e^-':
        return 'unknown'
    # A charged ion is assumed to require an explicitly specified solution
    # to calculate laboratory volume. Free ions are not pure liquids.
    if species.charge:
        return 'aqueous'
    formula = species.formula
    if species.isotope_labels:
        # Isotopically enriched substances require separate density confirmation.
        # Their phase might be analogous, but never infer enriched density.
        return 'unknown'
    if formula in SOLIDS_25C: return 'solid'
    if formula in LIQUIDS_25C: return 'liquid'
    if formula in GASES_25C: return 'gas'
    return 'unknown'


def density_hint(species):
    if species.isotope_labels or species.charge:
        return ''
    return PURE_LIQUID_25C_DENSITIES.get(species.formula, '')


def convert(species, moles, phase, *, density='', concentration='', pressure='1',
            molar_mass_override=''):
    """Return calculated quantity for one species, withholding unsupported guesses."""
    n = number(moles, '몰수') if not isinstance(moles, Decimal) else moles
    if phase not in PHASES:
        raise UnitError('물질 상태를 올바르게 선택해 주세요.')
    M = number(molar_mass_override, '수동 몰질량', allow_zero=False) if str(molar_mass_override).strip() else molar_mass(species)
    mass = n * M if M is not None else None
    vol = None
    unit = 'mol'
    comment = ''
    if phase == 'solid':
        if mass is None:
            comment = '몰질량 정보가 없어 g로 환산할 수 없습니다. 몰질량을 입력해 주세요.'
        else:
            unit = 'g'
    elif phase == 'liquid':
        if not str(density).strip():
            comment = '25°C 순수 액체 밀도(g/mL)가 필요합니다. 원액/혼합액을 확인하세요.'
        elif mass is None:
            comment = '몰질량 정보가 없어 L로 환산할 수 없습니다.'
        else:
            rho = number(density, '밀도', allow_zero=False)
            vol = mass / rho / Decimal(1000)
            unit = 'L'
    elif phase == 'aqueous':
        if not str(concentration).strip():
            comment = '수용액은 몰농도(mol/L)가 있어야 L로 환산할 수 있습니다.'
        else:
            c = number(concentration, '몰농도', allow_zero=False)
            vol = n / c
            unit = 'L'
    elif phase == 'gas':
        p = number(pressure, '기체 압력(atm)', allow_zero=False)
        vol = n * R_L_ATM_PER_MOL_K * T_25_K / p
        unit = 'L'
        comment = '25°C 이상기체 근사치: 실제 기체와 기압에 따라 달라집니다.'
    else:
        comment = '25°C 물질 상태가 확인되지 않아 mol만 표시합니다.'

    if unit == 'g':
        # Store the physical amount in grams, but display a suitable mass unit.
        display = automatic_display(mass, 'g')
    elif unit == 'L':
        # Store the physical amount in liters, but display mL below 1 L.
        display = automatic_display(vol, 'L')
    else:
        display = f'{format_number(n)} mol'
    return Quantity(species.formula, n, M, phase, mass, vol, unit, display, comment)


def automatic_display(value, base_unit):
    """Choose presentation unit without changing the underlying quantity.

    Mass:   < 1 g -> mg; 1 to <1000 g -> g; >= 1000 g -> kg.
    Volume: < 1 L -> mL; >= 1 L -> L.
    Never convert grams to milliliters: they measure different dimensions.
    This is exact Decimal arithmetic until the six-significant-digit display.
    """
    v = Decimal(value)
    if not v.is_finite() or v < 0:
        raise UnitError('단위 자동 변환에는 0 이상의 유한한 양이 필요합니다.')
    if base_unit == 'g':
        if v >= Decimal('1000'):
            return f'{format_number(v / Decimal(1000))} kg'
        if v < Decimal('1'):
            return f'{format_number(v * Decimal(1000))} mg'
        return f'{format_number(v)} g'
    if base_unit == 'L':
        if v < Decimal('1'):
            return f'{format_number(v * Decimal(1000))} mL'
        return f'{format_number(v)} L'
    raise UnitError(f'알 수 없는 기준 단위: {base_unit}')


def format_number(value, sig=6):
    if value is None: return '—'
    v = Decimal(value)
    result = format(v, f'.{sig}g')
    # Decimal general formatting may retain zeros (999.990). Remove these
    # cosmetic zeros without changing the underlying exact quantity.
    if 'e' in result.lower():
        significand, exponent = result.lower().split('e', 1)
        return significand.rstrip('0').rstrip('.') + 'e' + exponent
    return result.rstrip('0').rstrip('.') if '.' in result else result


def fraction_decimal(value):
    if value is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 35
        return Decimal(value.numerator) / Decimal(value.denominator)


def calculate_batch(solution, rows, *, pressure='1', convert_quantities=True):
    """Exact limiting-reagent arithmetic; optional legacy 25 C conversion.

    Actual-lab UI uses convert_quantities=False, reusing its validated
    temperature-dependent conversion factors instead of the old 25 C helper.
    """
    species = solution.left + solution.right
    nleft = len(solution.left)
    coeffs = [int(c) for c in solution.coefficients]
    rows = list(rows)
    if len(species) != len(rows) or len(coeffs) != len(rows):
        raise UnitError('물질 수와 입력 행 수가 일치하지 않습니다.')
    if not nleft or not solution.right or any(c <= 0 for c in coeffs):
        raise UnitError('모든 계수가 양수인 균형식이 필요합니다.')
    inputs = []
    missing = []
    for idx in range(nleft):
        raw = rows[idx].get('mol', '')
        if raw is None or not str(raw).strip():
            missing.append(idx)
            inputs.append(None)
        else:
            # Retain exact fractions from g/mL conversion; decimal input is exact.
            if isinstance(raw, Fraction):
                f = raw
            else:
                f = Fraction(number(raw, f'반응물 {idx+1}의 mol'))
            if f < 0:
                raise UnitError('몰수는 0 이상이어야 합니다.')
            inputs.append(f)
    extent = min(inputs[i] / coeffs[i] for i in range(nleft)) if not missing else None
    used = [None if extent is None else extent*c for c in coeffs[:nleft]]
    left_over = [None if extent is None else x-y for x,y in zip(inputs,used)]
    products = [None if extent is None else extent*c for c in coeffs[nleft:]]
    outputs = []
    if convert_quantities:
        for sp, row, moles in zip(species, rows, inputs+products):
            outputs.append(None if moles is None else convert(
                sp, fraction_decimal(moles), row.get('phase',phase_hint(sp)),
                density=row.get('density',''), concentration=row.get('concentration',''),
                pressure=pressure,molar_mass_override=row.get('molar_mass','')))
    return {
        'converted': outputs,
        'reaction_extent_mol': fraction_decimal(extent),
        'limiting_indices': [] if extent is None else [i for i,v in enumerate(inputs) if v/coeffs[i]==extent],
        'reactant_consumed_mol': [fraction_decimal(x) for x in used],
        'reactant_remaining_mol': [fraction_decimal(x) for x in left_over],
        'product_mol': [fraction_decimal(x) for x in products],
        'missing_reactants': missing,
        'exact_extent': extent, 'exact_inputs': inputs, 'exact_used': used,
        'exact_remaining': left_over, 'exact_products': products,
    }
