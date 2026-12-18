# Models & Agents
> **Anthropic released Claude Conjectures, thousands of AI-generated biology research ideas backed by up to $100 million in grants for independent labs.**

**What You Need to Know:** Anthropic’s biology team used Claude agents to surface tens of thousands of new research ideas from DNA and other data, including a validated new family of RNA-guided DNA-cutting enzymes named FRIDGE. The company is offering academic and nonprofit researchers $120,000 grants plus $100,000 in Claude credits per project, with more funding released as results are shared publicly. The project remains an experiment whose long-term value will depend on how many of the conjectures yield confirmed lab results.
---
### Top Story
Anthropic announced Claude Conjectures, a set of AI-generated ideas for molecular biology research drawn from large biological datasets. The company validated one output, a new family of RNA-guided enzymes called FRIDGE, in its own lab within two weeks. Eligible academic and nonprofit researchers can apply for $120,000 grants and $100,000 in Claude credits to test the ideas independently. Anthropic states it will release additional funding as projects progress and data are shared publicly. The effort is framed as an experiment in how AI can accelerate the earliest stage of scientific discovery. Source: [x.com](https://x.com/DarioAmodei/status/2133656852638634030)
---
### Model Updates
**MinervaE: Training an Open-Source Multilingual MoE with Two Pivot Languages — arXiv NLP**
MinervaE is a 20B-parameter open-source multilingual Mixture-of-Experts model with 3B active parameters per token. It was pretrained on approximately 8.3T tokens across 24 European languages using English and Italian as pivot languages. The release includes training data, intermediate checkpoints, and a bi-pivot tokenizer optimized for Italian morphology. The model shows leading results on Italian linguistic and cultural benchmarks while maintaining strong general performance. Source: [arxiv.org](https://arxiv.org/abs/2612.27322)

**LiveSurvey: Toward Living Surveys with a Typed Relation Graph — arXiv NLP**
LiveSurvey represents a body of literature as an explicit typed relation graph whose nodes hold papers and key claims and whose edges capture relations between them. The graph drives section organization, comparisons, and incremental rewriting when new papers arrive. On Bloom-Eval it leads in topic coverage, citation faithfulness, and higher-order critical analysis; on ResearchQA it covers the most rubric items across categories. Updating an existing survey with a new paper consumes about 4% of the tokens and a quarter of the time required for full regeneration. Source: [arxiv.org](https://arxiv.org/abs/2612.27329)

**CWAGraph: Retrieving What Was Never Explicitly Identified in Graph-Based RAG — arXiv NLP**
CWAGraph adds a Closed World Assumption layer to graph-based RAG to handle local completeness statements common in technical manuals and regulations. The layer identifies which entities fall under each scope-bounded rule and makes the corresponding closed-world evidence retrievable. A new SetQA benchmark of 493 LCS-related questions across two domains and three difficulty levels shows consistent gains over both chunk-based and standard graph-based RAG baselines. Source: [arxiv.org](https://arxiv.org/abs/2612.27273)

**Penro Loop: The Endless Ascent Inside a Finite Context Window — arXiv NLP**
Penro Loop is a training-free method that lets an agent model autonomously decide when to reorganize context, what to retain, and when to recall original text via a multi-level summary directory. On two primary models it raised multi-turn data-analysis accuracy at 128K from 69.0% to 70.3% while cutting cost 19%, and lifted average multi-stage software-engineering score at 272K from 0.773 to 0.893 while cutting cost 41%. At 1M context the method answered 16 and 15 more questions correctly across 145-question sessions while reducing cost by 93% and 86%. Source: [arxiv.org](https://arxiv.org/abs/2612.27532)

**Difficulty-Aware Inference-Time Steering for Large Language Models — arXiv NLP**
Difficulty-Aware Inference Time Steering (DA-ITS) uses in-context pointwise v-usable information to identify difficult examples and build steering vectors from selected subsets. Across seven general, biomedical, and clinical tasks and models from 7B to 70B parameters, DA-ITS outperforms few-shot prompting and prior advanced steering methods on average Macro-F1. Gains are particularly pronounced on domain-specific tasks. Source: [arxiv.org](https://arxiv.org/abs/2612.27847)
---
### Agent & Tool Developments
**ODFuse: Observation-Dependency-Guided Step Fusion for Efficient Tool-Use Agents — arXiv NLP**
ODFuse extends CodeAct-style agents by fusing only observation-resolved operations and deferring unresolved ones until their required evidence appears. On AppWorld and MCP-Universe with four backbones it reduces steps 27-78% versus vanilla CodeAct while committing 86% fewer over-fusions than unconditional fusion. The change cuts per-task cost by up to 50% in most settings at limited accuracy loss. Source: [arxiv.org](https://arxiv.org/abs/2612.28010)

**0xClaw: Autonomous Open-ended Agents with Phase-aware Budget Allocation and Temporal Pressure — arXiv NLP**
0xClaw splits hackathon-style open-ended tasks into seven phases and uses a fine-tuned 2B Budget Router to predict per-phase token, time, reasoning, and repair budgets. Across 20 tasks and more than 200 runs it matches Claude Code at 1.00 pass@1 while using 59% fewer tokens than that baseline, at roughly 2.5 times the wall-clock time of ARIS. Source: [arxiv.org](https://arxiv.org/abs/2612.28107)

**Mark Now, Sweep Later: Scheduling Context Edits under Prefix Caching in LLM Agents — arXiv NLP**
LazySweep decides when to remove dead tokens by comparing cumulative cache-read rent against the current recompute price. Across 7,215 sessions and seven price ratios it stays within 6.8% of the optimal hindsight schedule, while fixed schedules tuned to each ratio can be up to 13.5% worse and CADOC’s rule costs up to 19.4% more when results expire out of order. Source: [arxiv.org](https://arxiv.org/abs/2612.28038)

**Decoupling Medical LLM Reasoning with AgentTool Reinforcement Learning — arXiv NLP**
AgentTool RL separates parametric recall into an on-demand tool running in an isolated context and applies separate group-wise objectives for final-answer correctness and length-regularized recall coverage. On Qwen3-8B it raises five-benchmark average accuracy from 66.2% to 69.2%; on Qwen3.5-9B the gain is from 71.4% to 73.8%. Source: [arxiv.org](https://arxiv.org/abs/2612.27998)
---
### Practical & Community
**Adding segmentation and text-free pointing to vLLM for Molmo 3 — Hugging Face Blog**
The update adds segmentation and text-free pointing support to vLLM for the Molmo 3 model family. Source: [huggingface.co](https://huggingface.co/blog/allenai/molmo3-vllm)

**Granite Switch 4.1.2: Augmenting Frontier Models with Granite Switch — Hugging Face Blog**
IBM released Granite Switch 4.1.2, a system for augmenting frontier models with Granite Switch capabilities. Source: [huggingface.co](https://huggingface.co/blog/ibm-granite/granite-switch-4-1-2)

**Introducing EmbeddingGemma for Biomedicine — Google AI Blog**
Google released EmbeddingGemma for Biomedicine, an embedding model specialized for biomedical text. Source: [blog.google](https://blog.google/innovation-and-ai/technology/health/embeddinggemma-biomed/)

**Mistral 5. Nano and Flash — Mistral AI**
Mistral AI released Mistral 5 Nano and Flash models. Source: [mistral.ai](https://mistral.ai/news/mistral-5/)

**OpenAI Releases First Public Benefit Impact Report — OpenAI**
OpenAI published its first Public Benefit Impact Report covering progress on advancing the frontier, distributing benefits, protecting people, and responsible growth. Source: [x.com](https://x.com/OpenAI/status/2133672576673026071)
---
### Also Today
**Leveraging Similar Patient Context from Longitudinal EHRs to Enhance LLM Clinical Prediction — arXiv NLP:** Using MIMIC-IV v2.2, longitudinal embedding retrieval of similar patients plus full records improved AUROC/AUPRC on LongLOS and ICUTransfer for both Gemma-4 26B and Nemotron-3-Super 120B over target documentation alone. Source: [arxiv.org](https://arxiv.org/abs/2612.27409)

**Tool Use and Reasoning are Key to Weight Space Programming with Open-Weight LLMs — arXiv NLP:** Across 14 open-weight models from 30B to 550B, offloading evaluation to external tools and reasoning-focused fine-tuning proved essential for network understanding, repair, and writing tasks; no single model excelled at all three. Source: [arxiv.org](https://arxiv.org/abs/2612.27474)

**Mobilizing Patient Outcome Analysis by Small Language Models — arXiv NLP:** Task-aware clinical evidence selection on three 4B SLMs reduced note context 63-91% while improving outcome prediction for mortality, readmission, and ICU length-of-stay, though semantic selection overhead can offset savings. Source: [arxiv.org](https://arxiv.org/abs/2612.27546)

**Streaming Contextual Biasing for On-Device Speech LLMs — arXiv NLP:** Biasing-aware SFT plus RL with batch-shared lists, masked attention, and train-free top-k retrieval cut WER 10% on public sets and 46% on user contact lists for a small streaming speech LLM while keeping device latency acceptable under 4-bit weights. Source: [arxiv.org](https://arxiv.org/abs/2612.27663)

**Do LLM Judges Agree With Experts? An LLM-as-a-Judge Audit of Medical AI Agent Benchmarks — arXiv NLP:** Two LLM coders agreed with each other more than with expert labels on 44 clinical agent benchmarks; resolved scoring without expert input credited 16.7% of impossible agent-item cells on static benchmarks. Source: [arxiv.org](https://arxiv.org/abs/2612.27710)
---
### Under the Hood: Quantization Breaks RoPE Shift Invariance Through Predictable Harmonics
Key quantization breaks the mathematical shift invariance that exact-arithmetic RoPE is designed to provide, producing structured harmonics in output logits whose migration and phase follow rules governed by quantizer symmetry rather than bit width. The effect appears across eight models from four families and 0.6B–7B parameters; the first two harmonics matched predicted directions in 97.9% of 48 experimental conditions. Changing the quantization coordinate frame restores invariance at unchanged cache cost while preserving positional stability. The practical decision rule is therefore to test whether a given model’s dominant harmonics fall inside or outside the coordinate frame that preserves invariance before choosing a quantizer for long-context serving. Source: [arxiv.org](https://arxiv.org/abs/2612.27635)
---
### Things to Try This Week
- Apply CWAGraph’s Closed World Assumption layer on any technical-manual or regulatory corpus where scope-bounded rules matter; the SetQA benchmark gives a ready test set.
- Experiment with Penro Loop’s multi-level summary directory on 128K–1M context agent sessions to measure both accuracy lift and cost reduction on your own multi-turn workflows.
- Test DA-ITS difficulty-aware steering on biomedical or clinical tasks where standard few-shot prompting underperforms; the method requires only in-context PVI scoring.
- Run ODFuse-style observation-dependency fusion on any CodeAct-style tool-use agent to cut steps and cost while avoiding over-fusion errors.
- Explore MinervaE’s released checkpoints and bi-pivot tokenizer if you need a reproducible multilingual MoE baseline with documented Italian strength.
---
### On the Horizon
Anthropic will release more funding for Claude Conjectures projects as results are shared publicly. Source: [x.com](https://x.com/AnthropicAI/status/2133613476178256299)
