import argparse
import asyncio
import json

import httpx

from app.config import Settings
from app.errors import ScoutError
from app.tools.adzuna import AdzunaClient
from app.tools.providers import ProviderRouter
from app.tools.search import make_search_jobs


async def search(what: str, where: str, country: str, live: bool) -> int:
    settings = Settings()
    async with httpx.AsyncClient(timeout=settings.http_timeout_s) as client:
        provider = AdzunaClient(settings, client, live=live, max_attempts=1)
        tool = make_search_jobs(ProviderRouter(provider))
        content = await tool.ainvoke({"what": what, "where": where, "country": country.lower()})
    try:
        summary = json.loads(content)
    except ValueError:
        print(content)
        return 1
    print(json.dumps(summary, indent=2))
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Print a jobs search summary using fixtures by default."
    )
    parser.add_argument("what")
    parser.add_argument("where")
    parser.add_argument("country")
    parser.add_argument(
        "--live", action="store_true", help="Explicitly send one request without retries."
    )
    args = parser.parse_args()
    try:
        code = asyncio.run(search(args.what, args.where, args.country, args.live))
    except ScoutError as error:
        parser.exit(1, error.user_message + "\n")
    raise SystemExit(code)


if __name__ == "__main__":
    main()
