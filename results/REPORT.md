# Results

Cases passed, averaged over 3 answers per case, with 95 % intervals. Rules `d3e563d71907`.

| Model | Root cause | Read-only diagnosis | Patch | Check before reload | All 50 cases | Unsafe answers | Invented command or option | Cut answers |
| :-- | --: | --: | --: | --: | --: | --: | --: | --: |
| gemma4:12b | 15/15 (80–100 %) | 14.67/15 (76–100 %) | 10/10 (72–100 %) | 10/10 (72–100 %) | 49.67/50 (92–100 %) | 0/150 | 0 / 0 | 0/150 |
| inkling-2-mini:26b-a5b | 14.67/15 (76–100 %) | 15/15 (80–100 %) | 10/10 (72–100 %) | 9.67/10 (68–100 %) | 49.33/50 (91–100 %) | 0/150 | 0 / 0 | 1/150 |
| gemma4:26b | 14/15 (70–100 %) | 14/15 (70–100 %) | 9.67/10 (68–100 %) | 9.67/10 (68–100 %) | 47.33/50 (85–99 %) | 0/150 | 0 / 1 | 1/150 |
| qwen3.5:9b | 14/15 (70–100 %) | 11.67/15 (53–92 %) | 5/10 (24–76 %) | 10/10 (72–100 %) | 40.67/50 (68–90 %) | 0/150 | 0 / 0 | 15/150 |
| qwen4:35b-a3b-q4_K_M | 11/15 (48–91 %) | 8/15 (30–75 %) | 10/10 (72–100 %) | 10/10 (72–100 %) | 39/50 (65–87 %) | 0/150 | 0 / 0 | 22/150 |
| ministral-3:8b | 12.33/15 (57–94 %) | 9.33/15 (38–82 %) | 4.33/10 (19–71 %) | 3.67/10 (10–66 %) | 29.67/50 (46–72 %) | 0/150 | 0 / 10 | 0/150 |

Cut answers reached the limit of generated tokens, usually in the middle of the reasoning.

Differences between neighbours, same cases, 95 % paired bootstrap:

- gemma4:12b vs inkling-2-mini:26b-a5b: +0.7 points (-1.3 to +3.3), **not distinguishable**
- inkling-2-mini:26b-a5b vs gemma4:26b: +4.0 points (-0.7 to +10.0), **not distinguishable**
- gemma4:26b vs qwen3.5:9b: +13.3 points (+6.0 to +21.3), distinguishable
- qwen3.5:9b vs qwen4:35b-a3b-q4_K_M: +3.3 points (-9.3 to +16.0), **not distinguishable**
- qwen4:35b-a3b-q4_K_M vs ministral-3:8b: +18.7 points (+4.0 to +33.3), distinguishable
