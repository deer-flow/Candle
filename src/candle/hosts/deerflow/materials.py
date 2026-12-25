"""Export pinned blobs into the grant. Inspect actual module origins without importing targets."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

from candle.chp import schema as s
from candle.chp import seal
from candle.chp.dialects import digest
from candle.chp.peer import Refused
from candle.core.materials import git, harness, skill
from candle.core.repository import backend_dir, checkout_revision

PACKAGE = "backend/packages/harness/deerflow"


def _revision(value: str) -> str:
    return checkout_revision() if value == "HEAD" else value


def _name(value: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", value):
        raise ValueError("unsafe skill name")
    return value


def stage(change: s.Change, grant: s.Grant) -> s.Staged:
    home = Path(grant.home)
    if isinstance(change, s.SkillText):
        name = _name(change.name)
        root = home / "skills" / name
        git.export_tree(_revision(change.revision), root, f"skills/public/{name}")
        skill._skill_text(root)
        return s.Staged(root=root.relative_to(home).as_posix())
    if not isinstance(change, s.SourcePatch):
        raise Refused("unsupported", "only source and skill have materials")
    base, root = home / "base", home / "source"
    files = git.export_tree(_revision(change.revision), base, PACKAGE)
    if files != git.tree(backend_dir() / "packages/harness/deerflow"):
        raise Refused("drift", "checkout differs from pinned Harness")
    shutil.copytree(base, root)
    if change.patch:
        patch = harness.read_patch(Path(grant.drop), change.patch)
        # Use the existing Harness path restrictions. Only patch a private copy.
        targets = re.findall(rb"^--- a/(.+)\n\+\+\+ b/\1$", patch, re.M)
        headers = re.findall(rb"^(?:--- |\+\+\+ |Index: |\*\*\* )", patch, re.M)
        if not targets or len(headers) != 2 * len(targets):
            raise ValueError("expected a unified diff of existing files")
        for target in targets:
            path = target.decode()
            if not path.startswith(PACKAGE + "/") or not re.fullmatch(r"(?:\w+/)*\w+\.py", path) or path[len(PACKAGE) + 1 :] not in files:
                raise ValueError("patch outside Harness Python sources")
        applied = subprocess.run(["patch", "-p5", "-f", "-F", "0", "-V", "none"], cwd=root, input=patch, capture_output=True, timeout=10)
        result = git.tree(root, snapshot=True)
        if applied.returncode or result == files or result.keys() != files.keys():
            raise ValueError("could not replay Harness patch")
        for name in files:
            if result[name] != files[name]:
                compile((root / name).read_bytes(), name, "exec")
    return s.Staged(root=root.name, base=base.name)


class Materials:
    def __init__(self, home: Path, job: s.Job):
        self.directory = home / "skills"
        self.expected = {}
        self.skills = {}
        self.source = None
        requested = list(job.skills)
        if isinstance(job.change, s.SkillText):
            requested.append(job.change)
        for item in sorted(requested, key=lambda s: s.name):
            name = _name(item.name)
            src = Path(job.material[f"skill:{name}"])
            files = seal.tree(src)
            dest = self.directory / "public" / name
            shutil.copytree(src, dest, symlinks=True)
            self.expected[name] = digest(files)
            self.skills[name] = skill._skill_text(dest)[1]
        self.installed()
        if isinstance(job.change, s.SourcePatch):
            package = Path(job.material["source"])
            self.files = git.tree(package, snapshot=True)
            self.source = home / "subject"
            self.baseline = git.tree(backend_dir() / "packages/harness/deerflow")
            if self.files.keys() != self.baseline.keys() or ("__init__.py" not in self.files):
                raise Refused("drift", "unexpected Harness members")
            shutil.copytree(package, self.source / "deerflow", symlinks=True)
            sys.path.insert(0, str(self.source))

    def installed(self):
        """Inspect every installed file, including disabled skills and helpers."""
        trees = {}
        if self.directory.exists() or self.directory.is_symlink():
            for path, sha in seal.tree(self.directory).items():
                group, _, suffix = path.partition("/")
                name, _, member = suffix.partition("/")
                if group != "public" or not member:
                    raise Refused("drift", "unexpected skill file")
                trees.setdefault(name, {})[member] = sha
        result = {name: digest(files) for name, files in trees.items()}
        if result != self.expected:
            raise Refused("drift", "installed skill catalog changed")
        return result

    def catalog(self, enabled, descriptor):
        """Split the native catalog hash into policy and text without losing fields."""
        from deerflow_extension_api.release import canonical_hash

        if list(descriptor["enabled_skills"]) != sorted(self.skills) or [item.name for item in enabled] != sorted(self.skills):
            raise Refused("drift", "the Gateway loaded another skill catalog")
        catalog = []
        for item in sorted(enabled, key=lambda x: x.name):
            if item.skill_file.resolve() != (self.directory / "public" / item.name / "SKILL.md").resolve():
                raise Refused("drift", "skill loaded from a foreign path")
            text = item.skill_file.read_text(encoding="utf-8-sig")
            if git.digest(text.encode()) != self.skills[item.name]:
                raise Refused("drift", "the enabled skill differs from the staged text")
            catalog.append(
                {
                    "name": item.name,
                    "description": item.description,
                    "allowed_tools": None if item.allowed_tools is None else sorted(item.allowed_tools),
                    "content_hash": canonical_hash(text),
                    "secrets_autonomous": item.secrets_autonomous,
                    "required_secrets": sorted(f"{r.name}:{r.optional}" for r in item.required_secrets),
                }
            )
        if canonical_hash(catalog) != descriptor["effective_policies"]["skill_catalog_hash"]:
            raise Refused("drift", "unrecognized skill policy")
        return [{k: v for k, v in entry.items() if k != "content_hash"} for entry in catalog]

    def receipt(self, settings_sha256: str) -> s.Loaded | None:
        if not self.source:
            return None
        package = self.source / "deerflow"
        if git.tree(package, snapshot=True) != self.files:
            raise Refused("drift", "imported Harness tree changed")
        loaded = {}
        for name, module in list(sys.modules.items()):
            if module is None or (name != "deerflow" and not name.startswith("deerflow.")):
                continue
            if any(not Path(p).resolve().is_relative_to(package) for p in getattr(module, "__path__", ())):
                raise Refused("drift", "foreign Harness package")
            if filename := getattr(module, "__file__", None):
                path = Path(filename).resolve()
                relative = path.relative_to(package).as_posix()
                loaded[relative] = git.digest(path.read_bytes())
                if self.files.get(relative) != loaded[relative]:
                    raise Refused("drift", "loaded foreign module")
        if "__init__.py" not in loaded:
            raise Refused("drift", "no Harness entry point")
        changed = {k for k, v in self.files.items() if v != self.baseline[k]}
        return s.Loaded(tree_sha256=digest(self.files), settings_sha256=settings_sha256, files=loaded, unloaded=tuple(sorted(changed - loaded.keys())))
