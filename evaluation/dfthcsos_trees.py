"""Givens-tree construction and exact angle-word re-encoding for DFTHCSOS.

A tree defines a sequence of two-coordinate rotations that maps e_0 to each
unit vector. The functions here transform an already reconstructed source
vector set to a new rooted, topologically ordered tree. They do not optimize
the DFTHC factorization itself.
"""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import numpy.typing as npt


def validate_givens_tree(
    tree_edges: npt.ArrayLike,
    *,
    num_orbitals: int = 76,
) -> np.ndarray:
    """Validate a rooted tree with exactly one parent per non-root node.

    Nodes must be numbered so every parent index is smaller than its child.
    The verifier's Givens recurrence then processes each edge in array order,
    and every subtree's parent appears before its descendants.
    """
    if isinstance(num_orbitals, bool) or not isinstance(num_orbitals, int):
        raise TypeError("num_orbitals must be an integer")
    if num_orbitals < 2:
        raise ValueError("num_orbitals must be at least two")
    raw = np.asarray(tree_edges)
    if raw.shape != (num_orbitals - 1, 2):
        raise ValueError(
            f"tree_edges must have shape {(num_orbitals - 1, 2)}, got {raw.shape}"
        )
    if not np.issubdtype(raw.dtype, np.integer):
        raise ValueError("tree_edges must contain integers")
    edges = raw.astype(np.int64, copy=False)
    parents = np.full(num_orbitals, -1, dtype=np.int64)
    seen: set[tuple[int, int]] = set()

    for parent, child in edges:
        parent = int(parent)
        child = int(child)
        if not (0 <= parent < num_orbitals):
            raise ValueError(f"parent index out of range: {parent}")
        if not (0 <= child < num_orbitals):
            raise ValueError(f"child index out of range: {child}")
        if parent == child:
            raise ValueError("Givens tree cannot contain a self-edge")
        if parent >= child:
            raise ValueError("every parent index must be smaller than its child")
        if parents[child] != -1:
            raise ValueError(f"node {child} has more than one parent")
        pair = (min(parent, child), max(parent, child))
        if pair in seen:
            raise ValueError(f"duplicate Givens edge: {pair}")
        seen.add(pair)
        parents[child] = parent

    if parents[0] != -1:
        raise ValueError("root node 0 must not have a parent")
    missing = np.flatnonzero(parents[1:] < 0) + 1
    if len(missing):
        raise ValueError(f"every non-root node needs one parent; missing {missing.tolist()}")

    return edges


