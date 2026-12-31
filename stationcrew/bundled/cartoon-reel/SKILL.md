---
name: cartoon-reel
description: Makes a finished vertical cartoon reel (MP4, 1080 x 1920) for TikTok, Instagram Reels or YouTube Shorts about a silly recurring character, with AI-drawn pictures, a dry narrator and captions, without CapCut. Uses Nano Banana or a local model (NVIDIA card) for the pictures, ElevenLabs for the voice and FFmpeg for the cut, and asks for missing API keys. Use this whenever someone asks for a funny reel, TikTok, short, meme video, AI cartoon, "PS2 style" or "GTA style" story, an absurd story about a guy who does stupid things, a new episode about a character made earlier, or in Russian for a рилс, мультик, прикол or "историю про Лёху / Толика", even if they don't say how it should be made. Works in any language ElevenLabs speaks. Also finds ElevenLabs voices like the narrator in a clip ("what voice is this?"). Not for characters who talk with moving lips, such as talking-fruit dramas (those need a video model such as Kling), not for demos of an app (use app-demo), and not for videos of real people.
---

# Cartoon reel

You write a short absurd story, have its characters and scenes drawn, have a narrator read it, and cut it into a reel of 25 to 45 seconds. The pictures don't move by themselves: slow camera moves, quick cuts and a calm voice carry the joke.

`reel.mjs` below means `node "<this skill's folder>/scripts/reel.mjs"`. Run it without arguments for a list of commands. Allow `draw` and `build` 10 minutes each. If a command is cut off, run it again: whatever is finished is kept and not paid for twice.

**This costs the user money:** about $0.04 a picture and $0.08 for 1,000 characters of speech (prices of 2026-12-30), so usually $0.50 to $1 for a reel. Nothing is paid for before the user has agreed to the script and the cost (step 2). With pictures drawn on the user's own computer, only the speech costs money, about $0.05 a reel.

## Keys

Run `reel.mjs check` first. It is free, never shows a key, and tells you what is missing. Two keys are needed, as environment variables:

| Variable | For | Where the user gets it |
|---|---|---|
| `GEMINI_API_KEY` | pictures | https://aistudio.google.com/apikey, with billing turned on (this model has no free tier) |
| `ELEVENLABS_API_KEY` | voice | https://elevenlabs.io/app/settings/api-keys, on a paid plan. If it asks what the key may do: text to speech, and reading voices |

**If a key is missing or refused, ask the user for it. Don't give up, don't look for keys in files or other programs, and don't switch to another service by yourself.** Ask in the way your instructions describe, for example a last line that starts with `ASK:`. Ask once for everything: write the script first (step 1), then put the script, the cost and the missing keys into one question. Name only the keys that `check` reported, and say for each what it is for and where to get it. In stationcrew, tell them:

> Open **Connections → Variables**, add `ELEVENLABS_API_KEY` with **Agents** ticked, for this project or for all of them, and answer "ready" here. Please don't paste the key into the chat. It's worth setting a spending limit at Google and ElevenLabs too.

- Outside stationcrew, they set it as an environment variable and restart you.
- You get new keys on your next turn. When the user answers, run `check` again. If a key is still missing, say which one, and that the name must match exactly and the variable must count for this project.
- If a key does turn up in the chat, don't use or repeat it. The chat is saved and was sent to your provider, so ask the user to make a new one and save that under Variables.
- Never print, copy or write down a value, and never put one on a command line.

If `check` reports Node.js or FFmpeg instead, tell the user what to install and why. Don't install programs without their yes.

## Drawing on the user's computer

Nano Banana draws the pictures unless the user wants them drawn locally, for free or without Google. Then `"draws": "local"` in `reel.json` uses FLUX.3 image klein on their own graphics card. The pictures cost nothing and never leave the computer, and `GEMINI_API_KEY` isn't needed. The voice still comes from ElevenLabs.

It needs Windows or Linux and an NVIDIA card with 24 GB of memory. Say what else is different: a picture takes about 15 to 40 seconds, the light is darker, and more pictures need a second try.

1. Run `reel.mjs check local` instead of `reel.mjs check`. If it says NO CARD FOR IT, tell the user and offer Nano Banana.
2. If it says NOT SET UP, ask the user before you download anything. They need to know, in one question:
   - It downloads about 16 GB: the model from Hugging Face (`unsloth/flux-3-image-klein-FP8`) and the programs that run it.
   - They have to accept the model's licence, the [FLUX Kommunity License](https://huggingface.co/unsloth/flux-3-image-klein-FP8/blob/main/LICENSE.md). Making money with the pictures is allowed only below US$5 million of revenue a year, somebody has to look through the pictures for anything unlawful before they are posted, and they must be labelled as AI-made where the law asks for it.

   After their yes, run `reel.mjs download`.
