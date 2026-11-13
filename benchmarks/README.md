# Offline quality benchmarks

Three fixed benchmarks, run with no network, model or download access.

| File | Measures |
|---|---|
| `relevance_v1.json` | Paper relevance across four unrelated topics, including keyword traps, synonym-only relevant papers and ambiguous abstracts. |
| `novelty_v1.json` | Literature-challenge statuses, including older studies, abstract-only evidence, different outcomes and conflicting studies. |
| `support_v1.json` | Whether statements are supported by their cited quotations, including the sixteen required negative cases. |

Run them from the repository root:

```
python -I -c "import sys; sys.path[:0]=['src']; from research.quality_benchmark import main; raise SystemExit(main())"
```

## How to read the results

**Labels are not human ground truth.** Every label was assigned by an AI coding assistant, or follows the conclusions of an earlier AI literature review. No researcher has reviewed them. Each file's `label_provenance` block says this.

**Scripted responses are not a model.** Each case contains a hand-written stand-in for a model's answer. A score that uses them shows how the software treats a given answer, and says nothing about how accurate a real model would be. They include deliberate errors so the software's handling of mistakes is exercised.

**What is a real measurement here:**

- The baseline figures, which run the code from commit `a745f88`, or a frozen copy of it, on the same inputs.
- The `deterministic_high_flags` and always-supports stress results in the support benchmark, which use no scripted judgment.

**The benchmarks are small.** Forty papers, thirteen questions and twenty-one statements are too few to support any general accuracy claim.

## Using a live model later

`run_relevance` accepts a `model_factory`, so the same inputs can measure a real model once a live run is separately authorized. Report those numbers apart from any scripted result.
