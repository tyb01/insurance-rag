# Evaluation results

- Questions: 50. Reference answers marked as manually verified: 0.
- Judge model: google/gemini-3.1-flash-lite.
- Unanswerable and irrelevant questions are scored on abstention only.

## Quality by configuration

| Run | Answer relevancy | Faithfulness | Context precision | Context recall | Answer correctness |
|---|---|---|---|---|---|
| baseline | 0.6487 | 0.6684 | 0.4108 | 0.6646 | 0.528 |
| chunk1024 | 0.6572 | 0.7014 | 0.4338 | 0.8417 | 0.5605 |
| chunk256 | 0.7898 | 0.7526 | 0.455 | 0.7458 | 0.6294 |
| topk10 | 0.7413 | 0.7447 | 0.3974 | 0.8021 | 0.593 |
| topk3 | 0.6115 | 0.6432 | 0.4125 | 0.55 | 0.4417 |

## Abstention, latency and cost

| Run | Correct abstentions | Wrong abstentions | Mean latency (s) | P95 latency (s) | Generation cost (USD) | Failed queries | Unscored values |
|---|---|---|---|---|---|---|---|
| baseline | 10/10 | 11/40 | 1.8508 | 4.911 | 0.019111 | 0 | 0 |
| chunk1024 | 10/10 | 10/40 | 2.9038 | 5.974 | 0.069391 | 0 | 0 |
| chunk256 | 10/10 | 5/40 | 1.9755 | 4.327 | 0.0218 | 0 | 0 |
| topk10 | 10/10 | 6/40 | 2.435 | 5.216 | 0.033211 | 0 | 0 |
| topk3 | 10/10 | 13/40 | 1.8244 | 4.095 | 0.009877 | 0 | 0 |

## Baseline by question category

| Category | Answer relevancy | Faithfulness | Context precision | Context recall | Answer correctness |
|---|---|---|---|---|---|
| complex | 0.4566 | 0.45 | 0.425 | 0.9 | 0.4039 |
| cross_document | 0.7342 | 0.6642 | 0.15 | 0.3333 | 0.4216 |
| exclusion | 0.8303 | 0.9185 | 0.5167 | 0.8 | 0.819 |
| simple | 0.6591 | 0.7333 | 0.54 | 0.6833 | 0.5847 |

## Five weakest baseline answers

| ID | Question | Answer correctness | Context recall | Abstained |
|---|---|---|---|---|
| Q15 | What cash advance is available if a credit card is lost during an international trip? | 0.138 | 0.0 | True |
| Q19 | If the driver was under the influence of alcohol during an accident, will the motor policy pay? | 0.144 | 1.0 | True |
| Q26 | What is the difference between domestic and international travel insurance coverage? | 0.145 | 0.0 | True |
| Q23 | On a domestic trip the airline rejected my lost baggage claim because I filed it late. Will the travel insurer pay? | 0.147 | 1.0 | True |
| Q21 | My house was empty for 45 days and was burgled. Is the loss covered? | 0.148 | 1.0 | True |
