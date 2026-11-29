"""Finds a UEFN project's files: the .uefnproject, Content/, its Verse source and its saved actors."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

# Folders under Content/ that hold saved level data, not source.
_GENERATED_DIRS = {"__ExternalActors__", "__ExternalObjects__"}


class ProjectError(ValueError):
    pass


@dataclass
class Project:
    root: Path
    project_file: Path | None
    data: dict | None = None
    load_error: str | None = None
    plugin_names: list = field(default_factory=list)

    @property
    def content(self) -> Path:
        return self.root / "Content"

    @property
    def actors_dir(self) -> Path:
        return self.content / "__ExternalActors__"

    @property
    def title(self) -> str:
        if self.data and isinstance(self.data.get("title"), str) and self.data["title"].strip():
            return self.data["title"].strip()
        return self.project_file.stem if self.project_file else self.root.name

    @property
    def verse_packages(self) -> set:
        """The package names the project's Verse classes are saved under: "/<plugin>/_Verse"."""
        return {"/%s/_Verse" % name for name in self.plugin_names}

    def verse_files(self) -> list:
        if not self.content.is_dir():
            return []
        found = []
        for path in self.content.rglob("*.verse"):
            if not _GENERATED_DIRS.intersection(path.relative_to(self.content).parts):
                found.append(path)
        return sorted(found)

    def shown(self, path: Path) -> str:
        """A path relative to the project root when it is inside it."""
        try:
            return str(Path(path).resolve().relative_to(self.root.resolve()))
        except ValueError:
            return str(path)

    @classmethod
    def locate(cls, path) -> "Project":
        path = Path(path).expanduser()
        if path.is_file() and path.suffix.lower() == ".uefnproject":
            project_file, root = path, path.parent
        elif path.is_dir():
            root = path
            candidates = sorted(root.glob("*.uefnproject"))
            if not candidates:
                raise ProjectError("no .uefnproject file in %s (is this a UEFN project folder?)" % root)
            if len(candidates) > 1:
                raise ProjectError("several .uefnproject files in %s; pass the one to check: %s"
                                   % (root, ", ".join(c.name for c in candidates)))
            project_file = candidates[0]
        else:
            raise ProjectError("%s is not a UEFN project folder or .uefnproject file" % path)
        project = cls(root=root, project_file=project_file)
        try:
            data = json.loads(project_file.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("the file does not hold a JSON object")
            project.data = data
        except (OSError, ValueError) as e:
            project.load_error = str(e)
        project.plugin_names = _plugin_names(project.data, root)
        return project


def _plugin_names(data: dict | None, root: Path) -> list:
    """The project's own plugins (its Verse module): the root plugins in the project file, else the .uplugin files."""
    names = []
    if data:
        for plugin in data.get("plugins") or []:
            if isinstance(plugin, dict) and isinstance(plugin.get("name"), str):
                if plugin.get("bIsRoot", True):
                    names.append(plugin["name"])
    if not names:
        names = [p.stem for p in sorted(root.glob("*.uplugin"))]
    return names


def get_path(data: dict, keys: tuple):
    """data[k1][k2]... or None."""
    node = data
    for key in keys:
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node
