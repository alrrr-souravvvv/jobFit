"""Curated technical skill taxonomy and deterministic skill extraction.

The taxonomy is intentionally small and explainable so that matching stays
fast and auditable. Each canonical skill owns a set of lowercase aliases;
extraction counts whole-word, case-insensitive alias occurrences.
"""

from __future__ import annotations

import re
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass
from typing import Dict, List, Pattern, Tuple

from .text import normalize_whitespace


@dataclass(frozen=True)
class SkillSpec:
    name: str
    category: str
    aliases: Tuple[str, ...]


_RAW_SKILLS: List[Tuple[str, str, List[str]]] = [
    # Languages
    ("Python", "Languages", ["python"]),
    ("Java", "Languages", ["java"]),
    ("C++", "Languages", ["c++"]),
    ("C#", "Languages", ["c#"]),
    ("JavaScript", "Languages", ["javascript", "ecmascript"]),
    ("TypeScript", "Languages", ["typescript"]),
    ("SQL", "Languages", ["sql"]),
    ("Go", "Languages", ["golang", "go language"]),
    ("R", "Languages", ["r programming", "r language", "rstudio"]),
    ("Bash / Shell", "Languages", ["bash", "shell scripting", "shell script", "unix shell"]),
    ("MATLAB", "Languages", ["matlab"]),
    # AI & ML
    ("Machine Learning", "AI & ML", ["machine learning", "ml"]),
    ("Deep Learning", "AI & ML", ["deep learning"]),
    ("Artificial Intelligence", "AI & ML", ["artificial intelligence", "ai"]),
    ("Generative AI", "AI & ML", ["generative ai", "genai", "gen ai"]),
    (
        "LLMs / RAG",
        "AI & ML",
        [
            "large language models",
            "large language model",
            "retrieval-augmented generation",
            "retrieval augmented generation",
            "llms",
            "llm",
            "rag",
        ],
    ),
    ("NLP", "AI & ML", ["natural language processing", "nlp"]),
    ("Computer Vision", "AI & ML", ["computer vision"]),
    ("scikit-learn", "AI & ML", ["scikit-learn", "scikit learn", "sklearn"]),
    ("TensorFlow", "AI & ML", ["tensorflow", "tensor flow"]),
    ("PyTorch", "AI & ML", ["pytorch", "torch"]),
    ("Keras", "AI & ML", ["keras"]),
    ("Hugging Face", "AI & ML", ["hugging face", "huggingface"]),
    ("LangChain", "AI & ML", ["langchain", "langgraph", "lang graph"]),
    ("OpenCV", "AI & ML", ["opencv"]),
    ("Prompt Engineering", "AI & ML", ["prompt engineering", "prompt design"]),
    ("MLOps", "AI & ML", ["mlops", "ml ops", "ml pipelines", "ml pipeline"]),
    (
        "Model Evaluation",
        "AI & ML",
        [
            "model evaluation",
            "model validation",
            "cross-validation",
            "cross validation",
            "hyperparameter tuning",
        ],
    ),
    # Data
    ("NumPy", "Data", ["numpy"]),
    ("pandas", "Data", ["pandas"]),
    ("Matplotlib", "Data", ["matplotlib"]),
    ("Seaborn", "Data", ["seaborn"]),
    ("Plotly", "Data", ["plotly"]),
    ("Data Analysis", "Data", ["data analysis", "data analytics", "data analyst"]),
    ("Data Visualization", "Data", ["data visualization", "data visualisation", "data viz"]),
    ("Exploratory Data Analysis", "Data", ["exploratory data analysis", "eda"]),
    (
        "Statistics",
        "Data",
        [
            "statistics",
            "statistical analysis",
            "statistical modeling",
            "statistical modelling",
            "statistical methods",
        ],
    ),
    ("Probability", "Data", ["probability", "probability theory"]),
    ("A/B Testing", "Data", ["a/b testing", "a/b test", "ab testing"]),
    ("Data Engineering", "Data", ["data engineering", "etl", "data pipelines", "data pipeline"]),
    ("Power BI", "Data", ["power bi", "powerbi"]),
    ("Tableau", "Data", ["tableau"]),
    (
        "Excel / Spreadsheets",
        "Data",
        ["microsoft excel", "ms excel", "excel", "spreadsheets", "google sheets"],
    ),
    ("Jupyter / Colab", "Data", ["jupyter", "jupyter notebook", "google colab", "colab"]),
    # Web & APIs
    ("HTML", "Web & APIs", ["html", "html5"]),
    ("CSS", "Web & APIs", ["css", "css3"]),
    ("React", "Web & APIs", ["react", "react.js", "reactjs"]),
    ("Next.js", "Web & APIs", ["next.js", "nextjs"]),
    ("Node.js", "Web & APIs", ["node.js", "nodejs", "node js"]),
    ("Express.js", "Web & APIs", ["express.js", "expressjs"]),
    ("Flask", "Web & APIs", ["flask"]),
    ("FastAPI", "Web & APIs", ["fastapi", "fast api"]),
    ("Django", "Web & APIs", ["django"]),
    ("Streamlit", "Web & APIs", ["streamlit"]),
    (
        "REST APIs",
        "Web & APIs",
        ["rest apis", "rest api", "restful apis", "restful api", "restful services"],
    ),
    ("GraphQL", "Web & APIs", ["graphql"]),
    (
        "Full-Stack Development",
        "Web & APIs",
        [
            "full stack development",
            "full-stack development",
            "full stack",
            "full-stack",
            "fullstack",
        ],
    ),
    (
        "Frontend Development",
        "Web & APIs",
        [
            "frontend development",
            "front-end development",
            "frontend",
            "front-end",
            "front end",
        ],
    ),
    (
        "Backend Development",
        "Web & APIs",
        [
            "backend development",
            "back-end development",
            "backend",
            "back-end",
            "back end",
        ],
    ),
    (
        "Web Development",
        "Web & APIs",
        ["web development", "web developer", "web applications", "web application"],
    ),
    ("Microservices", "Web & APIs", ["microservices", "microservices architecture", "microservice architecture"]),
    ("System Design", "Web & APIs", ["system design", "distributed systems"]),
    # Databases
    ("MySQL", "Databases", ["mysql"]),
    ("PostgreSQL", "Databases", ["postgresql", "postgres"]),
    ("MongoDB", "Databases", ["mongodb", "mongo db"]),
    ("SQLite", "Databases", ["sqlite"]),
    ("Redis", "Databases", ["redis"]),
    ("NoSQL", "Databases", ["nosql", "no sql", "non-relational databases"]),
    (
        "DBMS",
        "Databases",
        [
            "database management systems",
            "database management system",
            "dbms",
            "relational databases",
            "relational database",
        ],
    ),
    # Cloud & Tools
    ("Git / GitHub", "Cloud & Tools", ["github", "gitlab", "bitbucket", "version control", "git"]),
    ("Docker", "Cloud & Tools", ["docker"]),
    ("Kubernetes", "Cloud & Tools", ["kubernetes", "k8s"]),
    ("AWS", "Cloud & Tools", ["amazon web services", "aws"]),
    ("Google Cloud", "Cloud & Tools", ["google cloud platform", "google cloud", "gcp"]),
    ("Azure", "Cloud & Tools", ["microsoft azure", "azure"]),
    ("Linux", "Cloud & Tools", ["linux", "ubuntu"]),
    (
        "CI/CD",
        "Cloud & Tools",
        [
            "continuous integration",
            "continuous deployment",
            "continuous delivery",
            "ci/cd",
            "cicd",
        ],
    ),
    (
        "Unit Testing",
        "Cloud & Tools",
        [
            "test-driven development",
            "automated testing",
            "unit testing",
            "unit tests",
            "pytest",
            "jest",
            "tdd",
        ],
    ),
    ("Agile / Scrum", "Cloud & Tools", ["agile", "scrum", "kanban"]),
    ("VS Code", "Cloud & Tools", ["visual studio code", "vs code", "vscode"]),
    ("Postman", "Cloud & Tools", ["postman"]),
    # CS Fundamentals
    (
        "Data Structures & Algorithms",
        "CS Fundamentals",
        [
            "data structures and algorithms",
            "data structures & algorithms",
            "data structures",
            "algorithms",
            "dsa",
        ],
    ),
    (
        "OOP",
        "CS Fundamentals",
        ["object-oriented programming", "object oriented programming", "oops", "oop"],
    ),
    ("Operating Systems", "CS Fundamentals", ["operating systems", "operating system"]),
    ("Computer Networks", "CS Fundamentals", ["computer networks", "computer networking", "tcp/ip"]),
    (
        "Software Engineering",
        "CS Fundamentals",
        ["software engineering", "software development life cycle", "sdlc"],
    ),
]

