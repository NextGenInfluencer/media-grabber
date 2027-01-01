# Media Grabber

**Download YouTube videos, Instagram reels, TikToks, photos, carousels and whole profiles, then edit, caption, translate and organize them. A free Windows app that does the work on your own PC.**

[**Download for Windows**](https://github.com/NextGenInfluencer/media-grabber/releases/latest) · [What's new](CHANGELOG.md) · [Privacy](docs/PRIVACY.md) · [Security](SECURITY.md)

https://github.com/user-attachments/assets/9ee121a0-ce99-4d91-a9ec-8d735f5c69f3

The whole app in about three minutes. GitHub starts the video without sound, so click the speaker to hear the music. The video was made with version 1.3, so what is new since 1.4 isn't in it yet.

- **[Download](#download)** from YouTube, Instagram, TikTok, Twitter / X, Pinterest and Vimeo, and get whole YouTube, Instagram and TikTok profiles. It can also tell you when your [favourite creators](#your-creators) post something new.
- **[Media Tools](#media-tools)** to trim, crop, join, shrink and convert videos, sound and pictures, put captions on clips, and make pictures larger.
- **[Captions Studio](#captions-studio)** for captions, lyrics and translations, including songs that mix languages, and to edit the video around them: cut clips on the beat, zoom into them, speed them up and slow them down, and let the crop follow a face.
- **[Library](#library)** with everything you downloaded or made, and where each file is.
- **[Metadata Cleaner](#metadata-cleaner)** to remove location, device and other private details.

**The app speaks nine languages:** English, Ελληνικά, Deutsch, Español, Português (Brasil), Русский, 한국어, 日本語 and 简体中文. Choose yours in **Settings**.

There is no account and no subscription. The video, pictures and demos on this page show the real app with sample files.

## Download

Paste one link or many. You see each one before you download it.

![The Download screen with Instagram, YouTube and TikTok links, the choices for a whole Instagram profile right under them, and saved creators with new posts](assets/ui_downloader.png)

- **YouTube videos, Shorts, playlists and channels,** as video or as MP3 when you only want the sound. A [whole playlist](#a-youtube-playlist-as-mp3) can become a music folder.
- **A post link gets that post, and a profile link gets everything.** For less, **Pick posts** yourself. Instagram and TikTok profiles also offer **Photos only** and **All videos**, and Instagram has **Reels only**.
- **Instagram profiles are sorted for you** into Reels, Photos and Carousels, with one folder for each carousel. A TikTok post with several photos gets its own folder too.
- **Several downloads at once.** Links to different sites download side by side. Instagram and YouTube go one at a time, because they block a PC that asks too fast.
- **Pick the quality,** up to 4K where the site offers it. At the same size, the app takes the format that opens in most editors and phones.
- **No double files.** Paste a link you already have, and the app shows you where the file is. **Download again** gets another copy.
- **Extras** can save a cover image, find the song's name, convert to H.264 for editing apps, or clean the metadata.
- **Your list stays.** Links go on downloading when you open another screen or close the window, and links that were not finished go on when you open the app again.
- **YouTube subtitles made by the creator** are kept with the video, and Captions Studio offers them.
- **When a download fails,** **Update and try again** gets the newest download tools and tries the link once more.
- **Instagram stories and highlights** are under **Pick posts** when you use a login. Do it rarely, and best with a second account: Instagram may limit an account that asks often.
- **Private or age-restricted posts** that your own account can see work with a login: press **Connect Instagram** or **Connect TikTok** and sign in on the site's own page, or use your Firefox login or a `cookies.txt` file.
- **Download without opening the app.** Copy a link, right-click the icon next to the clock and choose **Download copied link**.

![Picking posts from an Instagram profile, with filters for reels, photos and carousels](assets/ui_profile.png)

### Your creators

Save the creators you follow, from their profile or from one of their posts with **Save @name to Creators**. Press **Show all** on the Download screen to see everyone in one place.

- **New posts are found for you.** Once a day, while it is open, the app looks at your creators and shows what is new. It downloads nothing until you press **Download**. Choose twice a day, once a week or never, or leave out one creator with the bell on their card.
- **Notes help you remember** who everyone is. Search looks in names and notes.
- **Get new posts** downloads only what you don't have yet, and **Check all** does it for everyone. You can stop a check, and the app asks first when there are more than 30 new posts.
- **Many creators?** Filter by site, sort them, or choose several and check, download or remove them together.
- **Click a picture or name** to open that profile in your browser.

![The Creators screen with search, filters for each site, notes, and two creators with new posts](assets/ui_creators.png)

### A YouTube playlist as MP3

1. Paste the link of a playlist and set **Quality** to **Sound only (MP3)**.
2. Keep the playlist's name for the folder, or type your own.
3. Press **Download**.

The songs are saved in `Music\<name>`, numbered in playlist order, with the title, artist, album and cover picture in each file. The album is the folder's name. Download the playlist again later and you get only the songs you don't have yet. Private and deleted videos are left out.

A playlist downloaded as video goes to `YouTube\<name>` instead.

If the link is for one video in a playlist, choose **Only this video** or **Whole playlist**.

### When a site gets in the way

The app waits 5 to 10 seconds between YouTube videos, because YouTube blocks a PC that asks for many quickly. A long playlist or channel therefore takes a while. If YouTube still asks to confirm you're not a bot, the app tells you and stops asking for more.

Sites change often, so a download that worked yesterday can fail today. When newer download tools are out, the app shows an **Update** button.

## Media Tools

Open a video, song or picture you downloaded, or any file from your PC. For a picture you copied, such as a screenshot, press **Ctrl+V**. Your original file isn't changed.

- **Trim** by dragging the ends of the bar, or type the times. **Same file, only cut** under Format does it in a moment, without losing quality.
- **Change the shape** to 9:16, 16:9, 1:1 or 4:5, and cut the edges off or add black or blurred bars. Drag the box on the preview to choose what stays, or crop freely.
- **Rotate and mirror** with one click.
- **Set the resolution:** 4K, 1080p, 720p, 480p, or your own width and height.
- **Follow a face** when you turn a wide video into a vertical one. Choose who to follow, keep two people in view, or stack them. It works offline.
- **Make it smaller.** Choose half, a quarter or a tenth of the size, and see the expected size and resolution before you export.
- **Make a picture larger,** 2× or 4×. **Simple** is a careful resize that works on every PC. **[Sharper (AI)](#sharper-upscaling)** redraws fine detail on your graphics card. A slider shows you before and after.
- **Make a video sharper,** 2× as large, with the same AI. Every picture is redrawn, so it takes long. The app tells you how long before it starts.
- **Change the format** to MP4, MOV, MKV, WebM, GIF, MP3, M4A, WAV, FLAC, PNG, JPG or WebP.
- **Add a look or a sound effect,** such as vintage film, slowed and reverb, or less background noise. Remove the sound, or make it louder or quieter.
- **Add captions** in one of six ready styles, with the spoken word lit up. See the style on the preview, correct a wrong word before you export, translate them, or save them as a file.
- **Join several files into one,** videos, pictures and songs, in the order you choose.
- **Videos and photos from your phone work too.** HDR videos come out in normal colours, and iPhone photos (HEIC) can be opened, converted and joined with videos.
- **Do several files at once** with the same choices, and save the choices you use often as a **Setup**.

![Demo: opening a downloaded video in Media Tools, trimming it, moving the 9:16 crop box, and choosing a caption style and its place](assets/demo_tools.webp)

![A picture in Media Tools, set to 2× larger, with the buttons for shape, free crop, rotate and mirror above](assets/ui_upscale.png)

## Captions Studio

Make captioned reels, shorts and lyric videos. Your lines are on the left, the video is in the middle, and the timeline is below. The bar under the video shows the tools for whatever you select.

- **Get the words** by letting the app listen, by pasting the lyrics so it matches them to the singing, or from an SRT or LRC file. When a YouTube video has subtitles from its creator, the app offers those too.
- **Translate every line on your PC.** The translation sits under each line, and you can show the original, the translation or both on the video.
- **Mixed languages are fine.** A song can switch between Korean, Greek and English, even in the middle of a line.
- **Sing along.** One switch adds Korean and Greek lyrics in English letters, such as "saranghae" for 사랑해, under each line. It works on any PC.
- **You stay in charge.** Translations you wrote yourself are never replaced. Lines that need you have a yellow edge, say what is wrong and have the button that fixes it.
- **A second opinion.** With two translation models on your PC, one checks the other's translation and suggests fixes. You take or skip each one. It works best into Greek.
- **Not happy with a line?** With two translation models on your PC, **Another version** shows how the other one puts it.
- **Choose a look,** light up each word as it is sung, and drag captions on the video or the timeline. The lyrics, the sing-along line and the translation can each have their own style. Many fonts have full Greek, four are for Korean, ten for Chinese and Japanese can be downloaded, and you can add your own.
- **Export** the video, or save the captions as SRT or ASS.

![Demo: a sample song plays with its words lit up, then only the original, only the translation, and two other caption looks](assets/demo_captions.webp)

Automatic captions, timing and translations can be wrong, so listen through once before you post.

### Cut and arrange clips

Every change plays in the preview right away.

- **Trim** a clip by dragging its ends. Drag them back out and the clip returns, with its captions.
- **Cut a piece out of the middle.** Split the video twice and delete the part between. Its sound, captions and layers go with it.
- **Change the order** by dragging a clip past another, add clips from your PC or your downloads, and change their speed.
- **Keep only the sound** of a video and put other clips and pictures on it.
- **Change the colours** with 15 filters, light, warmth, curves and colour wheels, or match one clip to another.
- **Choose a shape:** 9:16, 16:9, 1:1, 3:4 or 4:3, with the whole video over a blurred copy of itself if you like.
- **Follow a face** when the shape cuts the sides off. The crop moves with the person while you watch. Choose who to follow, keep two people in view, or stack them.
- **Improve a clip:** a steadier picture, less noise, less flicker or smooth slow motion. You can also freeze it or play it backwards.

![Demo: a wide video of a drawn person becomes 9:16, and with Follow a face the crop moves along with them](assets/demo_follow.webp)

![Demo: trimming a clip, cutting a piece out of the middle and changing the order of the clips](assets/demo_cut.webp)

### Clips on the beat

Put your clips over a song and press **Cut on the beat**. The app finds the beat of the song, also in loud ones, and changes the clips on it. It works on any PC and needs no download.

- **Choose the pace:** a new clip on every beat, or every 2, 4 or 8 beats. Your clips can repeat until the song ends.
- **See the beats** on the sound's line. With **Snap to beat**, clips you move or trim by hand stop right on them.

![Demo: four clips over a song are cut on every second beat, and then change in time with the beat marks. The demo itself has no sound](assets/demo_beat.webp)

### Zoom and position

Every clip can have its own framing. Make its picture up to four times as large and drag it on the preview to choose what is seen.

- **Move during the clip.** Choose how the clip begins and how it ends, and the picture glides from one to the other.
- **Or take a ready-made move:** Punch in, Slow push in, Pull out, Slide left or Slide right.

![Demo: Slow push in on a drawn person at the beach. The end is made larger and dragged to the face, and the clip glides there](assets/demo_zoom.webp)

### Speed curves

Let a clip run fast, then slow for the best moment, then fast again. Start from one of six ready-made curves, or draw your own with up to five points.

- **Smooth slow motion** works out the pictures in between, so slow parts don't stutter.
- **The clip's own sound follows** and keeps its pitch. Where the clip runs slower than half or faster than twice its speed, it is silent.
- **Change it whenever you like.** The app always starts from the first pictures, so nothing gets worse.

Speed curves are for clips that lie over a song. They change how long a clip is, so make them first and cut on the beat after that.

![Demo: a drawn skater jumps at normal speed. Then a curve makes the clip fast, slow and fast again, and the jump plays in slow motion](assets/demo_curve.webp)

### Put anything on top

Add up to 40 pictures, videos, GIFs, texts, stickers, drawings and sounds. Each gets its own row on the timeline.

- **Place it by hand.** Drag, resize, turn, crop and mirror it on the preview, or send it to a half or a corner.
- **Make it move.** Let it slide, pop or zoom in and out, or glide from one place to another.
- **Change how it looks** with filters, round corners, a border, a shadow or a blend. One click finds a green screen's colour and removes it.
- **Start from a ready title.** There are 13, and you can change every one.
- **Draw on the picture** with a pen, marker, arrow and eraser.
- **Hide a face.** Click it, and a blur follows it through the video. Stickers, pictures, texts and drawings can follow a face too. The app marks the moments it isn't sure about, so watch your video once before you share it.
- **Put words behind you.** Lyrics or a title can lie behind the person in the video. It works best with one person.
- **Remove the background** of a picture or video that lies on top. It works best with one person or thing clearly in front, and is slow without an NVIDIA card.

![Demo: a picture, a Greek text and a sticker are added to a video and placed by hand](assets/demo_layers.webp)

### Change the sound

Click any sound on the timeline to set its volume, effect and fades. Effects include echo, concert hall, slowed and reverb, nightcore and vocal removal, and you can reduce noise or bring out the voice. You hear them in the preview.

Add one of 37 free sound effects, from a whoosh to a drum roll, record your own voice, or keep your own sounds under **My sounds** for every video. Draw a line to make a sound louder and quieter, or make all sounds equally loud.

![Demo: clicking the sound on the timeline and choosing the concert hall effect. The demo itself has no sound](assets/demo_sound.webp)

A few things look or sound only nearly the same in the preview. **See it as exported** and **Hear it as exported** play 5 seconds exactly as in the finished video.

## Library

Everything you downloaded or made is in one place. Four or more posts of one creator that you saved together are one card, so a whole profile doesn't bury your other downloads. Click it to see them all. The **Creators** tab has one card for each person, with everything you saved from them. **Select** picks many files at once, to move them to a creator or folder, delete them, or only take them out of the Library. Search, like files, reopen projects and look back through your history. Every file shows where it is saved, with a button that opens its folder, and **Edit in Media Tools** opens it there with one click.

![Demo: the Creators tab in the Library, one creator's posts, playing a reel, and selecting three files to move them](assets/demo_library.webp)

Your files are in `Documents\Media Grabber`:

| What | Folder |
| --- | --- |
| Instagram downloads | `Instagram\<creator>\Reels`, `Photos` or `Carousels\<post>` |
| YouTube playlists as MP3 | `Music\<playlist name>` |
| TikTok posts with several photos | `TikTok\<creator>\Carousels\<post>` |
| Other downloads | `<site>\<creator>` |
| Captions Studio videos | `Exports\Captions Studio` |
| Media Tools results | `Exports\Media Tools` |
| Cleaned files | `Exports\Cleaned files` |
| Saved frames | `Exports\Frames` |

The link, song name, post text and cover image of a download are in a `Details` folder next to it.

## Metadata Cleaner

Photos and videos can carry your location, your device, your name and the date. **Privacy only** removes these without lowering the quality, and works with iPhone HEIC photos too. It keeps labels that say a file was made with AI.

**Original clean** is the older mode. It crops, filters and re-encodes the file, so the picture changes slightly.

Clean one file, many or a whole folder. The cleaned copies are saved separately.

![Demo: cleaning a sample photo with Privacy only](assets/demo_cleaner.webp)

## Install

You need Windows 10 or 11 (64-bit). Everything else is included.

1. Download **`Media-Grabber-v1.5.0-Setup.exe`** from the [latest release](https://github.com/NextGenInfluencer/media-grabber/releases/latest) and run it. It doesn't need administrator rights.
2. Open **Media Grabber** from your desktop or the Start menu.

The app has its own window, made with Microsoft Edge WebView2, which is part of Windows 11. On a PC without it, the app opens in your browser instead, and **Settings** shows where to get it.

When you close the window, you can exit or keep the app running next to the clock, so downloads go on. You can change this in **Settings**.

**Windows may say "Windows protected your PC"** because the installer isn't signed with a paid certificate. To check your download, run `Get-FileHash .\Media-Grabber-v1.5.0-Setup.exe` in PowerShell and compare the result with the `SHA256SUMS` file on the release page. Then choose **More info** and **Run anyway**. [More about security](SECURITY.md).

**Already have an earlier version?** Install over it without uninstalling first. Your downloads, projects, history and settings stay.

**If you have 1.3.1 or older, you need this installer once,** because 1.4.0 brought newer versions of the parts inside the app. In 1.3.0 and 1.3.1, **Update** gives you the link. In 1.2.1 and earlier, **Update** says "Update failed" and changes nothing, so download the file above. From 1.4.0 on, the app tells you when there is a new version and updates itself.

### Subtitles and translation

These need extra files that aren't in the installer. The first time you use them, the app suggests what suits your PC and shows the size and license of each item. With a strong graphics card this can be many gigabytes. Nothing is downloaded until you agree. You can remove it again in **Settings**. When a newer AI pack is ready, the app shows its size and one **Update** button, and the one you have keeps working until you press it.

They work on any PC, but are faster and more accurate with an NVIDIA graphics card. Whisper writes down the words, or Cohere Transcribe 2 if you choose and download it. The translator depends on your graphics card: Gemma 4 or TranslateGemma on a strong one, and a lighter model on other PCs. Into Greek, TranslateGemma goes first if you have it, because it made fewer mistakes in our tests. You can always pick a model yourself.

### Words behind the person and removing a background

Both need a one-time download the first time you use them: 22 MB for words behind the person, and 180 MB to remove a background (115 MB on a PC without an NVIDIA card). Removing a background also needs the extra files for subtitles above. The app shows this first and downloads nothing until you agree.

### Sharper upscaling

**Sharper (AI)** in Media Tools needs a one-time download of about 75 MB: the Real-ESRGAN program and a model trained on photos. The app shows who made them, their size and their license first, and downloads nothing until you agree. It runs on NVIDIA, AMD and Intel graphics cards, and needs none of the extra files for subtitles. The app tries it once on your PC and tells you if your graphics card can't run it. You can remove it again in **Settings**. **Simple** needs no download.

## Your privacy

Your files, captions and lyrics stay on your PC. The app goes online to download what you ask for, to check for updates, and for features that need it, such as finding a song's name or searching for free stock video. [The full list](docs/PRIVACY.md).

Only download and share what you have the right to use. See [Responsible use](docs/RESPONSIBLE_USE.md).

<details>
<summary><h2>For developers</h2></summary>

You need Windows, Python 3.13 (64-bit), Node.js 26 or newer, and Git.

```powershell
git clone https://github.com/NextGenInfluencer/media-grabber.git
cd media-grabber
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
python app_local.py
```

FFmpeg comes with the Python packages. Subtitles and translation can be set up inside the app, or with `python -m assets.ai_setup --install`, which lists every package and asks before it installs.

Run the checks:

```powershell
python -m unittest discover -s tests -v
node tests/test_stream.js
node tests/test_caption_timing.js
node tests/test_caption_layers.js
node tests/test_caption_layer_editor.js
node tests/test_library.js
npm ci; npm run lint:inline
```

Build the installer with Inno Setup 6 installed:

```powershell
python build_staging.py
```

More: [handoff notes](docs/HANDOFF.md), [architecture](docs/v5-architecture.md), [checks on GitHub](docs/ci.md), [third-party notices](THIRD_PARTY_NOTICES.md).

</details>