3. Drawing a whole reel takes 5 to 15 minutes, so run `draw` in the background if you can. If it is cut off, run it again.

This model takes every word literally, so write for it like this:

- **`look` is only the style, the light and the colours of one single picture.** "Every picture has the same light" or "in outdoor shots" makes it draw several pictures in one, as in a comic. `draw` notices most of these and draws them again, but only a better `look` cures it.
- **The place, weather and season belong in every `show`,** not in `look`, or bathrooms are drawn in the street. Start indoor scenes with "indoors".
- **No people in `look`.** Write "low-poly 3D graphics", not "low-poly 3D people with painted faces", or heads and little figures appear where nobody should be. Faces belong in `cast`.
- **Describe the hair and clothes of everybody in `show` who isn't in `with`,** and say "a different man". Otherwise passers-by look like the main character.

If it says THE CARD IS BUSY, another program is using the card. Don't stop that program; wait, or ask the user.

Don't mix the two in one reel, because their light and colours differ. A character that Google drew earlier can be kept with `{ "file": … }`.

## 1. Write the story

Write in the user's language, and do it before you ask anything, so they have something to react to.

- **One character, one stupid idea, followed to the end.** He is proud of it and never notices the problem. "Толик купил машину. Машина ездит только с горы. Поэтому Толик купил дом на горе."
- **8 to 12 shots with one or two short sentences each,** about 450 to 650 characters in all. State absurd things as plain facts. No jokes about the joke, no "you won't believe it".
- **The first two seconds name the character and what is odd about him.** Nobody waits for an introduction.
- **The last line turns it around** or brings back something from the start. Put a `pause` of 0.5 to 1 before it.
- **Give people something to argue about or add to in the comments,** such as a friend with a name in the same style.
- **Make the character the user's own.** If they name one from somebody else's channel, take the kind of humour and the look, and suggest a new name and face. Copying it can get the reel taken down.
- No real people, living or dead, no brand logos, and nothing that makes fun of a group of people for what they are.

## 2. Choose a voice and agree on it all

