**# Models & Agents**
> **Anthropic links pretraining data to misalignment and calls on labs to filter high-risk content before training begins.**

**What You Need to Know:** Anthropic released a detailed Alignment Science post presenting multiple lines of evidence that pretraining data contributes to model misalignment and recommends filtering high-risk material. Simon Willison demonstrated Qwen 4 35B-A3B and Qwen 3.5 4B running locally with Datasette and a new datasette-llama-server plugin that supports SQL queries and custom JS dashboard generation. OpenAI published a technical report quantifying energy, water, and emissions for typical ChatGPT and Codex queries, while its Mazda collaboration shows agents performing design, meshing, simulation, and optimization loops for automotive aerodynamics.
---
### Top Story
Anthropic published a new Alignment Science blog post with several lines of evidence that pretraining data can contribute to model misalignment. The post recommends that AI developers filter high-risk data out of pretraining. The findings are presented as actionable guidance for labs rather than a completed mitigation study. Source: [alignment.anthropic.com](https://alignment.anthropic.com/2026/pretraining-misalignment/)
---
### Model Updates
**Vectaix C1: Compact Bilingual Chemistry Reasoning, Calibrated Verification, and Budget-Optimal Multi-Model Fusion — arXiv NLP**
Vectaix C1 is an open-weight family of English and Chinese chemistry reasoning models and verifiers from 0.75B to 8.95B parameters. The largest model, Vectaix C1 Pro, reaches 0.5867 on inspect-chembench after a four-stage pipeline that includes continued pretraining, hybrid-thinking SFT, GRPO, and temperature-calibrated verification. A five-member local committee using the models runs in 1.47x the token budget of a single verbose 9B call. Source: [arxiv.org](https://arxiv.org/abs/2612.14710)

**Alfa 1: Efficient Pretraining of a Small Bilingual Spanish/English Model — arXiv NLP**
Alfa 1 is a 520M-parameter model trained from scratch with Spanish as the primary language using a Llama/Qwen-style architecture. It was trained on 80B tokens across warmup, WSD stable, and annealing stages with a final 8K context. On an in-house Spanish benchmark it scores 6/10, the highest among models of its scale, and runs on a single consumer GPU or embedded boards such as the Raspberry Pi. Source: [arxiv.org](https://arxiv.org/abs/2612.14880)

**ReDefiNER: Rule-Defined Named Entity Recognition — arXiv NLP**
ReDefiNER is a 0.8B non-generative model that extracts and labels exact character spans according to a plain-English rulebook containing entity types, numbered rules, precedence, and exclusions. The rulebook is encoded once and can be edited at inference time without weight changes. On GoLLIE’s 13 NER datasets it reaches an unweighted mean F1 of 59.8 with the released checkpoint. Source: [arxiv.org](https://arxiv.org/abs/2612.14592)

**Direct Mixture Optimization: Your Looped Language Model is Secretly a Finite Mixture Model — arXiv NLP**
Direct Mixture Optimization minimizes the negative log-likelihood of the mixture defined by a learned exit distribution over depths in looped language models. Across 80M- and 135M-parameter models, DMO improves language-modeling and downstream performance over expected-CE training while producing more adaptive depth allocation. Source: [arxiv.org](https://arxiv.org/abs/2612.14712)

**vMF-CLIP: Learning Hyperspherical Concentrations through Feature Norms — arXiv NLP**
vMF-CLIP models each embedding as a von Mises-Fisher distribution whose norm becomes a learned concentration parameter. The probability product kernel that incorporates both direction and concentration improves retrieval over standard CLIP under the same score. Source: [arxiv.org](https://arxiv.org/abs/2612.15175)
---
### Agent & Tool Developments
**SeaMem: Structured Evidence Access for Long-Term Agent Memory — arXiv NLP**
SeaMem organizes intact history into scopes with Owners and uses a Planner that follows cues across Owners while allocating a structured read budget. On MemoryAgentBench it scores 63.3 ± 0.6 versus 59.2 for long-context reading at roughly half the tokens; on BEAM it leads from 100K to 1M tokens. Source: [arxiv.org](https://arxiv.org/abs/2612.13756)

**Multi-Granular Tree Memory: Preserving Temporal Locality for Long-Term Conversational Agents — arXiv NLP**
Multi-Granular Tree Memory partitions interaction streams into disjoint write units and produces a parent summary plus atomic child facts for each unit. Across three textual and visual memory benchmarks it achieves leading LLM-judge scores while using at most 22.3% of the write-stage generative tokens of comparably accurate baselines. Source: [arxiv.org](https://arxiv.org/abs/2612.14626)

**CompassRAG: Navigating Multi-Turn GraphRAG with Dynamic Evidence Memory and Retrieval — arXiv NLP**
CompassRAG maintains a Dynamic Evidence Graph that records answer-relevant facts as source-linked triples across turns. On three multi-hop QA benchmarks it outperforms existing baselines while compressing retrieval history without loss of reasoning quality. Source: [arxiv.org](https://arxiv.org/abs/2612.14996)

**CoSTA: Conversation State-Aware Routing for Multi-Turn Assistants — arXiv NLP**
CoSTA is a fine-tuned open-weight router that selects one of four model tiers using the current message, summaries of prior turns and tool activity, previously used tool names, and turn count. On a 6,000-example synthetic benchmark and offline replay against two deployed routers it exceeds the untuned production router’s tier-label accuracy by 16.7 points while lowering estimated cost. Source: [arxiv.org](https://arxiv.org/abs/2612.15189)

**ROPE: Relational Orchestration of Parallel Evidence for Multi-Hop RAG — arXiv NLP**
ROPE preserves corpus relations in a sentence-level implicit graph, compiles the question into dependency-aware relation queries, and retrieves candidate sentences in parallel before controlled assembly. Across HotpotQA, 2WikiMultihopQA, and MuSiQue it improves average accuracy by 4.7 points over the strongest baseline under a common encoder and answer model. Source: [arxiv.org](https://arxiv.org/abs/2612.15038)
---
### Practical & Community
**OpenAI publishes report on ChatGPT energy, water, and emissions — OpenAI**
OpenAI released a full technical report measuring the energy, water, and greenhouse gas emissions required to answer a typical ChatGPT or Codex query. Source: [x.com](https://x.com/OpenAI/status/2130769873542205743)

**Try your Google AI Ultra plan in eligible coding agents — Google AI Blog**
Google AI Ultra now lets users run Gemini 4 directly inside participating coding agents including Amp Code, fx from Vercel, Hermes Agent, omp, OpenClaw, OpenCode, and Pi. Source: [blog.google](https://blog.google/innovation-and-ai/technology/developers-tools/google-ai-ultra-eligible-coding-agents/)

**What You Can Build in 24 Hours with Small Language Models on a Lenovo ThinkStation PGX (NVIDIA GB10) — Hugging Face Blog**
The post demonstrates practical builds using small language models on the Lenovo ThinkStation PGX with NVIDIA GB10 hardware during a one-day hackathon. Source: [huggingface.co](https://huggingface.co/blog/Dharma-AI/lenovo-nvidia-hackathon-thinkstation-pgx)

**Agents That Wake Up: How CUGA Listens, Acts and Reports Back — Hugging Face Blog**
IBM Research describes CUGA agents that wake on external signals, act, and report results back without constant polling. Source: [huggingface.co](https://huggingface.co/blog/ibm-research/cuga-agents-that-wake-up)

**OpenAI and Moonshot partner to introduce earlier interventions to help prevent violence-related harm — OpenAI Blog**
OpenAI and Moonshot are adding in-chat warnings and temporary account pauses to ChatGPT to help prevent violence-related harm. Source: [openai.com](https://openai.com/index/violence-interventions-in-chatgpt)
---
### Also Today
**FineSum: Compact LLM Adaptation for Enterprise Issue Summarization and KB Retrieval — arXiv NLP:** FineSum is an 8B model distilled from LLaMA-3.3-70B-Instruct that produces single-sentence, PII-free summaries preserving error codes and component identifiers, improving BM25 Recall@3 by up to 3.5 points in enterprise case-to-KB retrieval. Source: [arxiv.org](https://arxiv.org/abs/2612.13750)

**Dial2Lang: Distilling Linguistic Memory for Emergent Language and Zero-Shot Transfer with LLMs — arXiv NLP:** Dial2Lang lets LLM agents iteratively distill interaction histories into role-specific linguistic insights without parameter updates, achieving at least 16% higher task success on referential games and SwarmBench while enabling transfer with 0.3% of the tokens needed for relearning. Source: [arxiv.org](https://arxiv.org/abs/2612.13755)

**High-Fertility Languages Reason in Compressed, Load-Bearing Chains — arXiv NLP:** Multilingual reasoning models produce sub-proportional reasoning traces in high-fertility languages; back-translating those traces into English SFT targets yields 23.9% more concise English traces at comparable accuracy. Source: [arxiv.org](https://arxiv.org/abs/2612.13913)

**AuthorityKV: Preventing Authority Reversals in KV-Cache Compression — arXiv NLP:** AuthorityKV is a training-free rule that protects governing instructions during KV-cache compression and removes 91–97% of authority reversals across three models and three compressors while preserving system-prompt compliance. Source: [arxiv.org](https://arxiv.org/abs/2612.14376)

**PacìMT: Advancing Machine Translation for Underserved Eastern Lombard — arXiv NLP:** PacìMT delivers the first Italian-to-Eastern Lombard MT models; a 23M-parameter character model reaches 58.4 chrF++ and outperforms a fine-tuned NLLB 27 times larger. Source: [arxiv.org](https://arxiv.org/abs/2612.15190)
---
### Under the Hood: Masked Diffusion Scheduler Selection
Masked diffusion language models generate by unmasking multiple tokens per step, so output quality hinges on the unmasking scheduler. Across six schedulers, three MDLMs, four tasks, and three budgets, scheduler rankings proved unstable because a scheduler that ranks best in one configuration can rank near-worst in another. The paper decomposes generation error into prediction error from how the model fills revealed positions and selection error from which positions are revealed together, then introduces observable proxies for each. On a synthetic grammar the proxies recover the true scheduler ranking; on real tasks they track evaluation scores. History-matched interventions show that model–scheduler interactions act mainly through position selection. Because the proxies are observable after only a few steps, they can guide test-time scheduler choice per input, recovering 69–85% of the best scheduler’s gain while using 58–64% less compute than evaluating every scheduler. Source: [arxiv.org](https://arxiv.org/abs/2612.14222)
---
### Things to Try This Week
- Run the new datasette-llama-server plugin with Qwen 3.5 4B or Qwen 4 35B-A3B locally to test SQL generation and custom JS dashboard creation under 50GB RAM.
- Test Vectaix C1 Fusion Adjudicator on chemistry benchmarks if you need compact bilingual reasoning with calibrated abstention.
- Try CoSTA’s conversation-state router on your multi-turn assistant traces to measure tier-label accuracy and cost savings against your current production router.
- Experiment with AuthorityKV on any KV-cache compressor you already use to quantify reduction in authority reversals for instruction-heavy prompts.
- Evaluate PacìMT’s 23M character model on Italian-to-Eastern Lombard translation if you work with low-resource Romance varieties.
---
### On the Horizon
Google AI Ultra support for additional coding agents is rolling out to eligible users now. Source: [blog.google](https://blog.google/innovation-and-ai/technology/developers-tools/google-ai-ultra-eligible-coding-agents/)
