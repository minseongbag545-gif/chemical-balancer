#!/usr/bin/env python3
"""Chemical Balancer 9.0 — exact stoichiometric calculation and Flet UI.

Requires: sympy>=1.12, flet>=0.25 (Flet 1.x recommended).
Use --test to run engine self-checks, --cli to balance from the terminal.
Charge notation: Fe^2+, SO4^2-, e^-; hydrates: CuSO4·5H2O.
"""
from __future__ import annotations

import argparse
import itertools
import asyncio
import time
import math
import re
import sys
from dataclasses import dataclass
from functools import reduce
from typing import Dict, List, Tuple

from sympy import Eq, Matrix, Rational, symbols
from repair_settings import DEFAULT_EDITS, EDIT_RANGE, validate_max_edits


# Current 118 element symbols. For cases where capitalization is ambiguous, use
# canonical element casing; only strictly unambiguous lowercase input is repaired.
ELEMENT_SYMBOLS = """H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og""".split()
ELEMENT_SET = set(ELEMENT_SYMBOLS)
# Frequent two-character element symbols preferred when restoring fully lowercase text.
COMMON_DOUBLE = {"he", "li", "be", "ne", "na", "mg", "al", "si", "cl", "ar", "ca", "sc", "ti", "cr", "mn", "fe", "ni", "cu", "zn", "ga", "ge", "as", "se", "br", "kr", "ag", "ba", "pt", "au", "pb", "sn", "hg", "sr", "rb", "cd", "pd", "sb"}

class FormulaError(ValueError):
    pass

@dataclass
class Species:
    formula: str
    atoms: Dict[str, Rational]
    charge: int = 0
    isotope_labels: bool = False
    isotope_atoms: Dict[str, Rational] | None = None

@dataclass
class Solution:
    formatted: str
    normalized: str
    coefficients: List[int]
    elements: List[str]
    left: List[Species]
    right: List[Species]
    note: str = ""
    zero_terms: Tuple[str, ...] = ()
    full_equation: str = ""
    isotope_conservation: bool = False


@dataclass
class Completion:
    title: str
    additions: str
    equation: str
    result: Solution
    warning: str

@dataclass
class Assessment:
    kind: str  # original, zero, proposed, error
    original_error: str
    result: Solution | None
    completions: List[Completion]


def normalize_equation(text: str) -> str:
    text = (text or "").strip()
    for token in ("⟶", "➔", "→", "⇒", "⟹", "=>", "⇌", "↔", "⟷"):
        text = text.replace(token, "->")
    # An equals sign inside CH3-CH=CH-CH3 is a chemical double bond,
    # not a reaction arrow. Support = as an arrow only for simple formulas.
    if "->" not in text and text.count("=") == 1:
        text = text.replace("=", "->")
    text = re.sub(r"\s+", "", text)
    if text.count('->') != 1:
        raise FormulaError("반응 화살표가 하나 필요합니다. 예: H2 + O2 -> H2O")
    if not all(text.split('->')):
        raise FormulaError("화살표 양쪽에 반응물과 생성물이 필요합니다.")
    return text


def split_species(side: str) -> List[str]:
    """Split a reaction side while preserving terminal ionic '+' signs.

    Examples after whitespace removal:
      Cu+Ag+      -> [Cu, Ag+]
      Cu2++Ag     -> [Cu2+, Ag]
      Fe^2++OH^-  -> [Fe^2+, OH^-]
    A '+' is a charge mark if it is followed by another '+', or ends
    the reaction side. Otherwise it is the separator between species.
    """
    parts: List[str] = []
    start = 0
    for i, char in enumerate(side):
        if char != '+':
            continue
        if i == len(side) - 1 or side[i + 1] == '+':
            continue
        part = side[start:i]
        if not part:
            raise FormulaError("'+' 주변에 빈 화학식이 있습니다.")
        parts.append(part)
        start = i + 1
    part = side[start:]
    if not part or part == '+':
        raise FormulaError("'+' 주변에 빈 화학식이 있습니다.")
    parts.append(part)
    return parts


def restore_case(raw: str) -> str:
    """Restore fully lowercase formulas via lightweight chemical conventions.

    If an uppercase symbol is already supplied, preserve capitalization as given.
    Lowercase strings sometimes have multiple interpretations; caller is informed.
    """
    if not raw or any(c.isupper() for c in raw):
        return raw
    # Frequent molecular formulas where element symbols are otherwise ambiguous.
    popular = {"co": "CO", "co2": "CO2", "no": "NO", "no2": "NO2",
               "n2o": "N2O", "n2o4": "N2O4", "n2o5": "N2O5", "so2": "SO2",
               "so3": "SO3", "h2o": "H2O", "h2o2": "H2O2", "nacl": "NaCl",
               "hcl": "HCl", "hbr": "HBr", "hno3": "HNO3", "h2so4": "H2SO4",
               "caco3": "CaCO3", "nahco3": "NaHCO3", "naoh": "NaOH",
               "koh": "KOH", "nh3": "NH3", "nh4": "NH4", "ch4": "CH4",
               "c2h5oh": "C2H5OH", "fe2o3": "Fe2O3", "feo": "FeO",
               "fe3o4": "Fe3O4", "cuso4": "CuSO4", "kmno4": "KMnO4"}
    if raw in popular:
        return popular[raw]
    out = []
    i = 0
    while i < len(raw):
        c = raw[i]
        if c.isalpha():
            two = raw[i:i+2]
            if len(two) == 2 and two in COMMON_DOUBLE:
                out.append(two.capitalize())
                i += 2
            else:
                out.append(c.upper())
                i += 1
        else:
            out.append(c)
            i += 1
    return ''.join(out)


