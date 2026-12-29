from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


ROOT = Path(__file__).parent


def locked_requirements(path):
    return {
        Requirement(line.removesuffix(" \\"))
        for line in path.read_text(encoding="utf-8").splitlines()
        if line and line[0].isalnum()
    }


def test_dependency_inputs_match_generated_locks():
    production = locked_requirements(ROOT / "requirements.txt")
    development = locked_requirements(ROOT / "requirements-dev.txt")
    for path, locked in (
        (ROOT / "requirements.in", production),
        (ROOT / "requirements.in", development),
        (ROOT / "requirements-dev.in", development),
    ):
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith(("#", "-")):
                continue
            declared = Requirement(line)
            matches = [
                entry for entry in locked
                if canonicalize_name(entry.name) == canonicalize_name(declared.name)
            ]
            assert matches, f"{path.name}: {declared.name} is missing from the lock"
            for entry in matches:
                versions = list(entry.specifier)
                assert len(versions) == 1 and versions[0].operator == "=="
                assert versions[0].version in declared.specifier, (
                    f"{path.name}: {declared} conflicts with locked {entry}"
                )
    assert production <= development, "Development lock must include the production lock"
