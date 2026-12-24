<!-- nav -->
[Start](../start.md) › [Pair the app](README.md) › **Step 3 of 4**
<!-- /nav -->

# Allow http at home (only if asked)

With an `http://` address the app asks once: **Use an unencrypted connection?** On your home network, tap
**Use http**.

<img src="../../images/app-http-question.webp" width="300" alt="The app asking: Use an unencrypted connection? 192.168.1.50 didn't answer over https, but it does over plain http; usually fine on your home network. Buttons Cancel and Use http">

**What you'll see:** this question once. With an `https://` address it never appears.

<details>
<summary>Why does it ask?</summary>

On plain `http://`, your access key travels unencrypted on your own network. At home that's a small risk. The app
switches to `https://` by itself if your server gets it later.
</details>

<!-- nav-bottom -->
---

[← Back](02-scan.md) · [Next →](04-forecast.md)
<!-- /nav-bottom -->
