# Models & Agents
> **Apple is exploring a dedicated App Store for AI agents to manage distribution and security risks.**

**What You Need to Know:** Apple is weighing a dedicated App Store for AI agents. The move would create a controlled channel for agent distribution while addressing mounting security concerns. Builders should watch how this intersects with existing agent frameworks and identity tools.
---
### Top Story
Apple is considering a dedicated App Store for AI agents. The store would handle distribution, updates, and security vetting for autonomous agents that interact with user data and external services. Multiple outlets report the same development today, indicating internal discussions at Apple about agent-specific app governance. This would give developers a centralized marketplace while letting Apple enforce safety and permission boundaries that general app stores do not currently address. The approach mirrors how Apple has handled extensions and shortcuts in the past but adds agent-specific controls for tool use and data access. Watch for any public beta or developer preview that clarifies submission requirements and review criteria. Source: [dataconomy.com](https://dataconomy.com/2026/12/07/apple-weighs-dedicated-app-store-for-ai-agents/)
---
### Model Updates

**Evidential Graph Reasoning for LLM Factuality: A Belief-Function Fusion of Retrieved Triples — arXiv NLP**
Evidential Graph Reasoning fuses knowledge-graph triples with Dempster-Shafer operators and abstains when evidence is weak or conflicting. The method improved accuracy over a no-retrieval baseline only when retrieved triples carried directional signal. High neutral-triple rates and wrong-signed evidence explained cases where the advantage disappeared. Results held across AVeriTeC and PubHealth with three language models. Source: [arxiv.org](https://arxiv.org/abs/2612.06456)

**Embedding Initialization from Pre-trained Language Models: Procrustes-Aligned Embeddings for Improved Training — arXiv NLP**
A Procrustes-aligned consensus method initializes new model embeddings from multiple source models and averages them weighted by quality. The approach improved pretraining performance over random initialization in single-seed comparisons. Gains are largest for small language models where the embedding layer forms a bigger share of total parameters. The method works with any downstream architecture because it only touches the embedding layer. Source: [arxiv.org](https://arxiv.org/abs/2612.06578)

**The Selection Rule Can Reverse LLM Abliteration Tool Comparisons: A Case Study of Heretic 1.x and 2.0 on Qwen2.5 — arXiv NLP**
Heretic 2.0 DiM left 25.9 percentage points less residual refusal than general-direction 1.x on Qwen2.5-32B under a ten-fold looser KL cap. Re-exporting one 1.x search at the looser cap reversed the version contrast within search-to-search variation. The study evaluated twelve 1.x models and multiple external tools on 972 held-out harmful prompts plus standard capability benchmarks. Source: [arxiv.org](https://arxiv.org/abs/2612.06691)
---
### Agent & Tool Developments
**F5 moves to buy Zenity as AI agent risks mount — FinTech Global**
F5 is acquiring Zenity to address growing security risks from AI agents. The deal targets agent-specific vulnerabilities that existing security tooling does not yet cover. Source: [FinTech Global](https://news.google.com/rss/articles/CBMiiAFBVV95cUxQbGV2TTZlem10YUZ3MWVuUU53eTg2VkJ3N0xQWjc5eTRhQWZZSEtfTU90X21kaEtnbzQzVVJxWHFZSTJJUHZkdlRyOWF5YXAtai1pX0hPV2FrT05FS1U3SThGLVJrMTFGcWt3OXI3MVBZREllQnlvQnVYV1lJWUhBd3JrT1ZkOGZK?oc=5)

**VerifyAI Agents Introduces Identity Verification Infrastructure for AI Agent Cybersecurity — EIN News**
VerifyAI Agents released identity verification infrastructure aimed at AI agent cybersecurity. The system provides verifiable identity for agents operating across services and sessions. Source: [einnews.com](https://www.einnews.com/pr_news/960526055/verifyai-agents-introduces-identity-verification-infrastructure-for-ai-agent-cybersecurity)

**California Sets Sights High on New AI Safety, Liability Rules — Bloomberg Law News**
California is advancing new AI safety and liability rules that would apply to agentic systems. The proposals target both model behavior and downstream deployment risks. Source: [news.bloomberglaw.com](https://news.bloomberglaw.com/us-law-week/california-sets-sights-high-on-new-ai-safety-liability-rules)
---
### Practical & Community
**Persona-Conditioned Memory Construction for Long-Term Role-Playing Agents — arXiv NLP**
DualMem stores facts and persona-conditioned insights as linked memory components for role-playing agents. A 4B construction model trained with supervised fine-tuning and reinforcement learning outperformed zero-shot memory frameworks driven by DeepSeek-V3.2 on factual recall, insight recall, and response quality. The RoleMemo dataset and code are publicly released. Source: [arxiv.org](https://arxiv.org/abs/2612.06745)

**DoubtMem: Operation-Level Faithfulness Rewards for Hallucination-Resistant Memory Extraction — arXiv NLP**
DoubtMem supervises each memory operation at the point it is taken rather than using only final QA accuracy. On HaluMem it reached 68% QA accuracy with an 11.83% hallucination rate. The framework optimizes extraction, update, and retrieval steps separately on faithfulness axes. Source: [arxiv.org](https://arxiv.org/abs/2612.06943)

**UrbanAgentBench : Evaluating Multimodal Agents for Real-world Urban Task Solving in Fragmented Spatial Environments — arXiv NLP**
UrbanAgentBench contains 242 long-horizon scenarios across map, web, and satellite modalities that require active information seeking and tool chaining. Top models achieved only 50% end-to-end success on Urban-Map-Web tasks and 35% on Urban-Satellite tasks due to compounding errors and perceptual grounding failures. Source: [arxiv.org](https://arxiv.org/abs/2612.07105)

**CompactSkills: From Textual Skills to Latent Steering for LLM Agents — arXiv NLP**
CompactSkills compresses procedural skills into 32 continuous vectors per skill for roughly 50x length reduction. The approach improved average accuracy over baselines and skill-compression methods across six benchmarks and three LLM backbones while lowering token consumption and time-to-first-token. Source: [arxiv.org](https://arxiv.org/abs/2612.07134)
---
### Also Today
**AutoG2P: Efficient and Automated Sentence-Level Grapheme-to-Phoneme Annotation for Low-Resource Languages with Persian as a Case Study — arXiv NLP:** The framework converts paired speech and grapheme inputs into high-quality phonemic corpora for Persian G2P without supplementary modules and delivers accurate phonemic representations for TTS and ASR. Source: [arxiv.org](https://arxiv.org/abs/2612.06464)

**Beyond Translation: Testing When Culturally Adapted Bias and Toxicity Benchmarks Remain Comparable — arXiv NLP:** The Adaptation Validity Protocol detected differential item functioning in 63.1% of tested BBQ units and 78.6% of tested HolisticBias units across 32 original-adaptation pairs and 84 LLMs. Source: [arxiv.org](https://arxiv.org/abs/2612.06498)

**Evaluating the Efficacy of Emotion Steering in Large Language Model-Based Virtual Patients — arXiv NLP:** Vector injection achieved higher target-emotion alignment than prompting on Qwen2.5-7B-Instruct but lower clinical faithfulness than the uninstructed baseline across 927 clinician turns. Source: [arxiv.org](https://arxiv.org/abs/2612.06575)

**GraphGram: Compressing LLM Input Embeddings with Shared Spelling Graphs — arXiv NLP:** GraphGram reconstructs selected embedding rows from token spellings using a graph isomorphism network and raises mean perplexity by 7.0% on held-out WikiText-103 while reducing embedding storage. Source: [arxiv.org](https://arxiv.org/abs/2612.07240)

**AraCuisine: Culturally Grounded Instruction-Tuning and Benchmarking for Arabic Culinary Reasoning — arXiv NLP:** Fine-tuning on the 475K-pair AraCuisine-IFT corpus improved accuracy by 2.43 to 9.22 points across five models on the 1,532-question AraCuisine-Bench. Source: [arxiv.org](https://arxiv.org/abs/2612.07244)
---
### Under the Hood: Continuous Latent Reasoning Collapse Modes
Continuous latent reasoning feeds a model’s own hidden state back as the next input instead of generating tokens, removing the vocabulary anchor that normally prevents drift. The study organized methods into compression, superposition, and recurrence strategies, then predicted and tested four distinct collapse modes on controlled arithmetic tasks. Compression without per-latent loss and recurrence through a learned projection both caused the model to ignore its own latents and perform no better than pause tokens. Recurrence on raw hidden states learned slowly and plateaued well below the per-latent-loss baseline even after extra training. Superposition preserved directional signal through averaging rather than true collapse. Simple batch-level statistics over the latent vectors detected collapsed states without any labels. The practical takeaway is that any latent-reasoning pipeline must supply an explicit training signal to every latent step or accept rapid loss of input-specific information. Source: [arxiv.org](https://arxiv.org/abs/2612.06444)
---
### Things to Try This Week
- Test continuous latent reasoning with per-latent loss on your own multi-step arithmetic or planning tasks to see whether the 3.2x speed gain holds outside the paper’s synthetic setting.
- Try DualMem or DoubtMem on any long-horizon agent that needs persona-consistent or hallucination-resistant memory across sessions.
- Evaluate your current agent stack against UrbanAgentBench scenarios if you build tools that must chain map, web, and visual data under partial observability.
- Compress procedural skills with CompactSkills if token budget or time-to-first-token is the current bottleneck for your agent workflows.
---
### On the Horizon
- More state-level AI safety and liability proposals are expected to follow California’s lead in the coming months.
- Additional agent identity and verification infrastructure releases are likely as acquisition activity in the space continues.
- Further research on latent reasoning stability and memory faithfulness is anticipated given the volume of preprints released today.
