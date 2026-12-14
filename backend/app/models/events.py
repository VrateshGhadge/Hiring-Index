from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .domain import ClarifyQuestion, ParsedRequest

Step = Literal["understand", "plan", "fetch", "dedupe", "analyse", "report"]
StepStatus = Literal["todo", "active", "done"]
RunStatus = Literal[
    "running", "needs_input", "completed", "insufficient_data", "failed", "cancelled"
]


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seq: int = Field(ge=0, description="Sequence number increasing per run and used as the SSE ID.")
    run_id: str = Field(description="Stable identifier of the research run.")
    ts: datetime = Field(description="ISO datetime when this event was emitted.")


class RunStarted(Event):
    type: Literal["run.started"] = Field(description="Event name for a new run.")
    started_at: datetime = Field(description="ISO datetime when the research run began.")


class RecapToken(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: Literal["role", "location", "currency", "seniority", "work_mode"] = Field(
        description="Request attribute shown in this recap token."
    )
    label: str = Field(description="Display text for the request attribute.")
    known: bool = Field(description="Whether a concrete value for this attribute is known.")


class Recap(Event):
    type: Literal["recap"] = Field(description="Event name for an updated request recap.")
    tokens: list[RecapToken] = Field(description="Request details shown as tokens.")


class StepUpdate(Event):
    type: Literal["step.update"] = Field(description="Event name for an updated research step.")
    step: Step = Field(
        description="Step in the understand, plan, fetch, dedupe, analyse, report order."
    )
    status: StepStatus = Field(description="Current state of this research step.")
    detail: str = Field(description="Short progress detail shown with the step.")


class Progress(Event):
    type: Literal["progress"] = Field(description="Event name for overall research progress.")
    percent: int = Field(ge=0, le=100, description="Completion percentage, nondecreasing per run.")
    step_index: int = Field(ge=1, le=6, description="One-based index of the current research step.")
    elapsed_ms: int = Field(ge=0, description="Milliseconds elapsed since the run began.")


class Feed(Event):
    type: Literal["feed"] = Field(description="Event name for a row in the activity feed.")
    t: str = Field(description="Display time for the row, such as 00:21 or now.")
    text: str = Field(description="Activity message shown to the user.")


class Broadening(Event):
    type: Literal["broadening"] = Field(description="Event name for a wider search attempt.")
    attempt: int = Field(description="Number of the broadened search attempt.")
    of: Literal[3] = Field(description="Total allowed attempts including the initial search.")
    reason: str = Field(description="Why the search needed to be broadened.")
    added: list[str] = Field(description="Areas or titles added to the search.")


class InterruptClarify(Event):
    type: Literal["interrupt.clarify"] = Field(
        description="Event name for the clarification pause."
    )
    questions: list[ClarifyQuestion] = Field(
        min_length=1, max_length=3, description="Questions to ask."
    )
    parsed_so_far: ParsedRequest = Field(
        description="Request details already understood by the agent."
    )
    original_text: str = Field(description="Unmodified hiring request entered by the user.")


class RunCompleted(Event):
    type: Literal["run.completed"] = Field(description="Event name for a completed run.")
    brief_id: str = Field(description="Stable ID of the generated market brief.")


class RunInsufficientData(Event):
    type: Literal["run.insufficient_data"] = Field(
        description="Event name for insufficient job data."
    )
    message: str = Field(description="User-facing explanation of the data shortfall.")
    suggestions: list[str] = Field(description="Ways the user can revise the search scope.")


class RunFailed(Event):
    type: Literal["run.failed"] = Field(description="Event name for a failed run.")
    code: str = Field(description="Stable application error code.")
    message: str = Field(description="Safe user-facing error message.")
    recoverable: bool = Field(description="Whether the failure may succeed after retrying.")


class RunCancelled(Event):
    type: Literal["run.cancelled"] = Field(description="Event name for a cancelled run.")


RunEvent = Annotated[
    RunStarted
    | Recap
    | StepUpdate
    | Progress
    | Feed
    | Broadening
    | InterruptClarify
    | RunCompleted
    | RunInsufficientData
    | RunFailed
    | RunCancelled,
    Field(discriminator="type"),
]
