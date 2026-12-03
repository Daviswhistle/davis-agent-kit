#!/usr/bin/env python3
"""Evidence-backed research workspaces. Stdlib; no brokerage or model API calls."""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from valuation import ModelError, calculate

VERSION = "1.0"
IDENTIFIER = re.compile(r"^[a-z][a-z0-9_-]{0,79}$")
DIMS = {"money": (1, 0), "shares": (0, 1), "price": (1, -1), "ratio": (0, 0)}


class ResearchError(ValueError):
    pass


def read_json(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ResearchError(f"duplicate JSON key: {key}")
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding="utf-8"),
                      object_pairs_hook=unique,
                      parse_constant=lambda x: (_ for _ in ()).throw(ResearchError(f"invalid number: {x}")))


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value, exclusive=False):
    with Path(path).open("x" if exclusive else "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
        f.write("\n")


def timestamp(value):
    if not isinstance(value, str):
        raise ResearchError("timestamp must be an ISO-8601 string with timezone")
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as e:
        raise ResearchError(f"invalid timestamp: {value}") from e
    if dt.tzinfo is None:
        raise ResearchError(f"timezone is required: {value}")
    return dt.astimezone(timezone.utc)


def now():
    return datetime.now(timezone.utc).isoformat()


def finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ResearchError(f"finite numeric value required, got {value!r}")
    try:
        number = float(value)
    except OverflowError as e:
        raise ResearchError("number exceeds supported range") from e
    if not math.isfinite(number):
        raise ResearchError("number must be finite")
    return number


def nonempty(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ResearchError(f"{label} must be nonempty text")


def safe_id(value):
    if not isinstance(value, str) or not IDENTIFIER.fullmatch(value):
        raise ResearchError(f"invalid id: {value!r}")
    return value


def init_workspace(path, company, security, cutoff, mode, currency, unit):
    timestamp(cutoff)
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    if (path / "case.json").exists():
        raise ResearchError("case.json already exists; edit the working case or choose a new workspace")
    (path / "sources").mkdir(exist_ok=True)
    case = {"schema_version": 1, "company": company, "security": security,
            "as_of": cutoff, "mode": mode, "currency": currency, "unit": unit,
            "price_input": "market_price", "price_at": cutoff,
            "inputs": {}, "scenarios": [], "analysis": {},
            "decision": {"posture": "insufficient", "reason": "Evidence collection has not finished.",
                         "trigger": "Complete decision-driving evidence and valuation.",
                         "opportunity_cost": "Not assessed."}}
    write_json(path / "case.json", case, exclusive=True)
    return {"workspace": str(path.resolve()), "case": str((path / "case.json").resolve())}


def add_source(workspace, source_id, source_file, url, title, published_at, date_basis, capture_kind):
    safe_id(source_id)
    parsed = urlparse(url)
    public = parsed.scheme == "https" and bool(parsed.netloc) and not parsed.username and not parsed.password
    provided = parsed.scheme == "provided" and bool(parsed.path) and not parsed.netloc
    if not (public or provided):
        raise ResearchError("use an HTTPS source URL or provided:filename for user-supplied evidence")
    if published_at:
        timestamp(published_at)
    nonempty(date_basis, "date_basis")
    nonempty(title, "title")
    data = Path(source_file).read_bytes()
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise ResearchError("import UTF-8 text; extract PDF text with page markers first") from e
    if not data.strip():
        raise ResearchError("empty source")
    if len(data) > 20_000_000:
        raise ResearchError("source exceeds 20 MB; split into explicitly identified documents")
    target = Path(workspace) / "sources" / source_id
    target.parent.mkdir(parents=True, exist_ok=True)
    target.mkdir()  # no replacement of an existing evidence item
    try:
        (target / "source.txt").write_bytes(data)
        meta = {"id": source_id, "url": url, "title": title, "published_at": published_at,
                "date_basis": date_basis, "captured_at": now(), "capture_kind": capture_kind,
                "sha256": sha(data), "bytes": len(data)}
        write_json(target / "metadata.json", meta, exclusive=True)
    except BaseException:
        shutil.rmtree(target)
        raise
    return meta


def load_sources(workspace):
    result = {}
    for folder in sorted((Path(workspace) / "sources").iterdir()):
        if not folder.is_dir():
            continue
        safe_id(folder.name)
        if folder.is_symlink() or (folder / "metadata.json").is_symlink() or (folder / "source.txt").is_symlink():
            raise ResearchError("source symlinks are not accepted")
        meta = read_json(folder / "metadata.json")
        data = (folder / "source.txt").read_bytes()
        if meta.get("id") != folder.name or meta.get("sha256") != sha(data):
            raise ResearchError(f"source identity or hash mismatch: {folder.name}")
        if meta.get("capture_kind") not in {"document", "extract", "synthetic"}:
            raise ResearchError(f"invalid capture kind: {folder.name}")
        timestamp(meta["captured_at"])
        if meta.get("published_at"):
            timestamp(meta["published_at"])
        nonempty(meta.get("date_basis"), f"{folder.name}.date_basis")
        result[folder.name] = {"metadata": meta, "text": data.decode("utf-8")}
    return result


def expression(text, resolve):
    """Arithmetic only, with dimensional checks. Never execute supplied Python."""
    if not isinstance(text, str) or len(text) > 2000:
        raise ResearchError("formula must be a short arithmetic expression")
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError as e:
        raise ResearchError("invalid formula") from e
    if len(list(ast.walk(tree))) > 100:
        raise ResearchError("formula is too complex")

    def visit(node):
        if isinstance(node, ast.Constant):
            return finite(node.value), DIMS["ratio"]
        if isinstance(node, ast.Name):
            item = resolve(node.id)
            return item["value"], DIMS[item["unit"]]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            n, dim = visit(node.operand)
            return (-n if isinstance(node.op, ast.USub) else n), dim
        if not isinstance(node, ast.BinOp):
            raise ResearchError("formula permits only input names, numbers and arithmetic")
        a, da = visit(node.left)
        b, db = visit(node.right)
        if isinstance(node.op, (ast.Add, ast.Sub)):
            if da != db:
                raise ResearchError("formula adds incompatible units")
            out, dim = (a + b if isinstance(node.op, ast.Add) else a - b), da
        elif isinstance(node.op, ast.Mult):
            out, dim = a * b, tuple(x + y for x, y in zip(da, db))
        elif isinstance(node.op, ast.Div):
            if b == 0:
                raise ResearchError("division by zero")
            out, dim = a / b, tuple(x - y for x, y in zip(da, db))
        elif isinstance(node.op, ast.Pow):
            if db != DIMS["ratio"] or b != int(b) or abs(b) > 10:
                raise ResearchError("power must be a dimensionless integer from -10 to 10")
            try:
                out, dim = a ** int(b), tuple(x * int(b) for x in da)
            except (ZeroDivisionError, OverflowError) as e:
                raise ResearchError("invalid power") from e
        else:
            raise ResearchError("unsupported arithmetic operator")
        return finite(out), dim

    return visit(tree.body)


def resolve_inputs(case, sources, warnings):
    raw = case.get("inputs")
    if not isinstance(raw, dict):
        raise ResearchError("inputs must be an object of sourced facts and explicit assumptions")
    values, active = {}, set()
    cutoff = timestamp(case["as_of"])

    def resolve(key):
        if key in values:
            return values[key]
        safe_id(key)
        if key not in raw:
            raise ResearchError(f"missing input: {key}")
        if key in active:
            raise ResearchError(f"circular formula: {key}")
        active.add(key)
        item = raw[key]
        if not isinstance(item, dict) or item.get("unit") not in DIMS:
            raise ResearchError(f"input {key} needs unit money/shares/price/ratio")
        kind = item.get("kind")
        if kind == "fact":
            sid = item.get("source_id")
            if sid not in sources:
                raise ResearchError(f"input {key} refers to missing source {sid}")
            source = sources[sid]
            meta = source["metadata"]
            if meta["capture_kind"] == "synthetic" and case["mode"] != "synthetic":
                raise ResearchError(f"synthetic evidence in real case: {sid}")
            if not meta.get("published_at"):
                raise ResearchError(f"public availability is unknown: {sid}")
            if timestamp(meta["published_at"]) > cutoff:
                raise ResearchError(f"future evidence after cutoff: {sid}")
            if case["mode"] != "synthetic" and timestamp(meta["published_at"]) > timestamp(meta["captured_at"]):
                raise ResearchError(f"publication is after its capture: {sid}")
            nonempty(item.get("locator"), f"{key}.locator")
            nonempty(item.get("period"), f"{key}.period")
            if item.get("quote"):
                norm = lambda s: " ".join(s.split())
                if norm(item["quote"]) not in norm(source["text"]):
                    raise ResearchError(f"quote not present in captured source: {key}")
            value = finite(item.get("value"))
        elif kind == "assumption":
            nonempty(item.get("rationale"), f"{key}.rationale")
            value = finite(item.get("value"))
        elif kind == "derived":
            value, dim = expression(item.get("expression"), resolve)
            if dim != DIMS[item["unit"]]:
                raise ResearchError(f"derived unit disagrees with formula: {key}")
        else:
            raise ResearchError(f"invalid input kind: {key}")
        for evidence in item.get("evidence", []):
            resolve(evidence)
        active.remove(key)
        values[key] = {"value": value, "unit": item["unit"], "kind": kind}
        return values[key]

    for key in raw:
        resolve(key)
    return values


def resolve_model(model, values, field=""):
    if isinstance(model, dict):
        if set(model) == {"ref"}:
            key = model["ref"]
            if key not in values:
                raise ResearchError(f"model references missing input: {key}")
            expected = {"discount_rate": "ratio", "terminal_growth": "ratio",
                        "ordinary_shares_per_security": "ratio", "shares": "shares",
                        "quote_price": "price"}.get(field, "money")
            if values[key]["unit"] != expected:
                raise ResearchError(f"model {field} requires {expected}, got {values[key]['unit']}")
            return values[key]["value"]
        return {k: resolve_model(v, values, k) for k, v in model.items()}
    if isinstance(model, list):
        return [resolve_model(v, values, field) for v in model]
    if isinstance(model, (int, float, bool)):
        raise ResearchError(f"unattributed numeric model field {field}; use an input ref")
    if not isinstance(model, str):
        raise ResearchError(f"invalid model field: {field}")
    return model


def digest_inputs(case, sources):
    return sha(canonical({"case": case, "sources": {k: v["metadata"] for k, v in sources.items()}}))


def engine_files():
    return {name: Path(__file__).with_name(name) for name in ("research.py", "valuation.py")}


def required_fact_reviews(case):
    inputs = case["inputs"]
    required = {k for k, v in inputs.items() if v["kind"] == "fact" and v.get("material", True)}
    visited = set()

    def visit(key):
        if key in visited or key not in inputs:
            return
        visited.add(key)
        item = inputs[key]
        if item["kind"] == "fact":
            required.add(key)
        if item["kind"] == "derived":
            for node in ast.walk(ast.parse(item["expression"], mode="eval")):
                if isinstance(node, ast.Name):
                    visit(node.id)
        for source in item.get("evidence", []):
            visit(source)

    def walk(value):
        if isinstance(value, dict):
            if set(value) == {"ref"}:
                visit(value["ref"])
            else:
                for child in value.values():
                    walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    visit(case.get("price_input"))
    walk(case.get("scenarios", []))
    return required


def is_observed_quote(case):
    item = case["inputs"][case["price_input"]]
    if item["kind"] == "fact":
        return True
    obs = item.get("observation", {})
    if item["kind"] != "derived" or obs.get("type") != "fx_conversion":
        return False
    price, fx = obs.get("native_price"), obs.get("fx_rate")
    inputs = case["inputs"]
    if (price not in inputs or fx not in inputs or inputs[price]["kind"] != "fact"
            or inputs[fx]["kind"] != "fact" or inputs[price]["unit"] != "price"
            or inputs[fx]["unit"] != "ratio"):
        return False
    if finite(inputs[price]["value"]) <= 0 or finite(inputs[fx]["value"]) <= 0:
        return False
    tree = ast.parse(item["expression"], mode="eval").body
    return (isinstance(tree, ast.BinOp) and isinstance(tree.op, ast.Mult)
            and isinstance(tree.left, ast.Name) and isinstance(tree.right, ast.Name)
            and {tree.left.id, tree.right.id} == {price, fx})


def audit(workspace, require_review=False):
    errors, warnings, values, models, valuations = [], [], {}, {}, {}
    result = {"version": VERSION, "ok": False, "errors": errors, "warnings": warnings,
              "values": values, "models": models, "valuations": valuations,
              "mechanical_checks_only": True}
    try:
        case = read_json(Path(workspace) / "case.json")
        if case.get("schema_version") != 1:
            raise ResearchError("unsupported case schema")
        for field in ("company", "security", "currency", "unit"):
            nonempty(case.get(field), field)
        if case.get("mode") not in {"current", "historical", "synthetic"}:
            raise ResearchError("mode must be current, historical or synthetic")
        cutoff = timestamp(case["as_of"])
        if case["mode"] != "synthetic" and cutoff > datetime.now(timezone.utc):
            raise ResearchError("real research cutoff cannot be in the future")
        if case["mode"] == "current" and (datetime.now(timezone.utc) - cutoff).days > 7:
            warnings.append("Current-mode cutoff is more than seven days old; refresh before acting.")
        sources = load_sources(workspace)
        result["evidence_digest"] = digest_inputs(case, sources)
        values.update(resolve_inputs(case, sources, warnings))
        price_id = case.get("price_input")
        if price_id is not None:
            if price_id not in values or values[price_id]["unit"] != "price" or values[price_id]["value"] <= 0:
                raise ResearchError("price_input must reference a positive price")
            price_at = timestamp(case["price_at"])
            if price_at > cutoff:
                raise ResearchError("price is after the evidence cutoff")
            if (cutoff - price_at).days > 7:
                warnings.append("Price is more than seven days old at cutoff; check investability.")
        elif case.get("scenarios") or case.get("decision", {}).get("posture") not in {"reject", "insufficient"}:
            raise ResearchError("a valuation or investable disposition requires price_input")
        else:
            warnings.append("No market quote; this is an early research rejection or evidence gap.")
        scenarios = case.get("scenarios")
        if not isinstance(scenarios, list):
            raise ResearchError("scenarios must be an array")
        roles = set()
        for scenario in scenarios:
            name = safe_id(scenario["name"])
            if name in models:
                raise ResearchError(f"duplicate scenario: {name}")
            roles.add(scenario.get("role"))
            model = resolve_model(scenario["model"], values)
            if model.get("currency") != case["currency"] or model.get("unit") != case["unit"]:
                raise ResearchError("scenario currency/unit must match the case")
            if model.get("quote_price") != values[price_id]["value"]:
                raise ResearchError("scenario quote price disagrees with case price")
            models[name] = model
            valuations[name] = calculate(model)
        decision = case.get("decision", {})
        posture = decision.get("posture")
        if posture not in {"act", "probe", "watch", "reject", "insufficient"}:
            raise ResearchError("decision posture must be act/probe/watch/reject/insufficient")
        for field in ("reason", "trigger", "opportunity_cost"):
            nonempty(decision.get(field), f"decision.{field}")
        analysis = case.get("analysis", {})
        for field in ("business", "thesis", "counter_thesis"):
            nonempty(analysis.get(field), f"analysis.{field}")
        for field in ("falsifiers", "unknowns"):
            if not isinstance(analysis.get(field), list):
                raise ResearchError(f"analysis.{field} must be an array")
        if not analysis["falsifiers"]:
            raise ResearchError("at least one observable falsifier is required")
        if posture in {"act", "probe"}:
            if case["mode"] == "synthetic" or not is_observed_quote(case):
                raise ResearchError("act/probe needs observed market price and real evidence")
            if not {"base", "adverse"} <= roles:
                raise ResearchError("act/probe needs base and adverse valuation scenarios")
            nonempty(decision.get("size_basis"), "decision.size_basis")
            require_review = True
        if not scenarios:
            if posture not in {"reject", "insufficient"}:
                raise ResearchError("valuation is missing")
            warnings.append("No valuation; this record only supports a research rejection or evidence gap.")
        if price_id is not None and not is_observed_quote(case):
            warnings.append("Price is an analyst assumption; this is a scenario, not an observed quote.")
        review_path = Path(workspace) / "review.json"
        if review_path.exists():
            review = read_json(review_path)
            if review.get("evidence_digest") != result["evidence_digest"]:
                raise ResearchError("review is stale: case or source metadata changed")
            nonempty(review.get("reviewer"), "review.reviewer")
            nonempty(review.get("assessment"), "review.assessment")
            checks = review.get("source_checks", {})
            if not isinstance(checks, dict) or not isinstance(review.get("findings", []), list):
                raise ResearchError("review source_checks must be an object and findings an array")
            for key in required_fact_reviews(case):
                check = checks.get(key, {})
                if not isinstance(check, dict) or check.get("verdict") not in {"supported", "qualified"}:
                    raise ResearchError(f"material fact lacks a support review: {key}")
                nonempty(check.get("reason"), f"review.source_checks.{key}.reason")
                if check["verdict"] == "qualified":
                    warnings.append(f"Qualified evidence: {key}: {check['reason']}")
                    if posture in {"act", "probe"}:
                        raise ResearchError(f"act/probe blocked by qualified material fact: {key}")
            for finding in review.get("findings", []):
                if not isinstance(finding, dict) or finding.get("severity") not in {"info", "warning", "blocker"}:
                    raise ResearchError("review finding requires severity info/warning/blocker")
                nonempty(finding.get("reason"), "finding.reason")
                if finding.get("severity") == "blocker":
                    raise ResearchError(f"review blocker: {finding.get('reason')}")
            result["reviewer"] = review["reviewer"]
            result["review_assessment"] = review["assessment"]
            result["review_findings"] = review.get("findings", [])
        elif require_review:
            raise ResearchError("review.json is required to seal or support act/probe")
        else:
            warnings.append("Independent source entailment and economic review is pending.")
    except (ResearchError, ModelError, ValueError, KeyError, TypeError, OSError) as e:
        errors.append(str(e))
    result["ok"] = not errors
    return result


def render(workspace, check):
    case = read_json(Path(workspace) / "case.json")
    sources = load_sources(workspace)
    lines = [f"# {case['company']} — investment research", "",
             f"Disposition: {case['decision']['posture']} · {case['decision']['reason']}",
             f"Evidence cutoff: {case['as_of']} · Security: {case['security']} · Mode: {case['mode']}",
             f"Money: {case['currency']} {case['unit']}; shares use the same scale; quote is per traded security.",
             f"Evidence digest: `{check['evidence_digest']}`", "",
             "## Business and competing explanations", ""]
    for key in ("business", "thesis", "counter_thesis"):
        lines += [f"{key}: {case['analysis'][key]}", ""]
    lines += ["## Reproducible valuations", ""]
    for name, valuation in check["valuations"].items():
        lines += [f"### {name}", "", "```json", json.dumps(valuation, ensure_ascii=False, indent=2), "```", ""]
    lines += ["## Evidence, assumptions and calculations", "",
              "| Input | Value | Unit | Kind | Basis |", "|---|---:|---|---|---|"]
    clean = lambda s: str(s).replace("|", "\\|").replace("\n", " ")
    link = lambda label, url: f"[{label}]({url})" if url.startswith("https://") else f"{label} ({url})"
    for key, item in case["inputs"].items():
        if item["kind"] == "fact":
            m = sources[item["source_id"]]["metadata"]
            basis = f"{link(item['source_id'], m['url'])} — {item['locator']} ({item['period']})"
        else:
            basis = item.get("expression", item.get("rationale", ""))
        lines.append(f"| {clean(key)} | {check['values'][key]['value']:.8g} | {item['unit']} | {item['kind']} | {clean(basis)} |")
    lines += ["", "## Falsifiers and next action", ""]
    lines += [f"- {x}" for x in case["analysis"]["falsifiers"]]
    lines += ["", f"Trigger: {case['decision']['trigger']}", "",
              f"Opportunity cost: {case['decision']['opportunity_cost']}", "", "Unknowns:", ""]
    lines += [f"- {x}" for x in case["analysis"]["unknowns"]]
    lines += ["", "## Review and limits", "",
              f"Source/economic reviewer: {check.get('reviewer', 'pending')}. Mechanical checks do not establish source entailment or investment skill.", ""]
    if check.get("review_assessment"):
        lines += [check["review_assessment"], ""]
    lines += [f"- Review {f['severity']}: {f['reason']}" for f in check.get("review_findings", [])]
    lines += [f"- {w}" for w in check["warnings"]]
    lines += ["", "## Sources", ""]
    for sid, entry in sources.items():
        m = entry["metadata"]
        lines.append(f"- {link(sid + ': ' + m['title'], m['url'])}; public availability {m['published_at']}; {m['date_basis']}; capture {m['capture_kind']}.")
    return "\n".join(lines) + "\n"


def seal(workspace):
    workspace = Path(workspace)
    check = audit(workspace, require_review=True)
    if not check["ok"]:
        raise ResearchError("; ".join(check["errors"]))
    runs = workspace / "runs"
    runs.mkdir(exist_ok=True)
    identity = {"evidence_digest": check["evidence_digest"],
                "review": read_json(workspace / "review.json"),
                "engine": {name: sha(file.read_bytes()) for name, file in engine_files().items()}}
    run_id = sha(canonical(identity))[:20]
    target = runs / run_id
    if target.exists():
        raise ResearchError(f"this evidence state is already sealed: {target}")
    staging = Path(tempfile.mkdtemp(prefix=".pending-", dir=runs))
    try:
        shutil.copy2(workspace / "case.json", staging / "case.json")
        shutil.copy2(workspace / "review.json", staging / "review.json")
        shutil.copytree(workspace / "sources", staging / "sources")
        snapshot_check = audit(staging, require_review=True)
        if (not snapshot_check["ok"] or snapshot_check.get("evidence_digest") != check["evidence_digest"]
                or read_json(staging / "review.json") != identity["review"]):
            raise ResearchError("inputs changed while sealing; retry from a stable workspace")
        (staging / "engine").mkdir()
        for name, file in engine_files().items():
            shutil.copy2(file, staging / "engine" / name)
            if sha((staging / "engine" / name).read_bytes()) != identity["engine"][name]:
                raise ResearchError("engine changed while sealing; retry from stable code")
        write_json(staging / "audit.json", snapshot_check)
        (staging / "report.md").write_text(render(staging, snapshot_check), encoding="utf-8")
        hashes = {p.relative_to(staging).as_posix(): sha(p.read_bytes())
                  for p in sorted(staging.rglob("*")) if p.is_file()}
        write_json(staging / "manifest.json", {"schema_version": 1, "created_at": now(),
                   "engine_version": VERSION, "run_id": run_id,
                   "evidence_digest": check["evidence_digest"], "files": hashes})
        staging.rename(target)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return {"run": str(target.resolve()), "report": str((target / "report.md").resolve()), "digest": check["evidence_digest"]}


def verify_run(path):
    path = Path(path)
    manifest = read_json(path / "manifest.json")
    expected = manifest["files"]
    actual = {p.relative_to(path).as_posix() for p in path.rglob("*")
              if p.is_file() and p.relative_to(path).as_posix() != "manifest.json"}
    if actual != set(expected):
        raise ResearchError("sealed file inventory changed")
    for rel, digest in expected.items():
        if Path(rel).is_absolute() or ".." in Path(rel).parts:
            raise ResearchError("unsafe manifest path")
        file = path / rel
        if file.is_symlink() or sha(file.read_bytes()) != digest:
            raise ResearchError(f"sealed file changed: {rel}")
    if digest_inputs(read_json(path / "case.json"), load_sources(path)) != manifest["evidence_digest"]:
        raise ResearchError("sealed evidence digest does not match its manifest")
    identity = {"evidence_digest": manifest["evidence_digest"], "review": read_json(path / "review.json"),
                "engine": {name: sha((path / "engine" / name).read_bytes()) for name in engine_files()}}
    expected_id = sha(canonical(identity))[:20]
    if expected_id != manifest.get("run_id") or path.name != expected_id:
        raise ResearchError("sealed content identity changed")
    return {"ok": True, "files_verified": len(expected), "evidence_digest": manifest["evidence_digest"]}


def search_sources(workspace, query, limit=8):
    case = read_json(Path(workspace) / "case.json")
    cutoff = timestamp(case["as_of"])
    terms = query.casefold().split()
    matches = []
    for sid, source in load_sources(workspace).items():
        m = source["metadata"]
        if not m["published_at"] or timestamp(m["published_at"]) > cutoff:
            continue
        for n, line in enumerate(source["text"].splitlines(), 1):
            if terms and all(t in line.casefold() for t in terms):
                matches.append({"source": sid, "line": n, "text": line[:600], "url": m["url"]})
                if len(matches) >= limit:
                    return matches
    return matches


def compare_runs(old, new):
    verify_run(old)
    verify_run(new)
    a, b = read_json(Path(old) / "case.json"), read_json(Path(new) / "case.json")
    if (a["company"], a["security"]) != (b["company"], b["security"]):
        raise ResearchError("compare requires the same company and security")
    return {"from": a["as_of"], "to": b["as_of"], "old_decision": a["decision"],
            "new_decision": b["decision"], "changed_inputs": {
                k: {"old": a["inputs"].get(k), "new": b["inputs"].get(k)}
                for k in sorted(set(a["inputs"]) | set(b["inputs"]))
                if a["inputs"].get(k) != b["inputs"].get(k)},
            "old_valuations": read_json(Path(old) / "audit.json")["valuations"],
            "new_valuations": read_json(Path(new) / "audit.json")["valuations"]}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    i = sub.add_parser("init", help="Create an editable research case without replacing files")
    i.add_argument("workspace", type=Path)
    for arg in ("company", "security", "cutoff", "currency", "unit"):
        i.add_argument("--" + arg, required=True)
    i.add_argument("--mode", choices=["current", "historical", "synthetic"], default="current")
    s = sub.add_parser("source", help="Import a dated UTF-8 document or explicitly labeled extract")
    s.add_argument("workspace", type=Path)
    for arg in ("id", "file", "url", "title", "date-basis"):
        s.add_argument("--" + arg, required=True)
    s.add_argument("--published-at", help="Verified public availability, not financial period-end")
    s.add_argument("--capture-kind", choices=["document", "extract", "synthetic"], required=True)
    for name in ("check", "render", "seal", "verify"):
        c = sub.add_parser(name)
        c.add_argument("workspace", type=Path)
    s = sub.add_parser("search")
    s.add_argument("workspace", type=Path)
    s.add_argument("query")
    c = sub.add_parser("compare")
    c.add_argument("old", type=Path)
    c.add_argument("new", type=Path)
    args = p.parse_args()
    try:
        if args.command == "init":
            out = init_workspace(args.workspace, args.company, args.security, args.cutoff, args.mode, args.currency, args.unit)
        elif args.command == "source":
            out = add_source(args.workspace, args.id, args.file, args.url, args.title, args.published_at, args.date_basis, args.capture_kind)
        elif args.command in {"check", "render"}:
            out = audit(args.workspace)
            if args.command == "render" and out["ok"]:
                print(render(args.workspace, out))
                return 0
            print(json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False))
            return 0 if out["ok"] else 2
        elif args.command == "seal":
            out = seal(args.workspace)
        elif args.command == "verify":
            out = verify_run(args.workspace)
        elif args.command == "search":
            out = search_sources(args.workspace, args.query)
        else:
            out = compare_runs(args.old, args.new)
        print(json.dumps(out, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (ResearchError, ModelError, ValueError, KeyError, TypeError, OSError) as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
