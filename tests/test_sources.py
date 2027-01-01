import json
import re

import pytest

from jobfit import quota, sources
from jobfit.models import Job
from jobfit.sources import (
    GLOBAL_GROUP,
    GROUP_ORDER,
    INDIA_BOARDS_GROUP,
    INDIA_GLOBAL_GROUP,
    INDIA_GROUP,
    SNAPSHOT_SOURCE_SPECS,
    SOURCE_SPECS,
    SOURCES_BY_KEY,
    SourceError,
    SourceSpec,
    _filter_india_relevant,
    clean_url,
    date_only,
    dedupe_jobs,
    fetch_source,
    fetch_sources,
    group_sources_by_group,
    parse_arbeitnow_jobs,
    parse_ashby_jobs,
    parse_greenhouse_jobs,
    parse_himalayas_jobs,
    parse_jobicy_jobs,
    parse_lever_jobs,
    parse_remoteok_jobs,
    parse_remotive_jobs,
    parse_smartrecruiters_jobs,
    parse_workable_job_detail,
    parse_workable_jobs,
    parse_workable_jobs_table,
    parse_wwr_rss,
    smartrecruiters_item_relevant,
    smartrecruiters_location,
    stable_job_id,
)


def make_job(source="Test", title="ML Engineer", company="Acme", url="https://example.com/job", location="Remote", **kwargs):
    return Job(
        id=kwargs.pop("id", stable_job_id(source, url)),
        source=source,
        title=title,
        company=company,
        location=location,
        description=kwargs.pop("description", "Python SQL"),
        url=url,
        **kwargs,
    )


# --------------------------------------------------------------------------------------
# Registry and helpers
# --------------------------------------------------------------------------------------


def test_source_registry_is_consistent():
    keys = [spec.key for spec in SOURCE_SPECS]
    assert len(keys) == len(set(keys))
    assert len(SOURCE_SPECS) == 39
    assert set(GROUP_ORDER) == {
        INDIA_GROUP,
        INDIA_GLOBAL_GROUP,
        INDIA_BOARDS_GROUP,
        GLOBAL_GROUP,
    }

    for spec in SOURCE_SPECS:
        assert spec.group in GROUP_ORDER
        assert spec.key and spec.platform and spec.homepage.startswith("https://")
        if spec.platform in {"greenhouse", "lever", "ashby", "smartrecruiters", "workable"}:
            assert spec.token
            assert spec.company
        if spec.requires_key:
            assert spec.platform in {"adzuna", "jooble"}
        assert SOURCES_BY_KEY[spec.key] is spec

    grouped = group_sources_by_group()
    assert [name for name, _ in grouped] == list(GROUP_ORDER)
    counts = {name: len(members) for name, members in grouped}
    assert counts[INDIA_GROUP] == 19
    assert counts[INDIA_GLOBAL_GROUP] == 12
    assert counts[INDIA_BOARDS_GROUP] == 2
    assert counts[GLOBAL_GROUP] == 6

    platforms = {spec.platform for spec in SOURCE_SPECS}
    assert {"workable", "smartrecruiters", "adzuna", "jooble"} <= platforms
    assert sum(1 for spec in SOURCE_SPECS if spec.platform == "workable") == 5
    assert sum(1 for spec in SOURCE_SPECS if spec.platform == "smartrecruiters") == 9

    remotive = SOURCES_BY_KEY["Remotive"]
    assert remotive.rate_limited is True
    assert sum(1 for spec in SOURCE_SPECS if spec.rate_limited) == 1

    keyed = [spec for spec in SOURCE_SPECS if spec.requires_key]
    assert {spec.platform for spec in keyed} == {"adzuna", "jooble"}
    assert len(SNAPSHOT_SOURCE_SPECS) == 37
    assert all(not spec.requires_key for spec in SNAPSHOT_SOURCE_SPECS)
    assert "Adzuna · India" not in {spec.key for spec in SNAPSHOT_SOURCE_SPECS}


def test_clean_url():
    assert clean_url(" https://example.com/a?b=1 ") == "https://example.com/a?b=1"
    assert clean_url("http://example.com") == "http://example.com"
    assert clean_url("javascript:alert(1)") == ""
    assert clean_url("ftp://example.com/file") == ""
    assert clean_url("https://example.com/has space") == ""
    assert clean_url("") == ""
    assert clean_url(None) == ""


def test_date_only_handles_all_source_formats():
    assert date_only("2026-12-29T15:57:20+00:00") == "2026-12-29"
    assert date_only("2026-12-14T16:15:23.019Z") == "2026-12-14"
    assert date_only("2026-12-17T08:53:56") == "2026-12-17"
    assert date_only("2026-12-16T11:10:34-05:00") == "2026-12-16"
    assert date_only("Tue, 01 Dec 2026 06:02:12 +0000") == "2026-12-01"
    assert date_only(1704067200) == "2024-01-01"
    assert date_only("1704067200") == "2024-01-01"
    assert date_only(1757916149833) == "2025-09-15"
    assert date_only("1757916149833") == "2025-09-15"
    assert date_only(0) == ""
    assert date_only("") == ""
    assert date_only(None) == ""
    assert date_only("not a date") == ""


def test_stable_job_id_is_deterministic_and_ignores_empty_parts():
    first = stable_job_id("Jobicy", "123", "", None)
    second = stable_job_id("Jobicy", "123")
    assert first == second
    assert re.fullmatch(r"[0-9a-f]{16}", first)
    assert stable_job_id("Jobicy", "124") != first


def test_dedupe_jobs_uses_canonical_url_and_role_keys():
    a = make_job("A", title="Data Analyst", company="Acme", url="https://example.com/jobs/1?utm_source=a")
    b = make_job("B", title="Data Analyst", company="Acme", url="https://example.com/jobs/1?utm_source=b")
    c = make_job("C", title="Data Analyst", company="Acme", url="https://other.example/jobs/999")
    unknown1 = make_job("A", title="Data Analyst", company="Unknown company", url="https://a.example/1")
    unknown2 = make_job("B", title="Data Analyst", company="Unknown company", url="https://b.example/2")

    unique = dedupe_jobs([a, b, c, unknown1, unknown2])
    # a/b share a URL; c shares company+title+location; unknown-company roles stay separate.
    assert unique == [a, unknown1, unknown2]


# --------------------------------------------------------------------------------------
# Global remote boards
# --------------------------------------------------------------------------------------


def test_parse_jobicy_jobs():
    payload = {
        "jobs": [
            {
                "id": "173167",
                "url": "https://jobicy.com/jobs/173167-ml-intern",
                "jobTitle": "Machine Learning Intern",
                "companyName": "Acme AI",
                "jobGeo": "Anywhere",
                "jobDescription": "<p>Build <b>Python</b> models &amp; ship them.</p>",
                "jobIndustry": "['AI & ML']",
                "jobType": "['Full-Time', 'Internship']",
                "pubDate": "2026-12-29T15:57:20+00:00",
            },
            {
                "id": "2",
                "url": "https://jobicy.com/jobs/2-data-analyst",
                "jobTitle": "Data Analyst",
                "companyName": "US Corp",
                "jobGeo": "USA",
                "jobExcerpt": "Short plain excerpt about SQL.",
                "jobIndustry": "[]",
                "pubDate": "bad-date",
            },
            {"id": "3", "url": "ftp://bad", "jobTitle": "Ignored"},
            "not-a-dict",
        ]
    }
    jobs = parse_jobicy_jobs(payload)
    assert len(jobs) == 2

    first, second = jobs
    assert first.source == "Jobicy"
    assert first.title == "Machine Learning Intern"
    assert first.company == "Acme AI"
    assert first.location == "Anywhere"
    assert first.remote is True
    assert first.worldwide is True
    assert first.tags == ["AI & ML", "Full-Time", "Internship"]
    assert first.published_at == "2026-12-29"
    assert first.description == "Build Python models & ship them."
    assert first.url == "https://jobicy.com/jobs/173167-ml-intern"
    assert re.fullmatch(r"[0-9a-f]{16}", first.id)

    assert second.location == "USA"
    assert second.worldwide is False
    assert second.remote is True
    assert second.description == "Short plain excerpt about SQL."
    assert second.published_at == ""
    assert second.tags == []

    for bad in (None, {}, {"jobs": "nope"}):
        with pytest.raises(SourceError):
            parse_jobicy_jobs(bad)


def test_parse_himalayas_jobs():
    payload = {
        "jobs": [
            {
                "title": "ML Engineer",
                "companyName": "Acme",
                "guid": "h1",
                "applicationLink": "https://himalayas.app/companies/acme/jobs/ml?utm_source=api",
                "description": "<p>Python and PyTorch</p>",
                "pubDate": "1704067200",
                "categories": ["AI", "Machine-Learning"],
                "parentCategories": ["Engineering", "AI"],
                "locationRestrictions": ["India"],
            },
            {
                "title": "Remote Data Analyst",
                "companyName": "Beta",
                "guid": "h2",
                "applicationLink": "https://himalayas.app/companies/beta/jobs/da",
                "description": "SQL and dashboards",
                "excerpt": "ignored because description exists",
                "pubDate": 1704067200,
                "locationRestrictions": [],
            },
            {
                "title": "Global Role",
                "companyName": "Gamma",
                "guid": "h3",
                "applicationLink": "https://himalayas.app/companies/gamma/jobs/global",
                "locationRestrictions": ["United States", "Worldwide"],
            },
            {"title": "Broken", "companyName": "NoLink"},
        ]
    }
    jobs = parse_himalayas_jobs(payload)
    assert len(jobs) == 3

    india, worldwide, mixed = jobs
    assert india.location == "India"
    assert india.worldwide is False
    assert india.remote is True
    assert india.url == "https://himalayas.app/companies/acme/jobs/ml?utm_source=api"
    assert india.tags == ["AI", "Machine-Learning", "Engineering"]
    assert india.published_at == "2024-01-01"
    assert india.description == "Python and PyTorch"

    assert worldwide.location == "Worldwide"
    assert worldwide.worldwide is True
    assert worldwide.published_at == "2024-01-01"
    assert worldwide.description == "SQL and dashboards"

    assert mixed.location == "United States, Worldwide"
    assert mixed.worldwide is True

    with pytest.raises(SourceError):
        parse_himalayas_jobs({"jobs": None})


