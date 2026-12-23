"""Generate missing or blank local credentials, preserving existing values."""
from pathlib import Path
import secrets
import tempfile

REQUIRED = ("GRAFANA_ADMIN_PASSWORD", "INFLUX_ADMIN_PASSWORD", "INFLUX_DB_API_TOKEN")


def setup(path):
    existing = path.read_text(encoding="utf-8-sig") if path.exists() else ""
    lines = existing.splitlines(keepends=True)
    for key in REQUIRED:
        matches = [i for i, line in enumerate(lines) if line.partition("=")[0].strip() == key]
        if not matches:
            if lines and not lines[-1].endswith("\n"):
                lines.append("\n")
            lines.append(f"{key}={secrets.token_hex(32)}\n")
        elif len(matches) == 1:
            i = matches[0]
            if lines[i].partition("=")[2].strip() in ("", "''", '""'):
                lines[i] = f"{key}={secrets.token_hex(32)}\n"
        else:
            raise SystemExit(f"Duplicate {key} in .env. Keep one entry and retry.")
    updated = "".join(lines)
    if updated != existing:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".env.", delete=False) as output:
            temporary = Path(output.name)
            output.write(updated)
        temporary.replace(path)


if __name__ == "__main__":
    setup(Path(__file__).resolve().parents[1] / ".env")
    print("Local credentials ready. Existing values retained. Keep .env private.")
