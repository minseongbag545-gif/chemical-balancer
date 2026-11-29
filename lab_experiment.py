"""Chemical Balancer v9.6 theoretical amounts, aqueous wt%, temperature, numerical ratios.

Ratio is a *user-defined* numeric comparison of g and mL; NOT a physical
stoichiometric ratio or a safe experimental recipe. No reaction extent field.
Exact coefficients are inherited from the v9.0 repair engine.
"""
from __future__ import annotations
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional
import re
from concurrent.futures import ThreadPoolExecutor, as_completed

import balancer_engine_v9_6 as core
import lab_units as unit
import physical_properties as offline
import aqueous_solution as aqueous
import pubchem_live
import aqueous_density
import ionic_quantities as ion
from repair_settings import validate_max_edits

class LabError(ValueError):pass

@dataclass
class QuantityRow:
    side: str
    formula: str
    coefficient: int
    moles: Decimal
    phase: str
    molar_mass: Optional[Decimal]
    display: str
    ratio_basis: Optional[Decimal]
    basis_unit: str
    note: str
    property_text: str
    aqueous_text: str = ''
    ratio: str = '미산출'
    batch_mass_g: Optional[Decimal] = None
    batch_volume_ml: Optional[Decimal] = None
    batch_density_note: str = ''

@dataclass
class LabCalculation:
    balanced: str
    rows: list[QuantityRow]
    ratio_text: str
    ratio_complete: bool
    notices: str


def parse_max_edits(value):
    try:
        return validate_max_edits(value)
    except ValueError as exc:
        raise LabError(str(exc)) from exc


def read_temperature(v):
    try:t=Decimal(str(v).strip())
    except Exception:raise LabError('온도를 숫자(°C)로 입력하세요.')
    if not t.is_finite() or t <= Decimal('-273.15') or t>Decimal('1500'):
        raise LabError('온도는 절대영도 초과, 1500°C 이하로 입력하세요.')
    return t


def _explicit_phases(equation):
    out={}
    try:
        lhs,rhs=core.normalize_equation(equation).split('->')
        for name,part in (('반응물',lhs),('생성물',rhs)):
            for t in core.split_species(part):
                m=re.search(r'\((s|l|g|aq)\)$',t,re.I)
                if m:
                    out[(name,core.parse_species(t).formula)]={'s':'solid','l':'liquid','g':'gas','aq':'aqueous'}[m.group(1).lower()]
    except Exception:pass
    return out


def inferred_phase(sp, t, online:pubchem_live.LiveProperty, stated_phase=None):
    if stated_phase:return stated_phase
    if sp.charge:return 'unknown'  # isolated ions != a measured reagent solution
    if sp.isotope_labels:return 'unknown'
    mp=pubchem_live.numeric_transition(online.melting_texts)
    bp=pubchem_live.numeric_transition(online.boiling_texts)
    if mp is not None and bp is not None and mp<bp:
        if t < mp:return 'solid'
        if t > bp:return 'gas'
        if mp < t < bp:return 'liquid'
    default_25=unit.phase_hint(sp)
    if t == 25:
        return default_25
    # At fixed near-atmospheric pressure, heating a known 25 C gas keeps it gas;
    # cooling a known 25 C solid keeps it solid (barring allotropes/reactions).
    if t > 25 and default_25=='gas':return 'gas'
    if t < 25 and default_25=='solid':return 'solid'
    # Cautious fallback: thermodynamic stability of water in 0..40 C only,
    # without assuming same density at every temperature.
    if sp.formula=='H2O' and 0<t<100:return 'liquid'
    return 'unknown'


def _property_text(sp,t,online,phase,density):
    if ion.classify_ion(sp):
        return ion.physical_summary(sp, ion.ion_molar_mass(unit.molar_mass(sp), sp.charge)
                                    if sp.atoms else None)
    src = ('PubChem CID '+str(online.cid) if online.status=='found' else '오프라인 기본 자료 / 미확인')
    name = online.name
    local=offline.get_property(sp)
    if not name and local: name=local.name
    mp='; '.join(online.melting_texts[:2]) if online.melting_texts else (local.mp if local else '')
    bp='; '.join(online.boiling_texts[:2]) if online.boiling_texts else (local.bp if local else '')
    # The local transition values are at ~1 atm, not necessarily for custom pressure.
    parts=[f'물질: {name or sp.formula}', f'상태({t}°C): {offline.STATE_LABEL.get(phase,"미확인")}',
           f'밀도({t}°C): {density} g/mL' if density else f'밀도({t}°C): 확인 불가',
           f'녹는점/어는점: {(mp or "미확인")[:140]}',
           f'끓는점: {(bp or "미확인")[:140]}', src]
    if online.source_url:parts.append(online.source_url)
    if online.secondary_source:parts.append('NIST: '+online.secondary_source)
    if online.evidence_status:parts.append(online.evidence_status)
    if online.density_at_temperature is None and online.density_texts:
        parts.append('조회 밀도 원문(설정 온도 검증 전): '+online.density_texts[0][:180])
    if online.warning:parts.append(online.warning)
    if local and local.caveat:parts.append(local.caveat)
    return ' | '.join(parts)


