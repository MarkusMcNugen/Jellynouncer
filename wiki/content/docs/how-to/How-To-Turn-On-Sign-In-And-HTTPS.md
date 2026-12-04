---
title: How To Turn On Sign-In And HTTPS
weight: 9
---

The web interface starts with no sign-in, so anyone who can open it can change the settings and make webhook keys. Until sign-in is on it answers only addresses that are not public on the internet, such as your own network, Docker's networks and VPN addresses, and refuses the rest. Turn sign-in on before it can be reached from anywhere you do not trust, and add HTTPS so the password does not cross the network in the clear.

An install you reach only from the internet, such as one on a rented server, is set up through an SSH tunnel: `ssh -L 1985:localhost:1985 <server>`, then open `http://localhost:1985`, where the web interface sees you as a local address. Behind a reverse proxy at a LAN address that `FORWARDED_ALLOW_IPS` does not name, every visitor arrives from the proxy's local address, so the web interface cannot tell the internet from your network; name the proxy there ([Environment Variables](Environment-Variables.md)).

## Turn on sign-in

1. On the Configuration page's Web interface tab, turn on **Require sign-in for this web interface**.
2. The **Turn on sign-in** window explains what follows; choose **Next**.
3. Enter a **Username** of at least 3 characters, an **Email** if you like, and a **Password** of at least 8 characters, twice, and choose **Create account**.

Sign-in is on as soon as the account exists, and this browser stays signed in. Every other browser asks for the username and password. Keep the password somewhere safe; [How To Reset A Forgotten Password](How-To-Reset-A-Forgotten-Password.md) is the way back in without it.

![The Configuration page's Web interface tab](/screenshots/configuration-web-interface.png)

When sign-in was on before and an account exists, the window names the account instead. **Set a new password** replaces its password first, and **Turn on sign-in** turns it on with the account as it is.

## Require a webhook key from Jellyfin

**Require a webhook key from Jellyfin**, on the same tab, refuses webhooks that do not carry a webhook key. Make a key under Webhook keys and give it to the Webhook plugin's destination, as [How To Set Up The Jellyfin Webhook Plugin](How-To-Set-Up-The-Jellyfin-Webhook-Plugin.md) shows. With sign-in off, anyone who can open the page can see and make keys, and the tab warns about it.

## Turn on HTTPS

You need a certificate and its private key, in PEM files.

1. On the Configuration page's HTTPS tab, turn on **Use HTTPS**.
2. Under **Certificate**, choose the certificate file and **Upload**; under **Private key**, choose the key file and **Upload**.
3. Save, and restart the container.

![The Configuration page's HTTPS tab](/screenshots/configuration-https.png)

From the next start the web interface serves HTTPS on the **HTTPS port**, 9000 by default, instead of HTTP on 1985, so publish that port from the container:

```yaml
    ports:
      - "1984:1984"
      - "9000:9000"
```

If the certificate and key cannot be loaded, the web interface stays on HTTP on 1985 and the log says why.

### Getting a certificate

- **From a certificate authority:** choose **Download a certificate request (CSR)**. It makes a key, which stays on the server, and a request for the host name in your browser's address bar, saved as `certificate.csr`. Give the request to the authority, then upload the certificate it issues; Jellynouncer pairs it with the key it made.
- **Self-signed:** `POST /api/ssl/generate-self-signed` makes one and turns HTTPS on; see [Web API Reference](Web-API-Reference.md#web-interface-https-certificates). Browsers warn about a self-signed certificate.
- **A PFX bundle** is set in `config.json`'s `ssl` section, with `cert_type` `pfx` and its `pfx_password`; see [Configuration Reference](Configuration-Reference.md#web_interface-and-ssl).

### HSTS

**Tell browsers to always use HTTPS (HSTS)** makes browsers that have seen the interface over HTTPS refuse to open it any other way for **How long browsers keep to HTTPS (seconds)**, a year by default. Leave it off with a self-signed certificate: a browser that has seen HSTS refuses to let anyone past that certificate's warning.
