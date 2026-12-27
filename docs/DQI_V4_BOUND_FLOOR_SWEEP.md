# DQI v4 register-bound floor sweep

This experiment varies the minimum error weight k_min used to derive the
per-step register bounds for the v4 packed two-phase decoder. The published
v4 layout uses k_min=20: shots below that weight are outside the empirical
register-bound guarantee, and two rare swap-rule exceptions in one shot can
exceed the single 7-bit exception slot.

## Experiment

The runner collects one shared dataset for all requested floors:

- random shots drawn from the exact DQI weight distribution;
- additional fixed-weight shots from two weights below the smallest tested
  floor through weight 35, so the empirical maxima are sampled across the
  supported correction range.

For each k_min, it computes the per-step AF, AG, W, R, VF, VG, M2, W2, LVF and
LVG maxima, writes a separate bounds_k{kmin}.json, and records:

- exact probability mass of error weights below k_min;
- observed random-shot frequencies of at least one and at least two
  swap-rule exceptions;
- observed classical sigma-model failure rate;
- sample counts, register-bound maxima and profile SHA-256.

The sum of low-weight mass, observed double-exception frequency and observed
sigma-model failure frequency is reported only as a conservative empirical
union-bound proxy. It is not an official verifier confidence bound and does
not substitute for the DQI R Q^2 T metric.

## Optional circuit builds

With local KickMix installed, --build-circuits compiles each profile and
records its actual qubit count, Toffoli-like count, reaction depth and
operation count. The candidate circuit is not saved by this screen. The
selected bounds path is exposed as Q_OPTIMUS_DQI_V4_BOUNDS_PATH and is
recorded by the paired campaign runner.

Run the experiment:

    python scripts/run_dqi_v4_bound_floor_sweep.py \
      --kmin-values 16 17 18 19 20 \
      --random-shots 20000 \
      --shots-per-weight 500

To include the local KickMix builds:

    python scripts/run_dqi_v4_bound_floor_sweep.py \
      --kmin-values 16 17 18 19 20 \
      --random-shots 20000 \
      --shots-per-weight 500 \
      --build-circuits

Then run a chosen profile through the official paired-seed verifier campaign:

    python scripts/run_dqi_v4_campaign.py \
      --bounds-file .runtime/dqi-v4-bounds/<run>/bounds_k18.json \
      --authorize-official-verification \
      --salt bound-k18-a \
      --salt bound-k18-b \
      --salt bound-k18-c \
      --salt bound-k18-d \
      --salt bound-k18-e

Only the unmodified official verifier can establish whether a lower floor
improves the actual DQI score. The bound sweep itself is classical and
empirical: its maxima are only as complete as the simulation sample.