def _density(sp,t,live):
    if sp.isotope_labels or sp.charge:return None
    if live.density_at_temperature is not None:
        return live.density_at_temperature
    if t==25:
        raw=unit.density_hint(sp)
        if raw:return Decimal(raw)
    # water standard empirical reference equation, valid in 0..40 C (1 atm).
    # Keep offline values at 25 C for consistency with previous version.
    if sp.formula=='H2O' and 0<=t<=40:
        if t==25:return Decimal('0.997047')
        x=float(t)
        rho=1000*(1-((x+288.9414)/(508929.2*(x+68.12963)))*(x-3.9863)**2)
        return Decimal(str(rho/1000))
    return None


def _mass_display(mass):
    return unit.automatic_display(mass,'g')


def _volume_display(vol_ml):
    return unit.automatic_display(vol_ml/Decimal('1000'),'L')


def _ratio_text(number):
    d=number.quantize(Decimal('0.001'),rounding=ROUND_HALF_UP)
    return format(d.normalize(),'f')


def calculate(solution, equation, *, temperature_c='25', pressure_atm='1',
              solutions=None, live=True, client=None, cid_choices=None):
    """Use an ALREADY approved exact balanced solution; never silently repair.

    One mol per formal coefficient is merely an arbitrary SCALE for comparing
    dimensions numerically. On screen we show only user-defined numerical ratios.
    """
    core.validation_lines(solution)
    T=read_temperature(temperature_c)
    P=unit.number(pressure_atm,'압력(atm)',allow_zero=False)
    known=_explicit_phases(equation)
    overrides=solutions or {}
    cid_choices=cid_choices or {}
    if client is None:client=pubchem_live.PubChemClient()
    species=solution.left+solution.right
    seen={}
    # Fetch distinct species concurrently but rate-limit individual HTTP calls
    # in PubChemClient; this keeps the GUI responsive on slower networks.
    unique={sp.formula:sp for sp in species}
    # Ionic species are already accurately identified by the stoichiometry
    # engine.  PubChem neutral-compound density must NEVER be assigned to an ion.
    for formula,sp in unique.items():
        if ion.classify_ion(sp):
            seen[formula]=pubchem_live.LiveProperty(formula,status='ion',
                           warning='정확한 전하 파서 사용: 독립 이온의 물성 조회 제외')
    neutral={formula:sp for formula,sp in unique.items() if formula not in seen}
    if live and neutral:
        with ThreadPoolExecutor(max_workers=3) as pool:
            tasks={pool.submit(client.lookup, sp, str(T), cid_choices.get(formula)):formula
                   for formula,sp in neutral.items()}
            for future in as_completed(tasks):
                formula=tasks[future]
                try:seen[formula]=future.result()
                except Exception as exc:
                    seen[formula]=pubchem_live.LiveProperty(formula,status='error',
                        warning=f'실시간 조회 오류: {type(exc).__name__}: {exc}')
    else:
        for formula in neutral:
            seen[formula]=pubchem_live.LiveProperty(formula,'offline',
                warning='실시간 조회 비활성화 (오프라인 자료만 사용)')
    rows=[]
    failures=[]
    for idx,(sp,coef) in enumerate(zip(species,solution.coefficients)):
        side='반응물' if idx<len(solution.left) else '생성물'
        if coef<=0:continue
        n=Decimal(int(coef))
        prop=seen[sp.formula]
        M=unit.molar_mass(sp)
        phase=inferred_phase(sp,T,prop,known.get((side,sp.formula)))
        # Only reactants may be commercial aqueous preparations.
        setting=overrides.get(sp.formula,{}) if side=='반응물' else {}
        is_solution=(side=='반응물' and bool(setting.get('aqueous',False))) or phase=='aqueous'
        note=''
        aq_text=''
        ratio_basis=None
        batch_mass=None
        batch_volume=None
        batch_note=''
        basis_unit=''
        display=f'{unit.format_number(n)} mol (환산 정보 부족)'
        ion_kind=ion.classify_ion(sp)
        if ion_kind=='electron':
            phase='electron'
            display=f'{unit.format_number(n)} mol (전자 수량; 독립 시약 아님)'
            note=('전자는 계수·전하 보존에는 참여하지만, 실험 시약의 g/mL로 '
                  '환산하지 않습니다. 전자 전달을 매개하는 실제 환원제/산화제가 필요합니다.')
        elif ion_kind=='ion':
            phase='ion'
            M=ion.ion_molar_mass(M,sp.charge)
            if M is None:
                note='이온의 원자량을 확인할 수 없어 상당 질량 환산을 보류합니다.'
            else:
                ratio_basis=M*n
                basis_unit='g'
                display=_mass_display(ratio_basis)+' (이온 상당 질량, 독립 시약량 아님)'
                note=('이온을 정상 인식했습니다. 표시된 g는 원자량에 전자 질량을 보정한 '
                      '이온 상당 질량이며, 실제로 구매·혼합할 시약의 g/mL가 아닙니다. '
                      '이온 농도와 짝이온(예: KI, 산 용액)을 정해야 실제 용액 부피를 계산할 수 있습니다.')
        elif M is None:
            note='이 동위원소/원소의 몰질량 자료가 없어 환산 불가'
        elif is_solution and side=='반응물':
            phase='aqueous'
            raw_pct=str(setting.get('percent','')).strip()
            mass=M*n
            if raw_pct:
                try:
                    # Determine density automatically from concentration AND current temperature.
                    # Never substitute pure-solute density or demand manual density input.
                    pct=unit.number(raw_pct,'용질 질량백분율(%)',allow_zero=False)
                    d=aqueous_density.automatic_density(sp.formula,pct,T)
                    rho=d.density_g_ml
                    aq=aqueous.calculate(n,M,method='mass_percent',
                                          concentration=raw_pct,
                                          solution_density=(str(rho) if rho is not None else ''))
                    batch_mass=aq.solution_mass_g
                    batch_volume=aq.solution_volume_l*Decimal(1000) if aq.solution_volume_l is not None else None
                    batch_note=f'{pct} wt% 수용액 전체량 · {T}°C'
                    if aq.solution_volume_l is not None:
                        ratio_basis=aq.solution_volume_l*Decimal(1000)
                        basis_unit='mL'
                        display=_volume_display(ratio_basis)+' 수용액'
                    else:
                        # A mass is still a correct answer even when a mixture's
                        # measured T/c density is unavailable.
                        ratio_basis=aq.solution_mass_g
                        basis_unit='g'
                        display=_mass_display(ratio_basis)+' 수용액'
                    aq_text=(f'용질 {_mass_display(aq.solute_mass_g)}, 물(용매) {_mass_display(aq.water_mass_g)}, '
                             f'전체 질량 {_mass_display(aq.solution_mass_g)}'
                             +(f', 전체 부피 {_volume_display(aq.solution_volume_l*1000)}' if aq.solution_volume_l is not None else ', 전체 부피: 온도·농도별 밀도 미확인'))
                    if rho is not None:
                        note=(f'수용액 밀도 {unit.format_number(rho)} g/mL 자동 계산 · '
                              f'{T}°C, {pct} wt% · {d.method}. 출처: {d.source}'
                              +(f' | {d.warning}' if d.warning else ''))
                    else:
                        note=(f'수용액 밀도 자동 조회 불가: {d.warning} '
                              '수용액 전체 질량(g) 기준으로 상대비 계산. 직접 밀도 입력은 불필요합니다.')
                except Exception as exc:
                    note=f'수용액 농도/자동 밀도 계산 오류: {exc}'
            else:
                note='수용액의 질량백분율(w/w %)을 입력해야 전체 시약량을 계산할 수 있습니다.'
                aq_text=f'용질만 {_mass_display(mass)} (수용액 총량 아님)'
        elif is_solution and side!='반응물':
            note='생성 이온은 독립된 순수 수용액의 농도를 알 수 없어 mol만 표시합니다.'
        elif phase=='solid':
            ratio_basis=M*n
            basis_unit='g'
            display=_mass_display(ratio_basis)
        elif phase=='liquid':
            rho=_density(sp,T,prop)
            if rho is not None:
                ratio_basis=M*n/rho
                basis_unit='mL'
                display=_volume_display(ratio_basis)
            else:
                note=f'{T}°C에서의 액체 밀도를 확인할 수 없어 mL 환산을 보류했습니다.'
        elif phase=='gas':
            ratio_basis=n*unit.R_L_ATM_PER_MOL_K*(T+Decimal('273.15'))/P*1000
            basis_unit='mL'
            display=_volume_display(ratio_basis)
            note='이상기체 근사. 실제 압력·비이상성·수증기 여부를 고려해야 합니다.'
        else:
            note=f'{T}°C 물질 상태가 불확실하여 mol만 표시합니다.'
        if phase in ('solid','liquid','gas','unknown') and M is not None and not is_solution:
            batch_mass=M*n
            if basis_unit=='mL':batch_volume=ratio_basis
            batch_note='순물질 가정' + (' · 이상기체 근사' if phase=='gas' else '')
        density=_density(sp,T,prop) if phase in ('liquid','solid') else None
        properties=_property_text(sp,T,prop,phase,density)
        if phase=='aqueous':
            properties='수용액: 농도·온도별 밀도는 아래 계산 근거 참조 | 혼합물 어는점·끓는점: 별도 자료 필요 (순수 용질 물성 사용 안 함)'
        elif phase=='gas' and M is not None:
            gas_density=P*M/(unit.R_L_ATM_PER_MOL_K*(T+Decimal('273.15'))*1000)
            properties+=f' | 이상기체 근사 밀도({T}°C, {P} atm): {gas_density:.6g} g/mL'
        if prop.status=='error':failures.append(sp.formula)
        rows.append(QuantityRow(side,sp.formula,int(coef),n,phase,M,
                      display,ratio_basis,basis_unit,note,properties,aq_text,
                      batch_mass_g=batch_mass,batch_volume_ml=batch_volume,batch_density_note=batch_note))

    determined=[x.ratio_basis for x in rows if x.ratio_basis is not None and x.ratio_basis>0]
    if determined:
        min_base=min(determined)
        for row in rows:
            if row.ratio_basis is not None:
                row.ratio=_ratio_text(row.ratio_basis/min_base)
    else:
        min_base=None
    complete=bool(rows) and all(row.ratio_basis is not None for row in rows)
    ratio_str=' : '.join(row.ratio if row.ratio_basis is not None else '?' for row in rows)
    notes=['사용자 지정 숫자비: g와 mL의 숫자를 동일 취급하고 kg/L는 ×1000으로 비교했습니다.',
           '물리적 질량비·몰비 또는 실제 실험 처방이 아닙니다.',
           '온도별 물성값이 확인되지 않으면 해당 항의 비는 ?로 표시됩니다.']
    if any(row.phase=='ion' for row in rows):
        notes.append('이온 항목은 계산 편의를 위해 상당 질량(g)으로 숫자비를 표시합니다. '
                     '이온은 독립된 시약이 아니므로 이 숫자비로 직접 혼합해서는 안 됩니다.')
    if any(row.phase=='electron' for row in rows):
        notes.append('전자 e^-는 전하 보존에 사용하지만 투입 가능한 시약의 질량/부피로 환산하지 않아 상대비에서 ?로 표시합니다.')
    if failures:notes.append('PubChem 실시간 조회 실패 또는 SSL/인터넷 문제: '+', '.join(sorted(set(failures))))
    if not complete:notes.append('일부 물질의 물성 또는 수용액 농도가 불명확해 전체 비율은 완성되지 않았습니다.')
    return LabCalculation(solution.formatted,rows,ratio_str,complete,'\n'.join(notes))


