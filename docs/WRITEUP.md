# Architecture

I built Talent Market Scout around one typed LangGraph. It parses the request, resolves ambiguity, plans the search, fetches and deduplicates postings, analyzes batches, and validates a brief. Conditional edges decide whether to clarify and whether to broaden, analyze, or stop. A bounded LangGraph `Send` fan-out extracts posting features. I calculate statistics and confidence in Python, retain posting IDs for each statistic, and validate the narrative against those specific facts. Both exports come from the same validated Brief. FastAPI streams actual graph progress to React. One worker owns the graph and in-memory checkpoints. Completed briefs and history survive a restart on disk.

# Human-in-the-loop

When the role or market is unclear, I generate choices and pause with `interrupt()`. I keep question generation separate from the interrupt node so resuming does not regenerate the questions. The API applies `Command(resume=...)` to the same thread and preserves the answers and assumptions in the report. The live Texas sample asked for a discipline and metro. I selected Software Engineer and Austin. The UI supports skipping or entering a custom answer, and explicit free text takes precedence.

# Failure modes

The Bengaluru run timed out during narrative generation after fetching 210 postings and retaining 145. I recovered the brief offline from the saved Adzuna audit using the deterministic generator. The original run remains failed, and some search metadata could not be recovered. Texas completed with 83 relevant postings. Both analysis batches used deterministic extraction after a provider rate limit and a budget cutoff. These limitations are recorded in the reports. Adzuna descriptions are truncated and lack explicit salary-period metadata. I exclude predicted salaries from pay statistics and surface thin samples. Posting counts describe observed demand, and the data does not establish candidate supply or hiring outcomes.

# What's next

I would persist checkpoints and per-run event cursors before supporting multiple workers. I would also tune structured extraction using a measured set of real postings and compare skill recall against human labels. Before wider distribution I would verify provider redistribution rights and funding for reliable request capacity. I would also reduce the thinking timing, because i think the agent makes too much thinking, and we can reduce it by giving proper prompts
