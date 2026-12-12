# Models & Agents
> **OpenAI's GPT-6.3 Astra triples usage limits for ChatGPT subscribers while adding native audio and video processing.**

**What You Need to Know:** OpenAI released GPT-6.3 Astra as its new flagship model, with direct audio-video input, a persistent reasoning mode that can run up to 24 hours, 25% faster API serving, and 3x usage allowances on paid ChatGPT plans. It leads on Terminal-Bench 4.1 at roughly one-tenth the cost per task of Claude Fable 5.2. Builders should test the new persistent mode and video understanding tool in the Responses API this week for long-horizon coding and design tasks.
---
### Top Story
OpenAI introduced GPT-6.3 Astra, its new flagship model for coding, visual design, and professional work. The model processes audio and video directly as tokens rather than relying on transcripts or frame extraction. It includes a persistent reasoning mode that lets the model work on a single request for up to 24 hours. On Terminal-Bench 4.1 the model scores higher than Gemini 4 Neon and Claude Fable 5.2 at one-tenth of Fable’s cost per task. ChatGPT Plus, Pro, and Business users receive three times the usage allowance compared with GPT-6.2 Astra. In the API both standard and fast modes run 25 percent faster at the same pricing as the prior version. The model is rolling out today to Plus, Pro, Business, Enterprise, and Edu users in ChatGPT and Codex, and is available now in the API. GPT-6.3 Astra sets a new frontier across coding, visual design, and professional work. It unlocks the ability to build things end to end that no model could before. At medium effort the model achieves the highest scores and the lowest cost per task across key benchmarks including AA Intelligence Index v5.0.2, Terminal-Bench-Science 0.1, Harvey Legal Agent Benchmark-AA v1.1, and internal Data Science tasks. The model communicates clearly, uses context effectively, and better understands user intent. Early testers noted it feels approachable even when handling complex ideas. GPT-6.3 Astra is the first Astra version that can perceive motion and sound directly. This capability allows it to understand how speech, audio, and action fit together. Internal designers found its frontend designs more stylistically creative and responsive. Across 855 website prompts reviewers preferred sites built by GPT-6.3 Astra over those built by GPT-6.2 Astra in nearly four out of five comparisons. The model learns from how a team has built and tested similar features and follows project conventions. It is also better at judging when to involve a developer. GPT-6.3 Astra sets a new high of 89.6 percent on the Vals AI Code Migration benchmark, which measures how well models rewrite programs in another language without changing behavior. Source: [openai.com](https://openai.com/index/introducing-gpt-6-3-astra)
---
### Model Updates
**Alibaba's Qwen team unveils Qwen-SVG, an AI model that generates images, animation, text, and sound as code: The Decoder**
Qwen-SVG outputs complete cartoon scenes with visuals, animation, subtitles, and sound entirely in editable SVG and CodeAudio formats. The approach keeps every element modifiable after generation instead of using internal numerical representations. No benchmarks or model-size details were released. Source: [the-decoder.com](https://the-decoder.com/alibabas-qwen-team-unveils-qwen-svg-an-ai-model-that-generates-images-animation-text-and-sound-as-code/)

**Zyphra Releases ZAYA1.5-8B-Diffusion: A Self-Speculative MoE Diffusion LLM With 1.3B Active Parameters and Up to 2.1x Faster Decoding: MarkTechPost**
ZAYA1.5-8B-Diffusion is an Apache 2.0 MoE diffusion language model with 8.8B total parameters and 1.3B active parameters. It drafts and verifies tokens in a single forward pass. The model achieves up to 2.1x faster decoding than prior approaches. Source: [marktechpost.com](https://www.marktechpost.com/2026/12/11/zyphra-zaya1-5-8b-diffusion-release/)

**IndiaAI Mission-supported Chariot-1 Foundation Models Launched to Boost Indigenous AI Capabilities: DD News**
The IndiaAI Mission released Chariot-1 foundation models to strengthen domestic AI capabilities. The announcement focuses on building models from scratch within India. Source: [ddnews.gov.in](https://ddnews.gov.in/en/indiaai-mission-supported-chariot-1-foundation-models-launched-to-boost-indigenous-ai-capabilities/)

**LLM vs SLM: 5x Cheaper Tokens and When Small Wins: shattered.io**
Small language models deliver up to 5x lower token costs than large models on equivalent tasks. The comparison highlights scenarios where smaller models remain competitive on quality while cutting inference expense. Source: [shattered.io](https://shattered.io/llm-vs-slm-gpt-6-2-astra-8-vs-gemini-4-hydrogen-1-50-input-dec-11/)
---
### Agent & Tool Developments
**CrowdStrike and Nvidia Partner towards a Kill Switch for AI Agents: Redmond Channel Partner**
CrowdStrike and Nvidia are developing controls that can halt or contain autonomous AI agents. The partnership targets enterprise safety requirements for agentic systems. Source: [rcpmag.com](https://rcpmag.com/articles/2026/12/11/crowdstrike-and-nvidia-partner.aspx)

**Microsoft gives Copilot Studio customers until December 23 to preserve real-time AI agent protections: Computerworld**
Microsoft extended a deadline to December 23 for Copilot Studio users to maintain existing real-time protections on AI agents. Customers must take action before the cutoff to retain current safeguards. Source: [computerworld.com](https://www.computerworld.com/article/4259987/microsoft-gives-copilot-studio-customers-until-december-23-to-preserve-real-time-ai-agent-protections.html)

**AWS re:Invent 2026 – can Greenlight make autonomous agents safe for enterprise use?: Diginomica**
Greenlight was presented at AWS re:Invent as a potential control layer for running autonomous agents safely inside enterprise environments. The session examined governance and oversight mechanisms. Source: [diginomica.com](https://diginomica.com/aws-reinvent-2026-can-greenlight-make-autonomous-agents-safe-enterprise-use)
---
### Practical & Community
**Adding GraphQL support to Datasette, and assembling queries with Datasette Agent (Advent Day 11): Simon Willison**
The datasette-graphql plugin now integrates with Datasette Agent so the agent can help compose and test GraphQL queries against SQLite data. A demonstration video shows the agent suggesting a creative workaround for denormalized data. Source: [simonwillison.net](https://simonwillison.net/2026/Dec/11/adding-graphql-support-to-datasette/)

**Cloudflare open-sources Infire, its Rust LLM inference engine: MLQ.ai**
Cloudflare released Infire, a Rust-based LLM inference engine, under an open-source license. The engine supports RDMA disaggregated prefill and decode stages. Source: [mlq.ai](https://mlq.ai/news/cloudflare-open-sources-infire-its-rust-llm-inference-engine-with-rdma-disaggregated-prefilldecode/)

**Anthropic opens Claude Duet to more than 150 countries: The Rundown AI**
Anthropic expanded access to Claude Duet across more than 150 countries. The rollout broadens availability of the multi-model agent interface. Source: [therundown.ai](https://www.therundown.ai/news/claude-duet-global-rollout)

**Corvic AI and IndyKite Announce Partnership to Advance Enterprise AI Agent Intelligence and Governance: AiThority**
Corvic AI and IndyKite formed a partnership focused on enterprise agent intelligence and governance tooling. The collaboration targets production deployment of agent systems. Source: [aithority.com](https://aithority.com/machine-learning/generative-ai/corvic-ai-and-indykite-announce-partnership-to-advance-enterprise-ai-agent-intelligence-and-governance/)
---
### Also Today
**Best Know Your Agent (KYA) Software: 4 Platforms Compared: shattered.io** Source: [shattered.io](https://shattered.io/best-know-your-agent-kya-software/)

**Cut Enterprise AI Agent Costs Without Moving Data: Snowflake** Source: [snowflake.com](https://www.snowflake.com/en/blog/lower-ai-agent-costs-snowflake-aible/)

**Governing autonomy: How to inventory, manage and control AI agents: SC Media** Source: [scworld.com](https://www.scworld.com/resource/governing-autonomy-how-to-inventory-manage-and-control-ai-agents)

**AI in the Workplace in 2027: From Doing the Work to Managing AI Agents: citybiz** Source: [citybiz.co](https://www.citybiz.co/article/945617/ai-in-the-workplace-in-2027-from-doing-the-work-to-managing-ai-agents/)
---
### Under the Hood: Tracking open-weight model downloads
The TRACE Act creates separate compliance paths for uploading versus downloading open model weights. Uploaders face disclosure rules tied to distribution scale, while downloaders must maintain records of acquisition and intended use. The design separates liability so that large-scale distribution triggers review without blocking individual or small-team experimentation. Enforcement focuses on verifiable logs rather than content inspection of the weights themselves. This structure reduces the compliance burden on researchers and startups while still giving regulators visibility into high-volume transfers. Builders evaluating open models should confirm whether their planned usage volume crosses any reporting thresholds before integrating weights into production pipelines. The legislation distinguishes obligations based on role in the supply chain. Uploaders of large volumes must provide distribution details that allow oversight of widespread releases. Downloaders keep acquisition logs that support traceability without requiring inspection of model contents. The approach aims to balance regulatory visibility with continued access for smaller users and research groups. Practical implementation relies on record-keeping rather than technical restrictions on the weights. Teams planning production use of open models can review their expected download volumes against the thresholds described in the act to determine whether additional logging steps apply. Source: [latent.space](https://latent.space/p/ainews-template-substack-style-02ee96225573512b/)
---
### Things to Try This Week
- Test GPT-6.3 Astra’s persistent reasoning mode in the Responses API on a multi-hour coding or design task to see how the 24-hour deadline changes output quality.
- Try Qwen-SVG for generating fully editable animated scenes if your workflow needs vector output that remains modifiable after generation.
- Run the new datasette-graphql plugin with Datasette Agent to let the agent help write and debug GraphQL queries against your SQLite datasets.
- Compare ZAYA1.5-8B-Diffusion against your current decoder on latency-sensitive tasks to measure the 2.1x speedup in practice.
- Review the TRACE Act requirements if you distribute or consume open-weight models at scale to ensure your logging meets the new obligations.
---
### On the Horizon
- Microsoft requires Copilot Studio customers to act by December 23 to keep current real-time AI agent protections: https://www.computerworld.com/article/4259987/microsoft-gives-copilot-studio-customers-until-december-23-to-preserve-real-time-ai-agent-protections.html