def parse_formula(formula: str, separate_isotopes: bool = False) -> Dict[str, Rational]:
    """Parse a neutral formula with (), [], {}, and hydrate separators.

    Hydrate fragments can start with a multiplier, e.g. CuSO4·5H2O.
    Only a chemical parser is used: unmatched symbols/characters are errors.
    """
    if not formula:
        raise FormulaError("빈 화학식은 사용할 수 없습니다.")
    if len(formula) > 500:
        raise FormulaError("화학식은 500자 이하로 입력해 주세요.")
    aggregate: Dict[str, Rational] = {}
    fragments = formula.replace('⋅', '·').split('·')  # Period is reserved for decimal stoichiometric subscripts.
    if any(not f for f in fragments):
        raise FormulaError("수화물 구분점 주변에 빈 부분이 있습니다.")
    for fragment in fragments:
        # Decimal hydrate coefficients are exact rational quantities:
        # '·3.7H2O' -> 37/10 H2O; '·0.5H2O' -> 1/2 H2O.
        # An isotope prefix (^18O) was normalized before entering this parser.
        m = re.match(r'^(\d+(?:\.\d+)?)(?=[A-Z({\[])', fragment)
        multiplier = Rational(m.group(1)) if m else Rational(1)
        if m:
            fragment = fragment[m.end():]
        if not fragment or multiplier < 0:
            raise FormulaError("수화물 계수와 화학식을 확인해 주세요.")
        pos = 0
        pairs = {'(': ')', '[': ']', '{': '}'}
        def parse_group(end: str | None = None, depth: int = 0) -> Dict[str, Rational]:
            nonlocal pos
            if depth > 30:
                raise FormulaError("괄호 중첩이 너무 깊습니다.")
            acc: Dict[str, Rational] = {}
            while pos < len(fragment):
                c = fragment[pos]
                if c in ')]}':
                    if c != end:
                        raise FormulaError(f"괄호가 맞지 않습니다: {formula}")
                    pos += 1
                    return acc
                if c in pairs:
                    pos += 1
                    sub = parse_group(pairs[c], depth + 1)
                    if not sub:
                        raise FormulaError("빈 괄호는 허용하지 않습니다.")
                    factor = read_number(allow_zero=True)
                    if factor:
                        for e, count in sub.items():
                            acc[e] = acc.get(e, 0) + count * factor
                elif c == '^':
                    # The isotope prefix attaches to exactly one element symbol.
                    # E.g. KMn^18O4: 4 atoms of explicitly labeled oxygen-18.
                    pos += 1
                    start = pos
                    while pos < len(fragment) and fragment[pos].isdigit():
                        pos += 1
                    if start == pos or pos >= len(fragment) or not fragment[pos].isupper():
                        raise FormulaError(f"동위원소를 ^18O처럼 표시해 주세요: {formula}")
                    mass = fragment[start:pos]
                    symbol = fragment[pos]
                    pos += 1
                    if pos < len(fragment) and fragment[pos].islower():
                        symbol += fragment[pos]
                        pos += 1
                    if symbol not in ELEMENT_SET:
                        raise FormulaError(f"알 수 없는 동위원소 원소 기호: {symbol}")
                    key = f'^{mass}{symbol}' if separate_isotopes else symbol
                    acc[key] = acc.get(key, Rational(0)) + read_number()
                elif c.isupper():
                    symbol = c
                    pos += 1
                    if pos < len(fragment) and fragment[pos].islower():
                        symbol += fragment[pos]
                        pos += 1
                    if symbol not in ELEMENT_SET:
                        raise FormulaError(f"알 수 없는 원소 기호: {symbol}")
                    acc[symbol] = acc.get(symbol, 0) + read_number()
                else:
                    raise FormulaError(f"해석할 수 없는 문자 '{c}' (위치 {pos+1}): {formula}")
            if end is not None:
                raise FormulaError(f"닫는 괄호 '{end}'가 없습니다.")
            return acc
        def read_number(allow_zero: bool = False) -> Rational:
            nonlocal pos
            begin = pos
            while pos < len(fragment) and fragment[pos].isdigit():
                pos += 1
            if pos < len(fragment) and fragment[pos] == '.':
                if pos + 1 >= len(fragment) or not fragment[pos+1].isdigit():
                    raise FormulaError("소수점 뒤에 숫자가 필요합니다. 수화물은 ·로 구분하세요.")
                pos += 1
                while pos < len(fragment) and fragment[pos].isdigit():
                    pos += 1
            if begin == pos:
                return Rational(1)
            count = Rational(fragment[begin:pos])
            if count < 0 or (count == 0 and not allow_zero) or count > 10**12:
                raise FormulaError("원자 수 표기는 0보다 크고 10¹² 이하여야 합니다.")
            return count
        chunk = parse_group()
        # A zero-count hydrate fragment is legitimate: CuSO4·(H2O)0 = CuSO4.
        # Still reject a species containing no atoms at all.
        for e, num in chunk.items():
            if num * multiplier:
                aggregate[e] = aggregate.get(e, 0) + num * multiplier
    if not aggregate:
        raise FormulaError("전체 원자 수가 0인 물질은 사용할 수 없습니다.")
    return aggregate


# Explicit isotope labels are best (^13C, ^18O), but commonly typed bare
# nuclides are recognized within parentheses and square brackets too.
# Other numbers (e.g. Fe0.95O, (CN)6, 2H2O) retain their normal meaning.
BARE_ISOTOPES = ('13C', '14C', '12C', '15N', '18O', '17O', '16O')


def normalize_isotopes(formula: str) -> str:
    # Long-established shorthand for water with oxygen-18.
    formula = formula.replace('H218O', 'H2^18O')
    pattern = r'(?<![0-9^])(?:' + '|'.join(BARE_ISOTOPES) + r')'
    return re.sub(pattern, lambda match: '^' + match.group(0), formula)


