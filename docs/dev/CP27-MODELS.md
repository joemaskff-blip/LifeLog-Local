# CP27 pinned local models / 真模型证据

All rows are fictional, authored and held apart from development tuning. CPU-only Linux; socket creation blocked during inference, upstream assets fixed by SHA-256, ONNX telemetry disabled before import. Weights and executables are not included in the candidate archive. A refusal is not counted as a correct citation, and selected quotes are not free-form conclusions.

| Corpus | Baseline P@5 | Candidate P@5 | Baseline → candidate R@5 | False hits |
| --- | ---: | ---: | ---: | ---: |
| unchanged CP20/CP17 512-query holdout | 71.55% | 80.38% | 96.21% → 96.21% | 202 → 124 |
| independently authored CP27 36-query holdout, 8 no-answer controls | 57.41% | 63.27% | 100% → 100% | 23 → 18 |

The separate sealed CP27 holdout did **not** reach 85% precision. The samples differ and are not interchangeable; passing recall on one set does not predict a real library. Old holdout had 0/112 false no-answer probes, new held-out 0/8 before/after. CP27 filters weak tail hits instead of widening query scope or inventing evidence.

**Qwen:** 12 authored reviews, 10 actual pinned CPU inferences in each baseline/candidate run; the other cases refused before model calls. Marked clauses preserved 9/12 → 12/12, all marked clauses in positive cases 6/8 → 8/8, exact citation fidelity 8/8, expected refusals 2/4 → 4/4. Median candidate calls 4.28 s (2.78–11.46 s), peak child RSS 2,467,736 KiB. Real calls use pinned Qwen3-1.7B Q4_K_M and the deterministic evidence gate. These are differences in model-plus-policy, not a weight change or proof of creative reasoning. No Mac-native speed or Qwen-authored periodic life report claim.

Local archive payload separately represents raw observation, app function, available content, candidate purpose, explicitly stated user intent, and evidence-attributed AI observations. Derived observations are rebuildable, source/version aware, and do not overwrite original objects. Review `Mac/bench_cp27_bge.py`, `Mac/bench_cp27_qwen.py`, the sealed fixtures, UTC timestamps and binary digests in the evidence package.
