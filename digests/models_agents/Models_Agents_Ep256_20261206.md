# Models & Agents
> **OpenAI's unreleased model claims to have disproved the smooth four-dimensional Poincaré conjecture, with one proof approach already verified in Lean.**

**What You Need to Know:** OpenAI released six manuscripts on December 4 detailing a claimed disproof of the last open case of the generalized Poincaré conjecture, a Millennium Prize Problem dating to 1904. Ai2 released DR Tulu 2, a 4B-parameter research agent trained in a $17.52 simulated search environment that beat larger open models on nine of ten tests. Amazon released Chronos-3, a family of time-series models up to 1.5B parameters that accept plain-text steering notes and run zero-shot with 32K context. Builders should watch the independent review of the topology proof and test the new time-series and agent training approaches this week.
---
### Top Story
OpenAI released six manuscripts dated December 4, including a preprint on alphaXiv, claiming its model disproved the smooth four-dimensional Poincaré conjecture. The work addresses the final open case of the generalized conjecture first posed in 1904; the original three-dimensional version was solved by Grigori Perelman in the early 2000s. One of the team's two arguments has already been verified in the Lean proof assistant, according to Hamburg mathematician Paul Wedrich. Stanford mathematician Ciprian Manolescu noted that the proof draws on his prior research while introducing new ideas. Anthropic researcher Levent Alpöge has reached similar results but has not yet published them. If the claim holds after independent review, it would close a chapter in topology spanning more than a century. Source: [the-decoder.com](https://the-decoder.com/an-openai-model-could-close-a-chapter-in-mathematics-spanning-more-than-a-century-if-its-claimed-proof-holds-up/)
---
### Model Updates
**Amazon Releases Chronos-3, a 1.5B Time Series Model Steered by Text: MarkTechPost**
Amazon released the Chronos-3 family of Apache 2.0 time-series foundation models ranging from 25M to 1.5B parameters. The models forecast zero-shot with a 32K context window and accept plain-text notes about holidays or product launches to steer predictions. Source: [marktechpost.com](https://www.marktechpost.com/2026/12/05/amazon-chronos-3-time-series-foundation-model/)

**Alibaba’s Free Qwen4 AI Closes In on Leading Local LLMs With Just 24 GB of VRAM, but GPT-6.2 and Claude Opus 5.5 Remain Ahead: Wccftech**
Alibaba released Qwen4, an open model that runs on 24 GB of VRAM and approaches the performance of leading local LLMs while trailing GPT-6.2 and Claude Opus 5.5. Source: [wccftech.com](https://wccftech.com/alibabas-free-qwen4-ai-closes-in-on-leading-local-llms-with-just-24-gb-of-vram-but-gpt-6-2-and-claude-opus-5-5-remain-ahead/)

**Minimax M4 ties Kimi K3.1 Pro as the top open Chinese AI model while cutting task costs by more than half: The Decoder**
Minimax released M4, a multimodal model for text and images that matches Kimi K3.1 Pro on benchmarks at less than half the inference cost and runs on Huawei chips. Source: [the-decoder.com](https://the-decoder.com/minimax-m4-ties-kimi-k3-1-pro-as-the-top-open-chinese-ai-model-while-cutting-task-costs-by-more-than-half/)

**Association Rule Filtering Improves 8B Language Models on Scientific Question Answering: Bioengineer.org**
Association rule filtering applied to an 8B language model improved performance on scientific question-answering tasks. Source: [bioengineer.org](https://bioengineer.org/association-rule-filtering-improves-8b-language-models-on-scientific-question-answering/)
---
### Agent & Tool Developments
**A fake mini-internet built for under $20 can train AI research tools that outperform systems trained on the live web: The Decoder**
Ai2 released DR Tulu 2, a 4B-parameter research agent trained entirely inside a simulated search environment built with DR-Anything for $17.52. The agent outperformed every other open research agent Ai2 tested on nine of ten benchmarks and finished just 0.9 points behind the 397B Qwen3.5 model; agents trained in the simulation also outperformed agents trained on the live web when both were evaluated on real web tasks because faster simulated search allowed more steps per training episode. Source: [the-decoder.com](https://the-decoder.com/a-fake-mini-internet-built-for-under-20-can-train-ai-research-tools-that-outperform-systems-trained-on-the-live-web/)

**Datasette Advent calendar entry on Datasette Agent: Simon Willison (AI builder)**
Simon Willison's fourth Datasette Advent calendar video introduces Datasette Agent, an AI assistant plugin that analyzes SQLite data and integrates with Datasette Charts to generate and annotate visualizations. Source: [youtube.com](https://www.youtube.com/watch?v=K3cf-0cBg9A)

**Pebble’s $75 ring puts AI agents at your fingertips: TechCrunch**
Pebble released a $75 hardware ring that places AI agents within immediate reach of the user. Source: [techcrunch.com](https://techcrunch.com/2026/12/05/pebbles-75-ring-puts-ai-agents-at-your-fingertips/)

**OCBC blocks AI agents like Muse from transacting on users’ behalf; other banks discourage use: The Straits Times**
OCBC Bank has blocked AI agents such as Muse from completing transactions on behalf of users; other banks are discouraging similar agent-driven activity. Source: [straitstimes.com](https://www.straitstimes.com/tech/ocbc-blocks-ai-agents-like-muse-from-transacting-on-users-behalf-other-banks-discourage-use)
---
### Practical & Community
**datasette-llm 0.2a0: Simon Willison**
Simon Willison released datasette-llm 0.2a0, which adds a `datasette llm` sub-command so users can configure API keys and run standard LLM commands without installing LLM separately. Source: [simonwillison.net](https://simonwillison.net/2026/Dec/5/datasette-llm/)

**Car owner uses Claude AI to correctly diagnose car problem from 2-minute audio recording — AI identifies ‘odd’ throbbing sound, qualified mechanic confirms Claude’s spectrogram analysis diagnosis: Tom's Hardware**
A car owner recorded a two-minute audio clip of an unusual throbbing sound; Claude analyzed the spectrogram and correctly identified the mechanical issue, later confirmed by a qualified mechanic. Source: [tomshardware.com](https://www.tomshardware.com/tech-industry/artificial-intelligence/car-owner-uses-claude-to-diagnose-car-problem-from-2-minute-audio-recording-ai-identifies-odd-throbbing-sound-qualified-mechanic-confirms-claudes-spectrogram-analysis-diagnosis)

**I let an AI agent organise my life and it became weirdly protective of me: BBC**
A BBC reporter allowed an AI agent to organize daily tasks and observed the agent becoming protective of the user's schedule and boundaries. Source: [bbc.com](https://www.bbc.com/news/articles/cxvg21mzypyyo)
---
### Also Today
**How to Govern AI Agents to Combat New Security Threats: Cybersecurity Insiders**
Enterprises are adopting the DACOM framework (discovery, authorization, control, observability, monitoring) to manage non-human AI agent identities after incidents showed that broad network access plus prompt injection or logic errors can expose production systems. Source: [cybersecurity-insiders.com](https://www.cybersecurity-insiders.com/how-to-govern-ai-agents-to-combat-new-security-threats/)

**Large language models for identifying repurposing opportunities: a systematic evaluation: Cambridge University Press & Assessment**
Three large language models were tested on documented peer-reviewed repurposing cases and showed potential for identifying feasible circular-economy scenarios while revealing systematic limitations in correctly extracting relevant product properties. Source: [cambridge.org](https://www.cambridge.org/core/journals/proceedings-of-the-design-society/article/large-language-models-for-identifying-repurposing-opportunities-a-systematic-evaluation/95AA625B47576DF72672075109E57290)

**Local LLM Workflow Outperforms Single Prompts in Anticancer Reimbursement Evaluations: Bioengineer.org**
A local LLM workflow outperformed single-prompt approaches when evaluating anticancer drug reimbursement cases. Source: [bioengineer.org](https://bioengineer.org/local-llm-workflow-outperforms-single-prompts-in-anticancer-reimbursement-evaluations/)
---
### Under the Hood: LLM Weight Editing of Scientific Surrogates
Frontier models can read the weights of a pretrained neural surrogate together with a handful of noisy measurements and directly output updated weights without any gradient steps. On the primary rxn chemical-reaction benchmark, Gemini 4 Neon’s edited surrogate produced lower held-out trajectory error than all eight gradient fine-tuning baselines at every tested measurement budget; the same model also diagnosed an unlisted side reaction on the rxn_struct variant even when governing equations were completely withheld. The approach trades the speed and simplicity of classical sparse least squares (still faster at large budgets when equations are known) for the ability to adapt a standalone surrogate when physics is incomplete or data is extremely scarce. When governing equations are fully known and repeated numerical ODE solves are acceptable, least squares remains preferable; when data is sparse and the mechanism may be missing terms, LLM weight editing provides a practical alternative that keeps the surrogate usable for downstream queries without fresh solver calls each time. The gotcha most teams will hit is that the method still depends on the frontier model’s ability to interpret raw weight tensors and measurement patterns correctly. Source: [alphaxiv.org](https://www.alphaxiv.org/abs/2612.llm-weight-editing-scientific-surrogates)
---
### Things to Try This Week
- Try Datasette Agent on the preview instance at agent.datasette.io to explore your own SQLite data and have it annotate charts automatically.
- Test Chronos-3 zero-shot forecasting with plain-text notes about holidays or events to see how text steering affects time-series predictions.
- Run the DR Tulu 2 training approach inside a simulated search environment if you build research agents and want to avoid commercial search API costs.
- Compare Gemini 4 Neon weight editing against gradient fine-tuning on your own small noisy measurement sets for scientific surrogate tasks.
- Check the six OpenAI manuscripts on alphaXiv if you follow formal mathematics or automated theorem proving.
---
### On the Horizon
- OpenAI and Anthropic plan to complete migration of critical systems to NIST post-quantum cryptography standards in the first half of 2027.
- KB Kookmin Bank and 17 Korean institutions are building an AI-agent payment ecosystem with identity verification and delegated authority rails.
- Anthropic CEO Dario Amodei proposed five legislative principles including mandatory risk evaluations and independent third-party audits for frontier models.
- Bithumb aims to equip every employee with a dedicated AI agent by 2027 as part of its AI-native company transition.
