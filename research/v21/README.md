# QuantForge V21 | September replay

Open [the report](../../docs/QuantForge-V21.html) locally. Simulation only. None of the 18 candidates passed validation. A blocked exit means no observed recovery under the simulation. Both evaluation periods are now known.

The compressed files are derived from [Slinky21, Pumpfun_v2_dataset](https://huggingface.co/datasets/Slinky21/Pumpfun_v2_dataset/tree/5e7101aa39db6d16b6f05335d1ec9e0be8d03bc4), redistributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). QuantForge filtered launches, aggregated events and omitted addresses. See ../curve.py and the September and confirmation manifests.

Run once from the repository root with Python 3.12, numpy 2.3.5 and scikit-learn 1.8.0. Use a fresh output directory for repeats.

```sh
mkdir -p .checks/v21
gzip -dc research/v21/curves.json.gz > .checks/v21/curves.json
gzip -dc research/v21/replica.json.gz > .checks/v21/replica.json
python -m research.challenge test .checks/v21/curves.json .checks/v21/holdout.json --lock research/v21/models/frozen.json
python -m research.replicate .checks/v21/replica.json research/v21/models .checks/v21/confirmation
env OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -m research.challenge fit .checks/v21/curves.json .checks/v21/refit.json
cmp .checks/v21/refit.json research/v21/models/frozen.json
```

Numerical differences across platforms may affect the final comparison.
