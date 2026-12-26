"""Read-only, advisory quality reports. Never relay source, fragments or raw tool output."""
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
import re
import subprocess

LABELS = {
    "maintainability": "PhpCodeArcheology",
    "web": "Biome",
    "duplicates": "jscpd",
}
WEB = {".js", ".cjs", ".mjs", ".jsx", ".ts", ".cts", ".mts", ".tsx", ".css"}
LANGUAGES = WEB | {
    ".php", ".twig", ".html", ".scss", ".dart", ".java", ".kt", ".sql", ".sh",
    ".py", ".rb", ".cs", ".cpp", ".rs", ".go", ".vue",
}
EXCLUDE = {"vendor", "node_modules", "dist", "build", "coverage", "var", ".next", "ci", ".git"}


class Incomplete(Exception):
    """Fixed messages only. No raw subprocess errors or input strings."""


def select(paths, stage):
    def relevant(p):
        if EXCLUDE.intersection(p.parts) or p.name.endswith((".min.css", ".min.js")):
            return False
        if stage == "maintainability":
            return p.parts[0] == "src" and p.suffix == ".php"
        return p.suffix in (WEB if stage == "web" else LANGUAGES)
    return {p.as_posix() for p in paths if relevant(p)}


def snapshot(api, revision, stage, target):
    """Materialize only regular, tracked source blobs. No checkout or project hooks."""
    if not re.fullmatch(r"[a-f0-9]{40}|HEAD", revision):
        raise Incomplete("Invalid source revision.")
    tree = api.git("ls-tree", "-r", "-z", revision)
    entries = {}
    for entry in tree.split("\0"):
        if not entry:
            continue
        meta, name = entry.split("\t", 1)
        mode, kind, oid = meta.split()
        if not select([Path(name)], stage):
            continue
        if mode not in ("100644", "100755") or kind != "blob" or not api.safe_path(name):
            raise Incomplete("Unsafe source path. Review the selected files.")
        entries[name] = oid
    if len(entries) > 2000:
        raise Incomplete("Source limit exceeded. Split this analysis by component.")
    size = 0
    for name, oid in entries.items():
        dest = target / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        size += int(api.git("cat-file", "-s", oid))
        if size > 16000000:
            raise Incomplete("Source snapshot exceeds 16 MB. Split the component.")
        with dest.open("xb") as out:
            subprocess.run(["git", "cat-file", "blob", oid], stdout=out, env=api.env, cwd=api.ROOT,
                           check=True, timeout=20, stderr=subprocess.DEVNULL)
    return entries


def location(value, root, selected):
    if not isinstance(value, str) or not value:
        return None
    path = Path(value)
    if path.is_absolute():
        try:
            path = path.relative_to(root)
        except ValueError:
            return None
    if path.as_posix() in selected:
        return path.as_posix()
    choices = [f for f in selected if f.endswith("/" + path.as_posix())]
    return choices[0] if len(choices) == 1 else None


def number(metrics, key):
    value = metrics.get(key)
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise Incomplete("Invalid numeric metric. Verify the pinned report schema.")
    return value


# Only measurements are read. Free-form tool messages may include private code.
RULES = {
    "files": [
        ("loc", 400, "lines", "Separate unrelated responsibilities."),
        ("duplicatedLines", 0, "potentially duplicated lines", "Review repeated logic before extracting shared code."),
    ],
    "classes": [
        ("loc", 300, "lines in class", "Split independent responsibilities."),
        ("usesCount", 20, "dependencies", "Check whether this class coordinates too many collaborators."),
        ("unusedPrivateMethodCount", 0, "possibly unused private methods", "Verify indirect calls before removing code."),
    ],
    "functions": [
        ("loc", 30, "lines in routine", "Extract a focused helper if it improves readability."),
        ("cc", 10, "cyclomatic complexity", "Simplify branches and cover edge cases."),
        ("cognitiveComplexity", 15, "cognitive complexity", "Use guard clauses to reduce nesting."),
        ("parameterCount", 4, "parameters", "Consider grouping related arguments."),
    ],
}


