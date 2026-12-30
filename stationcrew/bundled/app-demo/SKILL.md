---
name: app-demo
description: Makes a demo video (MP4) of the project you are working in by running the real app, recording real use of it in a hidden browser, and cutting that into a short film with titles, camera moves, sounds and, if wanted, a spoken narration. Use this whenever someone asks for a demo, demo video, product video, promo clip, walkthrough, narrated tour, voice-over for a demo, screen recording or "a video of my app / this project / this feature", even if they don't say how it should be made. Works for web apps, sites and local browser tools, and for desktop or phone apps if the user supplies a screen recording. Not for videos without a real app in them, such as pure motion graphics or explainers (use hyperframes), and not for plain screenshots.
---

# App demo

You run the app, use it as a customer would while a hidden browser records, choose the best seconds, and render a film of 15 to 45 seconds. The user asked for a finished video, so make the decisions yourself and show them the result. Ask only if you can't get the app to run, or if a demo would need a real account, real data or money.

The viewer has to be able to trust the film. Everything in it is the real app doing the thing the title says. Don't fake screens, results or numbers, and don't show features that don't work yet.

`demo.mjs` below means `node "<this skill's folder>/scripts/demo.mjs"`. Run it without arguments for a list of commands. Allow each command at least 2 minutes, and `render` 5, in a call of its own; the first `render` on a computer downloads a browser and can need 10. If your sandbox blocks starting a browser or reaching localhost, ask for permission to run it outside.

## 1. Prepare

1. Run `demo.mjs check`. If Node.js or FFmpeg is missing, tell the user what to install and why; don't install programs without their yes.
2. Learn what the app is for from its README, agent instructions and code. Find how to start it, its colours, logo and font.
3. Choose **one task** a new user would care about, with a result you can see, and about three moments in it. One task shown well beats a tour of every menu.
4. Make a work folder **outside the project**, in your temporary folder. Recording writes thousands of files, and dev servers that watch the project would restart in the middle of a take.

**Keep the user's data out of it.** The app on this computer may hold real customers, chats and keys. Start a separate copy on a free port with an empty data folder or test database and believable sample data. Look in the project's instructions for how; many have a rule about it. Don't stop, restart or change a copy the user already has running, and don't use production services. If the app needs a sign-in, use a test account and sign in before recording starts.

## 2. Record

```bash
demo.mjs start <work>                # opens the hidden browser at 1440 x 810; add --dark for a dark theme
demo.mjs do <work> <work>/step.js    # runs one step and prints what it returns
```

A step is plain JavaScript with `page` and `ctx` (Playwright) and `r`, the recorder. Write it to a file rather than the command line, so quotes survive.

```js
await page.goto("http://localhost:4321");
await r.start("split");                         // begins a take, named after what it shows
await r.sleep(600);
await r.click("#description");                  // a selector or a Playwright locator
await r.type("Dinner at Nonna's");
await r.click(page.getByRole("button", { name: "Split it" }));
await page.locator(".result").waitFor();
r.mark("result");                               // names this moment, to cut by later
await r.sleep(1800);                            // leave time to read what appeared
return [await r.stop(), await r.box(".result")];
```

| Call | What it does |
|---|---|
| `r.start(name)`, `r.stop()` | begins and ends a take; `stop` returns its length and moments |
| `r.click(target, { ms, dx, dy })` | moves the visible pointer there and clicks; notes the moment as `click1`, `click2`… `dx` and `dy` say where in the element, from 0 to 1 (0.5 is the middle) |
| `r.type(text, ms)` | types letter by letter into the focused field; notes `type1` and `typed1` (the end) |
| `r.replace(target, text, ms)` | clicks a field that already holds something, selects all of it and types over it |
| `r.move(x, y, ms)`, `r.scroll(distance, ms)` | moves the pointer, scrolls smoothly |
| `r.mark(name)` | names a moment; `end` is there already |
| `r.until(test, ms)` | waits until `test` returns true; returns false if time runs out |
| `r.box(target)` | the page area of an element, `[x, y, width, height]`, for the camera |
| `r.shot(name)` | saves a picture of the page for you to look at |

