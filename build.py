"""Build the offline HTML and its local stylesheet from the source files."""
from pathlib import Path
from base64 import b64encode
import json

root = Path(__file__).resolve().parent
src = root / "src"
data = json.loads((src / "demo_case.json").read_text(encoding="utf-8"))
data["schemaVersion"] = 1
data["case"]["isDemo"] = True
data.setdefault("notes", {})
data.setdefault("reviewed", [])
data.setdefault("updatedAt", "")
ids = {e["id"] for e in data["events"]}
assert len(ids) == len(data["events"])
for event in data["events"]:
    assert all(ref in ids for ref in event["relatedIds"])
for block in data["hearing"]:
    assert all(ref in ids for ref in block["eventIds"])
serialized = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
serialized = serialized.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026").replace("\u2028", r"\u2028").replace("\u2029", r"\u2029")
html = (src / "shell.html").read_text(encoding="utf-8")
css = (src / "style.css").read_text(encoding="utf-8") + "\n" + (src / "overrides.css").read_text(encoding="utf-8")
script = (src / "app.js").read_text(encoding="utf-8")
logo = "data:image/png;base64," + b64encode((src / "logo-justicia-justa.png").read_bytes()).decode("ascii")
assert "</script" not in script.lower()
html = html.replace("__BRAND_LOGO__", logo).replace("__CASE_DATA__", serialized).replace("__APP_SCRIPT__", script)
assert "__BRAND_LOGO__" not in html and "__CASE_DATA__" not in html and "__APP_SCRIPT__" not in html
out = root / "dist" / "index.html"
out.parent.mkdir(exist_ok=True)
out.with_name("styles.css").write_text(css, encoding="utf-8")
out.write_text(html, encoding="utf-8")
print(json.dumps({"file": str(out), "bytes": out.stat().st_size, "events": len(data["events"]), "hearing_blocks": len(data["hearing"])}, ensure_ascii=False))