def make_givens_tree(
    name: str,
    *,
    num_orbitals: int = 76,
    seed: int = 0,
) -> np.ndarray:
    """Create deterministic path, star, balanced, or random rooted trees."""
    if name == "path":
        edges = [(node - 1, node) for node in range(1, num_orbitals)]
    elif name == "star":
        edges = [(0, node) for node in range(1, num_orbitals)]
    elif name == "balanced":
        edges = [((node - 1) // 2, node) for node in range(1, num_orbitals)]
    elif name == "random":
        rng = np.random.default_rng(seed)
        edges = [
            (int(rng.integers(0, node)), node)
            for node in range(1, num_orbitals)
        ]
    else:
        raise ValueError(
            "tree name must be one of: path, star, balanced, random"
        )
    return validate_givens_tree(
        np.asarray(edges, dtype=np.int64),
        num_orbitals=num_orbitals,
    )


def encode_vectors_on_tree(
    vectors: npt.ArrayLike,
    tree_edges: npt.ArrayLike,
    *,
    brot: int,
    normalization_tolerance: float = 1e-8,
) -> np.ndarray:
    """Encode unit vectors into fixed-point Givens words on the given tree.

    The decomposition eliminates edges in reverse order. For current parent
    and child amplitudes (x, y), theta=atan2(y, x) and the inverse rotation
    maps the child amplitude to zero and the parent to hypot(x, y).

    The angle convention is theta/pi = word / 2**(brot - 1). Words are rounded
    to nearest-even integer and reduced modulo 2**brot because theta and
    theta+2*pi represent the same rotation.
    """
    if isinstance(brot, bool) or not isinstance(brot, int):
        raise TypeError("brot must be an integer")
    if not 1 <= brot <= 16:
        raise ValueError("brot must be in [1, 16]")
    if (
        isinstance(normalization_tolerance, bool)
        or not isinstance(normalization_tolerance, (int, float))
        or not np.isfinite(normalization_tolerance)
        or normalization_tolerance <= 0
    ):
        raise ValueError("normalization_tolerance must be finite and positive")

    values = np.asarray(vectors, dtype=np.float64)
    if values.ndim != 2:
        raise ValueError("vectors must be a two-dimensional array")
    if not np.isfinite(values).all():
        raise ValueError("vectors must contain only finite values")
    num_orbitals = values.shape[1]
    edges = validate_givens_tree(
        tree_edges,
        num_orbitals=num_orbitals,
    )
    norms = np.linalg.norm(values, axis=1)
    if np.any(norms <= 0):
        raise ValueError("all input vectors must have positive norm")
    if np.any(np.abs(norms - 1.0) > normalization_tolerance):
        raise ValueError(
            "all input vectors must be unit-normalized within the requested tolerance"
        )

    work = values.copy()
    angle_values = np.zeros(
        (len(values), len(edges)),
        dtype=np.float64,
    )
    for edge_index in reversed(range(len(edges))):
        parent, child = (int(value) for value in edges[edge_index])
        parent_values = work[:, parent].copy()
        child_values = work[:, child].copy()
        theta = np.arctan2(child_values, parent_values)
        cosine = np.cos(theta)
        sine = np.sin(theta)
        work[:, parent] = cosine * parent_values + sine * child_values
        work[:, child] = -sine * parent_values + cosine * child_values
        angle_values[:, edge_index] = theta

    if np.max(np.abs(work[:, 1:]), initial=0.0) > normalization_tolerance:
        raise ArithmeticError("tree elimination did not return all child amplitudes to zero")
    if np.max(np.abs(np.abs(work[:, 0]) - 1.0), initial=0.0) > normalization_tolerance:
        raise ArithmeticError("tree elimination did not recover a unit root amplitude")

    scale = 1 << (brot - 1)
    quantized = np.rint(angle_values / np.pi * scale).astype(np.int64)
    return np.mod(quantized, 1 << brot).astype(np.int64, copy=False)


def reconstruct_vectors_from_words(
    angle_words: npt.ArrayLike,
    tree_edges: npt.ArrayLike,
    *,
    brot: int,
) -> np.ndarray:
    """Reconstruct the unit-vector rows encoded by angle words."""
    words = np.asarray(angle_words)
    if words.ndim != 2 or not np.issubdtype(words.dtype, np.integer):
        raise ValueError("angle_words must be a two-dimensional integer array")
    if isinstance(brot, bool) or not isinstance(brot, int):
        raise TypeError("brot must be an integer")
    if not 1 <= brot <= 16:
        raise ValueError("brot must be in [1, 16]")
    if words.shape[1] != np.asarray(tree_edges).shape[0]:
        raise ValueError("angle_words column count must match Givens tree edge count")
    if np.any(words < 0) or np.any(words >= (1 << brot)):
        raise ValueError("angle_words contain values outside the declared precision")
    angles = words.astype(np.float64) * (np.pi / (1 << (brot - 1)))
    vectors = np.zeros((len(words), words.shape[1] + 1), dtype=np.float64)
    vectors[:, 0] = 1.0
    for index, (parent, child) in enumerate(validate_givens_tree(tree_edges)):
        p = vectors[:, parent].copy()
        c = vectors[:, child].copy()
        theta = angles[:, index]
        vectors[:, parent] = np.cos(theta) * p - np.sin(theta) * c
        vectors[:, child] = np.sin(theta) * p + np.cos(theta) * c
    return vectors
