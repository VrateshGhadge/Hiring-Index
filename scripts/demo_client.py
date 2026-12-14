"""Drive the Part 7 API against a server started with USE_FAKE_LLM=1 and USE_FIXTURES=1."""

import argparse
import json
from pathlib import Path

import httpx

TERMINAL = {"run.completed", "run.cancelled", "run.failed", "run.insufficient_data"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("request_text", nargs="?", default="Backend Engineer in Bangalore")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()

    with httpx.Client(base_url=args.base_url, timeout=45, trust_env=False) as client:
        response = client.post("/api/runs", json={"request_text": args.request_text})
        run_url = f"/api/runs/{response.raise_for_status().json()['run_id']}"
        with client.stream("GET", run_url + "/events") as stream:
            for line in stream.raise_for_status().iter_lines():
                if not line.startswith("data: "):
                    continue
                event = json.loads(line.removeprefix("data: "))
                print(f"{event['seq']:>3} {event['type']} {event.get('text', '')}", flush=True)
                if event["type"] == "interrupt.clarify":
                    answers = {
                        question["id"]: question["options"][0]["value"]
                        for question in event["questions"]
                        if question["options"]
                    }
                    client.post(run_url + "/resume", json={"answers": answers}).raise_for_status()
                if event["type"] in TERMINAL:
                    break
            else:
                raise SystemExit("The stream ended before a terminal event.")

        if event["type"] != "run.completed":
            raise SystemExit(event.get("message", event["type"]))
        for extension in ("json", "md"):
            name = f"{event['brief_id']}.{extension}"
            download = client.get(f"/api/briefs/{event['brief_id']}/export.{extension}")
            content = download.raise_for_status().content
            print(f"Downloaded {name} ({len(content)} bytes)")
            if args.output_dir:
                args.output_dir.mkdir(parents=True, exist_ok=True)
                (args.output_dir / name).write_bytes(content)


if __name__ == "__main__":
    main()
