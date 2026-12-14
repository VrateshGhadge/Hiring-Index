import pytest
from langchain_core.exceptions import OutputParserException
from langchain_core.messages import HumanMessage, SystemMessage

from app.agent.graph import IntakeRunner
from app.config import Settings
from app.errors import LLMOutputError, ScoutError
from app.models.domain import ClarifyAnswers, ParsedRequest
from app.services.llm import MAX_INPUT_CHARS, CallBudget, FakeLLM, LLMService


def offline(fake: FakeLLM | None = None) -> tuple[IntakeRunner, FakeLLM]:
    settings = Settings(
        _env_file=None, use_fake_llm=True, use_fixtures=True, fallback_provider="none"
    )
    fake = fake or FakeLLM()
    return IntakeRunner(settings, LLMService(settings, fake=fake), intake_only=True), fake


def test_clear_request_skips_pause():
    runner, fake = offline()
    state = runner.start("clear", "Data Analyst, Bangalore")
    assert state["reached_plan"] and not state.get("__interrupt__")
    assert state["parsed"].city == "Bengaluru"
    assert state["parsed"].currency == "INR"
    assert state["parsed"].ambiguities == []
    assert len(fake.calls) == 1


def test_pause_and_resume_without_rerunning_model():
    runner, fake = offline()
    state = runner.start("ambiguous", "Engineer, Texas")
    payload = state["__interrupt__"][0].value
    assert payload["type"] == "clarify"
    assert state["status"] == "needs_input"
    assert [question["field"] for question in payload["questions"]] == ["role", "location"]
    assert all(3 <= len(q["options"]) <= 6 and q["allow_free_text"] for q in payload["questions"])
    assert len(fake.calls) == 2
    result = runner.resume(
        "ambiguous", ClarifyAnswers(answers={"role": "Civil Engineer", "location": "Houston"})
    )
    assert result["reached_plan"] and not result.get("__interrupt__")
    assert result["parsed"].role == "Civil Engineer"
    assert result["parsed"].city == "Houston"
    assert result["clarify_rounds"] == 1
    assert [entry["answer"] for entry in result["qa_log"]] == ["Civil Engineer", "Houston"]
    assert len(fake.calls) == 2


@pytest.mark.parametrize(
    "answers",
    [
        ClarifyAnswers(skipped=True),
        ClarifyAnswers(answers={"role": "whatever", "location": "idk"}, free_text="any"),
    ],
)
def test_vague_and_skipped_answers_continue_with_assumptions(answers):
    runner, fake = offline()
    runner.start("defaults", "Engineer, Texas")
    state = runner.resume("defaults", answers)
    assert state["parsed"].role == "Software Engineer"
    assert state["parsed"].region == "Texas"
    assert state["parsed"].city is None
    assert "Assumed Anywhere in Texas for location." in state["assumptions"]
    assert state["reached_plan"] and state["clarify_rounds"] == 1
    assert len(fake.calls) == 2


def test_free_text_overrides_selected_answers_and_preserves_other_fields():
    runner, fake = offline()
    runner.start("written", "Engineer, Texas")
    state = runner.resume(
        "written",
        ClarifyAnswers(
            answers={"role": "Civil Engineer", "location": "Houston"},
            free_text="backend, Austin, senior",
        ),
    )
    assert state["parsed"].role == "Backend Engineer"
    assert state["parsed"].city == "Austin"
    assert state["parsed"].seniority == "senior"
    assert [entry["answer"] for entry in state["qa_log"]] == ["Backend Engineer", "Austin"]
    assert any("written location" in item for item in state["assumptions"])
    assert len(fake.calls) == 3


def test_empty_text_is_rejected_before_model_call():
    runner, fake = offline()
    with pytest.raises(ScoutError, match="Enter a role and location"):
        runner.start("empty", "  ")
    assert not fake.calls


@pytest.mark.parametrize("request_text, field", [("Nurse", "location"), ("asdf", "role")])
def test_missing_or_unrecognised_input_pauses(request_text, field):
    runner, _ = offline()
    state = runner.start("missing", request_text)
    assert field in [question.field for question in state["questions"]]
    assert state.get("__interrupt__")


