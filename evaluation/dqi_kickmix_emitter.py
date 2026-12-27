"""KickMix MBUC emitter for the certified 42-AND GF(2^12) multiplier.

Only CircuitBuilder.ixor_gf2_mul is intercepted. Linear forms are folded
directly onto operand registers using reversible CNOT preparation, matching
the licensed reference construction. Every temporary AND is paired with
del_and and all operand-basis changes are undone.
"""
from __future__ import annotations

from typing import Any, Sequence

from evaluation.dqi_gf4_multiplier import (
    BilinearTerm,
    compose_terms_to_polynomial_basis,
    terms_mul4096_gf4,
)


class DqiKickMixMultiplierError(RuntimeError):
    """Raised when the KickMix builder or field contract is unsupported."""


class KickMixGf4MultiplierEmitter:
    """Proxy a KickMix builder and replace GF(2^12) multiplication with 42 terms."""

    def __init__(self, builder: Any, kickmix_module: Any, field: Any) -> None:
        self._builder = builder
        self._km = kickmix_module
        degree = getattr(field, "degree", None)
        if degree is not None and int(degree) != 12:
            raise ValueError(f"42-AND multiplier requires field degree 12, got {degree}")
        self._terms: tuple[BilinearTerm, ...] = (
            compose_terms_to_polynomial_basis(terms_mul4096_gf4())
        )
        if len(self._terms) != 42:
            raise DqiKickMixMultiplierError(
                f"expected 42 bilinear terms, found {len(self._terms)}"
            )
        if any(not left or not right or not output for left, right, output in self._terms):
            raise DqiKickMixMultiplierError(
                "bilinear term list contains an empty input or output mask"
            )

    def __getattr__(self, name: str) -> Any:
        """Forward all non-multiplier builder methods unchanged."""
        return getattr(self._builder, name)

    @property
    def multiplier_and_terms(self) -> int:
        return len(self._terms)

    @staticmethod
    def _prepare_form(register: Sequence[Any], mask: int) -> tuple[int, tuple[int, ...]]:
        """Fold one nonzero linear form onto its lowest selected register bit."""
        selected = tuple(index for index in range(12) if (mask >> index) & 1)
        if not selected:
            raise DqiKickMixMultiplierError("bilinear term contains an empty linear form")
        pivot = selected[0]
        return pivot, selected[1:]

    def _prep(
        self,
        register: Sequence[Any],
        mask: int,
    ) -> tuple[int, tuple[int, ...]]:
        pivot, rest = self._prepare_form(register, mask)
        for index in rest:
            self._builder.cx(register[index], register[pivot])
        return pivot, rest

    def _unprep(
        self,
        register: Sequence[Any],
        pivot: int,
        rest: Sequence[int],
    ) -> None:
        for index in reversed(rest):
            self._builder.cx(register[index], register[pivot])

    @staticmethod
    def _targets(output_mask: int, target: Sequence[Any]) -> tuple[Any, ...]:
        return tuple(target[index] for index in range(12) if (output_mask >> index) & 1)

    def ixor_gf2_mul(
        self,
        left: Sequence[Any],
        right: Sequence[Any],
        *,
        target: Sequence[Any],
        field: Any,
        control: Any = None,
    ) -> None:
        """Perform target ^= left*right, optionally controlled by one qubit.

        For an uncontrolled term with one output bit, use a direct CCX. For
        multiple output bits, compute one MBUC AND, fan it out with CNOTs, then
        clear it. For a controlled term, compute the bilinear AND first; use a
        direct CCX for a single output, or a second MBUC AND plus CNOT fan-out
        for multiple outputs. No input or target register is assumed clean.
        """
        if getattr(field, "degree", 12) != 12:
            raise ValueError("KickMix multiplication field must have degree 12")
        if len(left) != 12 or len(right) != 12 or len(target) != 12:
            raise ValueError("GF(2^12) operands and target must each contain 12 qubits")
        if control is False:
            return

        controlled = control is not None and control is not True
        max_outputs = max(output.bit_count() for _, _, output in self._terms)
        needs_product_scratch = controlled or max_outputs > 1
        needs_controlled_scratch = controlled and max_outputs > 1

        scratch_count = int(needs_product_scratch) + int(needs_controlled_scratch)
        scratch = tuple(self._builder.alloc_qubits(scratch_count)) if scratch_count else ()
        product_scratch = scratch[0] if needs_product_scratch else None
        controlled_scratch = (
            scratch[1] if needs_controlled_scratch else None
        )

        try:
            for left_mask, right_mask, output_mask in self._terms:
                left_pivot, left_rest = self._prep(left, left_mask)
                right_pivot, right_rest = self._prep(right, right_mask)
                outputs = self._targets(output_mask, target)

                if controlled or len(outputs) > 1:
                    if product_scratch is None:
                        raise DqiKickMixMultiplierError("missing product scratch qubit")
                    self._builder.init_and(
                        left[left_pivot],
                        right[right_pivot],
                        product_scratch,
                    )

                    if controlled and len(outputs) > 1:
                        if controlled_scratch is None:
                            raise DqiKickMixMultiplierError(
                                "missing controlled-product scratch qubit"
                            )
                        self._builder.init_and(
                            product_scratch,
                            control,
                            controlled_scratch,
                        )
                        self._builder.cx(
                            controlled_scratch,
                            self._km.array(outputs),
                        )
                        self._builder.del_and(
                            product_scratch,
                            control,
                            controlled_scratch,
                        )
                    elif controlled:
                        self._builder.ccx(
                            product_scratch,
                            control,
                            outputs[0],
                        )
                    else:
                        self._builder.cx(
                            product_scratch,
                            self._km.array(outputs),
                        )

                    self._builder.del_and(
                        left[left_pivot],
                        right[right_pivot],
                        product_scratch,
                    )
                elif controlled:
                    # This branch is defensive; controlled terms always use
                    # product_scratch even when the term has one output bit.
                    self._builder.cccx(
                        left[left_pivot],
                        right[right_pivot],
                        control,
                        outputs[0],
                    )
                else:
                    self._builder.ccx(
                        left[left_pivot],
                        right[right_pivot],
                        outputs[0],
                    )

                self._unprep(right, right_pivot, right_rest)
                self._unprep(left, left_pivot, left_rest)
        finally:
            if scratch:
                self._builder.free(self._km.array(scratch))
