"""uefn-preflight: a read-only release check for a UEFN project.

Usage: uefn-preflight <project-dir> [--config FILE] [--live] [--actors PATH ...] [--json] [--verbose]

Exit status: 0 when nothing failed, 1 when a check failed, 2 when the project or the config cannot be read.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from .. import __version__
from .checks.devices import check_devices
from .checks.listing import check_listing
from .checks.live import check_live
from .checks.project_file import check_project_file
from .checks.source import check_verse_defaults, check_verse_text
from .config import ConfigError, load_config
from .project import Project, ProjectError
from .report import Report
from .verse import VerseSources


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="uefn-preflight",
        description="Read-only release check for a UEFN project: debug options saved in the level, project "
                    "settings, Verse string literals and listing images. Changes nothing.")
    parser.add_argument("project", help="the project folder (the one holding the .uefnproject file), or the file")
    parser.add_argument("--config", metavar="FILE",
                        help="settings file (default: preflight.toml in the project folder, if there is one)")
    parser.add_argument("--live", action="store_true",
                        help="also read the debug options from the open editor through its MCP server (read-only)")
    parser.add_argument("--mcp-url", metavar="URL", help="the editor's MCP server (default http://127.0.0.1:8000/mcp)")
    parser.add_argument("--actors", metavar="PATH", action="append",
                        help="check these actor files or folders (a backup, say) instead of the level's; "
                             "can be repeated")
    parser.add_argument("--json", action="store_true", help="print the results as JSON")
    parser.add_argument("--verbose", action="store_true", help="list every setting saved away from its default")
    parser.add_argument("--version", action="version", version="uefn-preflight %s" % __version__)
    return parser


def run(args) -> tuple:
    """Runs every check; returns (project, config, report)."""
    project = Project.locate(args.project)
    config_path = Path(args.config) if args.config else project.root / "preflight.toml"
    config = load_config(config_path, required=bool(args.config))
    if args.mcp_url:
        config.mcp_url = args.mcp_url
    sources = VerseSources.load(project.verse_files())
    report = Report()
    actor_paths = [Path(p).expanduser() for p in args.actors] if args.actors else None
    devices = check_devices(report, project, sources, config, actor_paths, args.verbose)
    if args.live:
        check_live(report, project, sources, config, devices)
    check_project_file(report, project, config)
    check_verse_defaults(report, project, sources, config)
    check_verse_text(report, project, sources, config)
    check_listing(report, project, config)
    return project, config, report


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        project, config, report = run(args)
    except (ProjectError, ConfigError) as e:
        print("uefn-preflight: %s" % e, file=sys.stderr)
        return 2
    if args.json:
        out = report.to_dict()
        out.update({"project": str(project.root), "title": project.title, "version": __version__,
                    "config": str(config.path) if config.path else None})
        print(json.dumps(out, indent=2))
    else:
        print("uefn-preflight %s: %s (%s), %s" % (__version__, project.title, project.root,
                                                 datetime.now().strftime("%Y-%m-%d %H:%M")))
        print("config: %s" % (config.path if config.path else "none (built-in defaults)"))
        print()
        print(report.table())
        print()
        print(report.summary())
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
