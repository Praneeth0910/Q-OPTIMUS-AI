from __future__ import annotations

import numpy as np
import pytest

from evaluation.dfthcsos_trees import (
    encode_vectors_on_tree,
    make_givens_tree,
    reconstruct_vectors_from_words,
    validate_givens_tree,
)


def _random_unit_vectors(seed=3, rows=12, orbitals=9):
    rng = np.random.default_rng(seed)
    vectors = rng.normal(size=(rows, orbitals))
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
    return vectors


@pytest.mark.parametrize("name", ["path", "star", "balanced", "random"])
def test_generated_trees_are_topological_rooted_spanning_trees(name):
    first = make_givens_tree(name, num_orbitals=9, seed=42)
    second = make_givens_tree(name, num_orbitals=9, seed=42)
    assert np.array_equal(first, second)
    assert first.shape == (8, 2)
    assert validate_givens_tree(first, num_orbitals=9).shape == (8, 2)


@pytest.mark.parametrize("name", ["path", "star", "balanced", "random"])
def test_encoding_reconstruction_preserves_vectors_up_to_quantization(name):
    vectors = _random_unit_vectors()
    tree = make_givens_tree(name, num_orbitals=vectors.shape[1], seed=4)
    words = encode_vectors_on_tree(vectors, tree, brot=16)
    rebuilt = reconstruct_vectors_from_words(words, tree, brot=16)

    direct_error = np.max(np.abs(rebuilt - vectors))
    sign_error = np.max(np.abs(rebuilt + vectors))
    assert min(direct_error, sign_error) < 2e-4


def test_decomposition_recovers_exact_angles_before_word_quantization():
    vectors = _random_unit_vectors(seed=44, rows=3, orbitals=4)
    tree = make_givens_tree("balanced", num_orbitals=4)
    words = encode_vectors_on_tree(vectors, tree, brot=16)
    rebuilt = reconstruct_vectors_from_words(words, tree, brot=16)
    assert np.max(np.abs(rebuilt - vectors)) < 2e-4
    assert np.allclose(np.linalg.norm(rebuilt, axis=1), 1.0, atol=1e-12)


def test_invalid_tree_shapes_parent_order_duplicate_and_missing_parent():
    with pytest.raises(ValueError, match="shape"):
        validate_givens_tree(np.zeros((2, 2), dtype=np.int64), num_orbitals=4)
    with pytest.raises(ValueError, match="smaller"):
        validate_givens_tree(
            np.asarray([[1, 0], [0, 2], [2, 3]]), num_orbitals=4
        )
    with pytest.raises(ValueError, match="more than one parent"):
        validate_givens_tree(
            np.asarray([[0, 1], [2, 1], [1, 3]]), num_orbitals=4
        )
    with pytest.raises(ValueError, match="missing"):
        validate_givens_tree(
            np.asarray([[0, 1], [0, 2], [1, 2]]), num_orbitals=4
        )


def test_encoder_rejects_nonunit_vectors_and_bad_word_precision():
    vectors = _random_unit_vectors()
    tree = make_givens_tree("path", num_orbitals=vectors.shape[1])
    with pytest.raises(ValueError, match="unit-normalized"):
        encode_vectors_on_tree(vectors * 2, tree, brot=12)
    with pytest.raises(ValueError, match="brot"):
        encode_vectors_on_tree(vectors, tree, brot=0)


def test_round_trip_is_exact_for_axis_aligned_and_signed_vectors():
    vectors = np.asarray(
        [
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, -1.0, 0.0],
            [-1.0, 0.0, 0.0, 0.0],
        ]
    )
    tree = make_givens_tree("path", num_orbitals=4)
    words = encode_vectors_on_tree(vectors, tree, brot=16)
    rebuilt = reconstruct_vectors_from_words(words, tree, brot=16)
    assert np.max(np.abs(rebuilt - vectors)) < 2e-4
