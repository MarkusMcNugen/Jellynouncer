---
title: How To Reset A Forgotten Password
weight: 10
---

There are two ways back in when the web interface's password is lost. Either way, every browser signed in to the account is signed out, and the settings and webhook keys stay as they are.

## From a shell on the host

Run the password command in the container and type the new password twice; it is not shown as you type:

```text
docker exec -it jellynouncer python -m jellynouncer.reset_password
```

```text
New password: 
The new password again: 
The password of jntest is set, and every browser signed in to it is signed out.
```

With more than one account, name it: `python -m jellynouncer.reset_password <username>`. A password has at least 8 characters.

## Without a shell

1. Set the container variable `JELLYNOUNCER_RESET_SIGN_IN=1` and restart the container. Sign-in is off from that start.
2. Open the web interface, and on the Configuration page's Web interface tab turn on **Require sign-in for this web interface**.
3. The **Turn on sign-in** window names the account. Choose **Set a new password**, enter it twice and choose **Set the password**, then **Turn on sign-in**.
4. Remove the variable and restart, so the next start does not turn sign-in off again.
