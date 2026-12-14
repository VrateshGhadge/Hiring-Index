import re
import unicodedata
from collections import Counter
from functools import lru_cache

from rapidfuzz.fuzz import ratio

ALIASES = {
    "PostgreSQL": ("postgres", "postgresql", "psql"),
    "Node.js": ("node", "nodejs", "node.js"),
    "JavaScript": ("js", "javascript", "ecmascript"),
    "TypeScript": ("ts", "typescript"),
    "Java": ("java",),
    "C": ("c", "c language"),
    "C++": ("c++", "cpp", "cplusplus"),
    "C#": ("c#", "csharp", "c sharp"),
    "F#": ("f#", "fsharp"),
    ".NET": (".net", "dotnet"),
    "ASP.NET": ("asp.net", "aspnet"),
    "Kubernetes": ("k8s", "kubernetes"),
    "AWS": ("aws", "amazon web services"),
    "GCP": ("gcp", "google cloud", "google cloud platform"),
    "Azure": ("azure", "microsoft azure"),
    "Machine Learning": ("ml", "machine learning"),
    "Natural Language Processing": ("nlp", "natural language processing"),
    "Data Engineering": ("data engineering",),
    "CI/CD": ("ci/cd", "cicd", "continuous integration"),
    "REST": ("rest", "rest api", "restful api"),
    "React": ("react", "reactjs", "react.js"),
    "Vue.js": ("vue", "vuejs", "vue.js"),
    "Angular": ("angular", "angularjs"),
    "Next.js": ("next.js", "nextjs"),
    "Go": ("golang", "go language"),
    "SQL Server": ("sql server", "mssql", "ms sql server"),
    "Excel": ("excel", "microsoft excel"),
    "Power BI": ("powerbi", "power bi"),
    "PyTorch": ("pytorch", "torch"),
    "scikit-learn": ("scikit-learn", "sklearn", "scikit learn"),
    "Apache Spark": ("apache spark", "pyspark", "spark"),
    "Apache Kafka": ("apache kafka", "kafka"),
    "Apache Airflow": ("apache airflow", "airflow"),
    "Ruby on Rails": ("ruby on rails", "rails"),
    "Microsoft Office": ("microsoft office", "ms office"),
    "Project Management": ("project management",),
    "Financial Modeling": ("financial modeling", "financial modelling"),
    "Financial Planning": ("financial planning",),
    "User Research": ("user research", "ux research"),
    "Interaction Design": ("interaction design",),
    "Quality Assurance": ("quality assurance", "qa"),
}
for name in (
    "Python SQL HTML CSS Sass Tailwind Docker Terraform Ansible Jenkins Git GitHub GitLab "
    "Linux Bash PowerShell Redis MySQL MariaDB MongoDB SQLite Oracle Snowflake BigQuery "
    "Databricks dbt Tableau Looker Pandas NumPy SciPy TensorFlow Keras JAX HuggingFace "
    "LangChain LangGraph FastAPI Django Flask Spring Hibernate Kotlin Scala Rust Swift Ruby "
    "PHP Laravel Symfony GraphQL gRPC WebSockets RabbitMQ Elasticsearch OpenSearch "
    "Prometheus Grafana Splunk Datadog Sentry Figma Photoshop AutoCAD Revit SolidWorks "
    "Salesforce HubSpot Jira Confluence SAP Workday QuickBooks Scrum Kanban MATLAB"
).split():
    ALIASES[name] = (name.casefold(),)

FILLER = {"team player", "communication", "hard working", "motivated", "problem solving"}
VERSION = re.compile(r"(?<=\D)\s+v?\d+(?:\.\d+)*(?:\.x)?$", re.IGNORECASE)
TOKEN_JOIN = r"[\w+#]"