def test_unsupported_country_asks_for_supported_market():
    runner, _ = offline()
    paused = runner.start("unsupported", "Nurse, Tokyo")
    assert "supported market" in paused["questions"][0].title
    resumed = runner.resume("unsupported", ClarifyAnswers(answers={"location": "Singapore"}))
    assert resumed["parsed"].country_code == "SG"


def test_invalid_resumes_and_checkpoint_isolation():
    runner, _ = offline()
    with pytest.raises(ScoutError, match="was not found"):
        runner.resume("unknown", ClarifyAnswers())
    runner.start("paused", "Engineer, Texas")
    clear = runner.start("new", "Data Analyst, Bangalore")
    assert clear["reached_plan"]
    with pytest.raises(ScoutError, match="not waiting"):
        runner.resume("new", ClarifyAnswers())
    done = runner.resume("paused", ClarifyAnswers(skipped=True))
    assert done["parsed"].country_code == "US"
    with pytest.raises(ScoutError, match="not waiting"):
        runner.resume("paused", ClarifyAnswers())


def test_alternate_titles_and_non_english_requests():
    canned = [
        ParsedRequest(role="Data Analyst", city="Berlin", country_code="DE"),
        ParsedRequest(role="Data Analyst", city="Berlin", country_code="DE"),
    ]
    runner, _ = offline(FakeLLM(canned))
    state = runner.start("variants", "Data Analyst or Data Scientist, Berlin")
    assert state["parsed"].title_variants == ["Data Analyst", "Data Scientist"]
    assert not state.get("__interrupt__")
    state = runner.start("translated", "Datenanalyst in Berlin")
    assert state["parsed"].country_code == "DE"
    assert not state.get("__interrupt__")


def test_contradictory_work_modes_prompt_for_clarification():
    runner, _ = offline()
    result = runner.start("conflict", "Data Analyst, Berlin, must be remote and onsite")
    assert [question.field for question in result["questions"]] == ["work_mode"]


@pytest.mark.parametrize(
    ("failures", "retries", "kinds"),
    [
        (1, 2, ["main", "main"]),
        (2, 1, ["main", "main", "fallback"]),
    ],
)
def test_retry_and_fallback(failures, retries, kinds):
    settings = Settings(_env_file=None, use_fake_llm=True)
    fake = FakeLLM([OutputParserException("bad schema")] * failures + [ParsedRequest(role="Nurse")])
    service = LLMService(settings, fake=fake)
    result = service.structured_call(
        [SystemMessage("Use the schema."), HumanMessage("x" * (MAX_INPUT_CHARS + 500))],
        ParsedRequest,
        retries=retries,
    )
    assert result.role == "Nurse"
    assert [kind for kind, _, _ in fake.calls] == kinds
    assert "did not match the schema" in fake.calls[1][2][-1].text
    assert sum(len(message.text) for message in fake.calls[0][2]) == MAX_INPUT_CHARS


def test_model_failure_is_typed_and_run_fails_friendly():
    settings = Settings(_env_file=None, use_fake_llm=True)
    failures = [OutputParserException("bad response")] * 4
    fake = FakeLLM(failures)
    with pytest.raises(LLMOutputError):
        LLMService(settings, fake=fake).structured_call([HumanMessage("Nurse")], ParsedRequest)
    runner, _ = offline(FakeLLM(failures))
    state = runner.start("failed", "Nurse")
    assert state["status"] == "failed"
    assert state["llm_calls"] == 4
    assert not state["reached_plan"]
    assert "bad response" not in state["error_message"]


def test_soft_cap_reserves_fallback_and_hard_cap_blocks():
    settings = Settings(_env_file=None, use_fake_llm=True)
    fake = FakeLLM([ParsedRequest(role="Nurse")])
    service = LLMService(settings, fake=fake)
    budget = CallBudget(calls=9)
    assert (
        service.structured_call([HumanMessage("Nurse")], ParsedRequest, budget=budget).role
        == "Nurse"
    )
    assert [kind for kind, _, _ in fake.calls] == ["fallback"]
    with pytest.raises(LLMOutputError, match="budget"):
        service.structured_call([HumanMessage("Nurse")], ParsedRequest, budget=budget)
    assert budget.calls == 10