SKILL_SPECS: Tuple[SkillSpec, ...] = tuple(
    SkillSpec(name=name, category=category, aliases=tuple(aliases))
    for name, category, aliases in _RAW_SKILLS
)
SKILL_NAMES: Tuple[str, ...] = tuple(spec.name for spec in SKILL_SPECS)
SKILL_INDEX: Dict[str, int] = {name: idx for idx, name in enumerate(SKILL_NAMES)}
SKILL_CATEGORY: Dict[str, str] = {spec.name: spec.category for spec in SKILL_SPECS}
SKILLS_BY_CATEGORY: "OrderedDict[str, List[str]]" = OrderedDict()

for _spec in SKILL_SPECS:
    SKILLS_BY_CATEGORY.setdefault(_spec.category, []).append(_spec.name)

_TRANSLATION = str.maketrans(
    {
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2212": "-",
        "\u2018": "'",
        "\u2019": "'",
    }
)


def normalize_for_matching(text: str) -> str:
    """Lowercase, unify punctuation variants, and collapse whitespace."""
    if not text:
        return ""
    value = unicodedata.normalize("NFKC", str(text)).translate(_TRANSLATION).lower()
    return normalize_whitespace(value)


def _alias_pattern(alias: str) -> str:
    normalized = normalize_whitespace(alias.lower())
    escaped = r"\s+".join(re.escape(part) for part in normalized.split(" ") if part)
    if normalized.endswith(("+", "#")):
        return r"(?<![a-z0-9+#])" + escaped + r"(?![a-z0-9+#])"
    if normalized.startswith(("+", "#")):
        return r"(?<![a-z0-9+#])" + escaped + r"(?![a-z0-9])"
    return r"(?<![a-z0-9])" + escaped + r"(?![a-z0-9])"