def skill_key(value: str) -> str:
    text = unicodedata.normalize("NFKC", value).casefold().strip().rstrip(".,;:")
    text = VERSION.sub("", text)
    text = re.sub(r"^(python|java|c\+\+|postgresql|node\.js)\d+(?:\.\d+)*$", r"\1", text)
    return " ".join(re.sub(r"[^\w+#]+", " ", text).split())


NAMES = {skill_key(alias): name for name, aliases in ALIASES.items() for alias in (*aliases, name)}
PROTECTED = set(NAMES.values())
# Single-letter skills are corroborated only in lists, with a language label, or as uppercase C.
MATCHER = re.compile(
    rf"(?<!{TOKEN_JOIN})(?:"
    + "|".join(
        re.escape(alias)
        for alias in sorted(
            {alias for aliases in ALIASES.values() for alias in aliases if alias != "c"},
            key=lambda alias: (-len(alias), alias),
        )
    )
    + rf")(?!{TOKEN_JOIN})",
    re.IGNORECASE,
)


def known_skills(text: str) -> set[str]:
    names = {NAMES[skill_key(match.group())] for match in MATCHER.finditer(text)}
    if re.search(r"(?<![\w+#])C(?![\w+#])", text):
        names.add("C")
    return names


def corroborated_skills(values: list[str], text: str) -> list[str]:
    known = known_skills(text)
    if re.search(r"\bGo\b", text):
        known.add("Go")
    source = f" {skill_key(text)} "
    skills = {}
    for value in values:
        if len(value) > 80:
            continue
        key = skill_key(value)
        if not key or key in FILLER:
            continue
        canonical = NAMES.get(key)
        if (canonical and canonical in known) or (
            not canonical and len(key) >= 3 and f" {key} " in source
        ):
            skills.setdefault(key if not canonical else canonical, canonical or key)
    return list(skills.values())[:12]


@lru_cache(maxsize=4096)
def familiar_spelling(key: str) -> str:
    # Fuzzy-match only a single obvious spelling edit on long names.
    if len(key) >= 8:
        candidates = {
            name
            for alias, name in NAMES.items()
            if len(alias) >= 8 and ratio(key, alias) >= 90 and one_edit(key, alias)
        }
        if len(candidates) == 1:
            return candidates.pop()
    return key


def one_edit(a: str, b: str) -> bool:
    if len(a) == len(b):
        differences = [i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
        return len(differences) == 1 or (
            len(differences) == 2
            and differences[1] == differences[0] + 1
            and a[differences[0]] == b[differences[1]]
            and a[differences[1]] == b[differences[0]]
        )
    if abs(len(a) - len(b)) != 1:
        return False
    short, long = sorted((a, b), key=len)
    difference = next((i for i, char in enumerate(short) if char != long[i]), len(short))
    return short == long[:difference] + long[difference + 1 :]


def group_skills(by_posting: dict[str, list[str]]) -> dict[str, set[str]]:
    names = Counter(
        NAMES.get(key) or familiar_spelling(key)
        for values in by_posting.values()
        for key in {skill_key(value) for value in values} - FILLER - {""}
    )
    representatives: dict[str, str] = {}
    by_prefix: dict[str, list[str]] = {}
    for name in sorted(names, key=lambda name: (name not in PROTECTED, -names[name], name)):
        key = skill_key(name)
        choices = by_prefix.setdefault(key[:2], [])
        representative = next(
            (
                prior
                for prior in choices
                if name not in PROTECTED
                and len(key) >= 8
                and ratio(key, skill_key(prior)) >= 90
                and one_edit(key, skill_key(prior))
            ),
            None,
        )
        representatives[name] = representative or name
        if representative is None:
            choices.append(name)
    grouped: dict[str, set[str]] = {}
    for posting_id, values in by_posting.items():
        for key in {skill_key(value) for value in values} - FILLER - {""}:
            name = representatives[NAMES.get(key) or familiar_spelling(key)]
            grouped.setdefault(name, set()).add(posting_id)
    return grouped
