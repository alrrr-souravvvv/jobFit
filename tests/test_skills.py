from jobfit.skills import (
    SKILL_PATTERNS,
    SKILL_SPECS,
    extract_skill_names,
    extract_skills,
    get_skill_category,
)


def test_taxonomy_has_unique_names_and_aliases():
    names = [spec.name for spec in SKILL_SPECS]
    assert len(names) == len(set(names))
    assert len(SKILL_PATTERNS) == len(SKILL_SPECS)

    owners = {}
    for spec in SKILL_SPECS:
        assert spec.category
        assert spec.aliases
        for alias in spec.aliases:
            assert alias == alias.lower().strip()
            assert "  " not in alias
            if alias in owners:
                assert owners[alias] == spec.name, f"duplicate alias {alias!r}"
            owners[alias] = spec.name


def test_basic_extraction_returns_canonical_names():
    skills = extract_skills("Skills: Python, pandas, NumPy, scikit-learn, SQL, Git, Docker")
    assert set(skills) == {"Python", "SQL", "scikit-learn", "NumPy", "pandas", "Git / GitHub", "Docker"}
    assert all(count == 1 for count in skills.values())


def test_java_does_not_match_javascript():
    skills = extract_skills("JavaScript, TypeScript and Java")
    assert skills["Java"] == 1
    assert skills["JavaScript"] == 1
    assert skills["TypeScript"] == 1


def test_sql_does_not_match_mysql_postgresql_sqlite_or_nosql():
    skills = extract_skills("MySQL, PostgreSQL, SQLite and NoSQL")
    assert "SQL" not in skills
    assert {"MySQL", "PostgreSQL", "SQLite", "NoSQL"} <= set(skills)

    mixed = extract_skills("SQL, MySQL and PostgreSQL")
    assert mixed["SQL"] == 1
    assert mixed["MySQL"] == 1
    assert mixed["PostgreSQL"] == 1


def test_cpp_and_csharp_use_symbol_aware_boundaries():
    skills = extract_skills("C++ and C# (not C)")
    assert skills == {"C++": 1, "C#": 1}
    assert extract_skills("C++17") == {}


def test_ai_and_ml_do_not_match_inside_unrelated_words():
    unrelated = extract_skills("html and email")
    assert "Machine Learning" not in unrelated
    assert "Artificial Intelligence" not in unrelated

    related = extract_skills("Applied ML and AI")
    assert related["Machine Learning"] == 1
    assert related["Artificial Intelligence"] == 1


def test_aliases_map_to_canonical_names():
    text = (
        "sklearn, scikit learn, HuggingFace, LangGraph, Postgres, k8s, Golang, "
        "R programming, PowerBI, Google Colab, MS Excel, CICD"
    )
    skills = extract_skills(text)
    expected = {
        "Go",
        "R",
        "scikit-learn",
        "Hugging Face",
        "LangChain",
        "Power BI",
        "Jupyter / Colab",
        "Excel / Spreadsheets",
        "PostgreSQL",
        "Kubernetes",
        "CI/CD",
    }
    assert set(skills) == expected
    assert skills["scikit-learn"] == 2


def test_multiword_aliases_allow_whitespace_variation():
    skills = extract_skills("machine\nlearning with node.js")
    assert skills["Machine Learning"] == 1
    assert skills["Node.js"] == 1


def test_counts_are_case_insensitive():
    assert extract_skills("Python python PYTHON") == {"Python": 3}


def test_git_and_github_are_grouped():
    skills = extract_skills("GitHub and version control")
    assert skills == {"Git / GitHub": 2}


def test_ambiguous_short_aliases_are_not_matched():
    skills = extract_skills("Go to the market and read R&D notes")
    assert "Go" not in skills
    assert "R" not in skills


def test_rag_and_llms_are_counted_separately():
    skills = extract_skills("LangChain, RAG and LLM")
    assert skills["LangChain"] == 1
    assert skills["LLMs / RAG"] == 2


def test_strip_html_skills_are_detected():
    from jobfit.text import strip_html

    text = strip_html("<p>Experience with <strong>Python</strong> and SQL.</p><script>alert('x')</script>")
    assert text == "Experience with Python and SQL."
    assert set(extract_skills(text)) == {"Python", "SQL"}


def test_empty_and_whitespace_text():
    assert extract_skills("") == {}
    assert extract_skills("   \n\t ") == {}
    assert extract_skill_names(None) == []  # type: ignore[arg-type]


def test_categories():
    assert get_skill_category("Python") == "Languages"
    assert get_skill_category("Machine Learning") == "AI & ML"
    assert get_skill_category("Not A Skill") == "Other"