def _compile_skill_pattern(aliases: Tuple[str, ...]) -> Pattern[str]:
    ordered = sorted({normalize_whitespace(a.lower()) for a in aliases}, key=len, reverse=True)
    return re.compile("(?:" + "|".join(_alias_pattern(alias) for alias in ordered) + ")")


SKILL_PATTERNS: Dict[str, Pattern[str]] = {
    spec.name: _compile_skill_pattern(spec.aliases) for spec in SKILL_SPECS
}


# Normalisation collapses whitespace before matching. Skip expensive
# boundary checks when no normalised alias can occur.
_ALIAS_LITERALS = {
    spec.name: tuple(normalize_whitespace(a.lower()) for a in spec.aliases)
    for spec in SKILL_SPECS
}


def extract_skills(text: str) -> Dict[str, int]:
    """Return ``{canonical_skill: occurrence_count}`` in taxonomy order.

    Matching is case-insensitive and requires whole words (punctuation-symbol
    skills such as C++ and C# use symbol-aware boundaries). Ambiguous short
    aliases that were likely to cause false positives (for example bare "R",
    "Go", or "JS") are deliberately excluded; see the alias list above.
    """
    normalized = normalize_for_matching(text)
    if not normalized:
        return {}
    counts: Dict[str, int] = {}
    for spec in SKILL_SPECS:
        if not any(a in normalized for a in _ALIAS_LITERALS[spec.name]):
            continue
        pattern = SKILL_PATTERNS[spec.name]
        count = sum(1 for _ in pattern.finditer(normalized))
        if count:
            counts[spec.name] = count
    return counts


def extract_skill_names(text: str) -> List[str]:
    """Return canonical skills found in ``text`` in taxonomy order."""
    return list(extract_skills(text).keys())


def get_skill_category(name: str) -> str:
    """Return the category for a canonical skill name."""
    return SKILL_CATEGORY.get(name, "Other")
