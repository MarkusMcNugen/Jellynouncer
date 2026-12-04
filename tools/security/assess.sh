#!/bin/bash
# The security assessment of IMAGE as the internet reaches it. A Jellynouncer
# of IMAGE runs on a Docker network of its own that reaches nothing outside,
# beside a Jellyfin with an empty library set up for the run, with a Discord
# address that leads nowhere, the web interface on HTTPS with a certificate
# made for the run, and sign-in on with an admin account and a view-only one.
# Every client reaches it by its host name. Trivy and Grype read the image's
# packages and files and Dockle its configuration; semgrep reads the source
# the image was built from. Signed out, ZAP's baseline scan, nuclei and nikto
# read both ports, testssl.sh the HTTPS port and nmap every port. checks.py
# then makes the checks a scanner cannot judge: the race for the first
# account, every route signed out and as the viewer, path traversal, body
# limits, methods, headers, the webhook service's keys, the page log's rate
# limit and the sign-in lockout with and without forged addresses. Last,
# since it changes what it scans, ZAP spiders and actively scans the web
# interface signed in as the owner, kept away from the routes that sign in or
# out or replace the databases. judge.py holds the scanners' findings against
# accepted.tsv. Scanners that fetch their own databases or rules run on
# Docker's default network and never reach the server; the web interface's
# 300 requests a minute for each address paces those that do.
#
# tools/security/assess.sh IMAGE SOURCE
#
# SOURCE is the directory of the Jellynouncer source IMAGE was built from.
# SECURITY_SCOPE=fast runs only what every image build runs: Trivy, ZAP's
# baseline scan, testssl.sh, nmap and checks.py. Every report goes to
# SECURITY_REPORTS, security-assessment in the working directory by default. Prints a line per step and per check; the status is 1
# when a check fails or a finding is not accepted.
set -uo pipefail

TOOLS=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
readonly TOOLS
readonly TRIVY=docker.io/aquasec/trivy:0.76.2@sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb
readonly ZAP=ghcr.io/zaproxy/zaproxy:2.17.1@sha256:d0fa70b1d435b883ed66ab97f8b50a5406dc75e9fbaeef80a8884293c8f9437c
readonly TESTSSL=docker.io/drwetter/testssl.sh:3.2@sha256:4d416222ad11e88e16c715e99ebb159a8f535e2f052dd722099e0a3955202e82
readonly CURL=docker.io/curlimages/curl:8.23.0@sha256:3fb7e13e5d179a845c97d78204f3f1064d1907037f26a3ebf91710571151fd93
readonly JELLYFIN=docker.io/jellyfin/jellyfin:12.4.20261026-211555@sha256:fea863d0cd9ec445985d9c75fc6ed64e38a1d2766cf0c250a33d553f4fc1b771
readonly GRYPE=docker.io/anchore/grype:v0.122.1@sha256:661583704a253c0448ed63998b5ea2cd9d5a76ee71eedc4aed439b8ce3e93a1c
readonly DOCKLE=docker.io/goodwithtech/dockle:v0.4.15@sha256:eade932f793742de0aa8755406c7677cd7696f8675b6180926f7eeffa7abe6b9
readonly SEMGREP=docker.io/semgrep/semgrep:1.187.0@sha256:0c8dfa7aa1ca8c50233ec9110e8cd88d139dedd603d56507493f74c6f4b3e062
readonly NMAP=docker.io/instrumentisto/nmap:7.98-r2@sha256:96f6ed194519b62421a1a1c57809e65a7f94d2aa1c8c25676f247e5e148c0827
readonly NUCLEI=docker.io/projectdiscovery/nuclei:v3.11.1@sha256:582d5546902e67052097cb2d07296c642d50a1afc5e44623cb038845df9a32eb
readonly NIKTO=ghcr.io/sullo/nikto:2.6.1@sha256:2ea1d2107af52638445807059f8ae2877b9fb8aed7792771dd1dc1d31c5016dd
# A private range no other test network here takes; the server and Jellyfin
# have fixed addresses and the clients take theirs from the start of the range
readonly SUBNET=10.89.92.0/24
readonly TARGET=10.89.92.10
readonly JELLYFIN_ADDRESS=10.89.92.11
readonly HOST=jnsec.test
readonly WEBHOOK_PORT=1984
# The web interface over HTTPS, which takes the place of 1985 once a
# certificate is set up
readonly WEB_PORT=9000
# Fixed addresses for the clients whose requests count against their own
# address, so a ban or a rate limit on one leaves the others alone: the
# script's own requests, the owner's and the viewer's checks, the signed-out
# checks, the rest of the checks, and the checks that ban or limit themselves.
# Scanners take addresses from the start of the range.
readonly SETUP_IP=10.89.92.49
readonly OWNER_IP=10.89.92.50
readonly VIEWER_IP=10.89.92.51
readonly SIGNED_OUT_IP=10.89.92.52
readonly CHECKS_IP=10.89.92.53
readonly AUTH_IP_1=10.89.92.54
readonly AUTH_IP_2=10.89.92.55
readonly LOCK_IP=10.89.92.60
readonly FORGE_IP=10.89.92.61
readonly RATE_IP=10.89.92.62
readonly NUCLEI_IP=10.89.92.70
readonly NIKTO_IP=10.89.92.71
readonly ZAP_IP=10.89.92.72
# Requests a second for a scanner of the web interface, under its 300 a minute
readonly PACE=4
# The ports nmap may find open: the webhook service and the web interface
readonly OPEN_PORTS="$WEBHOOK_PORT $WEB_PORT"

