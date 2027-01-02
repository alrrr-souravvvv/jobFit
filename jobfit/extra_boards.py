"""Opt-in public boards, independent of the 39-source snapshot."""

from .sources import INDIA_GLOBAL_GROUP, SourceSpec, dedupe_jobs, fetch_sources

BOARDS = tuple(
    SourceSpec(
        "Greenhouse · " + name,
        "greenhouse",
        INDIA_GLOBAL_GROUP,
        company=name,
        token=name.lower(),
        homepage="https://job-boards.greenhouse.io/" + name.lower(),
    )
    for name in ("Rubrik", "Stripe", "Databricks", "Coinbase")
) + (
    SourceSpec(
        "Lever · Fam",
        "lever",
        INDIA_GLOBAL_GROUP,
        company="Fam",
        token="fampay",
        homepage="https://jobs.lever.co/fampay",
    ),
    SourceSpec(
        "Ashby · Supabase",
        "ashby",
        INDIA_GLOBAL_GROUP,
        company="Supabase",
        token="Supabase",
        homepage="https://jobs.ashbyhq.com/Supabase",
    ),
    SourceSpec(
        "Ashby · ElevenLabs",
        "ashby",
        INDIA_GLOBAL_GROUP,
        company="ElevenLabs",
        token="elevenlabs",
        homepage="https://jobs.ashbyhq.com/elevenlabs",
    ),
)


def refresh(previous, fetch=fetch_sources):
    data = previous.copy()
    messages = []
    for result in fetch(specs=BOARDS):
        if result.ok:
            data[result.source] = result.jobs
            state = "live"
        else:
            state = "cached" if result.source in data else "unavailable"
        messages.append(
            f"{result.source} · {state} · {len(data.get(result.source, []))}"
        )
    return data, messages


def merged(jobs, extra):
    return (
        dedupe_jobs([*jobs, *(j for pool in extra.values() for j in pool)])
        if extra
        else jobs
    )