def test_parse_remoteok_jobs_skips_legal_notice():
    payload = [
        {"last_updated": "2026-12-29", "legal": "API terms..."},
        {
            "id": "1139558",
            "position": "Cloud Services Software Engineer",
            "company": "NVIDIA",
            "location": "Worldwide",
            "tags": ["devops", "python"],
            "description": "<p>Build clouds with Python.</p>",
            "apply_url": "https://remoteok.com/apply/1",
            "url": "https://remoteok.com/job/1",
            "epoch": "1704067200",
            "date": "2024-01-01T00:00:00+00:00",
        },
        {
            "id": "2",
            "position": "US Only Role",
            "company": "USCo",
            "location": "US Only",
            "tags": [],
            "description": "<p>Support customers.</p>",
            "url": "https://remoteok.com/job/2",
            "date": "2026-12-28T19:00:18+00:00",
        },
        {"id": "3", "position": "No Link", "company": "Skipped", "url": ""},
    ]
    jobs = parse_remoteok_jobs(payload)
    assert len(jobs) == 2

    first, second = jobs
    assert first.title == "Cloud Services Software Engineer"
    assert first.company == "NVIDIA"
    assert first.location == "Worldwide"
    assert first.worldwide is True
    assert first.remote is True
    assert first.tags == ["devops", "python"]
    assert first.url == "https://remoteok.com/apply/1"
    assert first.published_at == "2024-01-01"
    assert first.description == "Build clouds with Python."

    assert second.location == "US Only"
    assert second.worldwide is False
    assert second.published_at == "2026-12-28"

    with pytest.raises(SourceError):
        parse_remoteok_jobs({"unexpected": True})


def test_remoteok_repairs_double_encoded_utf8_and_mixed_text():
    # RemoteOK's API returns some descriptions as UTF-8 decoded as Latin-1
    # (for example "â\x80\x99" instead of "’") next to properly decoded symbols.
    payload = [
        {
            "id": "9",
            "position": "Senior Engineer â\x80\x93 Platform",
            "company": "CafÃ© Labs",
            "location": "Worldwide",
            "description": (
                "<p>Itâ\x80\x99s a great role â\x80\x94 build tools.Â\xa0"
                "Benefits: 40,000 â\x82\xac + • weekly lunch.</p>"
            ),
            "url": "https://remoteok.com/job/9",
            "date": "2026-12-29T00:00:00+00:00",
        },
        {
            "id": "10",
            "position": "Café • Data Analyst",
            "company": "Déjà Vu",
            "location": "Worldwide",
            "description": "<p>Normal Unicode: naïve résumé — 5★.</p>",
            "url": "https://remoteok.com/job/10",
        },
    ]
    jobs = parse_remoteok_jobs(payload)
    assert len(jobs) == 2

    repaired, untouched = jobs
    assert repaired.title == "Senior Engineer – Platform"
    assert repaired.company == "Café Labs"
    assert repaired.description == (
        "It’s a great role — build tools. Benefits: 40,000 € + • weekly lunch."
    )

    assert untouched.title == "Café • Data Analyst"
    assert untouched.company == "Déjà Vu"
    assert untouched.description == "Normal Unicode: naïve résumé — 5★."


def test_repair_mojibake_edge_cases():
    from jobfit.text import repair_mojibake

    assert repair_mojibake("") == ""
    assert repair_mojibake("plain ASCII text") == "plain ASCII text"
    assert repair_mojibake("Itâ€™s") == "It’s"
    assert repair_mojibake("naïve café résumé") == "naïve café résumé"
    assert repair_mojibake("à¤¹à¤¿à¤‚à¤¦à¥€") == "हिंदी"
    # Truncated or invalid sequences stay as-is rather than raising.
    assert repair_mojibake("broken â€") == "broken â€"
    assert repair_mojibake("C++ std::vector<int> & more") == "C++ std::vector<int> & more"


WWR_RSS = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:media="http://search.yahoo.com/mrss/">
  <channel>
    <title>We Work Remotely</title>
    <item>
      <title>Acme Corp: Junior ML Engineer</title>
      <region>Anywhere in the World</region>
      <category>Full-Stack Programming</category>
      <skills>Python, PyTorch, SQL</skills>
      <description><![CDATA[<p>Build <strong>models</strong> with Python.</p>]]></description>
      <link>https://weworkremotely.com/remote-jobs/acme-jr-ml?utm_source=feed</link>
      <guid>https://weworkremotely.com/remote-jobs/acme-jr-ml</guid>
      <pubDate>Tue, 01 Dec 2026 06:02:12 +0000</pubDate>
      <media:content url="https://example.com/logo.png" />
    </item>
    <item>
      <title>Standalone Role</title>
      <region>USA Only</region>
      <category>DevOps</category>
      <description>No company prefix, plain description.</description>
      <link>https://weworkremotely.com/remote-jobs/standalone</link>
      <guid>guid-2</guid>
      <pubDate>not a real date</pubDate>
    </item>
  </channel>
