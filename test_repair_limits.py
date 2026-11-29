"""Test all allowed counts on both engines and the actual approval flow."""
import inspect
import balancer_v9_0 as old
import balancer_engine_v9_6 as new
import approval_flow_v9_6 as gate
import lab_experiment as lab
from repair_settings import MIN_EDITS, MAX_EDITS, DEFAULT_EDITS, validate_max_edits

EQ = 'H2 + O2 -> H2O'
for n in range(MIN_EDITS, MAX_EDITS + 1):
    assert lab.parse_max_edits(str(n)) == lab.parse_max_edits(n) == n
    for engine in (old, new):
        result = engine.repair_equation(EQ, max_edits=n)
        assert result.status == 'original' and result.balanced is not None
    assert gate.inspect_equation(EQ, max_edits=n).kind == 'original'
for engine in (old, new):
    assert inspect.signature(engine.repair_equation).parameters['max_edits'].default == DEFAULT_EDITS
    # An equation whose oxygen direction needs correcting.
    eq = 'CO2 + H2O + O2 -> C6H12O6 + CO'
    assert engine.repair_equation(eq, max_edits=0).balanced is None
    for count in (4, 5, MAX_EDITS):
        fixed = engine.repair_equation(eq, max_edits=count)
        assert fixed.balanced is not None and 1 <= len(fixed.changes) <= count
for bad in (-1, MAX_EDITS+1, '1.5', 'abc', '', None, True, 4.0, '9'*5000):
    for call in (validate_max_edits, lab.parse_max_edits,
                 lambda v: old.repair_equation(EQ,max_edits=v),
                 lambda v: new.repair_equation(EQ,max_edits=v)):
        try: call(bad)
        except ValueError: pass
        else: raise AssertionError(f'Invalid edit limit accepted: {str(bad)[:50]}')
print('[PASS] 0..20 all accepted in both engines, parser and approval flow; invalid inputs rejected; real repairs with 4/5/20 pass')