- **Rehearse first.** Go through the task without `r.start`, look at `r.shot` pictures, and reset the app's data. Then record in one go. A take with the same name replaces the old one. If a step fails, its take is stopped: look at the page with `r.shot`, reset the data and record again.
- **Use `r.click`, `r.type` and `r.replace` while recording,** not `page.click` or `page.fill`: with those, things change by themselves and nobody sees why.
- **Long waits are fine.** A step may run for many minutes. `do` answers after 80 seconds, and `status` waits for the rest. You cut the waiting out later.
- **Look at every take:** `demo.mjs sheet <work> <take>` makes one picture of 12 moments; add `[from] [to] [pictures]` to look closer. Check for error messages, half-loaded pages, empty lists and private details.
- **Fields that recalculate while you type** show results in between: typing 20 shows the result for 2 first. Type those fast (`ms` around 25), or cut the moment out.
- If `stop` or `build` warns about a user name, folder path or email, deal with it. That check reads page text only, not images, canvases or frames, so look for yourself too.
- Only the first tab is recorded. If the app opens another one, go to its address in `page` instead.

**Desktop or phone app?** This browser can't open it. Ask the user for a screen recording of the task, say which steps to show, and bring it in with `demo.mjs import <work> <take> <video>`. The private-word check doesn't cover it, so look closely.

## 3. Cut

Write `<work>/demo.json`:

```json
{
  "name": "Splitter demo",
  "look": { "ink": "#241b3d", "paper": "#ffffff", "soft": "#c9bfe6", "font": "C:/project/fonts/Brand.woff2" },
  "shots": [
    { "title": "Three friends, one bill", "take": "split",
      "parts": [["click1-0.6", "click2+0.05", 1], ["result-0.4", "result+1.8", 1]],
      "view": [{ "show": [300, 60, 840, 407] }, { "at": 2.4, "show": [360, 170, 720, 349] }] },
    { "title": "Saved for later", "take": "split", "enter": "push",
      "parts": [["click3-0.4", "end", 1]],
      "view": [{ "show": [340, 60, 760, 368] }] }
  ],
  "end": { "name": "Splitter", "line1": "Split any bill in seconds", "line2": "npm start" }
}
```

- `parts` are pieces of the take, `[from, to, speed]`, joined without a gap. A moment is a number of seconds, a mark, or a mark with an offset. This is how you drop waiting, or run typing at speed 2. The page can change as soon as 0.07 s after a click's mark, so to end a shot on the old page stop at `click2+0.05`.
- `view` is what the camera shows: a page area in the numbers `r.box` gives. `at` is when the camera moves there, in seconds of the finished shot (after cuts and speed), and `move` how long that takes, 0.55 if you leave it out. The frame is wide (about 2.06 : 1), so more than your area may be visible, and it zooms in to 3 times at most: areas under about 640 × 310 show their surroundings too. Start about 35 above a field, or its label is cut off.
- **When a click opens another page and the camera has to move too,** end the shot at the click and show the new page in the next one, with `enter: "push"`. A camera that moves across the change shows empty page for a moment.
- `enter: "push"` slides the shot in. Use it when the story moves to a new place; otherwise leave it out.
- `look`: `ink` is the band behind the titles, so take a dark brand colour; `soft` is for the last line. `font` and `end.logo` are optional files. One font file serves all the text, so a variable font looks best; without one the film uses Inter. A logo replaces `name` and must be readable on `ink`.
- Clicks and typing get sounds by themselves. `"sounds": false` turns them off. `"audio": [{ "file": "music.mp3", "at": 0, "volume": 0.3 }]` adds a file.

### Narration

Add it when the user asks for a narrated video or a voice-over. Give each shot its line, and the end card one if it helps:

