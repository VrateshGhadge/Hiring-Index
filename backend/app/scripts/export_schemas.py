import json

from pydantic import TypeAdapter

from app.config import REPO_ROOT
from app.models.brief import Brief
from app.models.domain import ClarifyQuestion
from app.models.events import RunEvent


def main() -> None:
    schema_dir = REPO_ROOT / "docs" / "schemas"
    schema_dir.mkdir(parents=True, exist_ok=True)
    schemas = {
        "brief": Brief.model_json_schema(),
        "clarify_question": ClarifyQuestion.model_json_schema(),
        "run_event": TypeAdapter(RunEvent).json_schema(),
    }
    for name, schema in schemas.items():
        (schema_dir / f"{name}.json").write_text(
            json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main()
