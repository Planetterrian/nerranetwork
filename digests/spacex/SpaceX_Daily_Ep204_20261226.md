# SpaceX Daily
> **SpaceX caught both the Super Heavy booster and Ship sequentially in one mission, proving full orbital recovery is now operational.**

### Top News

1. **SpaceX completes first sequential catch of both Starship stages**
   The company recovered the Super Heavy booster and the Ship in back-to-back tower catches during the same flight. The 17-story Ship plunged through the atmosphere after a 22-hour orbit, flipped upright, and was snagged by the launch tower arms. This marks the first time both stages executed catch landings sequentially rather than in separate tests. Source: [thedailystar.net](https://www.thedailystar.net/news/world/news/spacexs-starship-lands-texas-4368226)

2. **US Air Force confirms Starlink speed limits matched Ukraine contract terms**
   The service imposed an 80 mph default cap on military lines after detecting unauthorized drone traffic routed through retail Starlink minis. The contract explicitly excluded drone operations, and the company later lifted the restriction on non-contract lines to protect civilian access. Source: [londoninsider.co.uk](https://londoninsider.co.uk/us-air-force-backed-spacexs-ukraine-satellite-slowdown-company-reveals-in-misinformation-rebuttal/)

3. **SpaceX targets Saturday launch of 27 Starlink satellites from Vandenberg**
   The mission will lift off from Space Launch Complex 4 East. Source: [ksby.com](https://www.ksby.com/news/launch-tracker/spacex-targets-saturday-launch-of-27-starlink-satellites-from-vandenberg)

4. **SpaceX wins patent for Starlink mobile direct-to-cell service**
   The patent covers technology enabling standard phones to connect directly to the constellation without specialized hardware. Source: [teslanorth.com](https://teslanorth.com/2026/12/25/spacex-wins-starlink-mobile-patent/)

5. **Cape Canaveral officials advise residents to document homes ahead of Starship launches**
   The guidance aims to record pre-launch conditions before potential sonic-boom or debris effects from upcoming Florida flights. Source: [clickorlando.com](https://www.clickorlando.com/video/news/2026/12/25/cape-canaveral-official-urges-residents-to-document-homes-before-spacex-starship-launch/)

6. **Elon Musk states C/C++ stack trains 3.6-trillion-parameter models on 220,000 GB300 GPUs in roughly 20 days**
   The claim contrasts with JAX frameworks that cannot scale beyond about 45,000 GPUs for the same workload. Source: [tradingview.com](https://www.tradingview.com/news/tradingview:f875bc76d1142:0-key-facts-spacex-profit-nearly-doubled-congress-plans-ukraine-probe-starship-recovered-both/)

### Also Today
**SpaceX improves training-compute power usage across successive runs:** Elon Musk reported efficiency gains but did not define the metric or quantify the improvement. Source: [digg.com](https://digg.com/ai/njpos9h6)

**Bloom Energy shares rise on Jefferies note naming SpaceX as a power catalyst:** The analyst highlighted data-center demand tied to the company's compute buildout. Source: [247wallst.com](https://247wallst.com/investing/2026/12/25/bloom-energy-is-up-144-this-year-as-jefferies-calls-spacex-a-key-power-catalyst-can-be-stock-hit-250-in-2027/)

## Community Buzz
NASASpaceflight shared its favorite Starship camera view from Christmas, noting it hooked family members into hours of propellant loading footage. Source: [x.com](https://x.com/NASASpaceflight/status/2136577410552455664)

NASASpaceflight posted a request for a Starship launch-and-catch composite image to serve as a video wall display. Source: [x.com](https://x.com/NASASpaceflight/status/2136529374543507752)

Elon Musk praised the SpaceX team for completing a difficult achievement. Source: [x.com](https://x.com/elonmusk/status/2136755722339905978)

## The Counterpoint
Representative Jimmy Panetta called for congressional testimony on SpaceX’s Starlink restrictions in Ukraine and questioned why the company had not disclosed its role earlier. SpaceX maintains the limits enforced explicit contract terms against drone use, while Ukrainian officials reported impacts on air-defense coordination. Resolution would require either contract amendments or clearer separation between military and civilian terminals. Source: [soapcentral.com](https://www.soapcentral.com/entertainment/news-politically-popular-attack-elon-katie-miller-hits-back-jimmy-panetta-amid-exchange-elon-musk-starlink-restrictions-ukraine)

### Engineering Deep Dive
SpaceX maintains its high-fidelity 6DOF vehicle simulation software entirely in-house, incorporating real flight telemetry, CFD loads, and multi-body dynamics that public tools cannot replicate at the same fidelity. Open-source alternatives such as the browser-based Starship Simulator on GitHub provide accessible 6DOF physics with hot-staging and tower-catch mechanics, while RocketPy offers validated multi-stage Python modeling under an open license. These public options allow developers to explore trajectories and catch sequences using real Starbase terrain data, yet they lack the proprietary sensor models and actuator response curves that SpaceX uses to certify flight software before hardware tests. The gap illustrates a classic first-principles ratio: raw physics equations are free, but the integration of flight-validated data, thermal models, and real-time hardware-in-the-loop testing multiplies the effective cost and capability of the internal tool. Public simulators therefore serve as useful training and visualization aids without replacing the closed-loop accuracy required for operational decisions.

### Market Watch
SPCX is at $155.15, +0.2% vs the previous close.

SpaceX completed the first full recovery of an orbital rocket.