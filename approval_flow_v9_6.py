"""Review gate for laboratory quantities.

Never substitute a repaired chemical equation without explicit confirmation.
Never claim atom/charge balance proves experimental feasibility.
Uses the untouched v9.0 repair engine.
"""
from __future__ import annotations
from dataclasses import dataclass
import balancer_engine_v9_6 as core
from repair_settings import DEFAULT_EDITS


@dataclass(frozen=True)
class Review:
    kind: str  # original, consent, unavailable
    original: str
    proposal: str
    changes: tuple[str, ...]
    reason: str
    assessment: core.RepairResult


def editable_formula(solution: core.Solution) -> str:
    """Provide a canonical parsable equation with repaired sides and species.

    Coefficients are intentionally omitted from this EDITABLE FIELD to avoid
    ambiguity: e.g. `13CO2` is carbon-13, not always 13*CO2. Exact balanced
    coefficients remain visible separately in result.solution.formatted.
    """
    if not solution.left or not solution.right:
        raise ValueError('완전한 양방향 반응식이 아닙니다.')
    return (' + '.join(x.formula for x in solution.left)
            + ' -> '
            + ' + '.join(x.formula for x in solution.right))


def rejection_reason(review: Review) -> str:
    """Explain why original input cannot be used for quantities unchanged."""
    if review.kind == 'original':
        return '입력한 반응식은 수정 없이 균형이 맞습니다.'
    if review.kind == 'unavailable':
        return ('원래 식에서 모든 물질의 계수가 양수인 보존 해를 찾지 못했습니다.\n\n'
                + review.reason)
    info = ['원래 입력한 반응식 그대로는 모든 항이 참여하는 양의 계수 균형식을 찾지 못했습니다.',
            '따라서 수학적으로 균형을 맞추려면 다음과 같은 물질의 추가 또는 방향 이동이 필요합니다.']
    info += ['• '+change for change in review.changes]
    info += ['자동 수정에 동의하지 않았으므로 원래 입력을 유지했고, 수정된 반응식으로 실험량을 계산하지 않았습니다.',
             '원소·전하 보존 여부만 확인한 제안이며 실제 반응 경로와 안전성은 확인되지 않았습니다.']
    if review.assessment.status == 'limited':
        info.append('계산 제한에 따라 제안이 최소 수정이라는 보장은 없습니다.')
    return '\n'.join(info)


def inspect_equation(equation: str, max_edits: int = DEFAULT_EDITS,
                     allow_electron: bool = False) -> Review:
    assessment = core.repair_equation(equation, max_edits=max_edits,
                                      allow_electron=allow_electron)
    sol = assessment.balanced
    if sol is None:
        reason = assessment.explanation
        if assessment.partial_solution is not None:
            reason += '\n계수가 0인 항을 제외한 부분해: '+assessment.partial_solution.formatted
        return Review('unavailable', equation, '', tuple(), reason, assessment)
    # Verify again before displaying a proposal or calculating a lab amount.
    core.validation_lines(sol)
    if any(int(c) <= 0 for c in sol.coefficients):
        return Review('unavailable', equation, '', tuple(),
                      '계수가 0 이하인 항이 포함됩니다. 현재 입력을 임의로 바꾸지 않습니다.', assessment)
    if assessment.status == 'original':
        return Review('original', equation, editable_formula(sol), (),
                      '원래 식의 원자 수 및 전하 보존을 검증했습니다.', assessment)
    if assessment.status in ('repaired', 'limited'):
        return Review('consent', equation, editable_formula(sol),
                      tuple(assessment.changes), assessment.explanation, assessment)
    return Review('unavailable', equation, '', tuple(),
                  '계산 결과를 분류할 수 없습니다: '+assessment.explanation, assessment)
