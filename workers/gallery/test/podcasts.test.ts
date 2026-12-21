import { afterEach, describe, expect, it, vi } from "vitest";
import {
  cleanFeedUrl, cleanPodcasts, PODCASTS_MAX, resolvePodcast, searchPodcasts,
  handlePodcastTop, summariseFeed, topPodcasts, topPodcastsDetailed,
} from "../src/podcasts";

const FEED = `<?xml version="1.0"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
<channel>
  <title>Hard &amp; Fast</title>
  <itunes:author>Some Studio</itunes:author>
  <itunes:image href="https://cdn.example.com/art.jpg"/>
  <item><title><![CDATA[Episode 12: The thing]]></title>
    <enclosure url="https://cdn.example.com/e12.mp3" length="1" type="audio/mpeg"/></item>
</channel></rss>`;

afterEach(() => vi.unstubAllGlobals());

describe("cleanFeedUrl", () => {
  it("keeps https feeds and upgrades http and feed: links", () => {
    expect(cleanFeedUrl("https://feeds.example.com/show.xml")).toBe("https://feeds.example.com/show.xml");
    expect(cleanFeedUrl("http://feeds.example.com/x")).toBe("https://feeds.example.com/x");
    expect(cleanFeedUrl("feed://feeds.example.com/x")).toBe("https://feeds.example.com/x");
  });
  it("refuses private hosts, credentials, odd ports and non-URLs", () => {
    for (const bad of ["https://localhost/x", "https://127.0.0.1/x", "https://a.internal/x",
                       "https://u:p@example.com/x", "https://example.com:8443/x",
                       "javascript:alert(1)", "ftp://example.com/x", "", "x".repeat(600)]) {
      expect(cleanFeedUrl(bad)).toBe("");
    }
  });
});

describe("cleanPodcasts", () => {
  it("dedupes, caps, keeps order and a known position", () => {
    const raw = [
      { url: "https://a.example.com/f", title: "<b>A</b>", position: "before" },
      { url: "https://A.example.com/f", title: "dupe" },
      { url: "https://b.example.com/f", position: "middle" },
      "junk",
      ...Array.from({ length: 20 }, (_, i) => ({ url: `https://c${i}.example.com/f` })),
    ];
    const out = cleanPodcasts(raw);
    expect(out.length).toBe(PODCASTS_MAX);
    expect(out[0]).toEqual({ url: "https://a.example.com/f", title: "A", position: "before" });
    expect(out[1].position).toBe("after");
  });
});

describe("summariseFeed", () => {
  it("reads the channel and the newest item", () => {
    expect(summariseFeed(FEED)).toEqual({
      title: "Hard & Fast", author: "Some Studio",
      image: "https://cdn.example.com/art.jpg", latest: "Episode 12: The thing",
    });
  });
  it("is null for a page or a feed with no audio", () => {
    expect(summariseFeed("<html><body>hi</body></html>")).toBeNull();
    expect(summariseFeed("<rss><channel><title>t</title><item><title>x</title></item></channel></rss>")).toBeNull();
  });
});

describe("directory", () => {
  it("search maps Apple results to feeds and drops those with none", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ results: [
      { collectionName: "Show One", artistName: "Ann", feedUrl: "https://one.example.com/rss",
        artworkUrl600: "https://img.example.com/1.jpg", primaryGenreName: "News" },
      { collectionName: "No feed" },
    ] }))));
    const hits = await searchPodcasts("show one");
    expect(hits).toEqual([{ url: "https://one.example.com/rss", title: "Show One",
      author: "Ann", image: "https://img.example.com/1.jpg", genre: "News" }]);
  });
  it("the chart keeps Apple's order through one lookup call", async () => {
    const fetchMock = vi.fn(async (url: string) => {
      if (url.includes("applemarketingtools")) {
        return new Response(JSON.stringify({ feed: { results: [{ id: "2" }, { id: "1" }] } }));
      }
      return new Response(JSON.stringify({ results: [
        { collectionId: 1, collectionName: "One", feedUrl: "https://one.example.com/rss" },
        { collectionId: 2, collectionName: "Two", feedUrl: "https://two.example.com/rss" },
      ] }));
    });
    vi.stubGlobal("fetch", fetchMock);
    const top = await topPodcasts();
    expect(top!.map((h) => h.title)).toEqual(["Two", "One"]);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });
  it("a failed chart is null, never an empty list passed off as the chart", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("no", { status: 500 })));
    expect(await topPodcasts()).toBeNull();
  });
  it("a failed chart says which Apple call refused, and with what status", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("no", { status: 500 })));
    expect(await topPodcastsDetailed()).toEqual({ failure: { stage: "chart", status: 500 } });
    vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("applemarketingtools")
      ? new Response(JSON.stringify({ feed: { results: [{ id: "1" }] } }))
      : new Response("slow down", { status: 403 })));
    expect(await topPodcastsDetailed()).toEqual({ failure: { stage: "lookup", status: 403 } });
    const resp = await handlePodcastTop(new Request("https://api.nerranetwork.com/api/podcasts/top"));
    expect(resp.status).toBe(502);
    expect(await resp.json()).toMatchObject({ ok: false, error: "chart unavailable",
      stage: "lookup", status: 403 });
  });
  it("the last good chart stands in when Apple refuses, and says it is not live", async () => {
    const store = new Map<string, string>();
    const kv = {
      get: async (k: string) => store.get(k) ?? null,
      put: async (k: string, v: string) => { store.set(k, v); },
    } as unknown as KVNamespace;
    vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("applemarketingtools")
      ? new Response(JSON.stringify({ feed: { results: [{ id: "1" }] } }))
      : new Response(JSON.stringify({ results: [
          { collectionId: 1, collectionName: "One", feedUrl: "https://one.example.com/rss" },
        ] }))));
    const live = await topPodcastsDetailed(kv);
    expect(live).toMatchObject({ stale: false });
    vi.stubGlobal("fetch", vi.fn(async () => new Response("no", { status: 403 })));
    const kept = await topPodcastsDetailed(kv);
    expect(kept).toMatchObject({ stale: true });
    expect("results" in kept && kept.results.map((h) => h.title)).toEqual(["One"]);
    // With nothing kept, the failure is reported, never an empty chart.
    expect(await topPodcastsDetailed({ get: async () => null, put: async () => {} } as unknown as KVNamespace))
      .toEqual({ failure: { stage: "chart", status: 403 } });
  });
});

describe("resolvePodcast", () => {
  it("reads a feed's title and art", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(FEED)));
    const out = await resolvePodcast("https://feeds.example.com/show.xml");
    expect(out).toMatchObject({ ok: true, podcast: { title: "Hard & Fast", position: "after" } });
  });
  it("follows an Apple Podcasts link to its feed", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => url.includes("itunes.apple.com/lookup")
      ? new Response(JSON.stringify({ results: [{ feedUrl: "https://feeds.example.com/a.xml" }] }))
      : new Response(FEED)));
    const out = await resolvePodcast("https://podcasts.apple.com/us/podcast/x/id123456789");
    expect(out.ok && out.podcast.url).toBe("https://feeds.example.com/a.xml");
  });
  it("says so when the page is not a podcast", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("<html></html>")));
    expect(await resolvePodcast("https://example.com/")).toEqual({ ok: false, error: "not_a_podcast" });
    expect(await resolvePodcast("https://localhost/")).toEqual({ ok: false, error: "bad_url" });
  });
});