def parse_php(data, root, selected):
    if data.get("toolVersion") != "2.11.2" or data.get("version") != "1.0":
        raise Incomplete("Unexpected PhpCodeArcheology report version.")
    if not all(isinstance(data.get(key), list) for key in ("files", "classes", "functions", "problems")):
        raise Incomplete("Missing PhpCodeArcheology report sections.")
    paths, measures, complexity, cognitive, indices = set(), {}, [], [], []
    for group, rules in RULES.items():
        for entry in data[group]:
            m = entry["metrics"]
            name = entry["name"]
            path = next((p for p in (
                location(m.get(k), root, selected) for k in ("sourceFile", "filePath", "fileName")
            ) if p), None)
            if group == "files":
                path = path or location(name, root, selected)
                if not path or path in paths:
                    raise Incomplete("File inventory mismatch in the quality report.")
                paths.add(path)
                indices.append(number(m, "maintainabilityIndex"))
            if group == "classes" and not path:
                path = location(name.split("\\")[-1] + ".php", root, selected)
            if group == "functions":
                complexity.append(number(m, "cc"))
                if "cognitiveComplexity" in m:
                    cognitive.append(number(m, "cognitiveComplexity"))
            for metric, threshold, label, advice in rules:
                if metric not in m:
                    continue
                value = number(m, metric)
                identity = (group, path or "", name if group != "files" else "", metric)
                measures[identity] = (value, threshold, label, advice, m.get("startLine", 1))
            if group == "files" and indices[-1] < 65:
                measures[(group, path, "", "mi")] = (
                    65 - indices[-1], 0, "points below maintainability target 65",
                    "Reduce complexity or break up large routines.", 1)
    if not selected or paths != set(selected) or not indices:
        raise Incomplete("The PHP report did not cover every selected source file.")
    details = f"{len(paths)} files · {len(data['classes'])} classes · {len(complexity)} routines"
    if complexity:
        details += f" · peak cyclomatic complexity {max(complexity):g}"
    if cognitive:
        details += f" · peak cognitive complexity {max(cognitive):g}"
    details += f" · lowest file maintainability index {min(indices):.1f}."
    return details, measures


def php_report(api, binary, root, selected):
    # Both snapshots use the same post-2.7 formulas. No existing report is migrated.
    (root / "php-codearch-config.yaml").write_text(
        'include: ["src"]\nacknowledgedVersion: "2.7.0"\nreportType: "json"\nreportDir: "out"\n')
    proc = api.run(["php", "-d", "memory_limit=512M", binary, "--no-color",
                    "--report-type=json", "--report-dir=" + str(root / "out"), "src"], root, 120)
    output = proc.stdout + proc.stderr
    counts = re.search(r"Analysed\s+(\d+) of (\d+) files? successfully", output)
    report = root / "out/json/report.json"
    if proc.returncode or "Aborted." in output or not counts or not report.is_file():
        raise Incomplete("No complete PHP report. Check the analyzer runtime, configuration and source syntax.")
    if int(counts[1]) != len(selected) or int(counts[2]) != len(selected):
        raise Incomplete("Partial analysis. Check for unsupported or invalid PHP files.")
    return parse_php(json.loads(report.read_text()), root, selected)


def php_review(api, binary, root, selected, base):
    head = php_report(api, binary, root, selected)
    old_root = api.temp / "reference"
    original = snapshot(api, base, "maintainability", old_root)
    if original == selected:
        reference = head[1]
    elif original:
        reference = php_report(api, binary, old_root, original)[1]
    else:
        reference = {}
    findings = []
    for identity, (value, threshold, label, fix, line) in head[1].items():
        if value <= threshold:
            continue
        before = reference.get(identity)
        if before is None or before[0] <= threshold:
            change = "New"
        elif value > before[0]:
            change = f"Increased from {before[0]:g}"
        elif value < before[0]:
            change = f"Improved from {before[0]:g}"
        else:
            change = "Existing"
        findings.append((identity[1], line, f"{change} · {value:g} {label}. {fix}"))
    return head[0] + f" Reference {base[:8]}.", findings


BIOME_RULES = {
    "noImplicitCoercions": "Use an explicit conversion such as Boolean(value) to clarify the intended type.",
    "noExcessiveLinesPerFunction": "Group related steps into smaller, named functions to make the flow easier to follow.",
    "noExcessiveCognitiveComplexity": "Simplify nested conditions and extract well-named operations.",
    "noUnusedVariables": "Remove the unused binding after checking for side effects.",
    "noUnusedImports": "Remove the unused import or use a side-effect import explicitly.",
    "noDuplicateProperties": "Check the duplicate CSS declaration and retain the intended fallback.",
    "noUselessElse": "Drop the redundant else after an early return.",
    "noForEach": "Consider a for-of loop when it improves control flow.",
}


def web_review(api, binary, root, selected):
    (root / "biome.json").write_text("{}")
    cmd = [binary, "lint", "--only=complexity", "--only=correctness/noUnusedVariables",
           "--only=correctness/noUnusedImports", "--only=suspicious/noDuplicateProperties",
           "--only=complexity/noExcessiveCognitiveComplexity", "--reporter=json",
           "--max-diagnostics=200", "."]
    proc = api.run(cmd, root, 90)
    data = json.loads(proc.stdout)
    info = data["summary"]
    if proc.returncode not in (0, 1) or (proc.returncode and not data["diagnostics"]):
        raise Incomplete("Biome ended without a usable result.")
    if info["skipped"] or info["diagnosticsNotPrinted"] or info["unchanged"] < len(selected):
        raise Incomplete("Partial Biome report. Review skipped files or diagnostic limits.")
    findings = []
    for entry in data["diagnostics"]:
        loc = entry["location"]
        path = location(loc.get("path"), root, selected)
        if not path:
            raise Incomplete("Biome returned an unexpected source location.")
        key = str(entry.get("category", "")).split("/")[-1]
        if not re.fullmatch(r"[A-Za-z0-9]{1,70}", key):
            key = "Review"
        hint = BIOME_RULES.get(key, "Review this Biome rule and simplify the expression if appropriate.")
        findings.append((path, loc["start"]["line"], f"{key} · {hint}"))
    return f"{len(selected)} web files · complexity, unused bindings and redundant expressions.", findings


