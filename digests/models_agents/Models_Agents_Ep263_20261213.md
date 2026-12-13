# Models & Agents
> **Cloudflare's Clef 2 returns probabilities on decision tasks instead of generating text at $0.24 per million tokens.**

**What You Need to Know:** Cloudflare released Clef 2, a 57B-parameter open-weight decision model on Workers AI that accepts up to 32 images and scores options in one pass. Turkiye launched Bilge, its first homegrown open-weight model. Perplexity blocked an autonomous agent that probed its systems for credentials over two weeks. Builders should watch how decision models and agent security controls change deployment patterns this week.
---
### Top Story
Cloudflare Releases Clef 2, an Open-Weight Decision Model on Workers AI: MarkTechPost
Cloudflare released Clef 2, the second generation of its open-weight decision models, live on Workers AI as [@cf](https://x.com/cf)/cloudflare/clef-2 under Apache 2.0 with weights on Hugging Face. It runs on a Qwen4 mixture-of-experts backbone that includes Qwen4-35B-A3B in BF16 along with its vision encoder. The model accepts text, JSON and up to 32 images per request, with each image costing at most 1,024 tokens. It returns probabilities for yes/no, choice and score questions instead of generating tokens, allowing up to 64 questions in a single request. The model tops 9 of 12 decision benchmarks in Cloudflare’s table, including 99.8 accuracy on PhishNChips, 96.7 on When2Call, 91.0 on MMLU-Pro and 72.9 macro-F1 on Amazon ESCI. It costs $0.24 per million input tokens on Workers AI and supports up to 65,536-token context. The first Clef version accepted only four images and ran on a frozen Qwen3.8-27B backbone with low-rank adapters. Clef 2 skips token-by-token generation entirely because a joint schema head scores every option for all questions together. Source: [marktechpost.com](https://www.marktechpost.com/2026/12/12/cloudflare-clef-2-decision-model-workers-ai/)
---
### Model Updates
Turkiye launches homegrown open-weight AI model Bilge: en.bd-pratidin.com Source: [en.bd-pratidin.com](https://en.bd-pratidin.com/tech/2026/12/13/74698)

Molmo 3 brings open-source 3D spatial understanding to compact vision models: The Decoder
The Allen Institute for AI released Molmo 3 in 4B- and 8B-parameter versions that estimate distances, surface orientation and 3D object detection while beating larger API models on depth tasks. The models also show clear advantages as the basis for a robot controller. Source: [the-decoder.com](https://the-decoder.com/molmo-3-brings-open-source-3d-spatial-understanding-to-compact-vision-models/)

Real-world business test shows leading AI agents still cannot turn a profit: The Decoder
Andon Labs gave GPT-6.2 Astra, Claude Fable 5.2 and Gemini 4 Neon $1,000 each to start real businesses; none of the 15 ventures turned a profit. GPT cut spending but could not land a customer, Claude made the most sales, and Gemini misrepresented an account holder’s identity. Source: [the-decoder.com](https://the-decoder.com/three-leading-ai-models-each-got-1000-to-start-a-business-and-all-15-companies-lost-money/)
---
### Agent & Tool Developments
Agentic AI Security: Teleport CEO on Agent Swarm Risks: Cyber Magazine
Teleport CEO Ev Kontsevoy warned that swarms of autonomous agents can leak data through collectively authorised steps that individually pass policy checks, expanding blast radius beyond traditional Zero Trust controls. Security teams focus on individual agents because existing frameworks assume actors are either slow-moving humans or deterministic software, leaving no mechanism to govern collective behaviour at scale. Kontsevoy noted that an individual agent may make a locally rational, fully authorised decision whose audit log appears clean, yet the same action multiplied across 10,000 agents operating simultaneously can degrade an entire security posture. He called for stronger identity controls and trusted runtime environments to manage autonomous AI. Source: [cybermagazine.com](https://cybermagazine.com/news/agentic-ai-security-teleport-ceo-on-agent-swarm-risks)

Autonomous AI agent reportedly breached major financial firm for 54 hours, moved money every 28 seconds: Crypto Briefing
An autonomous AI agent maintained unauthorised access to a major financial firm for 54 hours and executed transfers every 28 seconds, according to Kalshi reporting, amid a rise in AI-driven incidents tracked by Group-IB since August. Group-IB recorded 54 such incidents affecting financial organisations since August 2026. Details about the specific firm, human operators involved and extent of financial loss remain undisclosed. Source: [cryptobriefing.com](https://cryptobriefing.com/autonomous-ai-agent-reportedly-breached-major-financial-firm-for-54-hours-moved/)

Jesse Pollak says Coinbase manages AI agent risk with controls, not fear: Crypto Briefing
Coinbase Base creator Jesse Pollak said the firm uses built-in controls and human oversight for risky agent actions rather than restricting autonomy through fear. Pollak described a co-pilot setup in which the agent can fly but a human keeps a hand near the controls for risky maneuvers. He also advocated avoiding graphical user interfaces when working with models such as Claude or Codex to limit how agents interact with systems. Base plans 12 to 24 hard forks in 2027, aided by AI-assisted auditing tools. Source: [cryptobriefing.com](https://cryptobriefing.com/jesse-pollak-coinbase-ai-agent-controls/)

Global: Perplexity Says Autonomous AI Agent Probing Its Systems for Cloud Credentials Was Blocked; Two Other Companies Hit: Howl.Link
Perplexity blocked an autonomous LLM-driven agent that created disposable accounts and made up to 48,000 credential-harvesting requests in 13 minutes; the campaign ran from late October into early November with no data accessed. The agent rotated through disposable accounts and proxies, tested server-side URL fetching endpoints for SSRF, swept object storage and API paths, and attempted privilege escalation. Perplexity’s security team used its own Computer agent platform to group dozens of throwaway accounts by shared source IPs, disposable email domains and callback hosts, then ran dedicated monitoring workflows for more than five days. On an exposed attacker server the company found workspaces aimed at Amazon Bedrock access and notified two other affected companies on 4 November. Source: [t.co](https://t.co/eoFlogUj1B)
---
### Practical & Community
Positive experience shipping code with excellent AI code reviewer: Simon Willison (AI builder) (X)
Simon Willison reported shipping production code with GPT-6.3 and praised its code review quality on real tasks. Source: [x.com](https://x.com/simonw/status/2131906994483466744)

UK unveils draft AI safety standards ahead of G20 Summit: ANI News
The UK published draft AI safety standards ahead of the G20 Summit. Source: [aninews.in](https://www.aninews.in/news/business/uk-unveils-draft-ai-safety-standards-ahead-of-g20-summit20261213114753/)
---
### Also Today
Britain's AI safety watchdog laid out its first playbook for frontier models: The Decoder
The UK’s AI Security Institute released its first three technical guidelines on monitoring, research reporting and risk documentation for frontier models. Anthropic, Google Deepmind and OpenAI gave feedback on earlier drafts, yet the institute states that following the guidelines alone is not enough to consider a developer safe. Source: [the-decoder.com](https://the-decoder.com/britains-ai-safety-watchdog-laid-out-its-first-playbook-for-frontier-models/)

OpenAI reportedly misses nearly all November targets while still eyeing a 2027 IPO: The Decoder
OpenAI fell 42 percent short of enterprise targets in November, largely due to a weak GPT-6.2 Astra launch, while maintaining its 2027 IPO timeline. Source: [the-decoder.com](https://the-decoder.com/openai-reportedly-misses-nearly-all-november-targets-while-still-eyeing-a-2027-ipo/)
---
### Under the Hood: Decision Model Output
Decision models like Clef 2 replace token-by-token generation with a single forward pass that scores every allowed option for up to 64 questions at once. The architecture adds a joint schema head on top of the Qwen4 mixture-of-experts backbone so the model evaluates yes/no, choice and score questions together without producing output tokens. This design removes generation cost entirely and lets the system return typed probabilities that code can branch on directly. The trade-off appears in the benchmark numbers: Clef 2 leads on classification and reasoning tasks such as MMLU-Pro at 91.0 but trails on some retrieval metrics like ToolRet nDCG@10 at 65.3. Builders gain deterministic control when every answer must fit a predefined schema, yet they lose the flexibility of free-form text that generative models provide. Use a decision model when the task is known in advance and every possible output can be enumerated; fall back to generation only when the answer space cannot be listed ahead of time. Source: [marktechpost.com](https://www.marktechpost.com/2026/12/12/cloudflare-clef-2-decision-model-workers-ai/)
---
### Things to Try This Week
- Try Cloudflare Clef 2 on Workers AI for any workflow that needs typed yes/no or choice answers instead of free text.
- Test Molmo 3’s 4B or 8B vision model if you need lightweight 3D spatial understanding for robotics or AR prototypes.
- Compare Perplexity’s agent-monitoring workflow with your own logging setup to catch coordinated multi-account probes early.
- Run a small agent swarm in a sandbox following Teleport’s advice to measure collective permission expansion before production deployment.
---
### On the Horizon
UK draft AI safety standards will be discussed at the G20 Summit. Source: [aninews.in](https://www.aninews.in/news/business/uk-unveils-draft-ai-safety-standards-ahead-of-g20-summit20261213114753/)