def display_ratio_with_converted_unit(ratio, basis_unit):
    """Visual aid only: e.g. '1250 (1.25 kg)' for a g-based NUMBER ratio.

    A relative number remains dimensionless; the parenthetic label is a
    user-requested 1000:1 display convention and is NOT a measured mass/volume.
    Applied after user-selected reference scaling and final rounding.
    """
    if ratio == '?' or basis_unit not in ('g', 'mL'):
        return ratio
    try:
        numeric = Decimal(str(ratio).strip())
    except Exception:
        return ratio
    if not numeric.is_finite() or numeric < Decimal('1000'):
        return ratio
    converted = _ratio_text(numeric / Decimal('1000'))
    suffix = 'kg' if basis_unit == 'g' else 'L'
    return f'{ratio} ({converted} {suffix})'


def scaled_ratios(rows,reference='1'):
    """Re-scale the displayed dimensionless numeric ratio, NEVER quantities.

    The reference is the smallest g/mL *number*. 1->2 multiplies every
    displayed ratio by exactly 2, with rounding only at the final step.
    """
    factor=unit.number(reference, '기준 숫자비', allow_zero=False)
    values=[r.ratio_basis for r in rows if r.ratio_basis is not None and r.ratio_basis>0]
    if not values:
        return ['?' for _ in rows], '?', '없음'
    base=min(values)
    labels=[_ratio_text(Decimal(_ratio_text(r.ratio_basis/base))*factor) if r.ratio_basis is not None else '?' for r in rows]
    minrow=next(r for r in rows if r.ratio_basis==base)
    return labels, ' : '.join(labels), minrow.formula