FORMATS = {
    ".sh": "Shell", ".php": "PHP", ".js": "JavaScript", ".ts": "TypeScript",
    ".jsx": "JSX", ".tsx": "TSX", ".dart": "Dart", ".java": "Java", ".kt": "Kotlin",
    ".sql": "SQL", ".css": "CSS", ".scss": "SCSS", ".twig": "Twig", ".html": "HTML",
    ".py": "Python", ".cs": "C#", ".cpp": "C++", ".go": "Go", ".rs": "Rust",
    ".rb": "Ruby", ".vue": "Vue",
}


def language_details(data, root, selected):
    """Keep the per-file estimate separate from the PHP per-routine metrics."""
    inventory = Counter(Path(name).suffix for name in selected)
    files = defaultdict(dict)
    seen = set()
    for row in data["summary"]["files"]:
        name = location(row["path"], root, selected)
        if not name or name in seen:
            raise Incomplete("Unexpected file in the language breakdown.")
        seen.add(name)
        files[Path(name).suffix][name] = number(row, "complexity")
    if len(seen) != data["statistics"]["total"]["sources"]:
        raise Incomplete("The language breakdown does not match the scan inventory.")
    for ext, count in sorted(inventory.items()):
        group = files[ext]
        detail = f"{len(group)} of {count} files eligible for duplicate detection."
        peak = ""
        if group and ext not in {".css", ".scss", ".twig", ".html"}:
            candidate = max(group, key=group.get)
            if group[candidate] > 0:
                peak = candidate
                detail += f" Highest estimated file complexity: {group[peak]:g}."
        yield "jscpd · " + FORMATS.get(ext, ext[1:].upper()), detail, peak


def test_path(name):
    path = Path(name.lower())
    return bool({"test", "tests", "__tests__", "spec"}.intersection(path.parts)
                or re.search(r"(?:[.]spec|[.]test|Test)[.]", Path(name).name))


def duplication_review(api, binary, root, selected):
    report = api.temp / "clones"
    proc = api.run([binary, "--absolute", "--min-lines", "6", "--min-tokens", "65",
                    "--summary", "--summary-by", "complexity", "--summary-top", "2000",
                    "--reporters", "json", "--output", str(report), "."], root, 90)
    if proc.returncode:
        raise Incomplete("Duplicate scan did not complete.")
    data = json.loads((report / "jscpd-report.json").read_text())
    total, findings = data["statistics"]["total"], []
    if not total["sources"] or total["clones"] != len(data["duplicates"]):
        raise Incomplete("No eligible sources or inconsistent clone count.")
    languages = list(language_details(data, root, selected))
    with_tests = 0
    for pair in data["duplicates"]:
        first, second = pair["firstFile"], pair["secondFile"]
        a, b = [location(item["name"], root, selected) for item in (first, second)]
        if not a or not b:
            raise Incomplete("Unrecognized duplicate source path.")
        with_tests += int(test_path(a) or test_path(b))
        msg = f"{int(pair['lines'])} lines also at {b} L{int(second['start'])}. Share logic only if both blocks serve the same purpose."
        findings.append((a, first["start"], msg))
    detail = (f"{total['sources']} eligible files · {total['clones']} duplicate blocks · "
              f"{number(total, 'percentage'):.1f}% duplicated lines. "
              f"Pairs involving test files: {with_tests}. Minimum 6 lines and 65 tokens.")
    return detail, findings, languages


def review(api, stage, config):
    root = api.temp / "sources"
    current = snapshot(api, "HEAD", stage, root)
    name = LABELS[stage]
    if not current:
        return api.record(name, "Not applicable", "No matching tracked source files.")
    languages = []
    if stage == "maintainability":
        details, findings = php_review(api, api.binary("phpcodearcheology.phar"), root, current, config["base"])
    elif stage == "web":
        details, findings = web_review(api, api.binary("biome"), root, current)
    else:
        details, findings, languages = duplication_review(api, api.binary("jscpd"), root, current)
    api.record(name, "Advisory", details)
    for label, message, path in languages:
        api.record(label, "Advisory", message, path)
    for path, line, message in findings[:50]:
        api.record(name, "Warning", message, path, line)
    if len(findings) > 50:
        api.record(name, "Warning", f"{len(findings)} findings. Showing the first 50 locations.")
