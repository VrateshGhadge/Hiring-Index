# Talent Market Scout design notes

## Part 1

The brief leaves HTTP and data contracts to the implementation. The scaffold uses comma-separated CORS origins and resolves relative data paths from the repository root. Search queries carry keywords and an optional location override, with country and dates shared by the plan. Statistics use fractions from 0 to 1, and unavailable pay values use null. Credentials are validated by explicit methods when live clients need them. The event schema validates individual messages. The Part 7 publisher owns sequence numbers and nondecreasing progress across a run.

## Part 2

Adzuna's [search specification](https://developer.adzuna.com/swagger/spec/test2.json) lists 19 country codes, including India (`in`) and the US (`us`). Search uses HTTPS GET `/v1/api/jobs/{country}/search/{page}`, with pages starting at 1 and `results_per_page` as a query parameter. The schema shows a minimum of one but no published maximum. Scout caps it at 50, which both verification requests returned.

Exactly two live HTTP requests were made for initial verification, with redirects and retries disabled. A 30-day Data Analyst query returned 202 total matches for Bangalore and 97 for Austin, Texas. Both responses included the documented posting, location, company, category, contract and salary field names. All 100 descriptions were 500-character snippets, which limits skill extraction. The prediction field appeared as string values `0` and `1`. Currency and pay period were absent. Observed pay bounds were consistent with annual-scale figures, but the search response does not guarantee a per-posting pay period.

Adzuna's [access terms](https://developer.adzuna.com/docs/terms_of_service) put plan-specific limits in the account dashboard. This Pending Activation account has 25 total test calls. The two-call verification allowance has been used. Further development and automated tests use synthetic fixtures or mocked HTTP, and additional live calls require explicit approval. The CLI is offline by default even if credentials are present. Treg verification, implementation and tests are deferred, with `FALLBACK_PROVIDER=none`.

The provider reuses a caller-owned HTTP client, caches successful pages for five minutes, and meters live attempts at one token per second with a burst of two. Retries use jitter and honour `Retry-After`. A hold longer than 60 seconds surfaces a friendly error and blocks new live searches through that client until the hold expires. Each synthetic posting carries an `adzuna:fixture` source tag in addition to the fixture warning. The sandbox verification counted both HTTP attempts, with zero FX and zero LLM calls.

Salary classification first checks for a pay-period label tied to a matching amount in the snippet. Otherwise, annual-scale amounts are treated as annual based on the sample, and lower amounts are accepted only when one annualisation factor fits the currency's sanity bands. This is a heuristic, especially for higher monthly amounts without explicit cues. Plausibility thresholds are intentionally broad, with INR-specific bounds and a lower floor for part-time contracts. Exclusion flags are available for downstream aggregation. The keyless [Frankfurter single-rate endpoint](https://frankfurter.dev/#rate) is opt-in for live FX and uses a ten-minute cache. The [ECB reference rates](https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html) from 11 December 2026 supply a dated fallback across supported Adzuna currencies. The rate, date and source are available for later run notes.

## Part 3

Muse Ember 1.1 on the free route is both the main and fast model. OpenRouter's [model documentation](https://openrouter.ai/meta/muse-ember-1.1:free) lists tool calling and JSON Schema response support. The pinned ChatOpenAI adapter uses the native JSON Schema method and validates the resulting Pydantic object. The configured fallback is `openrouter/free`. Invalid schema outputs get up to two retries and then one fallback attempt. Authentication and quota errors surface immediately. The wrapper caps each run at ten model attempts, reserves the last two for fallback, and truncates prompt text to 12,000 characters. LangSmith tracing is disabled.

The two capability probes and the initial request of the live walkthrough all returned HTTP 429. Exactly three OpenRouter HTTP requests were made, with no successful completion. Live Pydantic output, tool calling and the live pause walkthrough remain unverified for this account. FakeLLM verified both graph paths and all retry and fallback cases without network access. Live Adzuna, Treg and FX calls were zero.

### State fields

The state holds request identity and input, parsed scope, clarification questions and answers, assumptions, and the question-and-answer log. It also carries status, start time, and cumulative model calls across checkpoints. Planning, fetch, statistics, and brief fields are typed placeholders. Raw postings, fetch errors, and batch features append through reducers for later parallel nodes. The intake and clarification schemas preserve explicit alternate titles while resolving known place names deterministically.

