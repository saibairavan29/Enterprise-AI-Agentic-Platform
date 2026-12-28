
from pathlib import Path
from importlib.metadata import (
    distributions,
    PackageNotFoundError,
)
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

PROJECT_ROOT = Path(__file__).resolve().parent.parent
REQUIREMENTS_FILE = PROJECT_ROOT / "requirements.txt"

installed = {
    canonicalize_name(dist.metadata["Name"]): dist.version
    for dist in distributions()
    if dist.metadata.get("Name")
}

print("Requirements file:", REQUIREMENTS_FILE)
print("\n========== DEPENDENCY AUDIT ==========")

if not REQUIREMENTS_FILE.exists():
    print("ERROR: requirements.txt not found")
    raise SystemExit(1)

missing = []
version_mismatch = []
available = []

for line in REQUIREMENTS_FILE.read_text(encoding="utf-8").splitlines():
    line = line.strip()

    if not line or line.startswith("#") or line.startswith(("-", "--")):
        continue

    try:
        requirement = Requirement(line)

        if requirement.marker and not requirement.marker.evaluate():
            continue

        name = canonicalize_name(requirement.name)
        version = installed.get(name)

        if version is None:
            missing.append(line)
        elif requirement.specifier and version not in requirement.specifier:
            version_mismatch.append((line, version))
        else:
            available.append((requirement.name, version))

    except Exception as error:
        print(f"[CHECK MANUALLY] {line}: {error}")

print(f"\n[INSTALLED: {len(available)}]")
for name, version in available:
    print(f"[OK] {name} == {version}")

print(f"\n[MISSING: {len(missing)}]")
for item in missing:
    print(f"[MISSING] {item}")

print(f"\n[VERSION MISMATCH: {len(version_mismatch)}]")
for requirement, version in version_mismatch:
    print(f"[MISMATCH] {requirement} | Installed: {version}")

print("\n========== AUDIT COMPLETE ==========")
