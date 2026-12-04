"""Holds the findings of assess.sh's scanners against the accepted list.

judge.py REPORTS ACCEPTED

Reads from REPORTS ZAP's active scan of the web interface, nuclei's and nikto's reports of each port, semgrep's of
the source, Grype's of the image's packages (its High and Critical findings that have a fixed version) and Dockle's
of the image's configuration, and prints one line per finding: accepted, with the reason, or not accepted. A ZAP alert is judged once per address it was raised at. Exits 1
when a finding is not accepted or a report is missing, since a scan that wrote nothing has not shown there is
nothing.

ACCEPTED holds one accepted finding a line: the tool, the finding's id, where it may occur and the reason, separated
by tabs; lines starting with # are comments. A ZAP id is the alert's plugin id, a nuclei id its template, with the
matcher after a colon when the template names one, a nikto id its test, a semgrep id its rule, a Grype id the
vulnerability and a Dockle id its check. Where is a regular expression searched in the finding's address, for
semgrep in its path and line, for Grype in the package's name and version, and for Dockle in its alerts, each
followed by a space and the finding's name or message, so a line can accept one header nikto names and not the
next; .* accepts the id anywhere. An accepted line no finding matched is reported, so the list can lose it.
"""

import json
import os
import re
import sys

PORTS = ("1984", "9000")
# Grype findings at these severities that have a fixed version are judged, as Trivy's gate judges its own; the rest
# wait on the base image's packages and are counted
GRYPE_JUDGED = ("High", "Critical")
# Dockle findings at these levels are judged; INFO and PASS are not
DOCKLE_JUDGED = ("FATAL", "WARN")


def accepted_list(path):
    rows = []
    with open(path, encoding="utf-8") as lines:
        for number, line in enumerate(lines, 1):
            text = line.rstrip("\n")
            if not text.strip() or text.lstrip().startswith("#"):
                continue
            fields = [field.strip() for field in text.split("\t")]
            if len(fields) != 4 or not all(fields):
                raise SystemExit(f"{path}:{number}: expected tool, id, where and reason, separated by tabs")
            tool, ident, where, reason = fields
            rows.append({"tool": tool, "id": ident, "where": re.compile(where), "text": where,
                         "reason": reason, "used": 0})
    return rows


def read_json(path, missing):
    """The report's JSON, or None after noting it as unreadable, as a scan still writing it or one that failed
    leaves it; an unreadable report fails the assessment as a missing one does."""
    try:
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)
    except (ValueError, OSError) as error:
        missing.append(f"{path} (unreadable: {error})")
        return None


def report_path(reports, name, missing):
    """The report's path, or None after noting it as missing."""
    path = os.path.join(reports, name)
    if os.path.exists(path):
        return path
    missing.append(path)
    return None


def zap_findings(reports, missing):
    path = report_path(reports, "zap-active.json", missing)
    if not path:
        return
    for site in (read_json(path, missing) or {}).get("site", []):
        for alert in site.get("alerts", []):
            instances = alert.get("instances") or [{"uri": site.get("@name", ""), "method": ""}]
            for instance in instances:
                where = f"{instance.get('method', '')} {instance.get('uri', '')}".strip()
                yield "zap", str(alert.get("pluginid", "")), alert.get("riskdesc", ""), alert.get("alert", ""), where


def nuclei_findings(reports, missing):
    for port in PORTS:
        path = report_path(reports, f"nuclei-{port}.jsonl", missing)
        if not path:
            continue
        with open(path, encoding="utf-8") as lines:
            for line in lines:
                if not line.strip():
                    continue
                try:
                    result = json.loads(line)
                except ValueError as error:
                    missing.append(f"{path} (unreadable line: {error})")
                    continue
                info = result.get("info", {})
                ident = result.get("template-id", "")
                if result.get("matcher-name"):
                    ident += ":" + result["matcher-name"]
                extracted = ",".join(result.get("extracted-results") or [])
                name = info.get("name", "") + (f" [{extracted}]" if extracted else "")
                yield "nuclei", ident, info.get("severity", ""), name, result.get("matched-at", "")


def nikto_findings(reports, missing):
    for port in PORTS:
        path = report_path(reports, f"nikto-{port}.json", missing)
        if not path:
            continue
        data = read_json(path, missing) or []
        for host in data if isinstance(data, list) else [data]:
            for item in host.get("vulnerabilities", []):
                where = f"{item.get('method', '')} :{port}{item.get('url', '')}".strip()
                yield "nikto", str(item.get("id", "")), "", item.get("msg", ""), where


def semgrep_findings(reports, missing):
    path = report_path(reports, "semgrep.json", missing)
    if not path:
        return
    data = read_json(path, missing) or {}
    for result in data.get("results", []):
        extra = result.get("extra", {})
        message = " ".join(extra.get("message", "").split())[:120]
        where = f"{result.get('path', '')}:{result.get('start', {}).get('line', '')}"
        yield "semgrep", result.get("check_id", ""), extra.get("severity", ""), message, where
    print(f"semgrep: {len(data.get('errors', []))} files or rules it could not read, as semgrep.json lists")


def grype_findings(reports, missing):
    path = report_path(reports, "grype.json", missing)
    if not path:
        return
    counted = 0
    for match in (read_json(path, missing) or {}).get("matches", []):
        vulnerability = match.get("vulnerability", {})
        artifact = match.get("artifact", {})
        severity = vulnerability.get("severity", "")
        fix = vulnerability.get("fix", {})
        if severity not in GRYPE_JUDGED or fix.get("state") != "fixed":
            counted += 1
            continue
        where = f"{artifact.get('name', '')} {artifact.get('version', '')}"
        yield "grype", vulnerability.get("id", ""), severity, f"fixed in {','.join(fix.get('versions') or [])}", where
    print(f"grype: {counted} findings below High or without a fixed version, as grype.json lists")


def dockle_findings(reports, missing):
    path = report_path(reports, "dockle.json", missing)
    if not path:
        return
    for detail in (read_json(path, missing) or {}).get("details", []):
        if detail.get("level") in DOCKLE_JUDGED:
            where = "; ".join(detail.get("alerts") or [])
            yield "dockle", detail.get("code", ""), detail.get("level", ""), detail.get("title", ""), where


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: judge.py REPORTS ACCEPTED")
    reports, accepted_path = sys.argv[1], sys.argv[2]
    accepted = accepted_list(accepted_path)
    missing = []
    findings = {}
    for source in (zap_findings, nuclei_findings, nikto_findings, semgrep_findings, grype_findings,
                   dockle_findings):
        for finding in source(reports, missing):
            findings[finding] = findings.get(finding, 0) + 1
    refused = 0
    for (tool, ident, severity, name, where), count in findings.items():
        times = f" ({count} times)" if count > 1 else ""
        row = next((row for row in accepted
                    if row["tool"] == tool and row["id"] == ident and row["where"].search(f"{where} {name}")), None)
        if row:
            row["used"] += count
            print(f"accepted {tool} {ident} {where}{times}: {row['reason']}")
        else:
            refused += count
            print(f"not accepted {tool} {ident} {severity} {name} at {where}{times}")
    for path in missing:
        print(f"missing report {path}")
    for row in accepted:
        if not row["used"]:
            print(f"no finding matched accepted {row['tool']} {row['id']} {row['text']}")
    total = sum(findings.values())
    print(f"{total} findings: {total - refused} accepted, {refused} not accepted; {len(missing)} reports missing")
    return 1 if refused or missing else 0


if __name__ == "__main__":
    sys.exit(main())