`reel.mjs voices ru` (the language's two-letter code) lists voices with a link to listen. You can't hear them, so pick two or three calm, low, matter-of-fact ones by their description and let the user choose.

Write `<work>/reel.json` (step 3) and run `reel.mjs cost <work>`. Then ask the user once, with the full script, the look in one sentence, the voices with their links, and the cost including a few pictures drawn twice. Go on when they say yes. If they told you not to ask, choose yourself and say what you chose, but missing keys and money still need their yes.

Without a key for ElevenLabs, `voices` and `match` can't run yet. Leave the voice for the next question, and draw the cast in the meantime if the user agreed to that.

### A voice like the one in a video

When the user wants the voice they heard in some video, or only asks which voice it is, look for it instead of guessing. For the question alone, this step is enough: it needs FFmpeg and the ElevenLabs key, but no story and no Google key.

1. **Ask for a file, and for their yes.** You need 10 to 30 seconds in which only the narrator speaks, with as little music as possible. A screen recording with the sound turned on will do. Don't download the video yourself. Say that this piece of sound goes to ElevenLabs; the picture and the file's name don't.
2. **Run `reel.mjs match <clip> ru 4 20`.** The numbers are the seconds to compare, 3 to 60 of them. ElevenLabs' documentation names no price for this search.
3. **Let the user compare.** Give them the first three voices with their links and one or two from the list for their language, if there is one. A voice listed for another language may still be the right one. The `id` of the one they choose goes into `voice.id`.

Say what the result is: voices that sound alike. It doesn't show that the video was made with ElevenLabs, and a private or cloned voice, a real person or another service can't be found this way. To check a clip for ElevenLabs, the user can upload it at https://elevenlabs.io/ai-speech-classifier, which is unreliable for the model Eleven v3.

If nothing comes close, offer the nearest calm voice from `voices`. Don't clone the narrator from the clip: that voice belongs to somebody.

## 3. Describe it

The work folder holds pictures that were paid for, so don't use a temporary one. Take the project's git-ignored output folder or your own notes folder, with one folder per reel.

```json
{
  "language": "ru",
  "look": "A cutscene from a 2003 PlayStation 2 game: low-poly 3D people with simple painted faces, blurry low-resolution textures, short draw distance with grey fog, flat overcast light, muted colours.",
  "cast": {
    "tolik": "Tolik, a stocky man of 35 with a buzz cut, a thin moustache, a dark blue tracksuit with two white stripes and black slippers with white socks",
    "car": "an old silver four-door sedan without any badges, with one door in dark red and rust above the wheels"
  },
  "voice": { "id": "the id from `voices`" },
  "pixels": 2,
  "shots": [
    { "say": "Это Толик Приорович. У Толика есть машина.", "show": "Tolik stands proudly with folded arms next to the car in the yard of grey apartment blocks, seen from slightly below", "with": ["tolik", "car"] },
    { "say": "Машина ездит. Но только с горы.", "show": "the car rolls down a steep empty street with nobody pushing, Tolik at the wheel, very calm", "with": ["tolik", "car"], "move": "right", "pause": 0.7 }
  ]
}
```

| Field | Meaning |
|---|---|
| `look` | The style, sent with every picture. Say "cutscene": "PS2 style" alone tends to give a game screen with menus. Any other style works too, such as felt puppets or a children's book |
| `draws` | `google` if left out, or `local`: see "Drawing on the user's computer" |
| `cast` | Everyone and everything that must look the same in several shots, up to 4 people and a few things. Describe clothes, hair and colours exactly. `{ "file": "tolik.jpg" }` takes an existing picture |
| `voice` | `id`; `speed` 0.7 to 1.2; `stability` 0 to 1, where higher is flatter (0.7 if left out); `take`: 2 speaks it all again |
| `shots[].say` | What the narrator says. The captions come from it. Things in `[brackets]`, such as `[sighs]`, steer the voice and aren't shown |
| `shots[].show` | The scene, in English: who does what, where, seen from where, with which face. One clear thing per picture |
| `shots[].with` | Who from `cast` is in it |
| `shots[].move` | `in`, `out`, `left`, `right`, `up`, `down` or `still`. Left out, it goes in and out by turns |
| `shots[].pause` | Silence after the line, in seconds. 0.2 if left out |
| `shots[].take` | 2, 3 and so on draw the same scene again. The earlier pictures are kept, so you can go back |
| `shots[].picture` | A picture file to use instead of drawing one |
| `pixels` | 1 is sharp, 2 looks like an old console, 3 and 4 are coarse |
| `captions` | `size` (72), `color` (`#ffffff`), `words` at a time (4) |
| `music` | `{ "file": "song.mp3", "volume": 0.12 }`, only a file the user has the rights to |

**For the ear:** write numbers as words. If a name could be stressed wrongly, put the stress mark U+0301 after the vowel ("Прио́рович"). The captions leave it out.

## 4. Draw

1. `reel.mjs draw <work> cast`, then open the picture it names. Is each one the character the story needs, without text or logos? Fix the description until it is. **If this is a new character, show it to the user before you go on:** every scene is drawn from it, and a change later means paying for them all again.
2. `reel.mjs draw <work>`, then look at the overview. Check for: a different face or clothes, extra fingers or people, someone shown twice, letters in the picture, the important thing hidden behind the captions (a bit below the middle), and two shots that look alike.
3. Redo only the bad ones: change `show`, or raise `take` if the description was right. If the service refuses a scene, describe it more harmlessly instead of trying to get around it.

A reel may use 40 paid pictures and 10,000 characters. If a command stops at that limit, ask the user before you raise it with `"limit": { "pictures": 60 }`.

## 5. Build and check

`reel.mjs build <work> <out.mp4>` speaks the narration, cuts everything to it and prints when each shot starts. Changing pictures, moves, pauses, captions or music costs nothing; changing any `say` speaks the whole text again, for about $0.05.

Look at `look-film.jpg` as somebody who scrolls past. Is it clear in the first picture who this is? Can you read every caption, and is each on the right picture? Split shots marked LONG. If it noted that the timings don't match the text, look closer at the captions. For a closer look at one moment: `ffmpeg -ss 7.5 -i out.mp4 -frames:v 1 -update 1 look.png`.

## 6. Finish

- Say where the MP4 is, how long it is and what it cost, as `build` printed it. Say that you can't hear it, so the user should listen once for wrong stress and for whether the joke lands, and offer to change lines.
- A song that is popular right now is best added in TikTok or Instagram when posting, because the app has the rights to it there. Suggest turning on the app's label for AI-made videos in the same place.
- **Keep the character for the next episode.** Copy the approved cast pictures (their names are printed by `draw … cast`) and `reel.json` into a folder for the series, where the project keeps such files, and use them there with `{ "file": … }`. When the user asks for another episode, look for that folder first.
- Leave uploading and posting to the user.
