# Release candidate

* Added explicit early-career signal filters, four further opt-in boards, offline CPU MiniLM integration and a title-family retrieval diagnostic.
* Added container and embedding verification jobs. See [release notes](docs/RELEASE.md).

# JobFit upgrade

Based on upstream 7e26f42c9ee99db7f26395fab25d47df45283863.

* Preserved Classic matching, source registry, job snapshot format, resume formats and optional keyed feeds.
* Added Evidence v2, section-based profile review, explicit skill groups, years and region cues, stable pair scores and optional offline LSA.
* Added a session tracker with JSON restore, feedback export, comparison, source breakdown and three optional India board integrations.
* Improved alias lookup speed and retained distinct same-board requisitions including query-based links.
* Added offline regression tests, benchmark scripts, annotation tools, browser screenshots, CI workflow and a container recipe.

See docs/implementation/FINAL_AUDIT.md for open items.