</rss>
"""


def test_parse_wwr_rss():
    jobs = parse_wwr_rss(WWR_RSS)
    assert len(jobs) == 2

    first, second = jobs
    assert first.title == "Junior ML Engineer"
    assert first.company == "Acme Corp"
    assert first.location == "Anywhere in the World"
    assert first.worldwide is True
    assert first.remote is True
    assert first.tags == ["Full-Stack Programming", "Python", "PyTorch", "SQL"]
    assert first.published_at == "2026-12-01"
    assert first.description == "Build models with Python."
    assert first.url == "https://weworkremotely.com/remote-jobs/acme-jr-ml?utm_source=feed"

    assert second.title == "Standalone Role"
    assert second.company == "Unknown company"
    assert second.location == "USA Only"
    assert second.worldwide is False
    assert second.published_at == ""
    assert second.description == "No company prefix, plain description."
    assert second.tags == ["DevOps"]

    # Bytes with a BOM are accepted too.
    assert len(parse_wwr_rss(("\ufeff" + WWR_RSS).encode("utf-8"))) == 2


def test_parse_wwr_rss_rejects_invalid_or_empty_feeds():
    with pytest.raises(SourceError):
        parse_wwr_rss("<rss><channel><item>")  # malformed XML
    with pytest.raises(SourceError):
        parse_wwr_rss("")
    with pytest.raises(SourceError):
        parse_wwr_rss(b"   ")


def test_parse_arbeitnow_jobs():
    payload = {
        "data": [
            {
                "slug": "sps-1",
                "company_name": "NOVAPAC",
                "title": "SPS Programmierer",
                "description": "<p>PLC and Python</p>",
                "remote": "False",
                "url": "https://www.arbeitnow.com/jobs/1",
                "tags": ["Automation Engineering"],
                "job_types": ["berufserfahren", "Full-time"],
                "location": "Wangen",
                "created_at": "1704067200",
            },
            {
                "slug": "dev-2",
                "company_name": "RemoteCo",
                "title": "Python Developer",
                "description": "<p>Remote role</p>",
                "remote": "True",
                "url": "https://www.arbeitnow.com/jobs/2",
                "tags": ["Python"],
                "job_types": [],
                "location": "Berlin",
                "created_at": 1704067200,
            },
            {"slug": "bad", "title": "No URL", "remote": True, "url": ""},
        ]
    }
    jobs = parse_arbeitnow_jobs(payload)
    assert len(jobs) == 2

    first, second = jobs
    assert first.company == "NOVAPAC"
    assert first.title == "SPS Programmierer"
    assert first.remote is False
    assert first.worldwide is False
    assert first.location == "Wangen"
    assert first.tags == ["Automation Engineering", "berufserfahren", "Full-time"]
    assert first.published_at == "2024-01-01"
    assert first.description == "PLC and Python"

    assert second.remote is True
    # A remote job in Berlin is still not "worldwide" — India location filtering
    # should not treat it as open to India.
    assert second.worldwide is False
    assert second.location == "Berlin"

    with pytest.raises(SourceError):
        parse_arbeitnow_jobs({"nope": []})


def test_parse_remotive_jobs():
    payload = {
        "0-legal-notice": "Please link back...",
        "jobs": [
            {
                "id": 2091220,
                "url": "https://remotive.com/remote-jobs/support/tier-3-2091220",
                "title": "Tier III Service Desk Engineer",
                "company_name": "Acme",
                "category": "Customer Support",
                "tags": ["windows", "python", "Python"],
                "job_type": "full_time",
                "publication_date": "2026-12-17T08:53:56",
                "candidate_required_location": "Worldwide",
                "description": "<p>Help desk with <b>Python</b> scripting.</p>",
            },
            {
                "id": 2,
                "url": "https://remotive.com/remote-jobs/ai/ml-intern-2",
                "title": "ML Intern",
                "company_name": "Beta",
                "category": "AI",
                "tags": ["pytorch"],
                "publication_date": "2026-12-01T00:00:00",
                "candidate_required_location": "India",
                "description": "Train models.",
            },
            {
                "id": 3,
                "url": "https://remotive.com/remote-jobs/ops/global-3",
                "title": "Global Ops",
                "company_name": "Gamma",
                "category": "",
                "tags": [],
                "publication_date": "",
                "candidate_required_location": "",
                "description": "Keep things running.",
            },
            {"id": 4, "title": "No URL", "company_name": "Skipped"},
        ],
    }
    jobs = parse_remotive_jobs(payload)
    assert len(jobs) == 3

    first, second, third = jobs
    assert first.location == "Worldwide"
    assert first.worldwide is True
    assert first.remote is True
    assert first.tags == ["windows", "python", "Customer Support"]
    assert first.published_at == "2026-12-17"
    assert first.description == "Help desk with Python scripting."

    assert second.location == "India"
    assert second.worldwide is False

    assert third.location == "Worldwide"
    assert third.worldwide is True

    with pytest.raises(SourceError):
        parse_remotive_jobs({"jobs": "not-a-list"})


# --------------------------------------------------------------------------------------
# Company career boards (ATS)
# --------------------------------------------------------------------------------------


def test_parse_greenhouse_jobs():
    payload = {
        "jobs": [
            {
                "id": 4970739101,
                "absolute_url": "https://job-boards.greenhouse.io/groww/jobs/4970739101",
                "title": "Data Analyst",
                "company_name": "Groww",
                "location": {"name": "Bengaluru-VTP, India"},
                "content": "<p>Analyze <strong>data</strong> with SQL &amp; Python.</p>",
                "first_published": "2026-09-14T03:49:28-04:00",
                "updated_at": "2026-12-16T11:10:34-05:00",
                "departments": [{"name": "Data"}, {"name": "Analytics"}, {"name": "data"}],
            },
            {
                "id": 2,
                "absolute_url": "https://job-boards.greenhouse.io/groww/jobs/2",
                "title": "ML Engineer",
                "location": {"name": "Remote, India"},
                "content": "<p>Remote ML role.</p>",
                "updated_at": "2026-12-16T11:10:34-05:00",
                "departments": [],
            },
            {
                "id": 3,
                "absolute_url": "https://job-boards.greenhouse.io/groww/jobs/3",
                "title": "Global ML Engineer",
                "location": {"name": "Remote"},
                "content": "<p>Global remote role.</p>",
                "departments": [],
            },
            {"id": 4, "title": "No URL", "location": {"name": "India"}},
        ]
    }
    jobs = parse_greenhouse_jobs(payload, "Greenhouse · Groww", company="Groww")
    assert len(jobs) == 3

    first, remote_india, global_remote = jobs
    assert first.company == "Groww"
    assert first.location == "Bengaluru-VTP, India"
    assert first.remote is False
    assert first.worldwide is False
    assert first.tags == ["Data", "Analytics"]
    assert first.published_at == "2026-09-14"  # first_published is preferred
    assert first.description == "Analyze data with SQL & Python."
    assert first.url == "https://job-boards.greenhouse.io/groww/jobs/4970739101"

    assert remote_india.location == "Remote, India"
    assert remote_india.remote is True
    assert remote_india.worldwide is False

    assert global_remote.location == "Remote"
    assert global_remote.remote is True
    assert global_remote.worldwide is True

    # Company falls back to payload company_name when not passed explicitly.
    fallback = parse_greenhouse_jobs({"jobs": [payload["jobs"][0]]}, "GH Test")
    assert fallback[0].company == "Groww"

    with pytest.raises(SourceError):
        parse_greenhouse_jobs({"jobs": "nope"}, "GH Test")


def test_parse_lever_jobs():
    payload = [
        {
            "id": "l1",
            "text": "Associate Data Scientist",
            "hostedUrl": "https://jobs.lever.co/meesho/l1",
            "applyUrl": "https://jobs.lever.co/meesho/l1/apply",
            "createdAt": 1757916149833,
            "country": "IN",
            "workplaceType": "onsite",
            "categories": {
                "location": "Bangalore, Karnataka",
                "allLocations": ["Bangalore, Karnataka"],
                "team": "Data",
                "commitment": "Full Time Employee",
            },
            "descriptionPlain": "About the role",
            "lists": [{"text": "Requirements", "content": "<li>Python</li><li>SQL</li>"}],
            "additionalPlain": "Benefits",
        },
        {
            "id": "l2",
            "text": "ML Engineer (Remote India)",
            "hostedUrl": "https://jobs.lever.co/meesho/l2",
            "createdAt": 1757916149833,
            "country": "IN",
            "workplaceType": "remote",
            "categories": {"location": "Remote", "allLocations": ["Remote"]},
        },
        {
            "id": "l3",
            "text": "US East Coast Engineer",
            "hostedUrl": "https://jobs.lever.co/meesho/l3",
            "country": "US",
            "workplaceType": "remote",
            "categories": {"location": "East Coast", "allLocations": ["East Coast"]},
        },
        {
            "id": "l4",
            "text": "US Remote Engineer",
            "hostedUrl": "https://jobs.lever.co/meesho/l4",
            "country": "US",
            "workplaceType": "remote",
            "categories": {"location": "Remote", "allLocations": ["Remote"]},
        },
        {
            "id": "l5",
            "text": "Multiple Locations Role",
            "hostedUrl": "https://jobs.lever.co/meesho/l5",
            "country": "IN",
            "workplaceType": "onsite",
            "categories": {"location": "Multiple", "allLocations": ["Multiple"]},
        },
        {
            "id": "l6",
            "text": "State Only Role",
            "hostedUrl": "https://jobs.lever.co/meesho/l6",
            "country": "IN",
            "workplaceType": "hybrid",
            "categories": {"location": "Tamil Nadu", "allLocations": ["Tamil Nadu"]},
        },
        {
            "id": "l7",
            "text": "Unspecified Remote",
            "hostedUrl": "https://jobs.lever.co/meesho/l7",
            "workplaceType": "remote",
            "categories": {"location": "", "allLocations": []},
        },
        {
            "id": "l8",
            "text": "C++ Template Role",
            "hostedUrl": "https://jobs.lever.co/meesho/l8",
            "country": "IN",
            "workplaceType": "onsite",
            "categories": {"location": "Pune", "allLocations": ["Pune", "Pune"]},
            "descriptionPlain": "Use std::vector<int> in daily work",
            "lists": [],
        },
        {
            "id": "l10",
            "text": "Plain Entities Role",
            "hostedUrl": "https://jobs.lever.co/meesho/l10",
            "country": "IN",
            "workplaceType": "onsite",
            "categories": {"location": "Pune"},
            "descriptionPlain": "Work on R&amp;D with C++ &amp; Python &#39;daily&#39;.",
        },
        {
            "id": "l11",
            "text": "HTML Fallback Role",
            "hostedUrl": "https://jobs.lever.co/meesho/l11",
            "country": "IN",
            "workplaceType": "onsite",
            "categories": {"location": "Noida"},
            "descriptionPlain": "",
            "openingPlain": "",
            "lists": [],
            "description": "<div><p>Payments <b>risk</b> analytics.</p><ul><li>SQL</li></ul></div>",
        },
        {"id": "l9", "text": "No URL", "categories": {"location": "India"}},
    ]
    jobs = parse_lever_jobs(payload, "Lever · Meesho", company="Meesho")
    assert len(jobs) == 10

    first = jobs[0]
    assert first.company == "Meesho"
    assert first.location == "Bangalore, Karnataka"
    assert first.remote is False
    assert first.worldwide is False
    assert first.url == "https://jobs.lever.co/meesho/l1/apply"
    assert first.tags == ["Data", "Full Time Employee"]
    assert first.published_at == "2025-09-15"
    for part in ("About the role", "Requirements", "Python", "SQL", "Benefits"):
        assert part in first.description
    assert "<li>" not in first.description

    assert jobs[1].location == "Remote, India"
    assert jobs[1].remote is True
    assert jobs[1].worldwide is False

    assert jobs[2].location == "East Coast"
    assert jobs[2].remote is True
    assert jobs[2].worldwide is False

    assert jobs[3].location == "Remote, United States"
    assert jobs[3].remote is True
    assert jobs[3].worldwide is False

    assert jobs[4].location == "Multiple locations, India"
    assert jobs[5].location == "Tamil Nadu"  # already recognized as India via state
    assert jobs[5].remote is False

    assert jobs[6].location == "Remote"
    assert jobs[6].remote is True
    assert jobs[6].worldwide is True

    assert jobs[7].location == "Pune"
    assert "std::vector<int>" in jobs[7].description

    assert jobs[8].description == "Work on R&D with C++ & Python 'daily'."
    assert jobs[8].location == "Pune"

    # Lever only populated the HTML description for this posting.
    assert jobs[9].description == "Payments risk analytics. • SQL"
    assert jobs[9].location == "Noida"

    with pytest.raises(SourceError):
        parse_lever_jobs({"ok": False}, "Lever · Test")


def test_parse_ashby_jobs():
    payload = {
        "jobs": [
            {
                "id": "a1",
                "title": "AI Engineer",
                "location": "India",
                "secondaryLocations": [{"location": "Bengaluru"}],
                "isRemote": True,
                "workplaceType": "Remote",
                "publishedAt": "2026-12-14T16:15:23.019+00:00",
                "descriptionPlain": "Build AI agents with Python.",
                "descriptionHtml": "<p>ignored</p>",
                "employmentType": "FullTime",
                "department": "AI",
                "team": "Research",
                "jobUrl": "https://jobs.ashbyhq.com/sarvam/a1",
                "applyUrl": "https://jobs.ashbyhq.com/sarvam/a1/apply",
                "isListed": True,
            },
            {
                "id": "a2",
                "title": "Global Remote Role",
                "location": "Remote",
                "secondaryLocations": [],
                "isRemote": True,
                "workplaceType": "Remote",
                "descriptionPlain": "Work from anywhere.",
                "jobUrl": "https://jobs.ashbyhq.com/sarvam/a2",
            },
            {
                "id": "a3",
                "title": "US Remote Role",
                "location": "Remote",
                "secondaryLocations": [{"location": "United States"}],
                "isRemote": True,
                "workplaceType": "Remote",
                "descriptionPlain": "US only.",
                "jobUrl": "https://jobs.ashbyhq.com/sarvam/a3",
            },
            {
                "id": "a4",
                "title": "Unlisted Role",
                "location": "India",
                "isListed": False,
                "jobUrl": "https://jobs.ashbyhq.com/sarvam/a4",
            },
            {
                "id": "a5",
                "title": "Onsite Researcher",
                "location": "Bengaluru",
                "secondaryLocations": [],
                "isRemote": False,
                "workplaceType": "OnSite",
                "descriptionHtml": "<p>Research <b>LLMs</b>.</p>",
                "jobUrl": "https://jobs.ashbyhq.com/sarvam/a5",
            },
            {"id": "a6", "title": "No URL", "location": "India"},
        ]
    }
    jobs = parse_ashby_jobs(payload, "Ashby · Sarvam AI", company="Sarvam AI")
    assert len(jobs) == 4

    first, global_remote, us_remote, onsite = jobs
    assert first.company == "Sarvam AI"
    assert first.location == "India; Bengaluru"
    assert first.remote is True
    assert first.worldwide is False
    assert first.tags == ["AI", "Research", "FullTime"]
    assert first.published_at == "2026-12-14"
    assert first.description == "Build AI agents with Python."
    assert first.url == "https://jobs.ashbyhq.com/sarvam/a1/apply"

    assert global_remote.location == "Remote"
    assert global_remote.remote is True
    assert global_remote.worldwide is True

    assert us_remote.location == "Remote; United States"
    assert us_remote.remote is True
    assert us_remote.worldwide is False

    assert onsite.location == "Bengaluru"
    assert onsite.remote is False
    assert onsite.worldwide is False
    assert onsite.description == "Research LLMs."

    with pytest.raises(SourceError):
        parse_ashby_jobs({"jobs": 5}, "Ashby · Test")


def test_india_relevance_filter_keeps_india_and_worldwide_only():
    jobs = [
        make_job("A", location="Bengaluru, India", worldwide=False),
        make_job("A", location="Tamil Nadu", worldwide=False),
        make_job("A", location="Remote, India", worldwide=False),
        make_job("A", location="Worldwide", worldwide=True),
        make_job("A", location="Remote", worldwide=True),
        make_job("A", location="Berlin, Germany", worldwide=False),
        make_job("A", location="Indiana, USA", worldwide=False),
        make_job("A", location="Remote, United States", worldwide=False),
    ]
    kept = _filter_india_relevant(jobs)
    assert [job.location for job in kept] == [
        "Bengaluru, India",
        "Tamil Nadu",
        "Remote, India",
        "Worldwide",
        "Remote",
    ]


# --------------------------------------------------------------------------------------
# Workable (official jobs.md feeds)
# --------------------------------------------------------------------------------------

WORKABLE_TABLE = """# Acme — All Open Positions

