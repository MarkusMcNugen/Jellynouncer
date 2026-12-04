---
title: How To Set The Public Address
weight: 8
---

Jellynouncer often reaches Jellyfin at an address only your network knows, such as `http://jellyfin:8096` between two containers. The people reading the posts cannot open that address, and Discord cannot fetch pictures from it. The public address is the one people open Jellyfin at, such as `https://jellyfin.example.com`.

## Set the public address

On the Configuration page's Jellyfin tab, enter the public address beside the server address and save, or set `JELLYFIN_PUBLIC_URL` in the container's environment. Leave it empty when the server address is the public one already.

![The Configuration page's Jellyfin tab](/screenshots/configuration-jellyfin.png)

With it set, each post's title links to the item at that address, its pictures come from there, and so do the pictures in the web interface's item windows.

## Addresses Discord cannot reach

Discord fetches a post's pictures itself, so a picture at an address only your network reaches would be missing. Jellynouncer treats these addresses as out of Discord's reach:

- a host name without a dot, such as `jellyfin`;
- a name ending in `.local`, `.lan`, `.home`, `.internal`, `.localdomain` or `.home.arpa`;
- a private, loopback, link-local or shared IP address, such as `192.168.1.20`.

A poster or cover at such an address is fetched by Jellynouncer and uploaded with the post instead, up to 8 MiB, so it still shows.

Links are stricter: Discord refuses a whole post that links to a host name without a dot. Jellynouncer leaves such links out, so the post still goes out, and logs once for each host that the post went out without its links there and that the public address would include them. A link at a private address with dots, such as `http://192.168.1.20:8096`, goes out, but opens only inside your network. The public address fixes both.