### Why the pause is two nodes

Question generation finishes before the dedicated interrupt node. LangGraph restarts the interrupt node on resume, so it can consume the answer without repeating a model call. The in-memory checkpointer uses the run ID as the thread ID and explicitly allows the Pydantic models this graph stores. Answer merging gives free text priority over a selected option and records the difference. Skipped and vague answers record assumptions and proceed to planning after one round.

### OpenRouter error handling and live verification follow-up

The CLI now distinguishes HTTP 401 (credentials rejected), 403 (access denied), and 429 (rate limited). It logs the status and allowlisted, sanitized error message, provider name, request ID, and Retry-After value when available. Request headers, raw upstream payloads, and credential values are excluded. All three statuses stop the model call immediately. Offline tests cover each status, redaction, and absent optional metadata.

The follow-up used **three live OpenRouter requests** under a shared five-request ceiling, with SDK retries disabled. The forced tool-call probe returned HTTP 404 because the available route did not accept `tool_choice="required"`. The clear request returned HTTP 200, validated as a Pydantic request for Bengaluru, and reached planning without an interrupt. The ambiguous request returned HTTP 429 at intake, so verification stopped before question generation. Live tool calling with automatic tool choice and the same-thread pause/resume walkthrough remain unverified. Live Adzuna, Treg, and FX calls were zero.

### NVIDIA configuration and automatic tool choice

The effective local settings were `nvidia/nemotron-3-ultra-550b-a55b:free` for main, `nvidia/nemotron-3.5-lightning:free` for fast, and `meta/muse-ember-1.1:free` for fallback. Part 3 now uses Pydantic structured output via `method="function_calling"` and `tool_choice="auto"`.

Six live OpenRouter HTTP requests were made in this verification round. The main model returned HTTP 200 and the expected tool name and title argument with automatic tool choice. The two intake runs each received HTTP 404 on both the main and fallback structured calls. The fast structured probe also returned HTTP 404. The shared cap stopped the subsequent fallback before sending another request. OpenRouter reported that no endpoints supported the parameter combination. There were no HTTP 429 responses and zero live Adzuna, Treg, or FX calls.

A local HTTP transport comparison showed that the successful plain tool call omitted `parallel_tool_calls` and the tool's `strict` field, while LangChain's structured wrapper supplied both. The adapter now disables the automatic parallel-call parameter and leaves strictness unset. An offline HTTP check confirmed automatic tool choice, absence of both flags and native `response_format`, and successful parsing of the mocked function response into `ParsedRequest`. The individual cause of the live 404s and the adjusted live Pydantic flow remain unverified. The existing offline suite covers the clear and same-thread pause/resume paths.

### Revised structured-output verification

The NVIDIA adapter uses LangChain's function-calling wrapper with explicit `tool_choice="auto"`. An offline transport test and the live request capture confirmed that it sends no forced tool selection, `strict`, `parallel_tool_calls`, or native `response_format` option. Muse Ember 1.1 uses native JSON Schema, as in its earlier successful Pydantic probe. Both modes have offline wire regression tests, and neither parses an arbitrary text response.

This round used exactly three live NVIDIA main-model requests, all HTTP 200. The revised wrapper validated `ParsedRequest` for Data Analyst, Bangalore and the graph reached planning. The ambiguous request reached the model but its tool arguments failed Pydantic validation, so it did not reach the pause. Direct binding with automatic tool choice returned one matching `ParsedRequest` tool call. Validation identified `currency` with `string_pattern_mismatch`. There was no upstream HTTP error to report.

The intake prompt now requests ISO 4217 codes or null explicitly. The Pydantic intake boundary normalizes case and treats missing or malformed optional currency text as unspecified, so the existing country default can apply. A wire test exercises the malformed currency case. Direct binding alone did not solve the field error, so the production NVIDIA path keeps LangChain's function-calling wrapper and Pydantic validation. The adjusted ambiguous live flow remains unverified under this call cap. Live Adzuna, Treg, and FX calls were zero.
