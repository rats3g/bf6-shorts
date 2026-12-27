# Google's app verification: answers to copy

For step 14 of [README.md](README.md). The form is at https://console.cloud.google.com/auth/verification and asks some of this in other words: take what fits.
What is between ⟨ ⟩ you fill in. Nothing here has been sent.

## About the app

**App name:** bf6-shorts

**What does the app do?**

> bf6-shorts is a free, open-source Windows program for people who play Battlefield 6. It finds the player's kills in the clips they recorded, and builds a vertical video (a YouTube Short) from the moments they pick. With this integration, the user can upload a finished video to their own YouTube channel from the program, instead of opening YouTube Studio and choosing the file there.
>
> It runs on the user's own PC. There is no server of ours, and we receive no user data.

**Type of client:** Desktop app (installed application). It uses the authorization code flow with PKCE (S256) and a `state` value in the user's own default browser, and a loopback redirect to `http://127.0.0.1:<port>`.

**Links to documentation (up to three):**

1. `https://bf6.rats3g.net/#youtube`
2. `https://bf6.rats3g.net/privacy.html`
3. `https://github.com/rats3g/bf6-shorts/blob/main/bf6/youtube.py` (the source code of everything that talks to Google)

**Demo video:** ⟨link of the unlisted video, see [demo-video.md](demo-video.md)⟩

## Why each scope is needed

### `https://www.googleapis.com/auth/youtube.upload`

> bf6-shorts uses this scope to upload the video that the user built in the program to the user's own YouTube channel (videos.insert), and to set the thumbnail the user designed for it (thumbnails.set). Each upload starts only after the user has seen a dialog with the channel, the title, the visibility (private by default; or a time at which it goes public) and the question whether it is made for kids, and has pressed "Upload". The program never uploads by itself, and never edits or deletes videos.
>
> A narrower scope isn't possible: this is the narrowest scope that YouTube offers for uploading a video.

### `https://www.googleapis.com/auth/youtube.readonly`

> bf6-shorts uses this scope for two things. (1) Before each upload it shows the name of the YouTube channel that the video will go to (channels.list with mine=true), so that a user with more than one account or channel doesn't upload to the wrong one. YouTube's Developer Policies (III.E.3) require this identification of the channel. (2) After an upload it asks whether YouTube has finished processing that video (videos.list for that video only: status and processingDetails, then snippet and contentDetails to see that it has its thumbnail), because the thumbnail of a Short can only be set once processing is complete, and to tell the user if YouTube rejected the video. If the user scheduled the video, it asks the same once that time is over, to show the user that the video is public.
>
> The youtube.upload scope allows neither call, and youtube.readonly is the narrowest scope for channels.list with mine=true. The other scopes that would allow it (youtube, youtube.force-ssl) could also change and delete the user's content, which the app doesn't need. It reads no playlists, subscriptions, comments, watch data or statistics.

## How user data is handled

> - The refresh token is stored only on the user's PC, encrypted with Windows' Data Protection API for that Windows account. It isn't written to logs, backups or error messages.
> - The channel's name and ID are shown and compared, and not stored.
> - For each upload, the video's ID, link, title, visibility, date and (if scheduled) time of publishing are stored on the user's PC, next to the video file, to show the link and to warn before the same video is uploaded twice. The user can delete them at any time.
> - "Sign out" revokes the token at https://oauth2.googleapis.com/revoke and deletes it from the PC immediately. If access is revoked in the Google Account, the program deletes its token the next time it is refused.
> - No data is sent to us or to anyone else. No ads, no analytics, no use for AI training, no human access. We comply with the Limited Use requirements of the Google API Services User Data Policy.

## If they ask

**Where can we test it?** Until it is in a release, a tester needs the version from source with the client file. Answer:

> The feature is built, and is hidden in the public download until the verification is complete, so that users don't meet an unverified app. We can send you a build that has it: please tell us where to. The demo video shows the complete flow.

(Then ask Claude for that build. Send it only to the address in Google's mail.)

**Why are upload links kept after signing out?** Google's policy says that what was obtained with the user's consent has to go when the user withdraws it. The program keeps the links of the user's own uploads on the user's own PC, on purpose. Answer:

> They are the user's own record of their own uploads, on their own PC, never accessible to us. They prevent a second upload of the same video. The privacy policy says so, and how to delete them. If you require it, we will delete them on sign-out.

(If they do require it, that is a small change. Ask Claude for it.)

**A question about the name or the logo?** *bf6-shorts* contains no Google or YouTube name. The logo is our own drawing of a crosshair.
