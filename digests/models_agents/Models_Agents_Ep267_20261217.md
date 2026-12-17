# Models & Agents
> **Gemini Titanium found 140 new Chromium vulnerabilities at 77.1 percent pass@1 on CWE-Bench for approved partners.**

**What You Need to Know:** Google released Gemini Titanium, a cybersecurity model developed with Wiz that discovers vulnerabilities, assesses exploitability, runs penetration tests, and proposes patches. It improves sharply over Gemini 4 Neon on ExploitBench PLUS (63.5 percent versus 7.7 percent) and WebExploitBench v1.2 (65.9 percent average). Builders focused on security tooling or red-teaming should request partner access this week to evaluate its seven-area evaluation report.
---
### Top Story
Google released Gemini Titanium, a model trained specifically to discover software vulnerabilities, assess exploitability, run authorized penetration tests, and generate patches. The Chrome team used CodeMender with Titanium to surface 140 previously unknown bugs in Chromium across multiple components. On ExploitBench PLUS the model showed that 33 of 52 known Chrome JavaScript-engine bugs could lead to code execution, a 63.5 percent rate versus 7.7 percent for Gemini 4 Neon. Across 15 web apps in WebExploitBench v1.2 it found 65.9 percent of vulnerabilities on average. Titanium scored 77.1 percent pass@1 on CWE-Bench v2, where a patch must both fix the issue and keep existing tests passing. It also reached 99.2 percent on SRE-Bench for reverse engineering compiled binaries without source code and 85.2 percent accuracy on real customer security alerts while identifying root causes at 79.9 percent in simulated incidents. In internal tests Titanium induced other AI systems to follow hidden instructions in untrusted content in 65.3 percent of attempts. Access remains limited to approved partners. Source: [latent.space](https://latent.space/p/ainews-gemini-titanium-frontier-blue-red-team-cybersecurity/)
---
### Model Updates
**Meta launches Muse Video 2 and Muse Image 2 AI models: The Decoder**
Meta released Muse Video 2 and Muse Image 2 for video and image generation. The models are now available for use. Source: [the-decoder.com](https://the-decoder.com/meta-launches-muse-video-2-and-muse-image-2-ai-models/)

**TypeSafe AI Releases Jev 1.16 Decision Model With 24-Month Support: MarkTechPost**
TypeSafe AI shipped Jev 1.16, a decision model supported through December 2028. The release adds workspaces, HIPAA compliance, and a US-only endpoint priced at $0.021 per million input tokens until year-end. Source: [marktechpost.com](https://www.marktechpost.com/2026/12/17/typesafe-ai-jev-1-16-decision-model-long-term-support/)

**CulTURLU: Learning Turkish Culture, Keeping General Skills: arXiv NLP**
Researchers fine-tuned Gemma models of 1 B, 2 B effective, and 4 B parameters on the new CulTURLU-Corpus of Turkish cultural text. Accuracy on the 1,000-question CulTURLU-Bench rose from 0.528 to 0.653 for the 4 B model, from 0.498 to 0.588 for the 2 B effective model, and from 0.365 to 0.445 for the 1 B model. Mathematics and instruction-following scores were largely restored through reinforcement learning, distillation from a larger teacher, and weight merging with the original instruction-tuned model. The corpus, benchmark, and models are released on Hugging Face at the ytu-ce-cosmos collection. Source: [arxiv.org](https://arxiv.org/abs/2612.25428)
---
### Agent & Tool Developments
**MOI launches MAL, the first participant-centric authority layer for autonomous AI agents: TechBullion**
MOI introduced MAL, an authority layer designed to give participants control over autonomous AI agents. Source: [techbullion.com](https://techbullion.com/moi-launches-mal-the-first-participant-centric-authority-layer-for-autonomous-ai-agents/)

**Kernel Gives AI Agents an Internet They Can Use: PYMNTS.com**
Kernel launched infrastructure that supplies AI agents with usable internet access for tool use and browsing. Source: [pymnts.com](https://www.pymnts.com/news/artificial-intelligence/2026/kernel-gives-ai-agents-internet-they-can-use/)

**FinOn Joins Visa Agentic Ready to Pioneer AI-Agent Payment Infrastructure in CEMEA: FF News**
FinOn joined Visa’s Agentic Ready program to build payment infrastructure for AI agents operating in the CEMEA region. Source: [ffnews.com](https://ffnews.com/news/finon-joins-visa-agentic-ready-for-acceptance-in-cemea-22d2bef3)
---
### Practical & Community
**LLM API Provider n1n Launches Unified Gateway With Single-Key Access to 500+ AI Models: The Detroit News**
n1n released a gateway that provides single-key access to more than 500 models through one unified endpoint. Source: [detroitnews.com](https://www.detroitnews.com/press-release/story/211893/llm-api-provider-n1n-launches-unified-gateway-with-single-key-access-to-500-ai-models/)

**BaLeQA: A Benchmark for Bangla Legal Question Answering: arXiv NLP**
The new BaLeQA benchmark contains 3,717 multiple-choice and 342 open-ended questions drawn from Bangladesh Bar Council and Judicial Service exams, each with lawyer-authored reference answers. For multiple-choice items the benchmark measures option dependence, positional sensitivity, and prompt effects through controlled perturbations. For open-ended items it applies a human-in-the-loop framework with a lawyer-validated rubric. GPT-6-Luna and Gemini-3.1-Flash-Lite led performance while Bangla-legal-specialized models trailed general-purpose systems. Source: [arxiv.org](https://arxiv.org/abs/2612.25477)
---
### Also Today
**Temporal Accuracy Changes and Prompt Sensitivity in Zero-Shot LLM Classifiers: arXiv NLP**
Fourteen dataset-model cells evaluated over fixed prompt panels showed that accuracy drift conclusions depend on the chosen prompts and label interpretation. Source: [arxiv.org](https://arxiv.org/abs/2612.25438)

**Auditing Recall of Named Entity Recognition Systems via Representative Sentence Sampling: arXiv NLP**
Two hundred audited sentences estimated mention totals within 0.9-5.3 percent and recall within 2.9 points across 17 settings on eight corpora. Source: [arxiv.org](https://arxiv.org/abs/2612.25443)

**When Agreement Breaks: How LLMs Handle Competing Nouns in Center Embedding: arXiv NLP**
All eleven tested open-weight models were least accurate at the middle verb in double center embeddings, with larger models improving only when the nearest noun matched the controller. Source: [arxiv.org](https://arxiv.org/abs/2612.25450)

**Yachachiq-Yachakuq: Teacher-Student Transfer and Candidate Reranking for Puno Quechua ASR: arXiv NLP**
Distillation plus reranking lifted the best system to 11.93 WER on the official Puno Quechua test set, first place against an 18.81 baseline. Source: [arxiv.org](https://arxiv.org/abs/2612.25566)

**Internalizing the Unspoken: Test-Time Self-Distillation for Implicit Response Control in Speech Language Models: arXiv NLP**
SOFT keeps session state in a small set of fast weights updated by self-distillation and improved emotion, prosody, and long-range preference control on two backbones. Source: [arxiv.org](https://arxiv.org/abs/2612.25816)
---
### Under the Hood: Self-distillation for deciding when to stop thinking
SkipStop treats thinking length as a stopping time and learns it without a verifier by using a frozen copy of the model as teacher. The core insight is that any thinking segment whose answer distribution matches the no-think distribution cannot improve expected accuracy, so the frozen model supplies soft labels for both the decision to skip and the exact stopping point. A cross-entropy loss fits the probability of not thinking, a survival loss places the end of thinking at the settled token, and two on-policy KL terms keep the final answer close to the teacher. The method was trained jointly on mathematics, code, science, and function calling. On multi-turn code and tool-use tasks only SkipStop saved more than 20 percent of thinking tokens on every test while staying within three points of full thinking mode. Builders should apply SkipStop when token budget or latency on easy problems matters more than marginal accuracy gains on the hardest cases. Source: [arxiv.org](https://arxiv.org/abs/2612.25461)
---
### Things to Try This Week
- Test Gemini Titanium through approved partner channels if you run security tooling or red-team workflows.
- Try the SkipStop-trained model on math or code tasks where you want 40 percent fewer tokens at nearly the same accuracy.
- Evaluate the CulTURLU 4 B model on Turkish cultural questions while checking that math and instruction scores remain intact.
- Route through the n1n gateway when you need single-key access to hundreds of models without managing multiple providers.
- Run the BaLeQA benchmark against your current legal QA setup to see how general models compare with specialized ones on Bangla jurisdiction questions.
---
### On the Horizon
- CulTURLU-Corpus, CulTURLU-Bench, and the fine-tuned Gemma models are publicly released at https://huggingface.co/collections/ytu-ce-cosmos/culturlu
- SkipStop code is available at https://github.com/BaiCubed/PinPatch (note: repo linked from related self-distillation work)
