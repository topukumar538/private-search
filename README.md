# Private Search

[![CI](https://github.com/topukumar538/private-search/actions/workflows/ci.yml/badge.svg)](https://github.com/topukumar538/private-search/actions/workflows/ci.yml)

A metasearch engine that queries several search providers at once, merges their results, and never passes on who is searching. Providers see the question, coming from this server; they never see the user's IP address, cookies or browser details, and the server never writes search words to its logs.

**Live demo:** https://private-search.onrender.com (free hosting: the first visit may take about a minute to wake up) · **Status:** in active development (see [Roadmap](#roadmap))

![Search results with the per-search privacy panel](docs/screenshot.png)

## How it works

```mermaid
flowchart LR
    U[Browser] -->|POST /api/search| A[FastAPI app<br/>validation, no-store]
    A --> K{Recent identical<br/>search in the cache?}
    K -->|yes: answer instantly,<br/>no provider asked| U
    K -->|no| P[Query planner<br/>picks the sources<br/>likely to help]
    P --> O[Orchestrator]
    O -->|parallel, 5 s cap each| T[Tavily]
    O -->|parallel, 5 s cap each| W[Wikipedia]
    O -->|parallel, 5 s cap each| S[Stack Overflow]
    T --> D[Deduplicate<br/>normalized URLs]
    W --> D
    S --> D
    D --> R[Rank<br/>reciprocal rank fusion]
    R -->|results + privacy report<br/>complete answers kept 5 min| U
```

| Source | Good for | Needs |
|---|---|---|
| **Tavily** | General web search | An API key |
| **Wikipedia** | Encyclopedia articles | A contact address in the User-Agent (Wikimedia policy) |
| **Stack Overflow** | Programming questions | Nothing (public API) |

1. The browser sends the query in a POST body, so it never appears in the address bar, browser history or access logs.
2. **Recent searches are answered from the cache.** If the same search (ignoring case and extra spaces) was answered in the last 5 minutes, the saved results are returned instantly and no provider is asked. Only complete answers are saved; if a source failed, the next search asks again.
3. **The query planner picks the sources.** Tavily is always asked. Stack Overflow only gets programming searches. Wikipedia is skipped for programming searches, unless the search asks what something is ("what is docker"). A one-word search goes to every source, since "python" could be the snake or the language. Simple rules, so every decision can be explained; and because Tavily answers every search, a wrong guess can make results a little worse but never empty. Each provider sees only the searches it can help with.
4. The orchestrator asks the chosen sources **concurrently** through one shared HTTP client. Each source has a hard time limit; a slow or failing source is reported and skipped while the others' results are still returned. A source that keeps failing is skipped instantly for a while (circuit breaker), so users don't wait for its timeout.
5. Results are validated at the boundary: a malformed item (missing title, non-web URL) is dropped on its own instead of failing the whole source. Snippets are cleaned of leftover markup and shortened at a word boundary.
6. Duplicate pages are merged using normalized URLs (case, default ports, tracking parameters such as `utm_source`, percent-encoding).
7. Results are ranked with **reciprocal rank fusion**, so pages that several sources agree on rise to the top.

## Privacy: what it protects, and what it doesn't

**In one sentence:** search providers can't see who is searching, and the app keeps no lasting record of searches or visitors.

| | |
|---|---|
| **Search providers see** | The search words, as typed, coming from this server's IP address |
| **Kept from providers** | The user's IP address, cookies and browser details (user agent, language, referring page) |
| **Server logs record** | Which providers answered, how fast, and error types. Never search words, error messages (which can contain URLs) or visitors' IP addresses (uvicorn's access log is turned off) |
| **Recent searches in the cache** | To answer repeats, complete results are kept in a private Redis (Render Key Value, reachable only from the app), never with who asked. The key is a keyed hash of the search (HMAC with a secret), so Redis never holds the search text as a key; the cached results still show the topic. Each entry expires 5 minutes after it was saved and is never served after that. Render's free Key Value plan keeps nothing on disk. |
| **Rate limiting** | Each visitor may make 10 new searches a minute; repeated searches answered from the cache don't count. The visitor's IP comes from Cloudflare's `CF-Connecting-IP` header (Render serves the app through Cloudflare). To count searches, a keyed hash of the IP (HMAC with a random secret that exists only in memory) is kept for about a minute; the IP itself is never stored, and nothing is logged. |
| **Result links** | Tracking parameters (`utm_*`, `gclid`, `fbclid`) are removed, and no referrer is sent, so the site doesn't learn the visit came from here |
| **The page itself** | No cookies, accounts or tracking scripts; nothing is loaded from another website |

**Not protected:**
- **Anything identifying typed into the query itself.** The query is forwarded exactly as typed, by design.
- **Opening a result** connects the browser directly to that site, which sees the user's IP address. The privacy panel suggests an incognito window, which stops the site linking the visit to the user's accounts and cookies (a VPN is needed to hide the IP).
- **Low traffic:** with few users, providers see one busy client rather than a large crowd.
- **The server itself:** users must trust the operator not to log, the hosting platform may keep its own request logs, and a compromised server could watch live requests.

### How the rules are enforced

Privacy claims are backed by tests, so a future change can't quietly break them:

- **Only the query leaves the server.** For every source, a test sends a search with fake user details (browser, cookies, language, IP headers), captures the outgoing request to the provider (URL, headers and body), and checks it against an **allowlist** of the only headers permitted to leave. Any other header fails the test, including leaks nobody thought of in advance.
- **Logs never contain search words.** While building this I found that `httpx` logs every request URL at INFO level by default, which would have written users' search words into the logs. The app silences it, and a test (with a negative control proving the test can detect a leak) keeps it that way.
- **Result links are cleaned.** Tests check that tracking parameters are removed from the links users click.

## Engineering highlights

- **Async fan-out with graceful degradation:** `asyncio.gather` over the chosen sources with per-source timeouts; partial results instead of total failure.
- **Rule-based query planner:** routes each search only to the sources likely to help, so no provider sees the whole query stream. Ambiguous words (java, rust, swift) only count as programming next to clear programming words.
- **Pluggable sources:** every provider implements one `SearchSource` interface, so adding a provider is one file plus tests.
- **Validation at the boundary:** a frozen Pydantic `SearchResult` model rejects unsafe or malformed data before it reaches ranking or the browser.
- **Shared Redis cache:** results are kept in Redis for 5 minutes, counted from when they were fetched, so they survive app restarts and redeploys. Keys are an HMAC of the normalized search. Redis expires entries itself and evicts the least recently used ones when full (`allkeys-lru`). If Redis is slow or down (0.5 s timeouts), searches still work, just without the cache. A repeated search is answered with no provider call, so providers see each repeated search only once.
- **Circuit breaker per source:** after 3 failures in a row within 60 s, the source is skipped instantly instead of waiting for its timeout. After 30 s one trial request checks if it's back; if not, the wait doubles, up to 5 minutes.
- **Per-visitor rate limiting:** 10 new searches a minute, counted with a keyed hash of the IP that lives only in memory. Over the limit, the API answers `429` with `Retry-After`, and every search response carries `X-RateLimit-Remaining`.
- **One shared HTTP client** created in FastAPI's lifespan, with connection limits and timeouts tuned below the orchestrator's cap.
- **100+ automated tests** using a fake network (`httpx.MockTransport`), so no test touches a real API.
- **CI on every push:** tests, Docker build, a check that secrets and tests are not in the image, and a container health smoke test.

## Performance

Load-tested with [Locust](https://locust.io) against the real app with **two simulated providers** (random 0.2–1.5 s delays, 5% failure rate each), so the test measures this server rather than third-party APIs and uses no API quota. Each simulated user searches, reads for 1–3 s, and searches again. An automated capacity search steps up the load, then bisects to find the most users the server handles within the target.

**Target:** p95 response time ≤ 2 s and errors ≤ 1%. **Result: about 1,250 concurrent users.**

| Users | Searches/s | p50 (ms) | p95 (ms) | p99 (ms) | Errors | Result |
|---|---|---|---|---|---|---|
| 100 | 28 | 1100 | 1500 | 1600 | 0.11% | pass |
| 250 | 69 | 1100 | 1500 | 1500 | 0.18% | pass |
| 500 | 140 | 1100 | 1500 | 1500 | 0.26% | pass |
| 1000 | 277 | 1100 | 1500 | 1600 | 0.31% | pass |
| 1250 | 339 | 1100 | 1600 | 1700 | 0.23% | pass |
| 1500 | 356 | 1600 | 2200 | 2400 | 0.24% | fail |

- Up to 1,000 users, p95 equals the slowest simulated provider's delay: the server's own overhead is negligible.
- The server saturates at about 350 searches/s. Beyond that, requests queue and latency rises, but errors stay at the expected ~0.25% (both providers failing on the same search). It slows down instead of failing.
- Caveat: measured before the cache and the third source were added, in WSL on one machine running both Locust and the server, so capacity on dedicated hardware is likely higher.

Reproduce it:

```bash
pip install locust
PYTHONPATH=. python loadtest/stub_server.py      # terminal 1
python loadtest/find_capacity.py                 # terminal 2
```

## Run it locally

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # then fill in the settings below
docker run -d --name search-redis -p 6379:6379 valkey/valkey:8   # the cache
uvicorn app.main:app --reload --no-access-log
```

Settings in `.env`:

| Setting | Used by | If missing |
|---|---|---|
| `TAVILY_API_KEY` | Tavily | Tavily is reported as failed; the other sources still answer |
| `CONTACT_EMAIL` | Wikipedia's User-Agent, so Wikimedia can reach the operator | Wikipedia is reported as failed; the other sources still answer |
| `REDIS_URL` | The cache (`redis://localhost:6379` locally, Render Key Value's internal URL in production) | Searches fail with a clear error: a missing setting is a mistake to fix, not something to hide |
| `CACHE_SECRET` | Hashing cache keys (any long random string; use a different one in production) | Searches fail with a clear error |

Open http://127.0.0.1:8000. Stack Overflow needs no setting. If Redis is set but not running, searches still work without the cache.

With Docker:

```bash
docker build -t private-search .
docker run --rm -p 7860:7860 --env-file .env -e REDIS_URL=redis://host.docker.internal:6379 private-search
```

(Inside the container, `localhost` is the container itself, so the app reaches Redis on your machine through `host.docker.internal`.)

Then open http://127.0.0.1:7860.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -v
```

Tests use `fakeredis`, so they need no Redis server.

## Project structure

```
app/
  main.py               API routes, rate limit, lifespan (HTTP client, rate-limit cleaner)
  models.py             SearchResult model and validation
  sources/              base.py (interface), tavily.py, wikipedia.py, stackexchange.py
  services/             search.py (orchestrator), cache.py (Redis), circuit_breaker.py,
                        rate_limiter.py, query_planner.py, deduplication.py, ranking.py,
                        snippets.py, http_client.py, logging_config.py
  static/index.html     the frontend (no build step, no external assets)
tests/                  unit and API tests with a fake network
loadtest/               Locust users, stub server, automated capacity search
docs/                   README screenshot
```

## Roadmap

- [x] Concurrent multi-source search with partial-failure handling
- [x] URL normalization, deduplication and rank fusion
- [x] Privacy-safe logging, tests and CI, Docker image
- [x] Load test with automated capacity search
- [x] Prove that no user-identifying headers reach providers (request-level tests)
- [x] Stack Overflow source
- [x] Search cache (in memory at first, now shared in Redis)
- [x] Circuit breaker per source
- [x] Per-visitor rate limiting (hashed IPs, memory only)
- [ ] Per-source daily budgets (with Redis, so they survive restarts)
- [x] Query planner that sends each query only to the sources likely to help, limiting how much of the query stream any one provider sees
- [ ] Benchmark: result quality versus provider exposure
- [ ] More sources: arXiv, GitHub
- [ ] Request coalescing