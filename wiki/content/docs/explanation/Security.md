---
title: Security
weight: 6
---

What protects the web interface, the webhook service and the secrets Jellynouncer holds. [Security Checks](Security-Checks.md) lists what scans the image and a server of it, on every build and before each release.

## The web interface

- **Sign-in** is off until it is turned on ([How To Turn On Sign-In And HTTPS](How-To-Turn-On-Sign-In-And-HTTPS.md)). With it off, anyone who can open the interface can change the settings and make webhook keys.
- **Until sign-in is on**, the interface answers only addresses that are not public on the internet: loopback, the local network, Docker's networks, and VPN ranges such as Tailscale's. A public address gets 403 and a page saying to turn sign-in on from the local network, so an install published to the internet before then cannot be taken over from outside. `/api/health` answers everyone.
- **Passwords** are stored as bcrypt hashes of an HMAC-SHA256 of the password keyed by a salt for each account, so every character of a long password counts.
- **Signing in** gives two tokens: an access token that lasts 30 minutes and a refresh token that lasts 7 days and works once. Refresh tokens are stored as their SHA-256 digests.
- **Tokens are signed** with `JWT_SECRET_KEY` when it is 32 bytes or more, and otherwise with a secret made at the first start and kept in the data folder, readable only by its owner.
- **Each client** may make 300 requests a minute, and five refused sign-ins within ten minutes ban it for 30 minutes ([Web API Reference](Web-API-Reference.md#rate-limits-and-bans)). A client's address is taken from `X-Forwarded-For` only when the request comes from a proxy listed in `FORWARDED_ALLOW_IPS`, which by default lists loopback and Docker's bridge networks, so a device on the LAN cannot claim another address to dodge a ban.
- **Request bodies** larger than 1 MiB are refused before anything reads them, on both services, so no request can fill the container's memory.
- **The pages' own log lines** are taken signed out, so an error on the sign-in page still arrives. They go to `jellynouncer-client.log` alone, at most 100 entries of 8 KB in a request, so no one can push the server's lines out of its logs with them.
- **Responses** carry a Content-Security-Policy, and with HSTS on, Strict-Transport-Security. The interactive API pages `/docs` and `/redoc` are off.
- **Pages load nothing from another site**: the fonts and icons are bundled with the web interface, so no visitor's address reaches a font service or a CDN.
- **HTTPS** certificates and keys are kept in the data folder's `ssl` folder, with the keys readable only by their owner.

## The webhook service

- It serves plain HTTP on port 1984. Keep it on a network Jellyfin reaches directly, or behind a proxy that adds HTTPS.
- `/sync`, `/stats` and `/validate-templates` always need a webhook key; `/webhook` needs one only while Require a webhook key from Jellyfin is on.
- Webhook keys are stored as SHA-256 hashes and shown once, when made. A revoked key is refused from the next request.
- The webhook service has no request limit and no bans.
- It serves no interactive API pages and no schema of its routes, and its answers carry headers that let a browser load, run or frame nothing from them.

## Secrets

- `config.json` holds the Jellyfin API key, the Discord webhook addresses, the rating services' keys, the TheTVDB PIN and the PFX password as they were entered. Each can come from an environment variable instead ([Environment Variables](Environment-Variables.md)).
- The web interface shows every secret as `***HIDDEN***`, and a secret sent back as the placeholder keeps its stored value.
- A connection test sends a saved secret only where it belongs: the Jellyfin key only to the saved server, a Discord test only to a Discord webhook address, and a rating service's key only to that service.
- The container's start script never prints the commands it runs, which would show the variables' values.
- A backup that includes the settings holds `config.json`, including its secrets.

## Templates

Templates are edited from the web interface and render in a sandbox that cannot run code in the container ([Templates And The Sandbox](Templates-And-The-Sandbox.md)).