def parse_species(text: str) -> Species:
    """Parse a compound, isotopes (including internal prefixes), and ionic charge.

    Supports [Fe(13CN)6]4-, [Cr2(18O)7]2-, Fe3+, H+, NO3-, SO4^2-,
    as well as the unambiguous equivalents with ^ isotope markers.
    A species' bare subscript may not be confused with an ionic charge.
    """
    original = text
    text = re.sub(r'\((aq|s|l|g)\)$', '', text, flags=re.I)
    charge = 0
    charge_explicit = re.search(r'\^(\d*)([+-])$', text)
    if charge_explicit:
        charge = int(charge_explicit.group(1) or '1') * (1 if charge_explicit.group(2) == '+' else -1)
        formula = text[:charge_explicit.start()]
    elif text.endswith(('+', '-')):
        sign = 1 if text[-1] == '+' else -1
        core = text[:-1]
        # A number after a closing bracket before + or - is the CHARGE
        # (e.g. [Fe(CN)6]4-), not a multiplier on the whole complex.
        enclosed = re.fullmatch(r'(.+[\]\}\)])(\d+)', core)
        if enclosed:
            formula = enclosed.group(1)
            charge = sign * int(enclosed.group(2))
        else:
            # Fe3+ denotes Fe^(3+), but NO3- denotes NO3^(-).
            atom = re.fullmatch(r'([A-Z][a-z]?)(\d+)', core)
            if atom and atom.group(1) in ELEMENT_SET:
                formula, charge = atom.group(1), sign * int(atom.group(2))
            else:
                formula, charge = core, sign
    else:
        formula = text

    if formula.lower() == 'e' and charge:
        if charge != -1:
            raise FormulaError('전자는 e^- 또는 e-로 입력해 주세요.')
        return Species('e^-', {}, -1, False, {})
    if not formula:
        raise FormulaError(f'빈 이온 화학식: {original}')

    # Recognize isotope prefixes BEFORE stripping a numeric leading coefficient.
    # '13CO2' is carbon-13 dioxide; '2H2O' is prefixed ordinary water.
    formula = normalize_isotopes(formula)
    formula = re.sub(r'^(?!\^)(\d+)(?=[A-Za-z({\[])', '', formula)
    corrected = restore_case(formula)
    isotopes = re.findall(r'\^(\d+)([A-Z][a-z]?)', corrected)
    isotope_labels = bool(isotopes)
    atom_formula = corrected
    if '-' in atom_formula or '=' in atom_formula:
        if atom_formula.startswith(('-', '=')) or atom_formula.endswith(('-', '=')):
            raise FormulaError('구조식의 결합 기호 위치를 확인해 주세요.')
        if re.search(r'[-=]{2,}', atom_formula):
            raise FormulaError('연속된 결합 기호를 해석할 수 없습니다.')
        atom_formula = re.sub(r'(?<=[A-Za-z0-9)\]}])[-=](?=[A-Za-z(\[{])', '', atom_formula)
        if '-' in atom_formula or '=' in atom_formula:
            raise FormulaError('결합 기호 위치를 해석할 수 없습니다.')
    atoms = parse_formula(atom_formula, separate_isotopes=False)
    isotope_atoms = parse_formula(atom_formula, separate_isotopes=True)
    charge_text = (f'^{abs(charge) if abs(charge) != 1 else ""}{"+" if charge > 0 else "-"}' if charge else '')
    return Species(corrected + charge_text, atoms, charge, isotope_labels, isotope_atoms)



# v8.5: Deterministic rational/nullspace solver. No simplex, no infinite LP loops.
class SolverLimit(FormulaError):
    pass

class NoNonnegativeSolution(FormulaError):
    pass


