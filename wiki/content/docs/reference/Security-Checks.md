---
title: Security Checks
weight: 7
---

What scans the image and a server of it, and when. A check fails on any finding that is neither fixed nor accepted, and each accepted finding has its reason in the repository, beside the check that accepts it.

## On every build

The **Publish** workflow builds the image for amd64 and arm64, each on a runner of its own architecture, on every push to `main`, on a manual run and every week, and runs `tools/security/assess.sh` with `SECURITY_SCOPE=fast` against a server of each before publishing them:

- Trivy over the image, which fails on a secret, and on a HIGH or CRITICAL vulnerability that has a fixed version, unless `tools/security/trivyignore` waives it.
- ZAP's baseline scan of both ports, against `tools/security/zap-baseline.conf`.
- testssl.sh on the HTTPS port, against `tools/security/testssl-accepted`.
- nmap, which must find only the webhook service's and the web interface's ports open.
- The checks of `tools/security/checks.py`, below.

The images are published, to Docker Hub and GitHub Container Registry, only when every check passes for both, and each architecture's reports are kept with the run as the artifact `security-reports-linux-amd64` or `security-reports-linux-arm64`. A vulnerability published with a fix can stop a publish until the image is rebuilt with the fix or the finding is waived with its reason.

## Before a release

`tools/security/assess.sh` assesses a server of the image as the internet reaches it. The server runs on a Docker network of its own that reaches nothing outside, beside an empty Jellyfin set up for the run, with HTTPS on a certificate from a CA made for the run and sign-in on, with an admin account and a view-only one. Every client reaches it by its host name.

- Trivy and Grype read the image's packages, Dockle its configuration, and semgrep the source the image was built from.
- Signed out, ZAP's baseline scan, nuclei and nikto read both ports, testssl.sh the HTTPS port and nmap every port. The web interface takes 300 requests a minute from one address, so its scans keep under that, each from an address of its own.
- `tools/security/checks.py` makes the checks a scanner cannot judge: eight simultaneous first-account setups, of which exactly one may succeed; every route the OpenAPI schema lists refused signed out, and every changing one refused to the view-only account, which can still read every page; names that climb out of the template, backup, log and asset folders; bodies far over any request's size, declared and streamed; TRACE and cross-origin preflights; the headers of both services; the webhook service's keys; the page log's size and rate limits; and the sign-in lockout, with and without forged addresses.
- Last, since it changes what it scans, ZAP spiders and actively scans the web interface signed in as the owner, with the routes of its OpenAPI schema, kept away from those that sign in or out or replace the databases, and stopped after 25 minutes, before the owner's token runs out.

`tools/security/judge.py` then holds every finding of ZAP's active scan, nuclei, nikto, semgrep, Grype and Dockle against `tools/security/accepted.tsv`, which names each accepted finding, where it may occur and why it is accepted. Grype's findings are judged as Trivy's are, at HIGH and CRITICAL with a fixed version. A finding the file does not accept, a failed check or a missing report fails the assessment.

Start it from the repository's Actions tab: the **Security assessment** workflow builds the image of the chosen branch or tag, assesses it, and keeps every report as the artifact `security-assessment`. An assessment takes about 70 minutes, most of it nikto and ZAP's active scan at the web interface's pace. On a test host with Docker:

```bash
bash tools/security/assess.sh IMAGE SOURCE
```

`SOURCE` is the directory of the Jellynouncer source the image was built from. `SECURITY_REPORTS` chooses the directory for the reports, `security-assessment` in the working directory by default, and `SECURITY_SCOPE=fast` runs only what every build runs.

## The reports

| File | What it holds |
|---|---|
| `trivy.json`, `trivy.txt` | Trivy's findings of every severity, and the gate's table |
| `grype.json`, `dockle.json` | Grype's findings in the image's packages and Dockle's in its configuration |
| `semgrep.json` | semgrep's findings in the source, and the files and rules it could not read |
| `zap-web.json`, `zap-webhook.json` | ZAP's baseline alerts for each port; `.html` beside each is the same for reading |
| `zap-active.json` | ZAP's alerts from the signed-in active scan, with each address raised at; `zap-active.plan.txt` is the plan it ran, the token left out |
| `testssl-9000.json`, `testssl-9000.txt` | testssl.sh's findings on the HTTPS port |
| `nmap.txt` | The ports nmap found open |
| `nuclei-PORT.jsonl`, `nikto-PORT.json` | nuclei's and nikto's findings on each port |
| `checks-NAME.txt` | Each group of targeted checks, a line per check |
| `judge.txt` | Each scanner finding, accepted with its reason or not |
| `container.log` | The server's log over the whole run |
