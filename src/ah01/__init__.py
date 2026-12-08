"""ah01: a visible-pane multi-agent conductor for the Rex terminal workspace.

Modules
    cli        entry point, setup commands (--doctor, --init, --config, --install-skill, --install-hooks)
    core       run and bus resolution, worker verbs, watch loop, quota, model catalog, agent start
    host_rex   every call to the Rex CLI, status collector, layout
    park       --park and --resume-all for whole Rex sessions
    runs       persistent run storage: run id, manifest, window binding, archive, index
    hook       role cards and context thresholds for Claude Code, Codex and Antigravity
    cards      the texts of all cards and notices (English and German)
    config     config.toml: agents, conductor, quota limits, thresholds, language
    agents     locating the agent CLIs
    protocol   file names and status markers of the bus protocol
    i18n       message translation (English source strings, German catalog)
"""

__version__ = "0.2.14"