> Last updated: 2026-12-31

| Title | Department | Location | Type | Salary | Posted | Details |
|-------|-----------|----------|------|--------|--------|---------|
| ML Engineer | AI & Data | Bengaluru, India (Hybrid) | Full-time | — | 2026-12-18 | [View](https://apply.workable.com/acme/jobs/view/ABC123.md) |
| Data Analyst | Analytics | India (Remote) | — | ₹12–18 LPA | 2026-12-10 | [View](https://apply.workable.com/acme/jobs/view/DEF456.md) |
"""

WORKABLE_DETAIL = """# ML Engineer

> Acme · Bengaluru, India (Hybrid) · Full-time · Posted 2026-12-18

**Workplace:** hybrid

**Department:** AI & Data

**Salary:** ₹12–18 LPA

## Description

**About the role**
Build *models* with [Python](https://python.org) &amp; SQL.

![team](https://cdn.example.com/team.png)

## Requirements

- 0–2 years with **Python**, SQL
- [Portfolio](https://example.com/me)

## Benefits

- Health cover

## Apply

[Apply at Acme](https://apply.workable.com/acme/j/ABC123/apply)

---
Powered by [Workable](https://www.workable.com)
"""


def test_parse_workable_jobs_table_reads_rows_and_tolerates_empty_boards():
    rows = parse_workable_jobs_table(WORKABLE_TABLE, token="acme")
    assert [row["code"] for row in rows] == ["ABC123", "DEF456"]
    first, second = rows
    assert first == {
        "code": "ABC123",
        "title": "ML Engineer",
        "department": "AI & Data",
        "location": "Bengaluru, India (Hybrid)",
        "employment_type": "Full-time",
        "salary": "",
        "posted": "2026-12-18",
        "url": "https://apply.workable.com/acme/j/ABC123/",
    }
    assert second["location"] == "India (Remote)"
    assert second["employment_type"] == ""  # placeholder dash dropped
    assert second["salary"] == "₹12–18 LPA"
    assert second["url"] == "https://apply.workable.com/acme/j/DEF456/"

    empty_board = (
        "# Acme — All Open Positions\n\n> Last updated: 2026-12-31\n\n"
        "| Title | Department | Location | Type | Salary | Posted | Details |\n"
        "|-------|-----------|----------|------|--------|--------|---------|\n"
    )
    assert parse_workable_jobs_table(empty_board, token="acme") == []

    with pytest.raises(SourceError):
        parse_workable_jobs_table("<html>not a markdown table</html>")
    with pytest.raises(SourceError):
        parse_workable_jobs_table("")


def test_parse_workable_job_detail_extracts_sections_and_apply_link():
    detail = parse_workable_job_detail(WORKABLE_DETAIL)
    assert detail["title"] == "ML Engineer"
    assert detail["company"] == "Acme"
    assert detail["location"] == "Bengaluru, India (Hybrid)"
    assert detail["employment_type"] == "Full-time"
    assert detail["posted"] == "2026-12-18"
    assert detail["workplace"] == "hybrid"
    assert detail["department"] == "AI & Data"
    assert detail["salary"] == "₹12–18 LPA"
    assert detail["apply_url"] == "https://apply.workable.com/acme/j/ABC123/apply"

    description = detail["description"]
    assert "About the role" in description
    assert "Build models with Python &amp; SQL." in description  # entities unescaped by _make_job
    assert "Requirements" in description and "Benefits" in description  # extra sections kept
    assert "Health cover" in description
    assert "Apply at Acme" not in description
    assert "Powered by" not in description
    assert "https://cdn.example.com/team.png" not in description
    assert "team" in description  # image alt text survives
    assert "**" not in description and "[Python]" not in description


def test_parse_workable_job_detail_starts_at_first_content_section():
    markdown = """# Apprentice - Clinical Informatics

> Innovaccer Analytics · Noida, India · — · Posted 2026-11-18

**Workplace:** on_site

**Department:** Analytics

## Requirements

Great apprenticeship for clinical data.

## Apply

[Apply at Innovaccer Analytics](https://apply.workable.com/innovaccer-analytics/j/6764C524ED/apply)
"""
    detail = parse_workable_job_detail(markdown)
    assert detail["employment_type"] == ""  # placeholder dash dropped
    assert detail["workplace"] == "on_site"
    assert detail["description"].startswith("Requirements")
    assert "Great apprenticeship for clinical data." in detail["description"]
    assert detail["apply_url"].endswith("/6764C524ED/apply")

    no_apply = parse_workable_job_detail(
        "# Role\n\n> Acme · Remote · Full-time · Posted 2026-12-01\n\n"
        "**Workplace:** remote\n\n## Description\n\nOwn the pipeline.\n\n"
        "---\nPowered by [Workable](https://www.workable.com)\n"
    )
    assert no_apply["apply_url"] == ""
    assert no_apply["description"] == "Own the pipeline."
    assert no_apply["workplace"] == "remote"

    empty = parse_workable_job_detail("")
    assert empty["title"] == "" and empty["description"] == "" and empty["apply_url"] == ""


def test_parse_workable_jobs_merges_details_and_strips_location_hints():
    rows = parse_workable_jobs_table(WORKABLE_TABLE, token="acme")
    rows += [
        {
            "code": "GHI789",
            "title": "Data Intern",
            "department": "—",
            "location": "Bengaluru, India (On-site)",
            "employment_type": "",
            "salary": "",
            "posted": "2026-12-05",
            "url": "https://apply.workable.com/acme/j/GHI789/",
        },
        {
            "code": "JKL000",
            "title": "Remote Contract Recruiter",
            "department": "People",
            "location": "Philippines (Remote)",
            "employment_type": "Contract",
            "salary": "",
            "posted": "2026-12-02",
            "url": "https://apply.workable.com/acme/j/JKL000/",
        },
        {
            "code": "RMT001",
            "title": "AI Trainer",
            "department": "Ops",
            "location": "Anywhere (Remote)",
            "employment_type": "",
            "salary": "",
            "posted": "2026-12-01",
            "url": "https://apply.workable.com/acme/j/RMT001/",
        },
    ]
    details = {
        "ABC123": WORKABLE_DETAIL,
        "DEF456": (
            "# Data Analyst\n\n> Acme · India · Full-time · Posted 2026-12-10\n\n"
            "**Workplace:** remote\n\n## Requirements\n\nSQL and dashboards.\n"
        ),
    }
    jobs = parse_workable_jobs(rows, details, source="Workable · Acme", company="Acme", token="acme")
    assert len(jobs) == 5
    by_title = {job.title: job for job in jobs}

    engineer = by_title["ML Engineer"]
    assert engineer.source == "Workable · Acme"
    assert engineer.company == "Acme"
    assert engineer.location == "Bengaluru, India"
    assert engineer.remote is False and engineer.worldwide is False
    assert engineer.tags == ["AI & Data", "Full-time"]
    assert engineer.published_at == "2026-12-18"
    assert engineer.url == "https://apply.workable.com/acme/j/ABC123/apply"
    assert "Requirements" in engineer.description and "Benefits" in engineer.description
    assert "Python & SQL." in engineer.description
    assert "Apply at Acme" not in engineer.description and "**" not in engineer.description

    analyst = by_title["Data Analyst"]
    assert analyst.location == "India"
    assert analyst.remote is True and analyst.worldwide is False
    assert analyst.description == "Requirements SQL and dashboards."
    assert analyst.url == "https://apply.workable.com/acme/j/DEF456/"  # canonical fallback
    assert analyst.tags == ["Analytics", "Full-time"]
    assert analyst.published_at == "2026-12-10"

    intern = by_title["Data Intern"]
    assert intern.description == ""
    assert intern.location == "Bengaluru, India"
    assert intern.remote is False
    assert intern.tags == []  # placeholder dash never becomes a tag
    assert intern.url == "https://apply.workable.com/acme/j/GHI789/"

    recruiter = by_title["Remote Contract Recruiter"]
    assert recruiter.location == "Philippines"
    assert recruiter.remote is True and recruiter.worldwide is False
    assert recruiter.tags == ["People", "Contract"]

    trainer = by_title["AI Trainer"]
    assert trainer.location == "Anywhere"
    assert trainer.remote is True and trainer.worldwide is True

    assert len({job.id for job in jobs}) == 5


class _FakeResponse:
    def __init__(self, text):
        self.text = text


def test_fetch_workable_uses_india_filter_and_keeps_rows_when_detail_fails(monkeypatch):
    spec = sources.SOURCES_BY_KEY["Workable · Innovaccer"]
    list_md = WORKABLE_TABLE + (
        "| Data Intern | — | Bengaluru, India (On-site) | — | — | 2026-12-05 | "
        "[View](https://apply.workable.com/acme/jobs/view/GHI789.md) |\n"
        "| Remote Contract Recruiter | People | Philippines (Remote) | Contract | — | 2026-12-02 | "
        "[View](https://apply.workable.com/acme/jobs/view/JKL000.md) |\n"
        "| AI Trainer | Ops | Anywhere (Remote) | — | — | 2026-12-01 | "
        "[View](https://apply.workable.com/acme/jobs/view/RMT001.md) |\n"
    )
    calls = []

    def fake_get(session, url, *, params=None, timeout=None, attempts=2):
        calls.append((url, params))
        if url == "https://apply.workable.com/innovaccer-analytics/jobs.md":
            return _FakeResponse(list_md)
        if url.endswith("/jobs/view/ABC123.md"):
            return _FakeResponse(WORKABLE_DETAIL.replace("/acme/", "/innovaccer-analytics/"))
        if url.endswith("/jobs/view/DEF456.md"):
            raise SourceError("HTTP 503")
        return _FakeResponse("")  # empty detail → list-row fallback

    monkeypatch.setattr(sources, "_get", fake_get)
    jobs = sources._fetch_workable(spec, sources.DEFAULT_TIMEOUT)

    titles = [job.title for job in jobs]
    assert "ML Engineer" in titles and "Data Analyst" in titles
    assert "Data Intern" in titles and "AI Trainer" in titles
    assert "Remote Contract Recruiter" not in titles  # Philippines-only role filtered out
    assert calls[0] == (
        "https://apply.workable.com/innovaccer-analytics/jobs.md",
        {"location[0][country]": "India"},
    )
    detail_urls = [url for url, _ in calls[1:]]
    assert len(detail_urls) == 5
    assert "https://apply.workable.com/innovaccer-analytics/jobs/view/ABC123.md" in detail_urls

    by_title = {job.title: job for job in jobs}
    assert by_title["ML Engineer"].source == spec.key
    assert by_title["ML Engineer"].company == "Innovaccer"
    assert by_title["ML Engineer"].url == "https://apply.workable.com/innovaccer-analytics/j/ABC123/apply"
    assert by_title["Data Analyst"].description == ""  # failed detail tolerated
    assert by_title["Data Analyst"].url == "https://apply.workable.com/innovaccer-analytics/j/DEF456/"


# --------------------------------------------------------------------------------------
# SmartRecruiters (public postings API)
# --------------------------------------------------------------------------------------


def _sr_item(posting_id, name, released, location, **extra):
    item = {
        "id": posting_id,
        "name": name,
        "releasedDate": released,
        "location": location,
        "department": {},
        "function": {},
        "typeOfEmployment": {"id": "full-time", "label": "Full-time"},
        "experienceLevel": {"id": "mid", "label": "Mid"},
        "company": {"identifier": "acme", "name": "Acme"},
    }
    item.update(extra)
    return item


def test_smartrecruiters_location_and_relevance_helpers():
    india = _sr_item(
        "1",
        "Engineer",
        "2026-12-24T06:31:00.000Z",
        {"city": "Gurgaon", "region": "", "country": "in", "remote": False, "hybrid": False, "fullLocation": "Gurgaon, , India"},
    )
    assert smartrecruiters_location(india) == ("Gurgaon, India", False, False)
    assert smartrecruiters_item_relevant(india) is True

    merged = smartrecruiters_location(
        india, {"location": {"city": "Gurgaon", "region": "Haryana", "country": "in", "remote": False, "hybrid": True}}
    )
    assert merged == ("Gurgaon, Haryana, India", False, False)

    remote_india = _sr_item(
        "2",
        "Engineer",
        "2026-12-24T06:31:00.000Z",
        {"city": "Bengaluru", "region": "Karnataka", "country": "in", "remote": True, "hybrid": False, "fullLocation": "Bengaluru, , India"},
    )
    assert smartrecruiters_location(remote_india) == ("Bengaluru, Karnataka, India", True, False)
    # A hybrid role is not treated as remote even when the source flags remote=true.
    assert smartrecruiters_location(remote_india, {"location": {"hybrid": True}}) == (
        "Bengaluru, Karnataka, India",
        False,
        False,
    )
    assert smartrecruiters_item_relevant(remote_india) is True

    anywhere = _sr_item(
        "3",
        "Engineer",
        "2026-12-24T06:31:00.000Z",
        {"city": "", "region": "", "country": "", "remote": True, "hybrid": False, "fullLocation": "Remote"},
    )
    assert smartrecruiters_location(anywhere) == ("Remote", True, True)
    assert smartrecruiters_item_relevant(anywhere) is True

    canada = _sr_item(
        "4",
        "Engineer",
        "2026-12-24T06:31:00.000Z",
        {"city": "Toronto", "region": "Ontario", "country": "ca", "remote": True, "hybrid": False, "fullLocation": "Toronto, , Canada"},
    )
    assert smartrecruiters_location(canada) == ("Toronto, Ontario, Canada", True, False)
    assert smartrecruiters_item_relevant(canada) is False
    assert smartrecruiters_item_relevant("not a dict") is False

    full_only = _sr_item(
        "5",
        "Engineer",
        "2026-12-24T06:31:00.000Z",
        {"city": "", "region": "", "country": "", "remote": False, "hybrid": False, "fullLocation": "Bengaluru, , India"},
    )
    assert smartrecruiters_location(full_only) == ("Bengaluru, India", False, False)
    assert smartrecruiters_item_relevant(full_only) is True


SR_DETAIL = {
    "id": "744000168853789",
    "active": True,
    "postingUrl": "https://jobs.smartrecruiters.com/ixigo/744000168853789-growth-engineer-full-stack-",
    "location": {"city": "Gurgaon", "region": "Haryana", "country": "in", "remote": False, "hybrid": True},
    "jobAd": {
        "sections": {
            "companyDescription": {"title": "Company Description", "text": "<p>Travel tech.</p>"},
            "jobDescription": {
                "title": "Job Description",
                "text": "<p>Build <strong>full-stack</strong> features with Python &amp; SQL.</p>",
            },
            "qualifications": {"title": "Qualifications", "text": "<ul><li>0-2 years</li></ul>"},
            "additionalInformation": {"title": "", "text": ""},
        }
    },
}


def test_parse_smartrecruiters_jobs_merges_details_and_skips_inactive():
    payload = {
        "offset": 0,
        "limit": 100,
        "totalFound": 4,
        "content": [
            _sr_item(
                "744000168853789",
                "Growth Engineer (Full stack)",
                "2026-12-24T06:31:00.000Z",
                {"city": "Gurgaon", "region": "", "country": "in", "remote": False, "hybrid": False, "fullLocation": "Gurgaon, , India"},
                department={"id": "eng", "label": "Engineering"},
                function={"id": "eng", "label": "Engineering"},
                typeOfEmployment={"id": "full-time", "label": "Full-time"},
                experienceLevel={"id": "entry", "label": "Entry"},
            ),
            _sr_item(
                "2",
                "ML Intern",
                "2026-12-20T10:00:00.000Z",
                {"city": "Bengaluru", "region": "Karnataka", "country": "in", "remote": True, "hybrid": False, "fullLocation": "Bengaluru, , India"},
                department={},
                function={"id": "data", "label": "Data & Analytics"},
                typeOfEmployment={"id": "intern", "label": "Internship"},
                experienceLevel={"id": "entry", "label": "Entry"},
            ),
            _sr_item(
                "3",
                "Closed Role",
                "2026-12-19T10:00:00.000Z",
                {"city": "Pune", "region": "Maharashtra", "country": "in", "remote": False, "hybrid": False, "fullLocation": "Pune, , India"},
            ),
            "not-a-posting",
        ],
    }
    details = {"744000168853789": SR_DETAIL, "2": {}, "3": {"id": "3", "active": False}}
    jobs = parse_smartrecruiters_jobs(
        payload, source="SmartRecruiters · ixigo", company="ixigo", details=details, token="ixigo"
    )
    assert len(jobs) == 2
    growth, intern = jobs

    assert growth.title == "Growth Engineer (Full stack)"
    assert growth.company == "ixigo"
    assert growth.location == "Gurgaon, Haryana, India"  # detail fills in the region
    assert growth.remote is False and growth.worldwide is False
    assert growth.url == "https://jobs.smartrecruiters.com/ixigo/744000168853789-growth-engineer-full-stack-"
    assert growth.published_at == "2026-12-24"
    assert growth.tags == ["Engineering", "Full-time"]  # experienceLevel is not a tag
    assert "<" not in growth.description
    assert (
        growth.description.index("Job Description")
        < growth.description.index("Qualifications")
        < growth.description.index("Company Description")
    )
    assert "Build full-stack features with Python & SQL." in growth.description
    assert "0-2 years" in growth.description and "Travel tech." in growth.description

    assert intern.title == "ML Intern"
    assert intern.company == "ixigo"
    assert intern.location == "Bengaluru, Karnataka, India"
    assert intern.remote is True and intern.worldwide is False
    assert intern.url == "https://jobs.smartrecruiters.com/ixigo/2"  # fallback when detail is missing
    assert intern.description == ""
    assert intern.tags == ["Data & Analytics", "Internship"]
    assert intern.published_at == "2026-12-20"

    listed = parse_smartrecruiters_jobs(payload["content"], source="S", company="ixigo", token="ixigo")
    assert [job.title for job in listed] == ["Growth Engineer (Full stack)", "ML Intern", "Closed Role"]
    assert listed[2].description == ""

    with pytest.raises(SourceError):
        parse_smartrecruiters_jobs({"content": "nope"})
    with pytest.raises(SourceError):
        parse_smartrecruiters_jobs("nope")


def _sr_summary(posting_id, name, released, *, country="in", city="Bengaluru", remote=False, full=None):
    return {
        "id": posting_id,
        "name": name,
        "releasedDate": released,
        "location": {
            "city": city,
            "region": "",
            "country": country,
            "remote": remote,
            "hybrid": False,
            "fullLocation": full or f"{city}, , {country}",
        },
        "department": {},
        "function": {"id": "eng", "label": "Engineering"},
        "typeOfEmployment": {"id": "full-time", "label": "Full-time"},
        "experienceLevel": {"id": "mid", "label": "Mid"},
    }


def test_fetch_smartrecruiters_pages_newest_india_first_and_caps_details(monkeypatch):
    spec = SourceSpec(
        "SmartRecruiters · TestCo",
        "smartrecruiters",
        INDIA_GROUP,
        company="TestCo",
        token="TestCo",
        homepage="https://example.com/careers",
    )
    monkeypatch.setattr(sources, "SMARTRECRUITERS_PAGE_SIZE", 2)
    monkeypatch.setattr(sources, "SMARTRECRUITERS_MAX_PAGES", 4)
    monkeypatch.setattr(sources, "SMARTRECRUITERS_MAX_DETAILS", 2)

    pages = {
        0: {
            "totalFound": 5,
            "content": [
                _sr_summary("A", "Old India Role", "2026-12-01T00:00:00.000Z"),
                _sr_summary(
                    "B",
                    "US Role",
                    "2026-12-30T00:00:00.000Z",
                    country="us",
                    city="Austin",
                    full="Austin, , United States",
                ),
            ],
        },
        2: {
            "totalFound": 5,
            "content": [
                _sr_summary("C", "Newest India Role", "2026-12-05T00:00:00.000Z", remote=True),
                _sr_summary(
                    "D", "Worldwide Role", "2026-12-03T00:00:00.000Z", country="", city="", remote=True, full="Remote"
                ),
            ],
        },
        4: {
            "totalFound": 5,
            "content": [_sr_summary("E", "Middle India Role", "2026-12-04T00:00:00.000Z", city="Pune")],
        },
    }
    details_by_id = {
        "C": {
            "id": "C",
            "active": True,
            "postingUrl": "https://jobs.smartrecruiters.com/TestCo/C-newest-india-role",
            "jobAd": {"sections": {"jobDescription": {"title": "Job Description", "text": "<p>Own the ML platform.</p>"}}},
        }
    }
    list_calls = []
    detail_calls = []

    def fake_get_json(session, url, *, params=None, timeout=None):
        if url == "https://api.smartrecruiters.com/v1/companies/TestCo/postings":
            list_calls.append(dict(params))
            return pages[params["offset"]]
        detail_calls.append(url)
        if url.endswith("/E"):
            raise SourceError("HTTP 404")
        return details_by_id[url.rsplit("/", 1)[-1]]

    monkeypatch.setattr(sources, "_get_json", fake_get_json)
    jobs = sources._fetch_smartrecruiters(spec, sources.DEFAULT_TIMEOUT)

    assert [call["offset"] for call in list_calls] == [0, 2, 4]
    assert all(call["limit"] == 2 for call in list_calls)
    assert detail_calls == [
        "https://api.smartrecruiters.com/v1/companies/TestCo/postings/C",
        "https://api.smartrecruiters.com/v1/companies/TestCo/postings/E",
    ]
    assert sorted(job.title for job in jobs) == ["Middle India Role", "Newest India Role"]
    by_title = {job.title: job for job in jobs}
    newest = by_title["Newest India Role"]
    assert newest.description == "Job Description Own the ML platform."
    assert newest.url == "https://jobs.smartrecruiters.com/TestCo/C-newest-india-role"
    assert newest.source == spec.key and newest.company == "TestCo"
    middle = by_title["Middle India Role"]
    assert middle.description == ""  # failed detail → list metadata fallback
    assert middle.url == "https://jobs.smartrecruiters.com/TestCo/E"


def test_fetch_smartrecruiters_stops_at_total_found(monkeypatch):
    spec = SourceSpec(
        "SmartRecruiters · Two",
        "smartrecruiters",
        INDIA_GROUP,
        company="Two",
        token="Two",
        homepage="https://example.com",
    )
    monkeypatch.setattr(sources, "SMARTRECRUITERS_PAGE_SIZE", 2)
    list_calls = []

    def fake_get_json(session, url, *, params=None, timeout=None):
        if url.endswith("/postings"):
            list_calls.append(dict(params))
            return {
                "totalFound": 2,
                "content": [
                    _sr_summary("X1", "First Role", "2026-12-02T00:00:00.000Z"),
                    _sr_summary("X2", "Second Role", "2026-12-01T00:00:00.000Z"),
                ],
            }
        return {"id": "X", "active": True, "jobAd": {"sections": {}}}

    monkeypatch.setattr(sources, "_get_json", fake_get_json)
    jobs = sources._fetch_smartrecruiters(spec, sources.DEFAULT_TIMEOUT)
    assert [job.title for job in jobs] == ["First Role", "Second Role"]
    assert [call["offset"] for call in list_calls] == [0]


# --------------------------------------------------------------------------------------
# Fetch wrappers and error isolation
# --------------------------------------------------------------------------------------


def test_fetch_source_isolates_errors_and_stamps_fetched_at(monkeypatch):
    good = SourceSpec("Test Good", "test-platform", GLOBAL_GROUP)
    bad = SourceSpec("Test Bad", "test-platform", GLOBAL_GROUP)
    unknown = SourceSpec("Test Unknown", "does-not-exist", GLOBAL_GROUP)

    sample = make_job("Test Good", url="https://example.com/a", fetched_at="")

    def fake_fetcher(spec, timeout, context=None):
        if spec.key == "Test Bad":
            raise SourceError("HTTP 503")
        return [sample, sample]

    monkeypatch.setitem(sources._FETCHERS, "test-platform", fake_fetcher)

    good_result = fetch_source(good)
    assert good_result.ok is True
    assert good_result.error == ""
    assert len(good_result.jobs) == 1  # deduped
    assert good_result.jobs[0].fetched_at.endswith("Z")
    assert good_result.elapsed >= 0

    bad_result = fetch_source(bad)
    assert bad_result.ok is False
    assert bad_result.error == "HTTP 503"
    assert bad_result.jobs == []

    unknown_result = fetch_source(unknown)
    assert unknown_result.ok is False
    assert "unsupported platform" in unknown_result.error


def test_fetch_sources_handles_empty_and_deduplicates_specs(monkeypatch):
    assert fetch_sources([]) == []

    calls = []
    spec_a = SourceSpec("A", "test-platform", GLOBAL_GROUP)
    spec_b = SourceSpec("B", "test-platform", GLOBAL_GROUP)

    def fake_fetcher(spec, timeout, context=None):
        calls.append(spec.key)
        return [make_job(spec.key, url=f"https://example.com/{spec.key}")]

    monkeypatch.setitem(sources._FETCHERS, "test-platform", fake_fetcher)
    results = fetch_sources([spec_a, spec_b, spec_a], max_workers=2)
    assert [result.source for result in results] == ["A", "B"]
    assert all(result.ok for result in results)
    assert sorted(calls) == ["A", "B"]


# --------------------------------------------------------------------------------------
# Optional keyed sources: Adzuna India and Jooble India
# --------------------------------------------------------------------------------------


def test_date_only_handles_dotnet_fractional_seconds():
    assert date_only("2023-09-15T12:55:35.3870000") == "2023-09-15"
    assert date_only("2023-09-15T12:55:35.3870000Z") == "2023-09-15"
    assert date_only("2026-12-30T23:59:59.1234567+05:30") == "2026-12-30"


def test_build_fetch_context_dedupes_caps_and_cleans():
    context = sources.build_fetch_context(
        [" Machine Learning ", "Data Science", "Machine Learning", "", "SWE", "Data Analyst", "Extra"],
        "  Bengaluru  ",
    )
    assert context.role_queries == ("Machine Learning", "Data Science", "SWE", "Data Analyst")
    assert context.location == "Bengaluru"
    assert sources.build_fetch_context([], None) == sources.FetchContext()
    assert sources.build_fetch_context(["ML"], "Remote") == sources.FetchContext(
        role_queries=("ML",), location="Remote"
    )


def test_parse_adzuna_jobs_normalizes_fields_and_attribution():
    payload = {
        "count": 2,
        "results": [
            {
                "id": "123",
                "title": "Data Scientist",
                "company": {"display_name": "Acme Analytics"},
                "location": {
                    "display_name": "Bengaluru, Karnataka",
                    "area": ["IN", "Karnataka", "Bengaluru"],
                },
                "description": "Build models &amp; dashboards with Python.",
                "redirect_url": "https://www.adzuna.in/land/ad/123?se=xyz",
                "created": "2026-12-30T10:15:00Z",
                "category": {"label": "Data Science Jobs"},
                "contract_type": "permanent",
                "contract_time": "full_time",
            },
            {
                "id": "124",
                "title": "Remote ML Engineer",
                "company": "Beta Labs",
                "location": {"display_name": "Remote"},
                "description": "Train models.",
                "redirect_url": "https://www.adzuna.in/land/ad/124",
                "created": "2026-12-29T08:00:00Z",
                "category": {"label": "IT Jobs"},
            },
            {"id": "no-title", "redirect_url": "https://www.adzuna.in/land/ad/999"},
            {"id": "no-url", "title": "No Link"},
            "not-a-dict",
        ],
    }
    jobs = sources.parse_adzuna_jobs(payload, source="Adzuna · India")
    assert [job.title for job in jobs] == ["Data Scientist", "Remote ML Engineer"]
    first = jobs[0]
    assert first.source == "Adzuna · India"
    assert first.company == "Acme Analytics"
    assert first.location == "Bengaluru, Karnataka"
    assert first.url == "https://www.adzuna.in/land/ad/123?se=xyz"
    assert first.description == "Build models & dashboards with Python."
    assert first.published_at == "2026-12-30"
    assert first.tags == ["Data Science Jobs", "permanent", "full_time"]
    assert first.remote is False and first.worldwide is False
    assert first.attribution_label == "Adzuna"
    assert first.attribution_url == "https://www.adzuna.in/"
    assert first.id == sources.stable_job_id("Adzuna · India", "123")
    second = jobs[1]
    assert second.company == "Beta Labs"
    assert second.remote is True and second.worldwide is False
    assert second.attribution_label == "Adzuna"
    with pytest.raises(SourceError):
        sources.parse_adzuna_jobs({"unexpected": True})
    with pytest.raises(SourceError):
        sources.parse_adzuna_jobs(None)


def test_parse_jooble_jobs_skips_expired_and_normalizes_fields():
    payload = {
        "totalCount": 3,
        "jobs": [
            {
                "id": 555,
                "title": "Machine Learning Intern",
                "location": "Bengaluru, Karnataka",
                "snippet": "Work on <b>Python</b> models &amp; data pipelines.",
                "salary": "25,000 - 35,000 INR",
                "source": "linkedin.com",
                "type": "Full-time",
                "link": "https://in.jooble.org/jdp/555",
                "company": "Gamma AI",
                "updated": "2026-12-30T09:00:00.0000000",
            },
            {
                "id": 556,
                "title": "Expired Role",
                "location": "Pune",
                "snippet": "Old",
                "link": "https://in.jooble.org/jdp/556",
                "expired": True,
            },
            {
                "id": 557,
                "title": "Remote Data Analyst",
                "location": "Remote",
                "snippet": "SQL and dashboards.",
                "source": "jooble",
                "link": "https://in.jooble.org/jdp/557",
                "company": "",
                "updated": "2026-12-28T09:00:00.0000000",
            },
            {"id": 558, "title": "No Link", "location": "India", "snippet": "x"},
        ],
    }
    jobs = sources.parse_jooble_jobs(payload, source="Jooble · India")
    assert [job.title for job in jobs] == ["Machine Learning Intern", "Remote Data Analyst"]
    first = jobs[0]
    assert first.company == "Gamma AI"
    assert first.location == "Bengaluru, Karnataka"
    assert first.description == "Salary: 25,000 - 35,000 INR · Work on Python models & data pipelines."
    assert first.url == "https://in.jooble.org/jdp/555"
    assert first.published_at == "2026-12-30"
    assert first.tags == ["Full-time", "linkedin.com"]
    assert first.remote is False and first.worldwide is False
    assert first.attribution_label == "" and first.attribution_url == ""
    assert first.id == sources.stable_job_id("Jooble · India", 555)
    second = jobs[1]
    assert second.company == "Unknown company"
    assert second.tags == []
    assert second.remote is True and second.worldwide is False
    with pytest.raises(SourceError):
        sources.parse_jooble_jobs({"jobs": "nope"})
    with pytest.raises(SourceError):
        sources.parse_jooble_jobs([])


def test_fetch_adzuna_queries_each_role_and_keeps_partial_results(monkeypatch):
    spec = SOURCES_BY_KEY["Adzuna · India"]
    monkeypatch.setenv("ADZUNA_APP_ID", "test-app-id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "test-app-key")
    calls = []

    def fake_get_json(session, url, *, params=None, timeout=None, attempts=None):
        calls.append({"url": url, "params": dict(params), "attempts": attempts})
        if params["what"] == "Data Science":
            raise SourceError("HTTP 503")
        return {
            "results": [
                {
                    "id": f"id-{params['what']}",
                    "title": f"{params['what']} Role",
                    "company": {"display_name": "Acme"},
                    "location": {"display_name": "India"},
                    "description": "Python",
                    "redirect_url": f"https://www.adzuna.in/land/ad/{params['what'].replace(' ', '-')}",
                    "created": "2026-12-30T00:00:00Z",
                }
            ]
        }

    monkeypatch.setattr(sources, "_get_json", fake_get_json)
    context = sources.build_fetch_context(
        ["Machine Learning", "Data Science", "Software Engineer"], "Remote"
    )
    jobs = sources._fetch_adzuna(spec, sources.DEFAULT_TIMEOUT, context)

    assert [call["url"] for call in calls] == [sources.ADZUNA_SEARCH_URL] * 2
    assert [call["params"]["what"] for call in calls] == ["Machine Learning", "Data Science"]
    assert all(call["attempts"] == 1 for call in calls)
    first_params = calls[0]["params"]
    assert first_params["app_id"] == "test-app-id"
    assert first_params["app_key"] == "test-app-key"
    assert first_params["where"] == "India"  # "Remote" is not a place
    assert first_params["results_per_page"] == sources.ADZUNA_RESULTS_PER_PAGE
    assert first_params["max_days_old"] == sources.ADZUNA_MAX_DAYS_OLD
    assert first_params["content-type"] == "application/json"
    assert [job.title for job in jobs] == ["Machine Learning Role"]
    assert all(job.source == "Adzuna · India" for job in jobs)


def test_fetch_adzuna_sends_city_location(monkeypatch):
    spec = SOURCES_BY_KEY["Adzuna · India"]
    monkeypatch.setenv("ADZUNA_APP_ID", "test-app-id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "test-app-key")
    calls = []

    def fake_get_json(session, url, *, params=None, timeout=None, attempts=None):
        calls.append(dict(params))
        return {"results": []}

    monkeypatch.setattr(sources, "_get_json", fake_get_json)
    context = sources.build_fetch_context(["Data Analyst"], "Pune")
    assert sources._fetch_adzuna(spec, sources.DEFAULT_TIMEOUT, context) == []
    assert calls[0]["where"] == "Pune"
    assert calls[0]["what"] == "Data Analyst"


def test_fetch_adzuna_redacts_keys_from_errors_and_hints_401(monkeypatch):
    spec = SOURCES_BY_KEY["Adzuna · India"]
    monkeypatch.setenv("ADZUNA_APP_ID", "super-secret-id-123")
    monkeypatch.setenv("ADZUNA_APP_KEY", "super-secret-key-456")
    context = sources.build_fetch_context(["Data Analyst"], "India")

    def leaky_get_json(session, url, *, params=None, timeout=None, attempts=None):
        raise RuntimeError(
            f"failed GET {url}?app_id={params['app_id']}&app_key={params['app_key']}"
        )

    monkeypatch.setattr(sources, "_get_json", leaky_get_json)
    result = fetch_source(spec, context=context)
    assert result.ok is False
    assert "super-secret-id-123" not in result.error
    assert "super-secret-key-456" not in result.error
    assert "[redacted]" in result.error

    def unauthorized(session, url, *, params=None, timeout=None, attempts=None):
        raise SourceError("HTTP 401")

    monkeypatch.setattr(sources, "_get_json", unauthorized)
    result_401 = fetch_source(spec, context=context)
    assert result_401.ok is False
    assert "HTTP 401" in result_401.error
    assert "ADZUNA_APP_ID and ADZUNA_APP_KEY" in result_401.error
    assert "super-secret" not in result_401.error


def test_fetch_jooble_posts_json_to_india_endpoint_and_keeps_partial_results(monkeypatch):
    spec = SOURCES_BY_KEY["Jooble · India"]
    monkeypatch.setenv("JOOBLE_API_KEY", "jooble-secret-key")
    calls = []

    def fake_post_json(session, url, *, json_body=None, timeout=None, attempts=None):
        calls.append({"url": url, "body": dict(json_body), "attempts": attempts})
        if len(calls) == 2:
            raise SourceError("HTTP 429")
        return {
            "jobs": [
                {
                    "id": 901,
                    "title": "Data Analyst",
                    "location": "Hyderabad, Telangana",
                    "snippet": "Python and SQL",
                    "link": "https://in.jooble.org/jdp/901",
                    "company": "Acme",
                    "updated": "2026-12-30T00:00:00.0000000",
                }
            ]
        }

    monkeypatch.setattr(sources, "_post_json", fake_post_json)
    context = sources.build_fetch_context(["Data Analyst", "Software Engineer", "Data Science"])
    jobs = sources._fetch_jooble(spec, sources.DEFAULT_TIMEOUT, context)

    assert [call["url"] for call in calls] == ["https://in.jooble.org/api/jooble-secret-key"] * 2
    assert all(call["attempts"] == 1 for call in calls)
    assert calls[0]["body"] == {
        "keywords": "Data Analyst",
        "location": "India",
        "page": 1,
        "ResultOnPage": sources.JOOBLE_RESULTS_PER_PAGE,
    }
    assert calls[1]["body"]["keywords"] == "Software Engineer"
    assert [job.title for job in jobs] == ["Data Analyst"]
    assert jobs[0].source == "Jooble · India"


def test_fetch_jooble_redacts_key_from_errors_and_hints_403(monkeypatch):
    spec = SOURCES_BY_KEY["Jooble · India"]
    monkeypatch.setenv("JOOBLE_API_KEY", "jooble-secret-key-789")
    context = sources.build_fetch_context(["Data Analyst"])

    def leaky_post_json(session, url, *, json_body=None, timeout=None, attempts=None):
        raise RuntimeError(f"POST {url} failed")

    monkeypatch.setattr(sources, "_post_json", leaky_post_json)
    result = fetch_source(spec, context=context)
    assert result.ok is False
    assert "jooble-secret-key-789" not in result.error
    assert "[redacted]" in result.error

    def forbidden(session, url, *, json_body=None, timeout=None, attempts=None):
        raise SourceError("HTTP 403")

    monkeypatch.setattr(sources, "_post_json", forbidden)
    result_403 = fetch_source(spec, context=context)
    assert result_403.ok is False
    assert "HTTP 403" in result_403.error
    assert "JOOBLE_API_KEY" in result_403.error
    assert "jooble-secret-key-789" not in result_403.error


def test_fetch_source_keyed_returns_not_configured_without_network(monkeypatch):
    adzuna = SOURCES_BY_KEY["Adzuna · India"]
    jooble = SOURCES_BY_KEY["Jooble · India"]
    network_calls = []
    monkeypatch.setattr(
        sources, "_get_json", lambda *a, **k: network_calls.append("get") or {"results": []}
    )
    monkeypatch.setattr(
        sources, "_post_json", lambda *a, **k: network_calls.append("post") or {"jobs": []}
    )
    context = sources.build_fetch_context(["Data Analyst"])

    adzuna_result = fetch_source(adzuna, context=context)
    assert adzuna_result.ok is False
    assert "ADZUNA_APP_ID and ADZUNA_APP_KEY" in adzuna_result.error

    monkeypatch.setenv("ADZUNA_APP_ID", "only-one-key")
    partial = fetch_source(adzuna, context=context)
    assert partial.ok is False
    assert "ADZUNA_APP_ID and ADZUNA_APP_KEY" in partial.error

    jooble_result = fetch_source(jooble, context=context)
    assert jooble_result.ok is False
    assert "JOOBLE_API_KEY" in jooble_result.error
    assert network_calls == []
    assert "only-one-key" not in partial.error


def test_fetch_source_keyed_requires_role_keywords(monkeypatch):
    spec = SOURCES_BY_KEY["Jooble · India"]
    monkeypatch.setenv("JOOBLE_API_KEY", "test-key")
    result = fetch_source(spec, context=sources.FetchContext())
    assert result.ok is False
    assert "no role keywords" in result.error


def test_fetch_sources_passes_context_to_keyed_fetchers(monkeypatch):
    monkeypatch.setenv("ADZUNA_APP_ID", "id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "key")
    spec = SourceSpec("Adzuna · Test", "adzuna", INDIA_BOARDS_GROUP, requires_key=True)
    seen = []

    def fake_fetcher(spec_arg, timeout, context):
        seen.append((spec_arg.key, context))
        return []

    monkeypatch.setitem(sources._FETCHERS, "adzuna", fake_fetcher)
    context = sources.build_fetch_context(["ML Engineer"], "Pune")
    results = fetch_sources([spec], context=context)
    assert results[0].ok is True
    assert seen == [(spec.key, context)]


def test_snapshot_specs_exclude_keyed_sources_and_keep_remotive():
    keys = {spec.key for spec in SNAPSHOT_SOURCE_SPECS}
    assert len(SNAPSHOT_SOURCE_SPECS) == 37
    assert "Adzuna · India" not in keys and "Jooble · India" not in keys
    assert "Remotive" in keys


class _PostFakeResponse:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class _FakePostSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, json=None, timeout=None):
        self.calls.append({"url": url, "json": json, "timeout": timeout})
        return self.responses.pop(0)


def test_post_json_retries_once_on_5xx(monkeypatch):
    monkeypatch.setattr(sources.time, "sleep", lambda seconds: None)
    session = _FakePostSession([_PostFakeResponse(503), _PostFakeResponse(200, {"jobs": []})])
    payload = sources._post_json(session, "https://in.jooble.org/api/k", json_body={"keywords": "ML"})
    assert payload == {"jobs": []}
    assert len(session.calls) == 2
    assert session.calls[0]["json"] == {"keywords": "ML"}


def test_post_json_does_not_retry_429_or_4xx():
    session_429 = _FakePostSession([_PostFakeResponse(429)])
    with pytest.raises(SourceError, match="HTTP 429"):
        sources._post_json(session_429, "https://in.jooble.org/api/k", json_body={})
    assert len(session_429.calls) == 1

    session_403 = _FakePostSession([_PostFakeResponse(403)])
    with pytest.raises(SourceError, match="HTTP 403"):
        sources._post_json(session_403, "https://in.jooble.org/api/k", json_body={})
    assert len(session_403.calls) == 1


def test_post_json_rejects_invalid_json():
    session = _FakePostSession([_PostFakeResponse(200, None)])
    with pytest.raises(SourceError, match="invalid JSON response"):
        sources._post_json(session, "https://in.jooble.org/api/k", json_body={})


def test_fetch_source_keyed_hints_429_without_exposing_key(monkeypatch):
    spec = SOURCES_BY_KEY["Jooble · India"]
    monkeypatch.setenv("JOOBLE_API_KEY", "secret-429-key")
    context = sources.build_fetch_context(["Data Analyst"])

    def rate_limited(session, url, *, json_body=None, timeout=None, attempts=None):
        raise SourceError("HTTP 429")

    monkeypatch.setattr(sources, "_post_json", rate_limited)
    result = fetch_source(spec, context=context)
    assert result.ok is False
    assert "HTTP 429" in result.error
    assert "quota or rate limit" in result.error
    assert "secret-429-key" not in result.error


def test_fetch_adzuna_counts_requests_in_quota_ledger(monkeypatch):
    spec = SOURCES_BY_KEY["Adzuna · India"]
    monkeypatch.setenv("ADZUNA_APP_ID", "test-app-id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "test-app-key")
    monkeypatch.setattr(sources, "_get_json", lambda *a, **k: {"results": []})
    context = sources.build_fetch_context(["ML", "Data Science"])

    assert sources._fetch_adzuna(spec, sources.DEFAULT_TIMEOUT, context) == []

    usage = quota.load_usage()
    assert usage["adzuna"]["day"]["count"] == 2
    assert set(usage["adzuna"]) == {"minute", "day", "week", "month"}
    assert "test-app-key" not in json.dumps(usage)


def test_fetch_adzuna_stops_at_local_quota_guard(monkeypatch):
    spec = SOURCES_BY_KEY["Adzuna · India"]
    monkeypatch.setenv("ADZUNA_APP_ID", "test-app-id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "test-app-key")
    monkeypatch.setenv("ADZUNA_DAILY_LIMIT", "1")
    calls = []

    def fake_get_json(session, url, *, params=None, timeout=None, attempts=None):
        calls.append(params["what"])
        return {"results": []}

    monkeypatch.setattr(sources, "_get_json", fake_get_json)
    context = sources.build_fetch_context(["ML", "Data Science"])

    # The first query uses the single allowed request; the second is blocked locally.
    assert sources._fetch_adzuna(spec, sources.DEFAULT_TIMEOUT, context) == []
    assert calls == ["ML"]

    # Budget already spent: fetch_source fails with a secret-free guard message and no request.
    result = fetch_source(spec, context=context)
    assert result.ok is False
    assert "Local quota guard" in result.error
    assert "1/1" in result.error
    assert "ADZUNA_DAILY_LIMIT" in result.error
    assert "test-app-key" not in result.error
    assert calls == ["ML"]
    assert quota.load_usage()["adzuna"]["day"]["count"] == 1


def test_fetch_jooble_counts_requests_and_stops_at_local_quota_guard(monkeypatch):
    spec = SOURCES_BY_KEY["Jooble · India"]
    monkeypatch.setenv("JOOBLE_API_KEY", "jooble-secret-key")
    monkeypatch.setenv("JOOBLE_DAILY_LIMIT", "2")
    calls = []

    def fake_post_json(session, url, *, json_body=None, timeout=None, attempts=None):
        calls.append(json_body["keywords"])
        return {"jobs": []}

    monkeypatch.setattr(sources, "_post_json", fake_post_json)
    context = sources.build_fetch_context(["Data Analyst", "ML", "Data Science"])

    assert sources._fetch_jooble(spec, sources.DEFAULT_TIMEOUT, context) == []
    assert calls == ["Data Analyst", "ML"]
    usage = quota.load_usage()
    assert usage["jooble"]["day"]["count"] == 2
    assert "jooble-secret-key" not in json.dumps(usage)

    result = fetch_source(spec, context=context)
    assert result.ok is False
    assert "Local quota guard" in result.error
    assert "2/2" in result.error
    assert "JOOBLE_DAILY_LIMIT" in result.error
    assert "jooble-secret-key" not in result.error
    assert calls == ["Data Analyst", "ML"]
    assert quota.load_usage()["jooble"]["day"]["count"] == 2
