# Live sample verification

The two original research attempts used live OpenRouter and Adzuna. Bengaluru was recovered offline from its saved live audit. Each sample has a hard limit of 12 admitted OpenRouter requests and six Adzuna HTTP requests. The Adzuna dashboard showed zero hits over 24 hours and did not expose the test-quota balance. The operator authorized using the recorded estimate of 23 remaining. OpenRouter reported 38 free daily requests before Bengaluru and 29 before Texas. Service counters and local attempt counts are recorded separately.

## Data Analyst, Bangalore

The run failed at its 300-second execution deadline while narrative generation was in flight. It used 11 OpenRouter attempts and six Adzuna HTTP requests. The model validated intake and planning and responded to five tool-selection calls. Three analysis requests failed and four batches used deterministic extraction. No fallback model call was made. The run fetched 210 postings and analyzed 145. At timeout, the live run had saved posting evidence and metrics. It used its six-request Adzuna allowance before it could validate a brief.

The [recovered sample](clear-data-analyst-bangalore/) used the existing deterministic extractor and brief generator with zero API requests. All statistic-to-posting evidence associations matched the original audit before final validation. The original live run remains failed. Search-query and broadening history were unavailable after timeout and are identified as such in the brief.

| Independently verified finding | Calculation and result |
| --- | --- |
| Relevant postings | Distinct saved in-market posting IDs: 145 |
| Last seven days | Count of postings dated less than seven days before the original run: 59 |
| Disclosed pay | Count of salary records with employer-disclosed amounts: 8 |
| Usable pay | Count of valid normalized annual INR midpoints: 8 |
| Median pay | Middle two of the eight annual midpoints, averaged: INR 1,525,000 |

The source postings remain in the ignored local run directory.

## Engineer, Texas

The live run paused for two questions, and resumed on the same thread with Software Engineer and Austin. The [five sample artifacts](ambiguous-software-engineer-austin/) were saved immediately, including the actual questions and selections.

The run took 351.1 seconds wall time (308.1 seconds processing and 43.0 seconds waiting for clarification). It used 11 OpenRouter attempts and six Adzuna HTTP requests. Four calls used model-selected search tools. A provider 429 during analysis and the local model-attempt cap caused deterministic extraction in both batches. One model fallback attempt was made. NVIDIA generated and validated the final narrative. The report covers 83 in-market postings, below the 300-posting target, and includes a note about the local Adzuna allowance and truncated descriptions.

### Independent verification

The checks used the local Adzuna posting audit and independently matched IDs and values to the exported evidence:

| Finding | Method and verified result |
| --- | --- |
| Relevant posting count | Count distinct in-market posting IDs: 83 |
| Last seven days | Count IDs published less than seven elapsed days before the run: 35 |
| Last 30 days | Count IDs published less than 30 elapsed days before the run: 83 |
| Disclosed and usable salary observations | Exclude predicted salaries, then validate annualized midpoint: 36 disclosed and 36 usable |
| Predicted salary observations | Count postings marked provider-predicted: 47, excluded from pay statistics |
| Annual salary median | Sort the 36 normalized midpoints and average the two middle values: USD 169,050 annually |
| Largest employer count | Group postings by normalized employer name: 9 postings, out of 83 |

Employer counts were also checked for the remaining reported employers. The ten reported skill frequencies matched distinct evidence-ID counts divided by 83. Every insight evidence ID resolved to a saved posting and matched its referenced statistic. Each confidence label was within its sample-size threshold, including downgrades. The original provider postings are stored locally under the ignored run directory. Public redistribution of source data has not been established.

## Total live usage

22 admitted OpenRouter model requests, 12 Adzuna HTTP requests, two separate OpenRouter quota-information reads, zero Treg requests and zero FX requests. The estimated remaining Adzuna allowance is 11 and has not been confirmed by the provider. Neither request was repeated.