def test_generated_option_ids_resolve_to_search_labels():
    from app.agent.prompts.clarification import QuestionSet
    from app.models.domain import ClarifyOption, ClarifyQuestion

    questions = QuestionSet(
        questions=[
            ClarifyQuestion(
                id="role",
                field="role",
                title="Which role?",
                options=[
                    ClarifyOption(value="software", label="Software Engineer"),
                    ClarifyOption(value="civil", label="Civil Engineer"),
                    ClarifyOption(value="mechanical", label="Mechanical Engineer"),
                ],
            ),
            ClarifyQuestion(
                id="location",
                field="location",
                title="Where?",
                options=[
                    ClarifyOption(value="dallas_fort_worth", label="Dallas-Fort Worth"),
                    ClarifyOption(value="austin", label="Austin"),
                    ClarifyOption(value="houston", label="Houston"),
                ],
            ),
        ]
    )
    runner, _ = offline(FakeLLM([ParsedRequest(role="Engineer", location_text="Texas"), questions]))
    runner.start("labels", "Engineer, Texas")
    result = runner.resume(
        "labels",
        ClarifyAnswers(
            answers={
                "role": "software",
                "location": "dallas_fort_worth",
            }
        ),
    )
    assert result["parsed"].role == "Software Engineer"
    assert result["parsed"].city == "Dallas–Fort Worth"
    assert result["parsed"].location_text == "Dallas-Fort Worth"
    assert [entry["answer"] for entry in result["qa_log"]] == [
        "Software Engineer",
        "Dallas-Fort Worth",
    ]


def test_enum_option_values_remain_canonical_when_labels_are_friendly():
    from app.agent.prompts.clarification import QuestionSet
    from app.models.domain import ClarifyOption, ClarifyQuestion

    question = ClarifyQuestion(
        id="mode",
        field="work_mode",
        title="Work mode?",
        options=[
            ClarifyOption(value="onsite", label="On-site"),
            ClarifyOption(value="hybrid", label="Hybrid working"),
            ClarifyOption(value="remote", label="Fully remote"),
        ],
    )
    runner, _ = offline(
        FakeLLM(
            [
                ParsedRequest(role="Data Analyst", location_text="Berlin"),
                QuestionSet(questions=[question]),
            ]
        )
    )
    runner.start("mode", "Data Analyst, Berlin, remote and onsite")
    result = runner.resume("mode", ClarifyAnswers(answers={"work_mode": "On-site"}))
    assert result["parsed"].work_mode == "onsite"
    assert result["qa_log"][0]["answer"] == "onsite"


def test_free_text_still_overrides_selected_option_identifiers():
    from app.agent.prompts.clarification import QuestionSet
    from app.models.domain import ClarifyOption, ClarifyQuestion

    question = ClarifyQuestion(
        id="role",
        field="role",
        title="Which role?",
        options=[
            ClarifyOption(value="software", label="Software Engineer"),
            ClarifyOption(value="civil", label="Civil Engineer"),
            ClarifyOption(value="mechanical", label="Mechanical Engineer"),
        ],
    )
    runner, _ = offline(
        FakeLLM(
            [
                ParsedRequest(role="Engineer", location_text="Texas"),
                QuestionSet(questions=[question]),
                ParsedRequest(role="Backend Engineer", location_text="Austin", seniority="senior"),
            ]
        )
    )
    runner.start("override-label", "Engineer, Texas")
    result = runner.resume(
        "override-label",
        ClarifyAnswers(
            answers={"role": "software", "location": "Houston"}, free_text="backend, Austin, senior"
        ),
    )
    assert result["parsed"].role == "Backend Engineer"
    assert result["parsed"].city == "Austin"
    assert result["parsed"].seniority == "senior"
    assert "Used the written role answer over the selected option." in result["assumptions"]
