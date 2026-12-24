# `qwen2.5:0.5b` -> `llama3.2:3b`

**Pass rate:** 47% -> 69% (+22%) on 32 shared tasks  
**Improved:** 9  **Regressed:** 2  
**Sign test:** p = 0.0654 (too few tasks changed to tell the two runs apart)

## Regressed

| Task | Before | After |
|---|---|---|
| logic-weekday | 100% | 0% |
| extract-json | 100% | 0% |

## Improved

| Task | Before | After |
|---|---|---|
| math-discount | 0% | 100% |
| fact-rlhf | 0% | 100% |
| code-anagram-groups | 0% | 100% |
| extract-phone | 0% | 100% |
| extract-order-id | 0% | 100% |
| follow-json-only | 0% | 100% |
| follow-summary-limit | 0% | 100% |
| code-second-largest | 0% | 100% |
| code-top-words | 0% | 100% |

