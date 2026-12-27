"""The submitted two-phase decoder (v4): classical model on random shots, and the full circuit on verifier shots."""
import pytest

import numpy as np  # noqa: E402

from ..model import gf, two_phase  # noqa: E402


def test_model_decodes_random_shots():
    from evaluation.dqi_sampling import optimal_dqi_weight_probabilities
    probs = optimal_dqi_weight_probabilities()
    rng = np.random.default_rng(5)
    for _ in range(100):
        S, _, pos, vals = gf.sample(rng, probs=probs)
        _, _, stash, swaps, _ = two_phase.phase1(S)
        vf, vg, rec = two_phase.phase2(stash, swaps)
        assert all(r['recoverable'] for r in rec)
        for p, v in zip(pos, vals):
            assert two_phase.forney_value(vf, vg, int(p)) == int(v)


@pytest.mark.slow
def test_full_circuit_on_verifier_shots():
    from dqi import verify_submission_dqi as V
    from .. import decoder
    circuit = decoder.build_circuit()                       # ~30 s
    spec = V.ProblemSpecDQI.benchmark_instance(num_shots=2560)   # fewer shots fail the 2^-128 bound
    out = V.verify(circuit, spec, seed=3, max_workers=1)
    assert out['status'] == 'PASS'
    # By design about 1 shot in 10,000 fails (two exception steps, or error weight below 20).
    assert out['value_errors'] + out['phase_errors'] <= 2
    assert circuit.num_qubits == 1825


@pytest.mark.parametrize("weight", [0, 1, 2, 7, 19, 20, 27, 35])
def test_model_decodes_every_supported_error_weight(weight):
    rng = np.random.default_rng(0xD412 + weight)
    syndromes, _, positions, values = gf.sample(rng, weight=weight)
    _, _, stash, swaps, _ = two_phase.phase1(syndromes)
    vf, vg, records = two_phase.phase2(stash, swaps)

    assert all(record["recoverable"] for record in records)
    for position, value in zip(positions, values):
        assert two_phase.forney_value(vf, vg, int(position)) == int(value)




def test_overflow_then_stored_events_reverse_cleanly_through_both_phases():
    state = ((0, 0), 0, 0)
    events = (3, 11, 28, 66)

    # Phase 1 forward: first two event indices are stored, later ones counted.
    for step in events:
        state = two_phase.record_exception_event(*state, step)
    assert state == ((4, 12), 2, 2)

    # Phase 2 forward traverses descending step order: overflow first, then
    # the two stored slots.
    for step in reversed(events):
        state = two_phase.clear_exception_event(*state, step)
    assert state == ((0, 0), 0, 0)

    # Phase 2 reverse restores in ascending order.
    for step in events:
        state = two_phase.record_exception_event(*state, step)
    assert state == ((4, 12), 2, 2)

    # Phase 1 reverse clears in descending order.
    for step in reversed(events):
        state = two_phase.clear_exception_event(*state, step)
    assert state == ((0, 0), 0, 0)


def test_exception_overflow_counter_covers_the_full_70_step_schedule():
    state = ((0, 0), 0, 0)
    events = tuple(range(two_phase.N))
    for step in events:
        state = two_phase.record_exception_event(*state, step)
    assert state == ((1, 2), two_phase.MAX_EXCEPTION_OVERFLOW, 2)
    for step in reversed(events):
        state = two_phase.clear_exception_event(*state, step)
    assert state == ((0, 0), 0, 0)


def test_exception_slot_model_rejects_order_mismatch_and_invalid_state():
    with pytest.raises(ValueError, match="reverse order"):
        two_phase.clear_exception_event((4, 12), 0, 2, 3)
    with pytest.raises(ValueError, match="stored_count does not match"):
        two_phase.record_exception_event((4, 0), 0, 0, 9)
    with pytest.raises(OverflowError, match="capacity exceeded"):
        two_phase.record_exception_event(
            (1, 2), two_phase.MAX_EXCEPTION_OVERFLOW, 2, 9
        )
