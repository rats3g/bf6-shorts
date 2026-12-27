# YouTube's audit: answers to copy

For step 16 of [README.md](README.md), which is **only needed for more than 100 uploads a day**. The form: https://support.google.com/youtube/contact/yt_api_form
([about the audit](https://developers.google.com/youtube/v3/guides/quota_and_compliance_audits)).

What is between ⟨ ⟩ you fill in. Your name and address stay out of this file, because the repository is public. The last section of the form, *Other Supporting Materials*, couldn't be read without signing in: look at what it asks. Nothing here has been sent.

## 1. Request

| It asks | Answer |
|---|---|
| Type of request | An audit, to request additional quota |

## 2. Who you are

| It asks | Answer |
|---|---|
| Organization or individual | Individual |
| Full legal name | ⟨your name⟩ |
| Organization's legal name | `self` |
| Parent company | none |
| Website | `https://bf6.rats3g.net` |
| Address | ⟨your address⟩ |
| Category | Creator Tools and Services |
| Size | Independent Developer / Sole Proprietor |
| Primary, technical and business contact | ⟨you, for all three⟩ |

## 3. What you do

**Describe your work as it relates to YouTube:**

> bf6-shorts is a free, open-source Windows program for players of the video game Battlefield 6. It analyzes gameplay clips that the user recorded, on the user's own PC, finds their kills, and builds a vertical video (a YouTube Short) from the moments the user picks. The user can then upload the finished video to their own YouTube channel from the program, with a title, description, tags and thumbnail they can edit, and with the visibility they choose.
>
> YouTube API Services are used only for that: to show which channel the user is signed in to, to upload the video the user has confirmed, to see when YouTube has processed it, and to set its thumbnail. The program doesn't show, download, search or analyze content or statistics from YouTube.
>
> There is no server: each copy of the program talks to YouTube directly from the user's PC, and the developer receives no user data.

| It asks | Answer |
|---|---|
| Target audience | People who play Battlefield 6 and publish clips on their own YouTube channel |
| How it makes money | Free service. No ads, no subscriptions, no sales |
| A Google representative | No |
| How you learned of the API | Google's developer documentation |
| Content owner IDs, Google Ads IDs | None |

## 4. The API client

| It asks | Answer |
|---|---|
| Name | `bf6-shorts` |
| Where to get it | `https://github.com/rats3g/bf6-shorts/releases` |
| Privacy policy | `https://bf6.rats3g.net/privacy.html` |
| Terms of service | `https://bf6.rats3g.net/terms.html` |
| Publicly accessible? | ⟨Yes, once uploading is in a release⟩ |
| Demo account | None is needed: there are no bf6-shorts accounts. Users sign in with their own Google account on Google's page |
| Login address | None: it's a Windows program |

**Special instructions:**

> 1. Download the zip, unpack it and start bf6-shorts.exe. It opens a page in the browser.
> 2. Choose a folder with Battlefield 6 clips. The program finds the kills in them.
> 3. Press "New short", accept a few moments, and press "Build".
> 4. On the "Video" tab, press "Sign in to YouTube", then "Upload to YouTube…".
>
> This needs recordings of the game with its kill feed. If you have none, the screencast shows every step: ⟨link⟩

## 5. How it uses the API

| It asks | Answer |
|---|---|
| Project number | ⟨the number on https://console.cloud.google.com/welcome , not the project's ID⟩ |
| Use case | Video Uploading & Account Management |
| OAuth? | Yes |
| Scopes | `youtube.upload`, `youtube.readonly` |
| Derived metrics | None: it reads no statistics |

**Endpoints, for one upload** (what each costs: https://developers.google.com/youtube/v3/determine_quota_cost):

| Endpoint | Calls | Units | Why |
|---|---|---|---|
| `videos.insert` | 1 | 1, of its own quota | The upload. After a lost connection it goes on with the same one, so it isn't counted again |
| `channels.list` (`mine=true`) | 2 | 2 | The channel in the dialog, and checked again when the user confirms |
| `videos.list` (`id=` that video) | about 3 to 6, 30 at most | 3 to 6 | Until YouTube has processed the video and shows its thumbnail. Of a scheduled one also after its time, usually once: is it public? |
| `thumbnails.set` | 1, 3 at most | 50 | The user's thumbnail; again if YouTube took it but the video doesn't have it |
| **Together** | | **1 upload, and about 58 other units** | |

So the 10,000 units a day are enough for about 175 uploads. **Above that, both quotas have to grow**: the uploads, and the units.

**How much to ask for:** look at [the quota page](https://console.cloud.google.com/apis/api/youtube.googleapis.com/quotas) for the busiest day so far, and ask for about three times that. For 500 uploads a day, for example:

> videos.insert: 500 calls per day. On our busiest day so far, our users uploaded ⟨number⟩ videos, and the default of 100 was used up on ⟨number⟩ days in the last month. One upload is one call; the program never uploads the same video twice without the user confirming it.
>
> Other endpoints: 30,000 units per day, which is 500 uploads × about 58 units (50 for thumbnails.set, 2 for channels.list, about 6 for videos.list).

## Evidence to attach

Make these with the program as it is then (JPEG or PNG):

- [ ] The privacy policy, whole page
- [ ] The homepage, with the YouTube logo and the link to the privacy policy in the picture
- [ ] The terms page, as a PDF (in the browser: Print > Save as PDF)
- [ ] Google's consent page with the name bf6-shorts and both permissions
- [ ] The panel on the Video tab when signed out (links to both policies) and when signed in (*Sign out* visible)
- [ ] https://myaccount.google.com/connections with bf6-shorts in it: how to withdraw the access there
- [ ] The dialog before an upload
- [ ] The progress, and the finished upload with its links
- [ ] A screencast from the sign-in to the video on YouTube: the one of [demo-video.md](demo-video.md)

## What an auditor may look at, and where it is

| Rule ([Developer Policies](https://developers.google.com/youtube/terms/developer-policies), [Minimum Functionality](https://developers.google.com/youtube/terms/required-minimum-functionality)) | In bf6-shorts |
|---|---|
| Link to YouTube's Terms of Service, and users agree to them | In the panel, in the dialog, on the website |
| Agree to a privacy policy before use | In the panel, above the button that signs in |
| Say which channel | The dialog's first line, asked from YouTube each time |
| Title up to 100 characters, description, visibility | The title and description on the Video tab; the dialog shows public, unlisted, private and scheduled |
| Don't change what the user typed | Sent as it is. A title that is too long is refused, not cut |
| The user certifies that the content follows the rules | In the dialog, above the button |
| Only by the user's own action | Nothing but the dialog's button starts an upload |
| A way to withdraw, and to delete | *Sign out* revokes and deletes; the privacy policy says the rest |
| YouTube's logo as it is, with a link, 20 px or higher | In the panel and on the homepage |
| One project for each program | One |
