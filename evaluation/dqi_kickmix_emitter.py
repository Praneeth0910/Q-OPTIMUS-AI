"""KickMix adapter for the exact 42-AND GF(2^12) bilinear multiplier.

The adapter intercepts CircuitBuilder.ixor_gf2_mul calls while forwarding all
other methods to the original builder. It preserves XOR-into-target semantics
and optional quantum control, using measurement-based AND uncomputation.
"""
from __future__ import annotations

from typing import Any, Sequence

from evaluation.dqi_gf4_multiplier import (
    BilinearTerm,
    compose_terms_to_polynomial_basis,
)


class DqiKickMixMultiplierError(RuntimeError):
    """Raised when the KickMix builder or field contract is unsupported."""


class KickMixGf4MultiplierEmitter:
    """Emit GF(2^12) products as XORs of 42 bilinear AND terms."""

    def __init__(self, builder: Any, kickmix_module: Any, field: Any) -> None:
        self._builder = builder
        self._km = kickmix_module
        self._field = field
        degree = getattr(field, "degree", None)
        if degree is not None and int(degree) != 12:
            raise ValueError(f"GF(4^6) multiplier requires degree 12, got {degree}")
        self._terms: tuple[BilinearTerm, ...] = compose_terms_to_polynomial_basis(
            __import__(
                "evaluation.dqi_gf4_multiplier",
                fromlist=["terms_mul4096_gf4"],
            ).terms_mul4096_gf4()
        )
        if len(self._terms) != 42:
            raise DqiKickMixMultiplierError(
                f"expected 42 bilinear terms, found {len(self._terms)}"
            )

    def __getattr__(self, name: str) -> Any:
        """Forward all non-multiplier builder methods unchanged."""
        return getattr(self._builder, name)

    @property
    def multiplier_and_terms(self) -> int:
        return len(self._terms)

    @staticmethod
    def _selected_bits(mask: int, register: Sequence[Any]) -> list[Any]:
        return [
            register[index]
            for index in range(12)
            if (mask >> index) & 1
        ]

    def _xor_linear_form(
        self,
        register: Sequence[Any],
        mask: int,
        target: Any,
    ) -> None:
        selected = self._selected_bits(mask, register)
        if not selected:
            raise DqiKickMixMultiplierError("bilinear term contains an empty linear form")
        self._builder.cx(self._km.array(selected), target)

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

        With no external control, each bilinear term uses one temporary AND
        that is removed by measurement-based uncomputation. With an external
        control qubit, a second AND combines the term with that control before
        toggling the output bits. All temporary qubits are returned to zero.
        """
        if getattr(field, "degree", 12) != 12:
            raise ValueError("KickMix multiplication field must have degree 12")
        if len(left) != 12 or len(right) != 12 or len(target) != 12:
            raise ValueError("GF(2^12) operands and target must each contain 12 qubits")
        if control is False:
            return
        controlled = control is not None and control is not True

        scratch = self._builder.alloc_qubits(4)
        left_form, right_form, product_form, controlled_form = (
            scratch[0],
            scratch[1],
            scratch[2],
            scratch[3],
        )

        for left_mask, right_mask, output_mask in self._terms:
            self._xor_linear_form(left, left_mask, left_form)
            self._xor_linear_form(right, right_mask, right_form)
            self._builder.init_and(left_form, right_form, product_form)

            if controlled:
                self._builder.init_and(
                    product_form,
                    control,
                    controlled_form,
                )
                output_control = controlled_form
            else:
                output_control = product_form

            for output_index in range(12):
                if (output_mask >> output_index) & 1:
                    self._builder.cx(output_control, target[output_index])

            if controlled:
                self._builder.del_and(
                    product_form,
                    control,
                    controlled_form,
                )
            self._builder.del_and(
                left_form,
                right_form,
                product_form,
            )
            self._xor_linear_form(left, left_mask, left_form)
            self._xor_linear_form(right, right_mask, right_form)

        self._builder.free(scratch)
