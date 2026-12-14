import re
from collections.abc import Callable
from pathlib import Path
from threading import Lock

from pydantic import BaseModel, ValidationError

from app.agent.nodes.brief import save_reports
from app.models.brief import Brief
from app.services.render import brief_to_json, brief_to_markdown
from app.services.run_files import atomic_write, run_directory


def valid_id(value: str) -> bool:
    return re.fullmatch(r"[0-9a-f]{32}", value) is not None


class HistoryEntry(BaseModel):
    id: str
    title: str
    meta: str
    created_at: str
    synthetic: bool


class BriefStore:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.directory = data_dir / "briefs"
        self.index = data_dir / "history"
        self.publication_lock = Lock()

    def save(self, brief: Brief, *, expired: Callable[[], bool]) -> None:
        brief_id = brief.brief_id
        if not valid_id(brief_id):
            raise ValueError("Invalid brief ID.")
        self.directory.mkdir(parents=True, exist_ok=True)
        self.index.mkdir(parents=True, exist_ok=True)
        json_text, markdown = brief_to_json(brief), brief_to_markdown(brief)
        request = brief.request
        title = ", ".join(filter(None, (request.role, request.city or request.location_text)))
        if request.work_mode != "any":
            title += f" ({request.work_mode})"
        date = brief.generated_at.date()
        synthetic = brief.stats.synthetic
        entry = HistoryEntry(
            id=brief_id,
            title=title or "Market brief",
            meta=f"{date} · {brief.stats.demand.postings_n} postings"
            + (" · Synthetic fixtures" if synthetic else ""),
            created_at=brief.generated_at.isoformat(),
            synthetic=synthetic,
        )
        run_path = run_directory(self.data_dir, brief_id)
        index_path = self.index / f"{brief_id}.json"
        public_path = self.directory / f"{brief_id}.json"
        with self.publication_lock:
            try:
                save_reports(run_path, json_text, markdown)
                atomic_write(index_path, entry.model_dump_json().encode())
                if expired():
                    raise TimeoutError
                # This last atomic rename is the visibility marker for history and downloads.
                atomic_write(public_path, json_text.encode())
                if expired():
                    raise TimeoutError
            except OSError:
                for path in (
                    public_path,
                    index_path,
                    run_path / "brief.json",
                    run_path / "brief.md",
                ):
                    path.unlink(missing_ok=True)
                raise

    def load(self, brief_id: str) -> Brief | None:
        if not valid_id(brief_id):
            return None
        try:
            with self.publication_lock:
                data = (self.directory / f"{brief_id}.json").read_bytes()
            brief = Brief.model_validate_json(data)
        except (OSError, ValidationError):
            return None
        return brief if brief.brief_id == brief_id else None

    def history(self, limit: int) -> list[HistoryEntry]:
        entries = []
        for path in self.index.glob("*.json"):
            if not valid_id(path.stem):
                continue
            try:
                entry = HistoryEntry.model_validate_json(path.read_bytes())
            except (OSError, ValidationError):
                continue
            brief = self.load(path.stem) if entry.id == path.stem else None
            if brief is not None and entry.synthetic == brief.stats.synthetic:
                entries.append(entry)
        return sorted(entries, key=lambda entry: (entry.created_at, entry.id), reverse=True)[:limit]