IMAGE=${1:-}
SOURCE=${2:-}
if [[ -z $IMAGE || ! -f $SOURCE/jellynouncer/web_api.py ]]; then
    printf 'usage: %s IMAGE SOURCE (the Jellynouncer source directory IMAGE was built from)\n' "$0" >&2
    exit 2
fi
SOURCE=$(cd "$SOURCE" && pwd)
readonly IMAGE SOURCE
SCOPE=${SECURITY_SCOPE:-full}
if [[ $SCOPE != full && $SCOPE != fast ]]; then
    printf 'SECURITY_SCOPE is full or fast, not %s\n' "$SCOPE" >&2
    exit 2
fi
readonly SCOPE

# Whether the run is the whole assessment rather than a build's fast scans
full() { [[ $SCOPE == full ]]; }
REPORTS=${SECURITY_REPORTS:-$PWD/security-assessment}
readonly REPORTS
readonly NAME=jnsec-$$
readonly JELLYFIN_NAME=jnsec-jellyfin-$$
readonly NET=jnsec-$$
WORK=$(mktemp -d)
readonly WORK
PASSED=0
FAILED=0
OWNER_TOKEN=
VIEWER_TOKEN=
JELLYFIN_KEY=
JELLYFIN_USER=
OWNER_PASSWORD=$(openssl rand -hex 16)
VIEWER_PASSWORD=$(openssl rand -hex 16)
readonly OWNER_PASSWORD VIEWER_PASSWORD
# checks.py reads the password and the tokens from its environment
export OWNER_PASSWORD OWNER_TOKEN VIEWER_TOKEN

step() { printf '%s step %s\n' "$(date -u +%H:%M:%S)" "$*"; }

# result <PASS|FAIL> <check> <detail>
result() {
    if [[ $1 == PASS ]]; then
        PASSED=$((PASSED + 1))
    else
        FAILED=$((FAILED + 1))
    fi
    printf '%s %s: %s\n' "$1" "$2" "$3"
}

# Runs every step whatever the steps before it returned
cleanup() {
    set +e
    step "cleanup"
    docker rm -f "$NAME" "$JELLYFIN_NAME" >/dev/null 2>&1
    docker network rm "$NET" >/dev/null 2>&1
    rm -rf -- "$WORK"
    step "cleanup done; reports in $REPORTS"
}
trap cleanup EXIT

# client <docker run arguments...>: a container on the server's network that
# reaches it by its host name
client() {
    docker run --rm --network "$NET" --add-host "$HOST:$TARGET" "$@"
}

# api <method> <path> <token or -> [body]: the web interface's answer to a
# client at SETUP_IP, its status code on the last line
api() {
    local auth=()
    [[ $3 != - ]] && auth=(-H "Authorization: Bearer $3")
    docker run --rm --network "$NET" --ip "$SETUP_IP" --add-host "$HOST:$TARGET" "$CURL" -sk -X "$1" "${auth[@]}" \
        -H 'Content-Type: application/json' ${4:+--data "$4"} -w '\n%{http_code}' "https://$HOST:$WEB_PORT$2"
}