```json
"voice": { "name": "af_heart", "speed": 1 },
"shots": [{ "title": "Three friends, one bill", "say": "Dinner for three? Type the total, and everyone's share is there.", … }],
"end": { …, "say": "Splitter. Try it at your next dinner." }
```

`build` speaks the lines on this computer, free and without an account, sets their loudness, and holds a shot still until its line is finished. The first time, it downloads about 720 MB and needs a few minutes; tell the user before you start it.

- **Voices:** `af_heart` and `am_michael` (American), `bf_emma` and `bm_george` (British), `ef_dora` (Spanish), `ff_siwis` (French), `if_sara` (Italian), `pf_dora` (Brazilian Portuguese), `hf_alpha` (Hindi). The narration's language must match the voice. English is the best of them. Other languages, such as German, Russian, Japanese or Chinese, need a recording.
- **The user's own voice** or any other recording: `"say": { "file": "C:/path/intro.m4a" }`, one file per shot. Offer this, or a HeyGen voice through the `media-use` skill (needs a sign-in and sends the text to HeyGen), if the language is missing or the user wants a more natural voice.
- **Write for the ear.** One short sentence per shot that adds the reason or the benefit. Don't read the title aloud and don't describe the clicks; people can see those. Check each claim as you do for titles.
- **Count on 3 words a second,** so a 5-second shot holds about 13 words. `build` tells you when a shot stands still for too long: shorten the line or show more of the take. `sayAt` starts a line later, in seconds of the shot.
- **You can't hear it, so read what `build` heard.** Speech recognition writes each line back. A different spelling of the same words is fine. If a name or number came out wrong, write it the way it sounds in `say` ("Post-gress"); the title keeps the real spelling.
- **The titles must still tell the story alone,** because many people watch without sound.

What makes it good:

- **Open with something worth seeing** in the first 3 seconds, not a login page or an empty screen.
- **Titles say what the user gets, in up to 6 words:** "Three friends, one bill", not "Expense creation module". Check each one, and both end lines, against the code or what you recorded.
- **Move in on what matters.** Page text is unreadable at full size on a phone, where most people will see this. Show the whole page briefly, if at all.
- **3 to 6 shots, each 2.5 to 8 seconds.** Cut all waiting. Leave results on screen long enough to read.
- **If you cut a wait, don't suggest that it was instant.** State a duration only if you measured it.

## 4. Render and check

```bash
demo.mjs build <work>                # cuts the shots, writes the film, prints notes
demo.mjs render <work> <out.mp4>     # checks, renders, and makes two pictures of the film to look at
```

Deal with every note from `build`; `PRIVATE:` must be gone before you render. Then open both pictures that `render` names, one frame per second and the changes of shot, and look at them as someone who has never seen the app. `demo.mjs sheet <work> film [from] [to] [pictures]` looks closer at any part. Is it clear what the app does? Can you read what matters? Does each title fit what is below it? Fix `demo.json`, or record again, and repeat until it is right. The first version rarely is.

Save the MP4 where the project keeps such files (a media or docs folder, or a git-ignored output folder), otherwise as `demo.mp4` in its main folder.

## 5. Finish

1. Run `demo.mjs stop <work>` and stop the copy of the app and anything else you started, and nothing else.
2. Keep the work folder until the user is happy: with it, changing a title or a cut takes two commands. `demo.mjs clean <work>` deletes the raw takes afterwards.
3. Tell the user, briefly: where the video is, how long it is, what it shows, what was sample data, and where you cut waiting out. Say that you checked the sound level but can't hear it, and if there is a narration, that the voice is computer-made and they should listen to it once. Tell them to share only the MP4, because the work folder may hold private details.

Leave committing, uploading and publishing to the user, and don't use the HyperFrames `share` or `publish` commands: they put the video online. These scripts keep HyperFrames' usage reports off.

Add music only if the user wants it, from their own file or through the `media-use` skill (needs a free sign-in). Under a narration keep its volume near 0.1. For effects beyond this format, edit `<work>/film/index.html` with the `hyperframes` skill, but only at the end: `build` writes that file again.
