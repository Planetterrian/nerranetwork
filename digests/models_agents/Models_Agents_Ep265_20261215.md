# Models & Agents
> **OpenAI's Skydive feature rolls out today in the ChatGPT desktop app for Pro users on macOS.**

**What You Need to Know:** OpenAI began rolling out Skydive, a new desktop capability, to ChatGPT Pro users outside the EEA, UK, and Switzerland, with Windows support planned soon. Hojo-ASR introduces a new family of lightweight speech models built on Qwen3-4B that reach top-tier English and multilingual results on the Open-ASR-Leaderboard while adding streaming, language identification, and punctuation. A new arXiv study shows that benchmark correlations above 0.73 often collapse among frontier models, with near-zero or reversed ranking agreement once performance reaches the top tier.
---
### Top Story
OpenAI began rolling out Skydive in the ChatGPT desktop app for macOS to Pro users outside the EEA, UK, and Switzerland, and to Business Premium users everywhere. The company is working to extend access to Pro users in the restricted regions and to Windows. Sam Altman described the feature as very fast and capable of making users feel like superheroes when it performs well. He added that it serves as a small reminder of how much better technology can get. The rollout follows earlier posts teasing the capability and sharing a user testimonial about its impact on accessibility. Source: [x.com](https://x.com/OpenAI/status/2132557299093017008)
---
### Model Updates
**HOJO-ASR Technical Report: arXiv NLP**
Hojo-ASR-V1 and Hojo-ASR-Multi-V1 are built on Qwen3-4B using a Speech-Encoder + Conformer-Adapter + LLM architecture. The models cover English-centric and 20-language/dialect scenarios respectively, cut average English word-error rate from 4.89 to 4.46 after GRPO reinforcement learning, and outperform Whisper and Qwen3-ASR-1.7B on the Open-ASR-Leaderboard while remaining lightweight. A six-stage modular training pipeline incorporates Group Relative Policy Optimization for post-training robustness under noisy and conversational conditions. For multilingual training the work applies multi-objective optimization to resolve cross-lingual gradient conflicts. Non-streaming weights are already open-sourced; streaming versions with language identification and punctuation prediction are scheduled for release soon. Source: [arxiv.org](https://arxiv.org/abs/2612.19049)

**Martelo-1: A Small Decision Model for Brazilian Portuguese: arXiv NLP**
Martelo-1 is a 4.2B-parameter open decision model fine-tuned on 214,778 examples for Brazilian Portuguese that scores options directly from next-token probabilities. It reaches 75.6% mean accuracy across 11 Portuguese test sets, four points ahead of the best other decision model of its size, and ranks second among 28 models overall. Its lead within the size class holds on official acts published after the training-data cutoff. On four of nine tasks, task-specific classifiers require between 45 and 2,400 labelled examples to surpass it; on the remaining five no classifier surpasses it even with all available labels. The model and inference server are released under Apache 2.0. Source: [arxiv.org](https://arxiv.org/abs/2612.19516)

**RuqLM: What Scales in a Small Arabic Language Model?: arXiv NLP**
Five Arabic Transformer models trained from scratch across a 40x parameter range on a fixed 76.8M-token budget show that surface-form and lexical-diversity metrics remain flat while entity-tracking improves steadily with scale. Single-mention abandoned characters drop from 30.9% at 0.74M parameters to 6.9% at 29.89M parameters. The work uses deterministic rule-based scoring on positional orthography, gender agreement, length-invariant MATTR-50, and discourse entity persistence rather than LLM judges to avoid ceiling effects. Two random seeds confirm the separation between surface and entity axes, with verbatim 12-gram corpus overlap below 0.1%. Source: [arxiv.org](https://arxiv.org/abs/2612.19103)

**Beyond Language Comprehension: Evaluating Linguistic and Literary Competence of Large Language Models in Punjabi: arXiv NLP**
Five LLMs evaluated on 745 closed-book questions from five UGC-NET Punjabi examinations show Claude achieving the highest accuracy in every exam and unit. All models exceed the unreserved JRF cutoff, yet accuracy diverges sharply between 84-93% on linguistics and reading comprehension versus 48-91% on literature, culture, and subject knowledge. Web search on the hardest items flagged probable errors in two official answer keys. Inter-model agreement and self-assessed difficulty served as useful indicators of answer reliability. The study is the first comprehensive evaluation of complete UGC-NET Punjabi examinations with syllabus-unit-wise and search-enabled analyses. Source: [arxiv.org](https://arxiv.org/abs/2612.19185)
---
### Agent & Tool Developments
**New Datasette feature: extract columns tool for refactoring tables: Simon Willison (AI builder)**
Datasette added an “extract columns” tool that pulls one or more columns from a denormalized table into a separate foreign-key table. The refactoring operation preserves data integrity while normalizing schema structure for downstream queries. A demo video walks through the exact workflow on a sample dataset, showing column selection, foreign-key creation, and automatic update of dependent views. The feature is designed to be scriptable so agents can propose and apply table refactorings without manual intervention. Source: [datasette.io](https://datasette.io/videos/day-14-extract-columns)
---
### Practical & Community
**Demis praises AI model personality in fascinating experiment: Demis Hassabis (DeepMind)**
Demis Hassabis highlighted an experiment showing Neon’s responses and stated that model personality will have a big impact on safety in multi-lineage multi-agentic systems. He noted the experiment demonstrates how distinct personalities can influence alignment outcomes when multiple model lineages interact. The post links directly to the experiment thread for further inspection of the response patterns. Source: [x.com](https://x.com/demishassabis/status/2132667128998174833)
---
### Also Today

**Future-Context Requirements for Streaming Accent Conversion: arXiv NLP**
A controlled sweep of 21 lookahead budgets found phone error rate falls smoothly at -0.045 PER per doubling with saturation onset near 340 ms, leaving substantial gains unclaimed at a 40 ms budget. Source: [arxiv.org](https://arxiv.org/abs/2612.19050)

**Source inversion: finding sources through internal language-model representations: arXiv NLP**
Averaged transformer-block outputs from OLMo-2 7B recover the correct source document among the top 10 candidates for 88.70% of query passages in a 1M-document benchmark and achieve 97.3% recovery of correct protein families in a million-gene GenSLM collection. Source: [arxiv.org](https://arxiv.org/abs/2612.19088)

**SoK: Evaluation of Jailbreak Attacks on LLMs is Flawed (and How to Fix It): arXiv NLP**
Popular jailbreak datasets suffer from poor lexical diversity, distorted semantics, and coarse success metrics that invalidate claims of human-aligned risk; the authors propose concrete fixes for each documented limitation. Source: [arxiv.org](https://arxiv.org/abs/2612.19281)

**Parametric Humans: A Psychologically Grounded Model of Human Personalities for Large Language Models: arXiv NLP**
The proposed parametric human combines stable HEXACO and Dark Tetrad traits with evolving homeostatic drives, core affect, and memory states updated by explicit psychological equations and a gate based on item response theory. Source: [arxiv.org](https://arxiv.org/abs/2612.19303)
---
### Under the Hood: Copula-based dependence in LLM benchmarks
Standard benchmark redundancy checks assume uniform dependence across the performance spectrum, yet copula modeling reveals that 47% of pairs follow families with zero asymptotic tail dependence even when bulk correlation exceeds 0.73. The mechanism produces conditional Spearman reductions up to 97% among top models, and no scalar measure detects the tail decomposition. The study validates the pattern across 316 benchmarks in BenchPress and 27 benchmarks in kensho/WILD, with bootstrap stability above 96% for two of three headline pairs. Practitioners therefore cannot treat high overall correlation as evidence that frontier-model rankings will remain stable across suites. Delta BIC values reach 585 for some pairs, confirming the non-Gaussian structure that standard Spearman, distance correlation, and mutual information all miss. Source: [arxiv.org](https://arxiv.org/abs/2612.19047)
---
### Things to Try This Week
- Try the new Datasette extract-columns tool on any denormalized table you maintain to see the foreign-key refactoring workflow in action.
- Download the open-sourced Hojo-ASR-V1 weights and test them on noisy conversational English or the ten covered Chinese dialects.
- Run Martelo-1 on any Brazilian Portuguese classification task to compare its zero-shot option scoring against larger generative models.
- Inspect the released N3-266B-Base checkpoints and 514B-token processing traces if you need inspectable frontier-scale pre-training data.
- Explore the parametric human model definition to prototype psychologically grounded agent personas with explicit state-update equations.
---
### On the Horizon
Skydive access for Pro users in the EEA, UK, and Switzerland plus Windows support is planned. Source: [x.com](https://x.com/OpenAI/status/2132557299093017008)

Streaming Hojo-ASR models with language and dialect identification will be released soon. Source: [arxiv.org](https://arxiv.org/abs/2612.19049)
