# Uploading to YouTube: what you do yourself

Everything in the program is built. It stays hidden until there is a file `google-client.json` next to `run.py`, which only
you can get, because the Google project is yours. This page says how, click by click.

- **Part A** gets it working for you. No review, no waiting, no money.
- **Part B** is for giving it to everyone in a release. It uses your domain `rats3g.net`, costs nothing, and needs a review by Google.
- **Part C** is only for the day when everyone together uploads more than 100 videos a day.

You can stop after part A for as long as you like.

Google changes the look of these pages now and then. If a button isn't where this page says, look for the same words nearby.
What Google's documentation said when this was written (December 24, 2026) is linked at each step.

> **Never put `google-client.json` in the repository, in an issue, in a chat or in a video.** Git ignores it, and the release
> script refuses to ship it by accident. If it gets out: [Clients](https://console.cloud.google.com/auth/clients) > your client >
> *Add secret*, then disable the old one.

---

## Part A: working for you

Use the Google account that should own the project for good. It can be the account of your channel, but needn't be.

### 1. Make the project

Open **https://console.cloud.google.com/projectcreate**

| Field | Type this |
|---|---|
| Project name | `bf6-shorts` |
| Location / Organization | leave as it is |

Press **Create**, and wait until the bell at the top right says it's done. Then choose `bf6-shorts` in the project menu at the top left.
**Check that name at the top on every page from here on**: that you're in another project is the usual reason why something is missing.
You need no billing account and no free trial: skip both if Google offers them.

Make only one project. YouTube's rules allow one for each program ([III.D](https://developers.google.com/youtube/terms/developer-policies)).

### 2. Switch on YouTube's part

Open **https://console.cloud.google.com/apis/library/youtube.googleapis.com**, check that it says *YouTube Data API v3*, and press **Enable**.

### 3. Say what the program is

Open **https://console.cloud.google.com/auth/overview** and press **Get started**.

| It asks | You answer |
|---|---|
| App name | `bf6-shorts` |
| User support email | your address. **Everyone who signs in can see it**; for another one, first make a [Google Group](https://groups.google.com) and choose that |
| Audience | **External**. Not *Personal*: that can never be changed back, and only you could ever sign in |
| Contact information | an address you read: Google writes there about the review |
| Agree to the User Data Policy | tick it |

Press **Create**. ([Google's own steps](https://developers.google.com/workspace/guides/configure-oauth-consent))

### 4. Let yourself in

Open **https://console.cloud.google.com/auth/audience**. *Publishing status* says **Testing**: leave it. Under **Test users** press **Add users**,
type the Google address you use for your YouTube channel, and press **Save**. Up to 100 people can be on that list.

### 5. Say what it may do

Open **https://console.cloud.google.com/auth/scopes** and press **Add or remove scopes**. At the bottom of the panel is **Manually add scopes**. Paste these two lines:

```
https://www.googleapis.com/auth/youtube.upload
https://www.googleapis.com/auth/youtube.readonly
```

Press **Add to table**, **Update**, then **Save** at the bottom of the page. Both now stand under *Your sensitive scopes*. Add no others: the program asks for exactly these.

### 6. Get the file

Open **https://console.cloud.google.com/auth/clients** and press **Create client**.

| Field | Choose |
|---|---|
| Application type | **Desktop app** |
| Name | `bf6-shorts for Windows` (only you see it) |
| Use this client for an AI-powered agent | leave it off |

Press **Create**, then **Download JSON** in the window that opens. Do it right there: Google doesn't show the secret again later.

### 7. Put it in its place

1. Rename the file you got (`client_secret_….json`) to **`google-client.json`**.
2. Move it into your bf6-shorts folder, the one with `run.py` in it.
3. Get the newest version from GitHub there (`git pull`) and start it: `.venv\Scripts\python run.py home`

```
bf6-shorts\
    run.py
    config.yaml
    google-client.json     <- here
```

An installed release (`bf6-shorts.exe`) doesn't have the uploading yet, so the file does nothing there.

### 8. Try it

Open a short that is built, and its **Video** tab. Above *Upload help* there is now this:

<img src="img/sign-in.png" width="541" alt="The panel Upload to YouTube with the button Sign in to YouTube">

1. Press **Sign in to YouTube**. Google opens in a new tab: choose the account from step 4, and your channel if it asks.
2. Google warns that it hasn't verified the app. That is right, as it hasn't yet. Press **Continue**, or **Advanced** and then **Go to bf6-shorts (unsafe)**.
   It looks about like this ([picture: Google](https://support.google.com/cloud/answer/7454865)):

   <img src="https://lh3.googleusercontent.com/YQHB9uDgEEXUFs7BMwoCckumFUpGOvKePMCbdmmRINaFjqC5-S5vgYot9uZiZQ1Qug" width="180" alt="Google's warning This app isn't verified, with a small link Advanced">

3. **Tick both boxes** (upload videos, view your account), and press **Continue**.
4. Back on the Video tab, press **Upload to YouTube…**, answer whether it's made for kids, leave it on *Private*, and upload:

   <img src="../docs/img/upload.png" width="420" alt="The dialog: channel, title, who can see it, made for kids">

5. Look at the video in [YouTube Studio](https://studio.youtube.com): title, description, tags, and after a few minutes the thumbnail.

   <img src="img/done.png" width="541" alt="The panel after an upload: Private on YouTube, with links to the video and to YouTube Studio">

**Worth checking here**, because it could only be tested against a stand-in for Google so far: that the sign-in comes back to the program, that the thumbnail shows on the Short,
and that *Sign out* removes bf6-shorts from [your account's connections](https://myaccount.google.com/connections).

The link *Privacy policy* in that panel leads nowhere until the website is on (step 10).

**You'll have to sign in again every 7 days** while the project is in *Testing*. That is [Google's rule](https://support.google.com/cloud/answer/15549945) and ends with step 12.

---

## Part B: for everyone

Without this, everyone who isn't on your list of test users is kept out; and if you only publish it without the review, everyone sees the warning, and [after 100 people](https://support.google.com/cloud/answer/15549945) nobody new gets in until the review is done.

The website goes to **`bf6.rats3g.net`**. Google only reviews an app whose homepage and privacy policy are on [a domain you own](https://support.google.com/cloud/answer/13464321), and
`rats3g.net` is yours. What is on `rats3g.net` itself, and its other records, stay as they are: these steps only add to them.

All the records below go in the same place at Cloudflare: **https://dash.cloudflare.com** > `rats3g.net` > **DNS** > **Records** > **Add record**
([straight to it, after choosing `rats3g.net`](https://dash.cloudflare.com/?to=/:account/:zone/dns/records)). When all is done there are three new ones:

| Type | Name | Content | From step |
|---|---|---|---|
| TXT | `_github-pages-challenge-rats3g` | a code that GitHub shows you | 9 |
| CNAME | `bf6` | `rats3g.github.io` | 10 |
| TXT | `@` | `google-site-verification=…`, which Google shows you | 11 |

### 9. Tell GitHub that the domain is yours

This keeps anyone else on GitHub from putting a site on your domain. GitHub [recommends it](https://docs.github.com/en/pages/configuring-a-custom-domain-for-your-github-pages-site/verifying-your-custom-domain-for-github-pages) before the domain is used.

1. Open **https://github.com/settings/pages** (your own settings, not the repository's) and press **Add a domain**. Type `rats3g.net`, without `bf6`: its subdomains are included.
2. GitHub shows a TXT record. Add it at Cloudflare:

   | Field | Type this |
   |---|---|
   | Type | **TXT** |
   | Name | `_github-pages-challenge-rats3g` (Cloudflare adds `.rats3g.net` by itself) |
   | Content | the code that GitHub shows |

3. Back at GitHub, press **Verify**. If it doesn't find the record yet, try again later: it can take up to 24 hours. You can go on with step 10 meanwhile. Leave the record there for good.

### 10. Publish the website

The pages are ready in [`docs/`](../docs): [homepage](../docs/index.html), [privacy policy](../docs/privacy.html) and [terms](../docs/terms.html). **Read the privacy policy first: it's published in your name.**
They have to be on `main` for this.

1. Open **https://github.com/rats3g/bf6-shorts/settings/pages**. Under *Build and deployment*, *Source*: **Deploy from a branch**. *Branch*: **main**, and beside it **/docs** instead of */ (root)*. **Save**.

   <img src="https://docs.github.com/assets/cb-24510/images/help/pages/publishing-source-folder-drop-down.png" width="480" alt="GitHub's Branch setting: the branch main, and beside it the menu for the folder"> ([picture: GitHub](https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages-site))
2. Look at *Custom domain* on the same page. It should say `bf6.rats3g.net`, from the file [`docs/CNAME`](../docs/CNAME). If it's empty, type that and press **Save**.
3. Add this record at Cloudflare:

   | Field | Choose |
   |---|---|
   | Type | **CNAME** |
   | Name | `bf6` |
   | Target | `rats3g.github.io` (without `/bf6-shorts`) |
   | Proxy status | **DNS only**, the gray cloud. Click the orange one to switch it off |
   | TTL | Auto |

   **The cloud has to be gray.** Cloudflare suggests orange, but then GitHub can't see its own record, and can't get the certificate for `https`. The privacy policy also names only GitHub as the host.
4. Back on GitHub's page, wait until it says *DNS check successful*, then tick **Enforce HTTPS**. GitHub says that can take up to 24 hours to become available.
5. Open **https://bf6.rats3g.net** and **https://bf6.rats3g.net/privacy.html** and see that both are there.

About the records you have already (as they were on 2026-12-24):

- The one named `*` can stay. It sends every name without a record of its own to your own server, so until step 3 `bf6.rats3g.net` goes there too. A record of its own
  [goes before `*`](https://developers.cloudflare.com/dns/manage-dns-records/reference/wildcard-dns-records/), so from then on `bf6` goes to GitHub and the rest stays as it is.
- If Cloudflare says that a record named `bf6` exists, edit that one into the CNAME above instead of adding it.

### 11. Prove to Google that the domain is yours

1. Open **https://search.google.com/search-console** with **the same Google account** as the project. Add a property, and choose **Domain** (on the left), not *URL prefix*.
2. Type **`rats3g.net`**, without `bf6`: Google [asks for the whole domain](https://developers.google.com/identity/protocols/oauth2/production-readiness/brand-verification), and a subdomain counts as part of it.
   If `rats3g.net` is in your list there already and verified, this step is done.
3. Copy the line that starts with `google-site-verification=` and add it at Cloudflare: type **TXT**, name `@`, content that line. Other TXT records named `@` (for email, for example) stay: there can be several.
4. Press **Verify**. If it isn't found yet, wait a while and press it again. Leave the record there for good.

### 12. Fill in the branding, and publish

1. Open **https://console.cloud.google.com/auth/branding**:

   | Field | Type this |
   |---|---|
   | App logo | [`google-review/img/logo-120.png`](img/logo-120.png) |
   | Application home page | `https://bf6.rats3g.net/` |
   | Application privacy policy link | `https://bf6.rats3g.net/privacy.html` |
   | Application terms of service link | `https://bf6.rats3g.net/terms.html` |
   | Authorized domains | `rats3g.net` (here without `bf6`) |

   **Save**.
2. Open **https://console.cloud.google.com/auth/audience** and press **Publish app**, then **Confirm**. The status is now *In production*.
3. Back on *Branding*, press **Verify branding**. It usually takes a few minutes, or 2 to 3 business days if a person looks at it. Then press **Publish branding**, within 7 days.
   ([Google's page](https://developers.google.com/identity/protocols/oauth2/production-readiness/brand-verification))

### 13. Record the video

Google wants to see the program at work. The script, shot by shot, is in **[demo-video.md](demo-video.md)**. Upload it to YouTube as **Unlisted** and copy its link.

### 14. Send it in for review

Open **https://console.cloud.google.com/auth/verification** and start the verification of *Data access*. The answers to copy are in **[verification-answers.md](verification-answers.md)**.

Google says it takes [up to 10 days](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification). Questions come by email to the contact address of step 3: answer in that same mail thread, or it stops there.

### 15. Hand it over for the release

When Google has approved it, open **https://github.com/rats3g/bf6-shorts/settings/secrets/actions**, press **New repository secret**, name it `GOOGLE_CLIENT_JSON`, and paste everything that is in `google-client.json`.
Then ask Claude to put uploading in a release. That is a small change that isn't made yet, on purpose:

- the release workflow puts the file inside the program (`_internal`), and `bf6/youtube.py` looks there too. Not next to the program: an update leaves a
  `google-client.json` there alone, as it could be someone's own, so it would never reach the people who update. And not in the repository: YouTube's rules forbid it in open source;
- the note *isn't part of the downloads yet* goes from the homepage, and the README gets a section.

In a downloaded program the file can be found by whoever looks for it. Google expects that of programs for a PC ("[not treated as a secret](https://developers.google.com/identity/protocols/oauth2#installed)"): it only says which program asks, and gives nobody access to an account.

---

## Part C: only for more than 100 uploads a day

Every project gets [100 uploads a day](https://developers.google.com/youtube/v3/determine_quota_cost), which everyone who uses bf6-shorts shares. You see how many are used at
**https://console.cloud.google.com/apis/api/youtube.googleapis.com/quotas**. When they are used up, the program says so, and until when.

### 16. Ask for more, with YouTube's audit

Fill in **https://support.google.com/youtube/contact/yt_api_form** with the answers in **[audit-answers.md](audit-answers.md)**.

**You don't need this to make videos public.** It used to be so: until November 2, 2026, projects without the audit could only upload private videos.
[YouTube ended that](https://developers.google.com/youtube/v3/revision_history).

---

Things to keep in mind afterwards: YouTube may take the quota away from a project that isn't used for [90 days](https://developers.google.com/youtube/terms/developer-policies). When the name, the logo, the domain or
what the program may do changes, steps 12 to 14 come again.
