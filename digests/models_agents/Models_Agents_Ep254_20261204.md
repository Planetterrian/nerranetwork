# Models & Agents
> **Datasette's new UI adds create, alter, and relationship tools that run with no install step.**

**What You Need to Know:** Simon Willison released a video demo of Datasette's table and foreign-key UI that starts from a single `uvx` command. Several new arXiv papers show concrete gains from synthetic deduction data, hybrid Mamba2 conversion of Qwen3, and acceptance-aligned speculative decoding. Builders should test the Datasette command on a local database and review the Qwen3-Hybrid-Mamba2-8B and DStreamer papers for immediate inference experiments.
---
### Top Story
OpenAI Foundation commits $100 million to Frontier for All to fund nonprofit AI projects. Nonprofits receive direct engineering support from OpenAI staff to select and deploy any AI tools that fit their needs. The program focuses on turning existing model capabilities into measurable community outcomes rather than creating new models. Recipients keep full choice of providers while OpenAI supplies implementation help. The announcement follows OpenAI's pattern of pairing capability releases with targeted deployment funding. Source: [x.com](https://x.com/OpenAI/status/2128580034936087028)
---
### Model Updates
**Lead into Gold: The Surprising Effect of Symbolically Generated Deduction Data on LLMs — arXiv NLP**
Replacing 5–10 % of a standard instruction mixture with short-program-generated multi-hop deduction documents lifts Qwen2.5-7B accuracy 14 points on ProofWriter, 6 points on FOLIO, and up to 7 points on GPQA-Diamond quantitative items while leaving general benchmarks unchanged. The gain appears across three model families from 3 B to 32 B parameters and teaches models to produce long derivations accepted by symbolic checkers. The method requires no teacher model and costs almost nothing to produce. Source: [arxiv.org](https://arxiv.org/abs/2612.04365)

**Hybrid-Recast: Converting Qwen3 to a GQA-Mamba2 Hybrid — arXiv NLP**
Qwen3-8B is converted by swapping grouped-query attention for Mamba2 in 17 of 36 decoder layers while keeping the remaining 19 layers unchanged. After four-stage training on roughly 15 billion tokens the hybrid model retains 97.5 % of the original GSM8K score and 97.7 % of the MMLU-Redux score. Cache memory drops 35 % at 1 k tokens and 45.7 % at 8 k tokens. Source: [arxiv.org](https://arxiv.org/abs/2612.04818)

**DStreamer: Acceptance-Aligned Diffusion Streaming for High-Throughput Serving and Online RLVR — arXiv NLP**
DStreamer adds a single-pass diffusion adapter inside existing models that re-uses the target KV cache and needs no separate draft cache. Across Qwen and GPT-OSS models it reaches up to 3.8× higher aggregate throughput than autoregressive decoding at matched per-request rate under concurrencies 64–1024. The RLVR extension delivers 1.93–2.15× end-to-end training speedup on Qwen3-4 B to 14 B while preserving final policy quality. Source: [arxiv.org](https://arxiv.org/abs/2612.04814)

**US Triage Bench: Models Answer the Question Asked and Miss the One That Matters — arXiv NLP**
A new conversational benchmark runs 4 500 dialogues across 50 scenarios scored by emergency physicians. Flagship models from four labs give unsafe advice in 20–45 % of cases under a one-line prompt and correctly handle only 34–69 % of patients needing same-day care. A short generic nurse-line prompt raises pass rates to 62–82 % and an explicit task prompt reaches 76–96 %. Source: [arxiv.org](https://arxiv.org/abs/2612.04587)

**Compiling Deterministic and Continuous Programs into Pretrained Transformer Weights — arXiv NLP**
Dominant-Beacon Orthogonal Preemption embeds stateful deterministic and continuous programs into calibration-cold experts of sparse MoE models without changing any tensor shapes or shared parameters. The resulting circuits run multi-tenant arithmetic, continuous quantum simulation, in-weight back-propagation, cellular automata, ray casting, and a stateful game engine. Capability changes on held-out benchmarks stay within confidence intervals that include zero. Source: [arxiv.org](https://arxiv.org/abs/2612.04520)
---
### Agent & Tool Developments
**MuddleBench: Benchmarking LLM Agents Across Surface Ambiguity and Information Completeness — arXiv NLP**
MuddleBench supplies 5 383 requests each rewritten in four matched versions that cross surface ambiguity and information completeness. Across 14 open-weight models, agents rarely ask for clarification even when information is missing and often act on incomplete requests. Fine-tuning on the four-way matched set largely removes the failure while fine-tuning on clear versions alone teaches agents to ask about ambiguity the context already resolves. Source: [arxiv.org](https://arxiv.org/abs/2612.05041)

**Paxa PoopeyASR: A Syllable-Rate Speech Recognizer for Thai and English — arXiv NLP**
Paxa PoopeyASR is a 50.5 M parameter recognizer that runs a shallow encoder at 50 frames per second for phone prediction and syllable boundaries, then a deeper encoder once per syllable. On six public Thai test sets it records the lowest weighted character error rate among open models at 13.33 while using 2.0 GFLOP per second of audio and running 161× real time on 8 CPU threads. Source: [arxiv.org](https://arxiv.org/abs/2612.05198)

**QS-Graph: Query-Shot Augmentation and Graph Hyperlink Expansion for Large-Scale Tool Retrieval — arXiv NLP**
QS-Graph performs query-shot augmentation and graph hyperlink expansion at index time so online retrieval needs only one query encoding and lightweight aggregation. Using only synthetic query-shots it outperforms existing baselines on ToolRex Web, Code, and Customized domains and matches supervised state-of-the-art on ToolBench without fine-tuning the embedding model. Source: [arxiv.org](https://arxiv.org/abs/2612.04768)
---
### Practical & Community
**New Datasette UI for tables, foreign keys, and relationships — Simon Willison**
The update adds create-table, alter-table, insert-row, and update-row operations plus foreign-key and many-to-many relationship configuration. It launches with the single command `uvx --pre datasette sightings.db --create --root` and requires no prior installation. Source: [x.com](https://x.com/simonw/status/2128653093068042563)

**DataSmith: Synthesizing Multilingual Instruction-Tuning Data with the Help of External Tools — arXiv NLP**
DataSmith instructs a teacher model to research with web access, linguistic knowledge bases, and expert systems before generating SFT data. Models trained on the resulting data outperform a classic synthetic pipeline on cultural knowledge, commonsense reasoning, and knowledge-based tasks, with the largest gains in low- to mid-resource languages. Native speakers rate the generated data higher on instruction following and coherence. Source: [arxiv.org](https://arxiv.org/abs/2612.04691)

**FonBench: A Tone-Aware Benchmark for Fongbe Speech Recognition — arXiv NLP**
FonBench ranks 87 system configurations from 69 repositories on a private 6 382-utterance test set. The best system reaches 13.59 % WER; the best system not trained on the JML corpus reaches 54.10 %. Tone accuracy separates systems sharply, with JML-trained models scoring about 90 % on tone marks and most community models scoring essentially zero. Source: [arxiv.org](https://arxiv.org/abs/2612.04743)
---
### Also Today
**Architectural Limits on Working Memory Make LLMs More Human-Like — arXiv NLP**
Pruning attention heads brings model comprehension accuracy closer to human levels on sentences that strain working memory while reducing the hidden dimension does not produce the same selective effect. Source: [arxiv.org](https://arxiv.org/abs/2612.04579)

**A Neuro-Symbolic Framework for Knowledge Graph Construction from Text — arXiv NLP**
NEF combines LLM triple extraction, deterministic entity linking, embedding-based predicate retrieval, and ontology-aware disambiguation to reach 0.628 macro F1 on the DBpedia-WebNLG task, outperforming a matched GPT-4o six-shot baseline. Source: [arxiv.org](https://arxiv.org/abs/2612.04731)

**Training-Free Improvement with Translation-Instruction Soft-Token Injection for Indonesian Retrieval Augmented Generation — arXiv NLP**
Prepending or appending a short translation instruction and compressing it into a single soft token improves embedding quality on three Indonesian benchmarks across five open-weight models in 11 of 15 settings without any parameter updates. Source: [arxiv.org](https://arxiv.org/abs/2612.05132)

**When LLMs Speak for Groups: Demographic Misrepresentation in Synthetic Survey Responses — arXiv NLP**
Three leading LLMs produce group-specific answers less accurate than simply assigning every group the survey average, with larger errors for disadvantaged groups across health, employment, crime, politics, technology, education, and values topics. Source: [arxiv.org](https://arxiv.org/abs/2612.04885)

**Shifted in Training, Recovered at Inference: Recentering Thinking Models in Privileged On-Policy Self-Distillation — arXiv NLP**
A simple training-free offset subtraction at inference recovers accuracy lost during on-policy self-distillation on Qwen3 and OLMo 3 models and reduces reference hallucination by 56–75 %. Source: [arxiv.org](https://arxiv.org/abs/2612.04920)
---
### Under the Hood: Semantic Irreversibility
Semantic irreversibility measures how strongly a language model prefers an original text order over the same intact chunks arranged in reverse. The measure exhibits universal power-law scaling: the score drops as preserved chunk size grows, showing that models first master local syntax and later acquire coherence over larger spans. During pre-training the score rises steadily across increasing context lengths, tracing a trajectory from word order to discourse structure. Post-training further increases the score in lockstep with reasoning capability, and the correlation with downstream task performance exceeds that of next-token prediction loss. The probe therefore supplies a scale-resolved signal that links acquisition of linguistic directionality to the emergence of multi-step reasoning without requiring new labeled data. Source: [arxiv.org](https://arxiv.org/abs/2612.05007)
---
### Things to Try This Week
- Run `uvx --pre datasette sightings.db --create --root` on any local database to test the new table and relationship UI without installation.
- Replace 5–10 % of an instruction-tuning mixture with the synthetic deduction corpus from arXiv:2612.04365 and measure gains on ProofWriter or FOLIO.
- Convert a Qwen3-8B checkpoint with the Hybrid-Recast recipe to cut KV cache 35–46 % while retaining over 97 % of original benchmark scores.
- Evaluate DStreamer on your current vLLM serving workload to measure throughput lift under batch sizes 64–1024.
- Add the short nurse-line prompt from US Triage Bench to any medical-advice agent and re-test unsafe advice rate on the 50 scenarios.
---
### On the Horizon
- Continued pre-training and post-training pipelines for low-resource languages are expected to expand following the NaijaWeb and LUNI results.
- More hybrid attention–state-space conversions of existing frontier models are likely after the Qwen3-Hybrid-Mamba2 demonstration.
- Additional conversational medical benchmarks modeled on US Triage Bench are anticipated as triage safety receives more attention.
- Training-free embedding interventions for mid-resource languages will probably appear in more retrieval pipelines after the Indonesian soft-token results.