def primitive_integer_coefficients(values):
    vals = [Rational(v) for v in values]
    if not vals or any(v < 0 for v in vals) or all(v == 0 for v in vals):
        raise FormulaError('양의 계수 해가 아닙니다.')
    denominator = math.lcm(*(int(v.q) for v in vals))
    ints = [int(v * denominator) for v in vals]
    common = reduce(math.gcd, (v for v in ints if v > 0))
    return [v // common for v in ints]


def _valid_ray(matrix, vec):
    return (any(v > 0 for v in vec) and all(v >= 0 for v in vec) and
            matrix * Matrix(vec) == Matrix.zeros(matrix.rows, 1))


def _positive_cone_rays(matrix, max_subsets=2200):
    """Extreme rays of ker(A) intersect x>=0, using exact linear algebra.

    No floating point LP and no uncontrolled search. The caller explicitly
    distinguishes resource limits from impossible chemistry.
    """
    basis = matrix.nullspace()
    if not basis:
        return []
    B = Matrix.hstack(*basis)
    n, k = B.shape
    if k == 1:
        ray = list(B[:, 0])
        if all(v <= 0 for v in ray):
            ray = [-v for v in ray]
        return [primitive_integer_coefficients(ray)] if _valid_ray(matrix, ray) else []
    total_subsets = math.comb(n, k - 1)
    if total_subsets > max_subsets:
        raise SolverLimit(
            f'정확한 해 탐색의 경우의 수가 {total_subsets:,}개로 커졌습니다. '
            '이 프로그램의 안전한 계산 한도를 초과했습니다. '
            '반응식을 단계별로 나누거나 물질을 줄여 주세요.')
    rays = []
    seen = set()
    for active in itertools.combinations(range(n), k - 1):
        constraint_rows = B.extract(list(active), list(range(k)))
        kernel = constraint_rows.nullspace()
        if len(kernel) != 1:
            continue
        candidate = list(B * kernel[0])
        if all(v <= 0 for v in candidate):
            candidate = [-v for v in candidate]
        if not _valid_ray(matrix, candidate):
            continue
        ints = tuple(primitive_integer_coefficients(candidate))
        if ints not in seen:
            rays.append(list(ints))
            seen.add(ints)
    return rays


def _compact_exact_positive(matrix, baseline):
    """Optionally find a smaller primitive exact positive solution.
    Never worsens baseline; bounded small search only, no nonterminating LP.
    """
    basis = matrix.nullspace()
    k = len(basis)
    if k == 0 or k > 3:
        return baseline
    rref, pivots = matrix.rref()
    free = [i for i in range(matrix.cols) if i not in pivots]
    if len(free) != k:
        return baseline
    bound = {1: 15, 2: 16, 3: 8}[k]
    best = baseline
    best_score = (sum(baseline), max(baseline), tuple(baseline))
    for choices in itertools.product(range(1, bound + 1), repeat=k):
        candidate = [Rational(0)] * matrix.cols
        for col, value in zip(free, choices):
            candidate[col] = Rational(value)
        for row, pivot in enumerate(pivots):
            candidate[pivot] = -sum(rref[row, col] * candidate[col] for col in free)
        if not all(v > 0 and v.q == 1 for v in candidate):
            continue
        integer = primitive_integer_coefficients(candidate)
        score = (sum(integer), max(integer), tuple(integer))
        if score < best_score and _valid_ray(matrix, integer):
            best, best_score = integer, score
    return best


def nonnegative_null_vector(matrix):
    """Returns exact nonnegative primitive vector with maximal support.

    All extreme rays are enumerated when within a clearly bounded limit; their
    sum contains every coordinate that can be positive in any feasible ray.
    """
    rays = _positive_cone_rays(matrix)
    if not rays:
        return None
    combined = [sum(ray[i] for ray in rays) for i in range(matrix.cols)]
    if not _valid_ray(matrix, combined):
        raise FormulaError('정확한 원소 보존 검산에 실패했습니다.')
    coeffs = primitive_integer_coefficients(combined)
    if all(coeffs):
        coeffs = _compact_exact_positive(matrix, coeffs)
    if not _valid_ray(matrix, coeffs):
        raise FormulaError('최종 계수의 원자 수 검산에 실패했습니다.')
    return coeffs


def validation_lines(result):
    nleft = len(result.left)
    species = result.left + result.right
    keys = list(result.elements)
    if any(s.charge for s in species):
        keys.append('전하')
    lines = []
    for key in keys:
        def subtotal(items, coefficients):
            return sum(Rational(amount) *
                       (item.charge if key == '전하' else
                        (item.isotope_atoms if result.isotope_conservation else item.atoms).get(key, 0))
                       for item, amount in zip(items, coefficients))
        a = subtotal(result.left, result.coefficients[:nleft])
        b = subtotal(result.right, result.coefficients[nleft:])
        if a != b:
            raise FormulaError(f'내부 검산 오류: {key} {a} != {b}')
        def pretty(value):
            value = Rational(value)
            return str(int(value.p)) if value.q == 1 else f'{value.p}/{value.q}'
        lines.append(f'{key}: {pretty(a)} = {pretty(b)}')
    return lines


def render(items, amounts, omit_zeros=True):
    parts = []
    for item, c in zip(items, amounts):
        if c == 0 and omit_zeros:
            continue
        parts.append(f'{c if c != 1 else ""}{item.formula}')
    return ' + '.join(parts) if parts else '∅'


def _original_matrix(species, nleft, isotope_mode):
    def counts(sp):
        return sp.isotope_atoms if isotope_mode else sp.atoms
    els = sorted(set().union(*(counts(s).keys() for s in species)))
    rows = [[(1 if i < nleft else -1) * counts(sp).get(el, Rational(0))
             for i, sp in enumerate(species)] for el in els]
    if any(sp.charge for sp in species):
        rows.append([(1 if i < nleft else -1) * sp.charge
                     for i, sp in enumerate(species)])
    return Matrix(rows), els


def _make_solution(species, nleft, coefficients, elements, isotope_mode,
                   moved=(), warn=None):
    moved = set(moved)
    left_indices = [i for i in range(nleft) if i not in moved] + [
        i for i in range(nleft, len(species)) if i in moved]
    right_indices = [i for i in range(nleft, len(species)) if i not in moved] + [
        i for i in range(nleft) if i in moved]
    lhs = [species[i] for i in left_indices]
    rhs = [species[i] for i in right_indices]
    fullcoeffs = [coefficients[i] for i in left_indices + right_indices]
    zeros = tuple(f'{species[i].formula} (#{i + 1})' for i, c in enumerate(coefficients) if c == 0)
    note = ''
    if moved:
        note += '원문 반응 방향으로는 비음수 해가 없으므로 다음 물질을 반대편으로 옮긴 수정식입니다: ' + ', '.join(species[i].formula for i in sorted(moved)) + '. '
    if zeros:
        note += '0 계수 물질은 축약식에서 제외했으며, 모든 물질이 참여하는 반응이라는 뜻은 아닙니다. '
    if isotope_mode:
        note += '동위원소 라벨과 미표지 원소는 별도로 원자 수를 보존했습니다. '
    note += '계수 보존은 실제 반응 가능성을 보장하지 않습니다.'
    result = Solution(
        render(lhs, fullcoeffs[:len(lhs)]) + ' → ' + render(rhs, fullcoeffs[len(lhs):]),
        render(species[:nleft], [1]*nleft, False) + ' -> ' + render(species[nleft:], [1]*(len(species)-nleft), False),
        fullcoeffs, elements, lhs, rhs, note, zeros,
        render(lhs, fullcoeffs[:len(lhs)], False) + ' → ' + render(rhs, fullcoeffs[len(lhs):], False),
        isotope_mode,
    )
    validation_lines(result)
    return result


def _exact_impossibility_explanation(matrix, elements, species, nleft):
    """Explain a proven all-zero-only kernel, without relying on numeric optimization.

    This result remains impossible when moving species across the arrow: moving a
    species only flips a column sign, which does not change the matrix rank.
    """
    # Rows with nonzero entries on only one side have a forced zero coefficient
    # for each represented species, assuming nonnegative reaction coefficients.
    lines = ["화학식을 정상적으로 읽었지만, 원소 수와 전하를 정확하게 보존하는 0이 아닌 계수 해가 없습니다."]
    labels = list(elements) + (['전하'] if any(sp.charge for sp in species) else [])
    candidates = []
    for row_idx, label in enumerate(labels):
        nonzero = [i for i in range(matrix.cols) if matrix[row_idx, i] != 0]
        if nonzero and (all(matrix[row_idx, i] > 0 for i in nonzero) or
                        all(matrix[row_idx, i] < 0 for i in nonzero)):
            if len(nonzero) == 1:
                idx = nonzero[0]
                if label == '전하':
                    candidates.append(f"전하 보존 때문에 {species[idx].formula}의 계수가 0이어야 합니다")
                else:
                    candidates.append(f"{label} 원소가 {species[idx].formula}에만 있어 해당 물질의 계수가 0이어야 합니다")
    if candidates:
        lines.append(' / '.join(candidates[:3]) + '.')
    if any('(H2O)0' in sp.formula for sp in species):
        lines.append('참고: (H2O)0은 0개이므로 수소와 산소 원자 수에 기여하지 않도록 처리했습니다.')
    lines.append('모든 계수가 0인 해는 화학반응의 균형식이 아니므로 출력하지 않습니다. 반응물이나 생성물의 추가·변경이 필요합니다.')
    return '\n'.join(lines)


def assess_equation(equation):
    normalized = normalize_equation(equation)
    rtext, ptext = normalized.split('->')
    left = [parse_species(s) for s in split_species(rtext)]
    right = [parse_species(s) for s in split_species(ptext)]
    species = left + right
    nleft = len(left)
    if len(species) > 35:
        raise FormulaError('한 반응식에는 최대 35개 물질을 입력할 수 있습니다.')
    isotope_mode = any(s.isotope_labels for s in species)
    A, elements = _original_matrix(species, nleft, isotope_mode)
    if not elements:
        raise FormulaError('원소가 없습니다.')
    # If nullspace is trivial, NO redistribution or direction change can help.
    # Detect this exactly, before bounded nonnegative-cone/direction searches.
    if not A.nullspace():
        raise NoNonnegativeSolution(_exact_impossibility_explanation(A, elements, species, nleft))
    original = nonnegative_null_vector(A)
    if original is not None and any(original[:nleft]) and any(original[nleft:]):
        solution = _make_solution(species, nleft, original, elements, isotope_mode)
        return Assessment('zero' if solution.zero_terms else 'original', '', solution, [])

    # Search single material move first, then two and three if necessary.
    # Crucially, NEVER call SymPy simplex on the GUI event thread.
    best = None
    checked = 0
    max_checks = 550
    original_basis = A.nullspace()
    for move_count in (1, 2, 3):
        if move_count >= len(species):
            break
        for move in itertools.combinations(range(len(species)), move_count):
            checked += 1
            if checked > max_checks:
                break
            moves = set(move)
            left_idx = [i for i in range(nleft) if i not in moves] + [i for i in range(nleft,len(species)) if i in moves]
            right_idx = [i for i in range(nleft,len(species)) if i not in moves] + [i for i in range(nleft) if i in moves]
            if not left_idx or not right_idx:
                continue
            if any(all(vector[i] == 0 for vector in original_basis) for i in moves):
                continue
            signed = A.copy()
            for i in move:
                signed[:, i] = -signed[:, i]
            try:
                values = nonnegative_null_vector(signed)
            except SolverLimit:
                continue
            if values is None or not all(values):
                continue
            score = (sum(values), max(values), move)
            if best is None or score < best[0]:
                best = (score, move, values)
        if best is not None or checked > max_checks:
            break

    if best is not None:
        _, moved, vec = best
        result = _make_solution(species, nleft, vec, elements, isotope_mode, moved)
        return Assessment('moved', '원래 방향에는 양의 계수 해가 없습니다.', result, [])
    if original is not None and any(original[:nleft]) and any(original[nleft:]):
        result = _make_solution(species, nleft, original, elements, isotope_mode)
        return Assessment('zero', '', result, [])
    if checked > max_checks:
        raise SolverLimit('정해진 자동 방향 보정 탐색 한도에 도달했습니다. 해가 없다는 확정 판정은 아닙니다.')
    raise NoNonnegativeSolution('원문 방향으로는 양의 계수 균형식이 없고, 최대 3개 물질의 방향을 바꾼 범위에서도 양의 해를 찾지 못했습니다. 반응식을 확인해 주세요.')


# ───────────────────────── v9.0: exact minimal-edit repair ──────────────────────
# "Minimal" is always relative to the declared edit operations and candidate
# library. No program can establish chemical feasibility from atom conservation.

@dataclass
class RepairResult:
    status: str                   # original | repaired | partial | impossible | limited
    original: str
    balanced: Solution | None
    changes: Tuple[str, ...]
    explanation: str
    checked: int
    complete_search: bool
    partial_solution: Solution | None = None


# Small, EXPLICIT candidate library, intentionally not an unbounded generator.
# Ion/electron products are FORMAL stoichiometric suggestions only.
CANDIDATE_FORMULAS = (
    'H2O', 'O2', 'H2', 'H^+', 'OH^-', 'H2O2',
    'NH3', 'NH4^+', 'CO2', 'CO', 'N2', 'SO4^2-',
    'SO2', 'Cl^-', 'K^+', 'NO3^-', 'e^-',
)


def _parse_input(text):
    normalized = normalize_equation(text)
    rtext, ptext = normalized.split('->')
    lhs = [parse_species(s) for s in split_species(rtext)]
    rhs = [parse_species(s) for s in split_species(ptext)]
    if len(lhs) + len(rhs) > 28:
        raise FormulaError('원래 반응물과 생성물은 합계 28개 이하로 입력해 주세요.')
    return lhs, rhs, normalized


def _make_signed_matrix(species, signs, isotope_mode):
    def counts(sp):
        return sp.isotope_atoms if isotope_mode else sp.atoms
    elems = sorted(set().union(*(counts(sp).keys() for sp in species)))
    if not elems:
        raise FormulaError('화학식에 원소가 없습니다.')
    rows = [[sign * counts(sp).get(e, Rational(0)) for sign, sp in zip(signs, species)]
            for e in elems]
    if any(sp.charge for sp in species):
        rows.append([sign * sp.charge for sign, sp in zip(signs, species)])
    return Matrix(rows), elems


def _sign_necessary(matrix):
    # Every nonzero row must have both signs for strictly positive coefficients.
    for r in range(matrix.rows):
        values = list(matrix.row(r))
        if not any(v > 0 for v in values) or not any(v < 0 for v in values):
            return False
    return True


def _exact_full_support(matrix):
    if not _sign_necessary(matrix):
        return None
    try:
        rays = _positive_cone_rays(matrix, max_subsets=1800)
    except SolverLimit:
        raise
    if not rays:
        return None
    combined = [sum(ray[i] for ray in rays) for i in range(matrix.cols)]
    if not all(v > 0 for v in combined):
        return None
    coeffs = primitive_integer_coefficients(combined)
    if not _valid_ray(matrix, coeffs):
        raise AssertionError('exact nullspace verification failed')
    return coeffs


def _ordered_result(species, signs, coeffs, isotope_mode, explanation):
    lhs_indices = [i for i, sign in enumerate(signs) if sign == 1]
    rhs_indices = [i for i, sign in enumerate(signs) if sign == -1]
    order = lhs_indices + rhs_indices
    ordered_species = [species[i] for i in order]
    ordered_coeffs = [coeffs[i] for i in order]
    _, elements = _make_signed_matrix(species, signs, isotope_mode)
    result = _make_solution(ordered_species, len(lhs_indices), ordered_coeffs, elements, isotope_mode)
    result.note = explanation + ' ' + result.note
    validation_lines(result)  # independently verify each conserved element & charge
    return result


def _repair_candidates(existing, separate_isotopes, allow_electron):
    keys = set().union(*(sp.atoms.keys() for sp in existing))
    candidates = []
    for formula in CANDIDATE_FORMULAS:
        if formula == 'e^-' and not allow_electron:
            continue
        sp = parse_species(formula)
        if not set(sp.atoms).issubset(keys):
            continue
        # Don't add unlabelled O (etc.) to an isotope-only system and silently
        # pretend it has a known isotopic source. Such candidates are skipped.
        if separate_isotopes:
            labeled_bases = {re.sub(r'^\^\d+', '', key)
                             for orig in existing for key in (orig.isotope_atoms or {})
                             if key.startswith('^')}
            if any(el in labeled_bases for el in sp.atoms):
                continue
        if not any(sp.atoms or sp.charge for _ in [None]):
            continue
        if any(sp.formula == old.formula for old in existing):
            # A species already on one side may sometimes be added to the
            # other, but that effectively cancels and is not a useful repair.
            continue
        for side in ('반응물', '생성물'):
            candidates.append((sp, 1 if side == '반응물' else -1,
                               f'{side}에 {sp.formula} 추가'))
    return candidates


def repair_equation(text, *, max_edits=DEFAULT_EDITS, allow_electron=False, max_checks=950):
    """Find a verifiably balanced edit with the fewest edits in a finite library.

    Edits: move an original species across the arrow, or add one library species
    on a specified side. All ORIGINAL species must have strictly positive
    coefficient in a repaired result. The algorithm never silently deletes them.
    A complete search of a budget proves minimality *within those operations*.
    """
    max_edits = validate_max_edits(max_edits)
    lhs, rhs, normalized = _parse_input(text)
    original_species = lhs + rhs
    n = len(original_species)
    base_signs = [1] * len(lhs) + [-1] * len(rhs)
    isotope_mode = any(s.isotope_labels for s in original_species)
    A, elems = _make_signed_matrix(original_species, base_signs, isotope_mode)
    checked = 1
    try:
        orig_full = _exact_full_support(A)
    except SolverLimit:
        orig_full = None
    if orig_full is not None:
        result = _ordered_result(original_species, base_signs, orig_full, isotope_mode,
                                 '원래 반응식이 추가·변경 없이 균형을 만족합니다.')
        return RepairResult('original', normalized, result, (),
                            '원래 화학식은 변경할 필요가 없습니다.', checked, True)

    partial = None
    # For a solvable but only partially supported input, show exact zero
    # coefficients if no fully supported repair can be found.
    try:
        zero_coeffs = nonnegative_null_vector(A)
        if zero_coeffs is not None and any(zero_coeffs[:len(lhs)]) and any(zero_coeffs[len(lhs):]):
            partial = _ordered_result(original_species, base_signs, zero_coeffs, isotope_mode,
                                      '일부 물질의 계수가 0인 정확한 해입니다.')
    except SolverLimit:
        pass

    pool = _repair_candidates(original_species, isotope_mode, allow_electron)
    t0 = time.monotonic()
    time_budget = 18.0
    limited = False
    # Evaluate all possible repairs at a given edit count; stop after the first
    # edit depth with a feasible solution, choosing the simplest coefficient set.
    for edits in range(1, max_edits + 1):
        best = None
        best_score = None
        for number_moves in range(min(edits, n) + 1):
            number_adds = edits - number_moves
            if number_adds > len(pool):
                continue
            # Reversing directions alone cannot change matrix rank. If full
            # rank, at least one addition must occur.
            if number_adds == 0 and not A.nullspace():
                continue
            for moves in itertools.combinations(range(n), number_moves):
                for adds in itertools.combinations(range(len(pool)), number_adds):
                    if checked >= max_checks or time.monotonic() - t0 > time_budget:
                        limited = True
                        break
                    # Avoid adding the same chemical species on both sides.
                    added_species = [pool[i][0].formula for i in adds]
                    if len(added_species) != len(set(added_species)):
                        continue
                    signs = list(base_signs)
                    for i in moves:
                        signs[i] *= -1
                    new_species = original_species + [pool[i][0] for i in adds]
                    new_signs = signs + [pool[i][1] for i in adds]
                    checked += 1
                    M, _ = _make_signed_matrix(new_species, new_signs, isotope_mode)
                    if not _sign_necessary(M):
                        continue
                    try:
                        coeffs = _exact_full_support(M)
                    except SolverLimit:
                        limited = True
                        continue
                    if coeffs is None:
                        continue
                    actions = tuple(
                        [f'{original_species[i].formula}: 반대편으로 이동' for i in moves]
                        + [pool[i][2] for i in adds])
                    explanation = ' / '.join(actions) + '. 모든 원래 물질의 계수가 양수입니다.'
                    solution = _ordered_result(new_species, new_signs, coeffs, isotope_mode, explanation)
                    # Prefer moving rather than inventing reagents when tied on
                    # edit count, then simpler integer coefficients.
                    score = (number_adds, sum(coeffs), max(coeffs), actions)
                    if best is None or score < best_score:
                        best_score, best = score, (solution, actions)
                if limited:
                    break
            if limited:
                break
        if best is not None and not limited:
            solution, actions = best
            warning = (f'{edits}개 항목 수정으로 정확한 균형식을 찾았습니다. '
                       '이는 앱의 정해진 후보 물질과 수정 규칙 내에서 최소 수정입니다. '
                       '원자·전하 보존만 확인했으며 실제 반응성, 안정성, 실험 가능성은 확인하지 않았습니다.')
            return RepairResult('repaired', normalized, solution, actions, warning, checked, True, partial)
        if best is not None and limited:
            # Even if later candidates were skipped, a known valid edit can be
            # provided honestly as a provisional suggestion.
            solution, actions = best
            return RepairResult('limited', normalized, solution, actions,
                                '검산된 수정안입니다. 탐색 제한으로 최소 수정이라고 보증할 수는 없습니다.',
                                checked, False, partial)
        if limited:
            break
    msg = (f'최대 {max_edits}개 수정 및 {len(pool)}개의 방향별 후보를 확인하는 범위에서 '
           '모든 원래 물질이 참여하는 균형식을 찾지 못했습니다. '
           '이 결과는 화학적으로 절대 불가능하다는 증명이 아닙니다.')
    if limited:
        msg = ('탐색 횟수 또는 실행 시간 한도에 도달했습니다. ' + msg)
    if partial:
        return RepairResult('partial', normalized, None, (), msg, checked, not limited, partial)
    return RepairResult('impossible' if not limited else 'limited', normalized, None, (), msg, checked, not limited)


EXAMPLES = [
    ('수소와 산소', 'H2 + O2 -> H2O'),
    ('자동 보완 · 철 착이온', '[Fe(CN)6]^4- + (NH4)2SO4·(H2O)0 -> Fe2O3 + CO2 + N2 + SO2'),
    ('물질 이동', 'CO2 + H2O + O2 -> C6H12O6 + CO'),
    ('소수 조성', 'Fe0.95O + O2 -> Fe2O3'),
    ('전하 보존', 'Cu + Ag+ -> Cu2+ + Ag'),
    ('소수 결정수', '[Fe0.95(NH3)5.5(H2O)0.5]2(SO4)2.85·3.7H2O + [Cr2O7]^2- + H^+ -> Fe^3+ + Cr^3+ + NH4^+ + SO4^2- + H2O'),
]


def run_self_tests():
    import time
    initial = [
        ('H2 + O2 -> H2O', 'original'),
        ('Cu + Ag+ -> Cu2+ + Ag', 'original'),
        ('Fe0.95O + O2 -> Fe2O3', 'original'),
        ('CO2 + H2O + O2 -> C6H12O6 + CO', 'repaired'),
        ('[Fe(CN)6]^4- + (NH4)2SO4·(H2O)0 -> Fe2O3 + CO2 + N2 + SO2', 'repaired'),
        ('Al2(SO4)3 + Ca(OH)2 -> Al(OH)3 + CaSO4', 'original'),
        ('CH3-CH=CH-CH3 + Br2 -> CH3-CH(Br)-CH(Br)-CH3', 'original'),
    ]
    assert parse_species('(NH4)2SO4·(H2O)0').atoms == parse_species('(NH4)2SO4').atoms
    assert parse_species('Fe0.95O').atoms['Fe'] == Rational(19, 20)
    for eq, expected in initial:
        start = time.monotonic()
        result = repair_equation(eq)
        assert result.status == expected, (eq, result.status, result.explanation)
        assert result.balanced is not None, (eq, result.explanation)
        assert all(result.balanced.coefficients), eq
        validation_lines(result.balanced)
        print('[PASS]', expected, f'{time.monotonic()-start:.3f}s', result.balanced.formatted[:140], flush=True)
    target = repair_equation('[Fe(CN)6]^4- + (NH4)2SO4·(H2O)0 -> Fe2O3 + CO2 + N2 + SO2')
    assert len(target.changes) == 2, target.changes
    assert any('O2 추가' in change for change in target.changes), target.changes
    assert any('OH^-' in change for change in target.changes), target.changes
    assert target.complete_search
    print('[PASS] minimum two edits proven within configured candidate library', flush=True)


def run_ui():
    try:
        import flet as ft
    except ImportError:
        raise SystemExit('Flet이 설치되지 않았습니다. 실행하기.command로 실행해 주세요.')

    def main(page):
        page.title = 'Chemical Balancer 9.0 | 최소 수정안 탐색'
        page.theme_mode = ft.ThemeMode.DARK
        page.bgcolor = '#0B1220'
        page.padding = 24
        page.scroll = ft.ScrollMode.AUTO
        page.window.width = 1020
        page.window.height = 820
        page.theme = ft.Theme(color_scheme_seed='#7296D8')
        heading = ft.Text('CHEMICAL BALANCER', size=34, weight=ft.FontWeight.BOLD, color='#F0F5FF')
        subtitle = ft.Text('Exact Balancing + Minimal Repair · v9.0', size=14, color='#A2B6D5')
        field = ft.TextField(
            label='원래 반응식', multiline=True, min_lines=3, max_lines=7,
            value='[Fe(CN)6]^4- + (NH4)2SO4·(H2O)0 -> Fe2O3 + CO2 + N2 + SO2',
            text_size=16, filled=True, bgcolor='#17243A', color='#F0F6FF',
            border_color='#334968', border_radius=12)
        allow_electrons = ft.Checkbox(label='전자(e⁻)도 보완 후보로 허용 (반쪽 반응식용)', value=False)
        max_edits = ft.TextField(
            label='최대 수정 개수', value=str(DEFAULT_EDITS), width=200)
        state = ft.Text('반응식을 입력하고 계산을 누르세요.', size=13, color='#A2B6D5')
        answer = ft.Text('수정된 균형식이 여기에 표시됩니다.', size=20, weight=ft.FontWeight.BOLD,
                         selectable=True, color='#B8D7FF')
        changes = ft.Text('', size=14, selectable=True, color='#F7CD77')
        notes = ft.Text('', size=12, selectable=True, color='#B5C6DF')
        checks = ft.Column(spacing=3)
        running = False

        async def calculate(e=None):
            nonlocal running
            if running:
                return
            running = True
            button.disabled = True
            state.value = '정확한 원소·전하 보존식과 최소 수정안을 계산 중입니다…'
            state.color = '#A7C3FF'
            answer.value = '계산 중…'
            changes.value = ''
            notes.value = ''
            checks.controls.clear()
            page.update()
            try:
                result = await asyncio.to_thread(
                    repair_equation, field.value or '',
                    max_edits=validate_max_edits(max_edits.value), allow_electron=bool(allow_electrons.value))
                if result.balanced is not None:
                    answer.value = result.balanced.formatted
                    answer.color = '#70E6BD' if result.status == 'original' else '#F7CD77'
                    state.value = ('✓ 원래 반응식 그대로 검산 완료' if result.status == 'original' else
                                   '✓ 수정안의 원자 수·전하 검산 완료')
                    state.color = '#70E6BD'
                    if result.changes:
                        changes.value = '수정 사항:\n' + '\n'.join(f'• {c}' for c in result.changes)
                    notes.value = result.explanation + '\n' + result.balanced.note
                    for line in validation_lines(result.balanced):
                        checks.controls.append(ft.Text(line, size=13, color='#B9CEE7', selectable=True))
                else:
                    answer.value = '지정한 수정 범위에서 완전한 균형식을 찾지 못했습니다.'
                    answer.color = '#F7CD77'
                    state.value = '탐색 종료 — 아래 설명을 확인하세요.'
                    state.color = '#F7CD77'
                    notes.value = result.explanation
                if result.partial_solution is not None:
                    notes.value += '\n\n참고: 원래 식에서 일부 항의 계수가 0인 해\n' + result.partial_solution.formatted
                notes.value += f'\n\n확인한 후보 조합: {result.checked}개' + (
                    '' if result.complete_search else ' (탐색 한도에 도달함)')
            except ValueError as err:
                state.value = '화학식 입력 오류'
                state.color = '#F18E9C'
                answer.value = str(err)
                answer.color = '#F18E9C'
            except Exception as err:
                state.value = '내부 오류 — 오류 내용을 복사해 알려주세요.'
                state.color = '#F18E9C'
                answer.value = f'{type(err).__name__}: {err}'
                answer.color = '#F18E9C'
            finally:
                running = False
                button.disabled = False
                page.update()

        button = ft.FilledButton('정확한 계수 계산 + 최소 수정안 찾기',
                                 icon=ft.Icons.SCIENCE, on_click=calculate)

        def example_click(formula):
            async def handler(e):
                field.value = formula
                page.update()
                await calculate()
            return handler

        example_buttons = ft.Row([
            ft.OutlinedButton(title, on_click=example_click(formula))
            for title, formula in EXAMPLES
        ], wrap=True, spacing=8)
        result_panel = ft.Container(
            content=ft.Column([
                ft.Text('BALANCED / REPAIRED EQUATION', size=13, color='#95B6F0',
                        weight=ft.FontWeight.BOLD),
                answer, ft.Divider(color='#314966'), changes, notes,
                ft.Text('정확한 원소 수·동위원소·전하 검산', size=15,
                        color='#DFEDFF', weight=ft.FontWeight.BOLD), checks,
            ], spacing=12), padding=22, bgcolor='#152238', border_radius=16)
        page.add(ft.Column([
            heading, subtitle, field, ft.Row([max_edits, allow_electrons], wrap=True),
            ft.Text(EDIT_RANGE, size=12, color='#A2B6D5'),
            button, state, result_panel,
            ft.Text('예제 반응식', size=14, color='#B8D7FF'), example_buttons,
            ft.Text('수정안은 질량·전하 보존을 만족하는 수학적 제안입니다. 실제 화학 반응의 생성물·조건을 보증하지 않습니다.',
                    color='#9EB2D1', size=12),
        ], spacing=15))

    if hasattr(ft, 'run'):
        ft.run(main)
    else:
        ft.app(target=main)


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Exact chemical equation balancer with finite minimal repairs')
    parser.add_argument('--test', action='store_true', help='Run regression tests without GUI')
    parser.add_argument('--cli', action='store_true', help='Print one reaction in the terminal')
    parser.add_argument('--edits', type=validate_max_edits, default=DEFAULT_EDITS, help=f'Maximum number of repairs ({EDIT_RANGE})')
    parser.add_argument('--electrons', action='store_true', help='Allow free electrons in formal proposals')
    parser.add_argument('equation', nargs='*')
    args = parser.parse_args()
    if args.test:
        run_self_tests()
    elif args.cli or args.equation:
        formula = ' '.join(args.equation) or input('반응식 > ')
        try:
            result = repair_equation(formula, max_edits=args.edits, allow_electron=args.electrons)
            print('판정:', result.status)
            print('수정:', ' / '.join(result.changes) or '없음')
            print('결과:', result.balanced.formatted if result.balanced else '완전한 균형식 없음')
            print('안내:', result.explanation)
            if result.balanced:
                print('검산:', '\n' + '\n'.join(validation_lines(result.balanced)))
        except FormulaError as exc:
            print('입력 오류:', exc)
            sys.exit(1)
    else:
        run_ui()


if __name__ == '__main__':
    main()