# checks <address> <check>: one of checks.py's checks, from a client at that
# address, its report in checks-<check>.txt; each PASS and FAIL line counts
checks() {
    local line code
    docker run --rm --network "$NET" --ip "$1" --add-host "$HOST:$TARGET" -e HOST="$HOST" -e WEB_PORT="$WEB_PORT" \
        -e WEBHOOK_PORT="$WEBHOOK_PORT" -e OWNER_PASSWORD -e OWNER_TOKEN -e VIEWER_TOKEN \
        -v "$TOOLS/checks.py:/checks.py:ro" --entrypoint python "$IMAGE" /checks.py "$2" >"$REPORTS/checks-$2.txt" 2>&1
    code=$?
    while IFS= read -r line; do
        printf '%s\n' "$line"
        case $line in
            "PASS "*) PASSED=$((PASSED + 1)) ;;
            "FAIL "*) FAILED=$((FAILED + 1)) ;;
        esac
    done <"$REPORTS/checks-$2.txt"
    ((code == 0)) || result FAIL "checks $2" "stopped with status $code; see checks-$2.txt"
}

token_of() { sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p' | head -n 1; }

# jellyfin <method> <path> <authorization> [JSON body]: Jellyfin's answer,
# asked from inside its own container
jellyfin() {
    local body=()
    [[ -n ${4:-} ]] && body=(-H 'Content-Type: application/json' --data "$4")
    docker exec "$JELLYFIN_NAME" curl -fsS -X "$1" -H "Authorization: $3" "${body[@]}" "http://localhost:8096$2"
}

# json <Python expression over r>: the expression's value for the JSON on
# stdin, read with the image's own Python
json() {
    docker run --rm -i --network none --entrypoint python "$IMAGE" -c \
        "import json, sys; r = json.load(sys.stdin); print($1)"
}

# A Jellyfin with an empty library, its first-start wizard done, an account,
# and an API key for Jellynouncer: the key goes in JELLYFIN_KEY and the
# account's id in JELLYFIN_USER
start_jellyfin() {
    local client='MediaBrowser Client="assessment", Device="assessment", DeviceId="assessment-setup", Version="1"'
    local signed_in ready=
    docker run -d --name "$JELLYFIN_NAME" --network "$NET" --ip "$JELLYFIN_ADDRESS" "$JELLYFIN" >/dev/null || return 1
    # A fresh Jellyfin answers before its first start is over; it is ready once
    # its public information answers twice a few seconds apart
    for _ in $(seq 1 90); do
        if jellyfin GET /System/Info/Public "$client" 2>/dev/null | grep -q '"Version"'; then
            sleep 5
            if jellyfin GET /System/Info/Public "$client" 2>/dev/null | grep -q '"Version"'; then
                ready=1
                break
            fi
        fi
        sleep 2
    done
    if [[ -z $ready ]]; then
        docker logs --tail 20 "$JELLYFIN_NAME" 2>&1
        return 1
    fi
    jellyfin POST /Startup/Configuration "$client" \
        '{"UICulture":"en-US","MetadataCountryCode":"US","PreferredMetadataLanguage":"en"}' || return 1
    jellyfin GET /Startup/User "$client" >/dev/null || return 1
    jellyfin POST /Startup/User "$client" '{"Name":"assessment","Password":"assessment-password-1234"}' || return 1
    jellyfin POST /Startup/RemoteAccess "$client" '{"EnableRemoteAccess":true,"EnableAutomaticPortMapping":false}' ||
        return 1
    jellyfin POST /Startup/Complete "$client" || return 1
    signed_in=$(jellyfin POST /Users/AuthenticateByName "$client" \
        '{"Username":"assessment","Pw":"assessment-password-1234"}') || return 1
    JELLYFIN_USER=$(json 'r["User"]["Id"]' <<<"$signed_in")
    client="$client, Token=\"$(json 'r["AccessToken"]' <<<"$signed_in")\""
    jellyfin POST '/Auth/Keys?app=Jellynouncer' "$client" || return 1
    JELLYFIN_KEY=$(jellyfin GET /Auth/Keys "$client" |
        json 'next(key["AccessToken"] for key in r["Items"] if key["AppName"] == "Jellynouncer")')
    [[ -n $JELLYFIN_KEY && -n $JELLYFIN_USER ]]
}

start_server() {
    mkdir -p "$WORK/config" "$WORK/data" "$WORK/logs" "$WORK/certs" "$WORK/ca" || return 1
    # The server's certificate comes from a CA made for the run, which testssl.sh is told to trust, so its grade
    # judges the TLS settings rather than who issued the certificate
    openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj "/CN=Jellynouncer assessment CA" \
        -keyout "$WORK/ca/ca.key" -out "$WORK/ca/ca.pem" >/dev/null 2>&1 || return 1
    openssl req -newkey rsa:2048 -nodes -subj "/CN=$HOST" -keyout "$WORK/certs/key.pem" \
        -out "$WORK/ca/server.csr" >/dev/null 2>&1 || return 1
    printf 'subjectAltName=DNS:%s\nextendedKeyUsage=serverAuth\n' "$HOST" >"$WORK/ca/server.ext"
    openssl x509 -req -in "$WORK/ca/server.csr" -CA "$WORK/ca/ca.pem" -CAkey "$WORK/ca/ca.key" -CAcreateserial \
        -days 2 -extfile "$WORK/ca/server.ext" -out "$WORK/certs/cert.pem" >/dev/null 2>&1 || return 1
    cat >"$WORK/config/config.json" <<EOF
{
  "jellyfin": {"server_url": "http://$JELLYFIN_ADDRESS:8096", "api_key": "$JELLYFIN_KEY", "user_id": "$JELLYFIN_USER"},
  "discord": {"webhooks": {"default": {"name": "Default", "url": "https://discord.com/api/webhooks/1/assessment",
                                       "enabled": true}}},
  "ssl": {"enabled": true, "cert_type": "pem", "cert_path": "/app/certs/cert.pem", "key_path": "/app/certs/key.pem"}
}
EOF
    chmod -R a+rwX "$WORK"
    docker run -d --name "$NAME" --hostname "$HOST" --network "$NET" --ip "$TARGET" -e PUID=99 -e PGID=100 \
        -v "$WORK/config:/app/config" -v "$WORK/data:/app/data" -v "$WORK/logs:/app/logs" \
        -v "$WORK/certs:/app/certs:ro" "$IMAGE" >/dev/null || return 1
    for _ in $(seq 1 90); do
        [[ $(api GET /api/health - | tail -n 1) == 200 ]] && return 0
        # A server that has exited will not answer; its log says why
        [[ $(docker inspect -f '{{.State.Running}}' "$NAME" 2>/dev/null) == true ]] || break
        sleep 2
    done
    docker logs --tail 40 "$NAME" 2>&1
    return 1
}

# The view-only account, registered by the owner the setup race made
make_viewer() {
    local token
    token=$(api POST /api/auth/login - "{\"username\":\"owner\",\"password\":\"$OWNER_PASSWORD\"}" | token_of)
    [[ -n $token && $(api POST /api/auth/register "$token" \
        "{\"username\":\"viewer\",\"password\":\"$VIEWER_PASSWORD\",\"is_admin\":false}" | tail -n 1) == 201 ]]
}

# New access tokens for the owner and the viewer, which last 30 minutes
sign_in() {
    OWNER_TOKEN=$(api POST /api/auth/login - "{\"username\":\"owner\",\"password\":\"$OWNER_PASSWORD\"}" | token_of)
    VIEWER_TOKEN=$(api POST /api/auth/login - "{\"username\":\"viewer\",\"password\":\"$VIEWER_PASSWORD\"}" |
        token_of)
    [[ -n $OWNER_TOKEN && -n $VIEWER_TOKEN ]]
}

scan_image() {
    docker save -o "$WORK/image.tar" "$IMAGE" || return 1
    chmod a+r "$WORK/image.tar"
    docker run --rm -v "$WORK:/work:ro" -v "$REPORTS:/out" "$TRIVY" image --quiet --input /work/image.tar \
        --scanners vuln,secret --format json --output /out/trivy.json || return 1
    # The gate: a HIGH or CRITICAL vulnerability that has a fixed version, and a secret of any severity;
    # trivy.json keeps the rest
    docker run --rm -v "$WORK:/work:ro" -v "$TOOLS/trivyignore:/trivyignore:ro" "$TRIVY" image --quiet \
        --input /work/image.tar --scanners vuln --severity HIGH,CRITICAL --ignore-unfixed \
        --ignorefile /trivyignore --exit-code 1 --format table || return 1
    docker run --rm -v "$WORK:/work:ro" -v "$TOOLS/trivyignore:/trivyignore:ro" "$TRIVY" image --quiet \
        --input /work/image.tar --scanners secret --ignorefile /trivyignore --exit-code 1 --format table
}

# zap_baseline <url> <label>: fails on any warning zap-baseline.conf does not accept
zap_baseline() {
    cp "$TOOLS/zap-baseline.conf" "$REPORTS/zap-baseline.conf"
    client -v "$REPORTS:/zap/wrk:rw" "$ZAP" zap-baseline.py -t "$1" -c zap-baseline.conf \
        -J "zap-$2.json" -r "zap-$2.html"
}

# Fails at MEDIUM and above unless testssl-accepted names the finding
testssl_port() {
    client -v "$REPORTS:/out" -v "$WORK/ca/ca.pem:/ca.pem:ro" "$TESTSSL" --warnings batch --quiet --color 0 \
        --overwrite --add-ca /ca.pem --ip "$TARGET" --jsonfile "/out/testssl-$1.json" "$HOST:$1" \
        >"$REPORTS/testssl-$1.txt" 2>&1
    # The image's own Python reads the report, so the host needs none
    docker run --rm -i -v "$REPORTS:$REPORTS:ro" --entrypoint python "$IMAGE" - \
        "$REPORTS/testssl-$1.json" "$(grep -v '^#' "$TOOLS/testssl-accepted" | cut -f1)" <<'PY'
import json
import sys

accepted = set(sys.argv[2].split())
with open(sys.argv[1]) as report:
    found = [item for item in json.load(report)
             if item.get("severity") in ("MEDIUM", "HIGH", "CRITICAL") and item["id"] not in accepted]
for item in found:
    print(item["severity"], item["id"], item.get("finding", ""))
sys.exit(1 if found else 0)
PY
}

# Grype reads the saved image's packages against its own database, a second
# reading beside Trivy's, and Dockle reads the image's configuration
scan_image_more() {
    docker run --rm -v "$WORK:/work:ro" -v "$REPORTS:/out" "$GRYPE" docker-archive:/work/image.tar -o json \
        --file /out/grype.json >"$REPORTS/grype.log" 2>&1
    result "$([[ -s $REPORTS/grype.json ]] && echo PASS || echo FAIL)" "grype writes its report" \
        "$(tail -n 1 "$REPORTS/grype.log")"
    docker run --rm -v "$WORK:/work:ro" -v "$REPORTS:/out" "$DOCKLE" --input /work/image.tar --format json \
        --output /out/dockle.json --exit-code 0 >"$REPORTS/dockle.log" 2>&1
    result "$([[ -s $REPORTS/dockle.json ]] && echo PASS || echo FAIL)" "dockle writes its report" \
        "$(tail -n 1 "$REPORTS/dockle.log")"
}

# semgrep reads what the image is built from, the services, their templates,
# the web interface's source and the Dockerfile, with the rules for Python,
# JavaScript, React, Dockerfiles, secrets and security audits
scan_source() {
    docker run --rm -v "$SOURCE:/src:ro" -v "$REPORTS:/out" "$SEMGREP" semgrep scan --metrics off \
        --config p/python --config p/javascript --config p/react --config p/dockerfile --config p/secrets \
        --config p/security-audit --json --output /out/semgrep.json /src/main.py /src/jellynouncer \
        /src/docker-entrypoint.sh /src/templates /src/config /src/web/src /src/web/index.html /src/web/public \
        /src/Dockerfile >"$REPORTS/semgrep.log" 2>&1
    result "$([[ -s $REPORTS/semgrep.json ]] && echo PASS || echo FAIL)" "semgrep writes its report" \
        "$(tail -n 1 "$REPORTS/semgrep.log")"
}

# The ports open on the server, which must be the webhook service's and the
# web interface's alone
scan_ports() {
    local open
    client "$NMAP" -Pn -n -p- -T4 --open -oG - "$TARGET" >"$REPORTS/nmap.txt" 2>&1
    open=$(grep -oE '[0-9]+/open' "$REPORTS/nmap.txt" | cut -d/ -f1 | sort -n | paste -sd ' ')
    result "$([[ $open == "$OPEN_PORTS" ]] && echo PASS || echo FAIL)" "open ports" \
        "nmap found ${open:-none} open, where $OPEN_PORTS are expected"
}

# nuclei's templates, fetched on Docker's default network into a home of their
# own that the scans then read, since the server's network reaches nothing
fetch_nuclei_templates() {
    mkdir -p "$WORK/nuclei" && chmod 0777 "$WORK/nuclei" || return 1
    docker run --rm -e HOME=/nuclei -v "$WORK/nuclei:/nuclei" "$NUCLEI" -update-templates \
        >"$REPORTS/nuclei-update.log" 2>&1
}

# nuclei_port <port> <url> <address or -> [nuclei arguments]: nuclei's scan of
# one port with the fetched templates and no out-of-band checks, from that
# address when one is given; its findings in nuclei-<port>.jsonl
nuclei_port() {
    local port=$1 url=$2 at=()
    [[ $3 != - ]] && at=(--ip "$3")
    shift 3
    docker run --rm --network "$NET" "${at[@]}" --add-host "$HOST:$TARGET" -e HOME=/nuclei \
        -v "$WORK/nuclei:/nuclei" -v "$REPORTS:/out" "$NUCLEI" -u "$url" -duc -ni -silent \
        -jsonl -o "/out/nuclei-$port.jsonl" "$@" >"$REPORTS/nuclei-$port.log" 2>&1 || return 1
    # nuclei writes no file when it finds nothing
    [[ -f $REPORTS/nuclei-$port.jsonl ]] || : >"$REPORTS/nuclei-$port.jsonl"
}

# nikto_port <port> <url> <address or -> [nikto arguments]: nikto's scan of
# one port, from that address when one is given; its findings in
# nikto-<port>.json
nikto_port() {
    local port=$1 url=$2 at=()
    [[ $3 != - ]] && at=(--ip "$3")
    shift 3
    docker run --rm --network "$NET" "${at[@]}" --add-host "$HOST:$TARGET" -v "$REPORTS:/out" "$NIKTO" \
        -h "$url" -nointeractive -Format json -output "/out/nikto-$port.json" "$@" >"$REPORTS/nikto-$port.log" 2>&1
}

# The web interface's OpenAPI schema without the routes that sign in or out
# or replace the databases, for ZAP to import: importing sends each route a
# request, and refused sign-ins would ban the scan's address
openapi_for_scan() {
    api GET /openapi.json - | sed '$d' | docker run --rm -i --network none --entrypoint python "$IMAGE" -c '
import json, re, sys
schema = json.load(sys.stdin)
schema["paths"] = {path: item for path, item in schema["paths"].items() if not re.match(sys.argv[1], path)}
json.dump(schema, sys.stdout)' '^/api/(auth/|backup/restore/)' >"$REPORTS/openapi-scan.json"
    [[ -s $REPORTS/openapi-scan.json ]]
}

# ZAP's spider and active scan of the web interface signed in as the owner,
# from ZAP_IP, with the routes openapi_for_scan leaves, paced under the rate
# limit and kept off the routes that sign in or out or replace the databases.
# It stops after 25 minutes, before the owner's token runs out.
zap_active() {
    local origin="https://$HOST:$WEB_PORT"
    {
        printf 'env:\n  contexts:\n    - name: web\n      urls: ["%s/"]\n' "$origin"
        printf '      includePaths: ["%s/.*"]\n      excludePaths:\n' "$origin"
        printf '        - "%s/api/auth/.*"\n        - "%s/api/backup/restore/.*"\n' "$origin" "$origin"
        printf '  parameters:\n    failOnError: false\n    failOnWarning: false\n    progressToStdout: true\n'
        printf 'jobs:\n  - type: replacer\n    parameters:\n      deleteAllRules: true\n    rules:\n'
        printf '      - description: session\n        matchType: req_header\n        matchString: Authorization\n'
        printf '        matchRegex: false\n        replacementString: "Bearer %s"\n' "$OWNER_TOKEN"
        printf '  - type: openapi\n    parameters:\n      apiFile: /zap/wrk/openapi-scan.json\n'
        printf '      targetUrl: "%s"\n      context: web\n' "$origin"
        printf '  - type: spider\n    parameters:\n      context: web\n      url: "%s/"\n' "$origin"
        printf '      threadCount: 1\n      maxDuration: 3\n'
        printf '  - type: passiveScan-wait\n'
        printf '  - type: activeScan\n    parameters:\n      context: web\n      threadPerHost: 1\n'
        printf '      delayInMs: %s\n      maxScanDurationInMins: 25\n' "$((1000 / PACE))"
        printf '  - type: passiveScan-wait\n'
        printf '  - type: report\n    parameters:\n      template: traditional-json\n      reportDir: /zap/wrk\n'
        printf '      reportFile: zap-active.json\n'
        printf '  - type: report\n    parameters:\n      template: traditional-html\n      reportDir: /zap/wrk\n'
        printf '      reportFile: zap-active.html\n'
    } >"$REPORTS/zap-active.yaml"
    chmod 0644 "$REPORTS/zap-active.yaml"
    docker run --rm --network "$NET" --ip "$ZAP_IP" --add-host "$HOST:$TARGET" -v "$REPORTS:/zap/wrk:rw" "$ZAP" \
        zap.sh -cmd -autorun /zap/wrk/zap-active.yaml >"$REPORTS/zap-active.log" 2>&1
    sed "s/$OWNER_TOKEN/<token>/g" "$REPORTS/zap-active.yaml" >"$REPORTS/zap-active.plan.txt"
    rm -f "$REPORTS/zap-active.yaml"
    result "$([[ -f $REPORTS/zap-active.json ]] && echo PASS || echo FAIL)" "ZAP's active scan writes its report" \
        "the spider $(grep -oE 'found [0-9]+ URLs' "$REPORTS/zap-active.log" | head -n 1)"
}

mkdir -p "$REPORTS" && chmod 0777 "$REPORTS" || exit 1
step "assessing $IMAGE, reports in $REPORTS"
images=("$TRIVY" "$ZAP" "$TESTSSL" "$CURL" "$JELLYFIN" "$NMAP")
full && images+=("$GRYPE" "$DOCKLE" "$SEMGREP" "$NUCLEI" "$NIKTO")
for image in "${images[@]}"; do
    docker pull --quiet "$image" >/dev/null || { step "pull FAIL $image"; exit 1; }
done

step "jellyfin"
docker network create --internal --subnet "$SUBNET" "$NET" >/dev/null || { step "network FAIL $NET"; exit 1; }
if ! start_jellyfin; then
    result FAIL "jellyfin" "did not finish its first start or give an API key at $JELLYFIN_ADDRESS"
    exit 1
fi
result PASS "jellyfin" "an empty Jellyfin answers at $JELLYFIN_ADDRESS with an API key for Jellynouncer"

step "server"
if ! start_server; then
    result FAIL "server" "did not answer on https://$HOST:$WEB_PORT/api/health"
    exit 1
fi
result PASS "server" "answers on HTTPS at $HOST:$WEB_PORT"

step "accounts"
checks "$CHECKS_IP" setup-race
if make_viewer && sign_in; then
    result PASS "sign-in" "the owner and a view-only account sign in"
else
    result FAIL "sign-in" "the owner's sign-in or the viewer's registration or sign-in did not answer as expected"
fi

step "image"
if scan_image >"$REPORTS/trivy.txt" 2>&1; then
    result PASS "trivy" "no fixable HIGH or CRITICAL vulnerability, and no secret, that trivyignore does not waive"
else
    result FAIL "trivy" "see trivy.txt"
fi
if full; then
    scan_image_more
    step "source"
    scan_source
fi

step "baseline scans"
for target in "https://$HOST:$WEB_PORT/ web" "http://$HOST:$WEBHOOK_PORT/ webhook"; do
    read -r url label <<<"$target"
    if zap_baseline "$url" "$label" >"$REPORTS/zap-$label.txt" 2>&1; then
        result PASS "zap baseline $label" "no warning the accepted list does not name"
    else
        result FAIL "zap baseline $label" "see zap-$label.txt"
    fi
done
if testssl_port "$WEB_PORT"; then
    result PASS "testssl $WEB_PORT" "no finding at MEDIUM or above outside testssl-accepted"
else
    result FAIL "testssl $WEB_PORT" "see testssl-$WEB_PORT.txt"
fi

step "ports"
scan_ports

# nuclei and nikto on both ports, signed out and at once: the web interface's
# scans paced, each from an address of its own, and the webhook service's,
# which has no rate limit, at full speed
scan_signed_out() {
    local nuclei_web nuclei_webhook nikto_web nikto_webhook scan pid port
    step "nuclei and nikto, signed out"
    if fetch_nuclei_templates; then
        result PASS "nuclei templates" "fetched; see nuclei-update.log"
    else
        result FAIL "nuclei templates" "see nuclei-update.log"
    fi
    # Templates that find exposed files, misconfiguration, generic flaws, the
    # technologies that answer and their TLS. At the web interface's pace the
    # product-specific CVE templates would take hours, and Trivy and Grype read
    # the image's packages for those.
    nuclei_port "$WEB_PORT" "https://$HOST:$WEB_PORT" "$NUCLEI_IP" -rl "$PACE" -c 1 \
        -t http/exposures,http/misconfiguration,http/vulnerabilities/generic,http/technologies,ssl &
    nuclei_web=$!
    nuclei_port "$WEBHOOK_PORT" "http://$HOST:$WEBHOOK_PORT" - &
    nuclei_webhook=$!
    nikto_port "$WEB_PORT" "https://$HOST:$WEB_PORT/" "$NIKTO_IP" \
        -Pause "$(awk -v pace="$PACE" 'BEGIN { print 1 / pace }')" &
    nikto_web=$!
    nikto_port "$WEBHOOK_PORT" "http://$HOST:$WEBHOOK_PORT/" - &
    nikto_webhook=$!
    for scan in "$nuclei_web $WEB_PORT" "$nuclei_webhook $WEBHOOK_PORT"; do
        read -r pid port <<<"$scan"
        if wait "$pid"; then
            result PASS "nuclei $port" "$(grep -c . "$REPORTS/nuclei-$port.jsonl") findings"
        else
            result FAIL "nuclei $port" "$(tail -n 3 "$REPORTS/nuclei-$port.log" | tr '\n' ' ')"
        fi
    done
    for scan in "$nikto_web $WEB_PORT" "$nikto_webhook $WEBHOOK_PORT"; do
        read -r pid port <<<"$scan"
        wait "$pid"
        result "$([[ -s $REPORTS/nikto-$port.json ]] && echo PASS || echo FAIL)" "nikto $port" \
            "$(grep -oE '[0-9]+ requests: [0-9]+ error[^ ]* and [0-9]+ item[^ ]*' "$REPORTS/nikto-$port.log")"
    done
}
full && scan_signed_out

# The scans take longer than an access token lasts
step "targeted checks"
sign_in || result FAIL "sign-in again" "the owner or the viewer did not sign in again"
checks "$SIGNED_OUT_IP" signed-out
# Refused sign-in routes count toward a ban, so they are split between two
# addresses, each kept under the five that ban one
checks "$AUTH_IP_1" signed-out-auth-1
checks "$AUTH_IP_2" signed-out-auth-2
checks "$VIEWER_IP" viewer
checks "$OWNER_IP" traversal
for check in headers methods webhook-keys limits; do
    checks "$CHECKS_IP" "$check"
done
checks "$RATE_IP" client-log-rate
checks "$LOCK_IP" lockout
checks "$FORGE_IP" forged-lockout

# ZAP's active scan, last since it changes what it scans, then judge.py over
# every scanner's findings
scan_signed_in_and_judge() {
    local alive
    step "ZAP active scan, signed in as the owner"
    if sign_in && openapi_for_scan; then
        zap_active
        alive=$(api GET /api/auth/status "$OWNER_TOKEN" | tail -n 1)
        result "$([[ $alive == 200 ]] && echo PASS || echo FAIL)" "the owner's session lasts the active scan" "$alive"
    else
        result FAIL "ZAP active scan" "the owner did not sign in again or the OpenAPI schema did not load"
    fi
    step "findings"
    if docker run --rm -v "$REPORTS:/reports:ro" -v "$TOOLS:/tools:ro" --entrypoint python "$IMAGE" -I \
        /tools/judge.py /reports /tools/accepted.tsv >"$REPORTS/judge.txt" 2>&1; then
        result PASS "every scanner finding is fixed or accepted" "judge.py; see judge.txt"
    else
        result FAIL "every scanner finding is fixed or accepted" "judge.py lists the others in judge.txt"
    fi
    grep -E '^(not accepted|missing report|no finding matched)|findings:' "$REPORTS/judge.txt" | head -n 80
}
full && scan_signed_in_and_judge

docker logs "$NAME" >"$REPORTS/container.log" 2>&1
printf '%s passed, %s failed\n' "$PASSED" "$FAILED"
((FAILED == 0))
