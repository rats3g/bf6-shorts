# The demo video for Google: script

For step 13 of [README.md](README.md). Google's people watch it to see three things: the whole sign-in, the consent page with both permissions, and what the program does with each of them
([what they check](https://support.google.com/cloud/answer/13804565)). It can be plain: a screen recording with captions is enough, and you needn't speak.

## Before you record

- [ ] Steps 1 to 12 are done, so that Google's page shows the name *bf6-shorts*.
- [ ] A short is built, one **without music of others**: the video will be on YouTube. Give it a title and a thumbnail on the Video tab.
- [ ] You're signed out in bf6-shorts (*Sign out* on the Video tab). Also remove bf6-shorts at https://myaccount.google.com/connections if it's still there, so that Google asks for everything again.
- [ ] Google's pages are in **English**: the language menu is at the bottom left of the sign-in page.
- [ ] Notifications are off, and other tabs closed. Your email address will be visible on Google's page: fine for an unlisted video, or use another Google account that has a channel.
- [ ] Never in the picture: the file `google-client.json`, and the *Clients* page with its secret. The client **ID** in the address bar is no secret, and has to be visible.
- [ ] Record the whole screen in 1080p or more (OBS, or Windows' own Snipping Tool: Windows + Shift + R), without cutting anything out of the sign-in.

## The shots

Put the caption on the screen, or say it.

| # | On the screen | Caption (in English, to copy) |
|---|---|---|
| 1 | The homepage `https://bf6.rats3g.net`. Scroll to *Uploading to YouTube*, then click *Privacy policy* and scroll through it slowly. | This is bf6-shorts, a free Windows program that builds YouTube Shorts from the user's own Battlefield 6 clips. Its homepage describes the YouTube integration and links to the privacy policy. |
| 2 | bf6-shorts' home page. Open the short; show its *Cut list* for a moment and play a few seconds on the *Video* tab. | The program runs on the user's PC. The user picks moments from their clips and builds a video. |
| 3 | The panel *Upload to YouTube* on the Video tab. Point at the links to the privacy policy and YouTube's Terms of Service. | Uploading is optional. The user agrees to the privacy policy and YouTube's Terms of Service by signing in. |
| 4 | Click **Sign in to YouTube**. Google's page opens in the browser. **Click into the address bar and move along it until `client_id=…` is visible. Stay there for 5 seconds.** | The sign-in happens on Google's page in the user's own browser. The address contains the app's OAuth client ID. |
| 5 | Choose the account (and the channel, if it asks). If the "hasn't verified" page comes: *Advanced*, *Go to bf6-shorts*. | The user chooses their Google account. |
| 6 | The consent page, **in English**, with the name *bf6-shorts* and both permissions. Stay there for 5 seconds. Tick both, and press *Continue*. | The consent screen shows the app name and the two requested scopes: youtube.upload and youtube.readonly. |
| 7 | "You're signed in to YouTube". Close the tab, back to the Video tab. | Google redirects to the program on 127.0.0.1. The user is signed in. |
| 8 | Click **Upload to YouTube…**. In the dialog, point at **Channel**. Stay for 5 seconds. | Use of youtube.readonly: before each upload, the program shows which channel the video will go to. |
| 9 | Point at the title, *Who can see it?* (Private is chosen) and *Is it made for kids?*. Choose *Unlisted* and *No*. Point at the text about the Terms of Service. | The user decides who can see the video, private by default, and must say whether it is made for kids. |
| 10 | Click **Upload as unlisted**. Let the progress run to the end. | Use of youtube.upload: the program uploads the video only after this click. The user can cancel. |
| 11 | Wait until the panel says *With your thumbnail*. (The wait may be cut out, or sped up.) | youtube.readonly tells the program when YouTube has processed this video. Then youtube.upload sets its thumbnail. |
| 12 | Click **Open video**, then **YouTube Studio**: show the video with its title, description and thumbnail. | The video is on the user's channel, with the title, description, tags and thumbnail the user chose. |
| 13 | Back in bf6-shorts: click **Upload to YouTube…** once more, show the warning, press *Cancel*. | The program warns before the same video is uploaded twice. |
| 14 | Click **Sign out**. Then open https://myaccount.google.com/connections and show that bf6-shorts isn't there any more. | Signing out revokes the access at Google and deletes the token from the PC. |

## Afterwards

1. Upload it at https://studio.youtube.com with the title `bf6-shorts: OAuth demo`, visibility **Unlisted**, not made for kids.
2. Open its link in a private browser window, to see that it plays without signing in.
3. Put the link in the form ([verification-answers.md](verification-answers.md)).
4. Leave it there until Google has approved, and also for the audit (part C), which asks for such a video too.
