"""Single source of truth for repair-count validation (UI, CLI, engines)."""
import re

MIN_EDITS = 0
MAX_EDITS = 20
DEFAULT_EDITS = 2
EDIT_RANGE = f'{MIN_EDITS}~{MAX_EDITS}'


def validate_max_edits(value):
    if type(value) is int:
        n = value
    elif isinstance(value, str) and re.fullmatch(r'[0-9]+', value.strip()):
        digits = value.strip().lstrip('0') or '0'
        if len(digits) > len(str(MAX_EDITS)):
            raise ValueError(f'최대 수정 개수는 {EDIT_RANGE}을 입력하세요. (기본값 {DEFAULT_EDITS})')
        n = int(digits)
    else:
        raise ValueError(f'최대 수정 개수에는 {EDIT_RANGE} 범위의 정수를 입력하세요. (기본값 {DEFAULT_EDITS})')
    if not MIN_EDITS <= n <= MAX_EDITS:
        raise ValueError(f'최대 수정 개수는 {EDIT_RANGE}을 입력하세요. (기본값 {DEFAULT_EDITS})')
    return n
