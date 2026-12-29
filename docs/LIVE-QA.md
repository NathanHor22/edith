# Live Q&A · user flow and build plan

The host asks "any questions?". You press one button, and either talk to the room
through your badge or send your question to the big screen. Nobody passes a mic round,
and the host never sorts questions.

The two-mode flow is a proposal. See the [500-person capacity plan](LIVE-QA-500.md)
for measured limits, room setup and the tests to pass before using it at an event.

## Experience rules

1. **One decision per screen.** Never more than two buttons, each labelled beside its key.
2. **The badge always says what happens next.** No spinner without words.
3. **The mic opens only when you press.** While it is open, the screen says so.
4. **Every press gets an answer at once** (*target* 0.1 s), even if the network is slow.
5. **Offer a way out of the line.** If live fails or time runs out, offer the screen and confirm the outcome.
6. **The host has one job.** Answer, then press Next.

## The person asking

**Start.** The badge lights up with one soft chime.

| Badge shows | + | − |
| --- | --- | --- |
| **Any questions?** | Ask live | Send to screen |

Ignore it and it goes dark after a few seconds. Lift the badge and the choice is still there until Q&A closes.

**Ask live**

| Moment | Badge shows | + | − |
| --- | --- | --- | --- |
| Nobody is talking | **LIVE · Speak now** · 30 s countdown | Done | Stop |
| Someone is talking | **You're 3rd** | | Send to screen instead |
| One person ahead | **You're next** | | Send to screen instead |
| Your turn, with a chime | **Your turn** | Talk | Skip |
| Talking | **LIVE · Speak now** · countdown | Done | Stop |
| Finished | **Thanks, that's been asked** | | |

- Show **Joining…** immediately. Only show **LIVE** after the PC grants the mic and the badge is ready.
  A late grant or a turn after waiting requires a fresh press. Keep the private double-tap separate.
- If you don't press within 10 seconds of your turn, the next person is called. You move back one place, once.
- "Send to screen instead" starts a recording. Pause the live place during capture and transfer,
  restore it on cancel, and release it on receipt. Never call a badge while it records privately.

**Send to screen**

| Moment | Badge shows | + | − |
| --- | --- | --- | --- |
| Straight away | **Recording · not on speakers** · 20 s countdown | Done | Cancel |
| Sent | **Received · Checking your question** | | |
| Text ready | *your question as text* · 5 s | Post now | Remove |
| Waiting for a display slot | **In the list** · with 19 others if grouped | | |
| On screen | **On screen, with 19 others** | | |
| Answered | **Your question was answered** | | |

**Received** appears only after the PC has safely stored the recording. Until then it says **Sending**.
Only say **On screen** when the group actually appears. A busy session can end before every group is shown.

## The host

The host wears a badge marked as host at check-in.

| Moment | Badge shows | + | − |
| --- | --- | --- | --- |
| Before Q&A | **Q&A** | Open | |
| Someone talking | *name* · **LIVE** | | Mute |
| Answering | **4 waiting · 6 on screen** | Next | |
| Hold − for two seconds | **Q&A closed** | | |

- **The first question starts on its own.** The first ready live turn or eligible screen question starts while the room is free.
- **Next takes turns:** one live person, then the top screen question. If one side is empty it uses the other.
- A live mic closes by itself when the person finishes, so Next is never needed to cut someone off.
- The PC dashboard has the same Open, Next, Mute and Close as a backup for staff.

## The big screen

- **Someone is live:** their name, large, with live captions left out at first.
- **A screen question is up:** the question, large, then "Asked by Aisha, Daniel, Mei and 17 others".
- **Below:** the next few screen questions, most-asked first. Questions only move between answers, so nothing
  jumps while people are reading.
- **Names:** each person chooses at check-in whether to show their name. Without that yes, they count as "others".

## What the AI does

- **Turns speech into text** with the local Whisper setup we already have.
- **Combines questions with the same meaning** and shows one person's real wording, never an invented version.
  If unsure, it keeps them apart. Different amounts or opposite meanings never combine.
- **Remembers what was asked.** A live question is transcribed too. When the host finishes the answer
  and presses Next, mark the matching group answered. Hearing a question alone never marks it answered.
- **Holds back abuse and empty recordings.** The asker sees "We couldn't post that. Try again?".

It cannot check a live question before the room hears it. That is what Mute is for.

## When things go wrong

| Problem | What people see |
| --- | --- |
| Wi-Fi drops while live | The room sound fades out. Badge: **Lost connection.** + Try again · − Send to screen |
| Wi-Fi drops while sending | **Saved. Sending when connected.** It retries by itself. |
| Question can't be understood | **Didn't catch that.** + Try again |
| Q&A closes while you wait | **Out of time.** − Send to screen, open for 60 more seconds |
| Transcription is behind | Live carries on. Badge keeps saying **Received · Checking your question**. |
| Squealing starts | The PC lowers the volume, then mutes. The room keeps a normal handheld mic as backup. |

## Targets

| Moment | Target |
| --- | --- |
| Host presses Open → 95% of badges light up | 2 s |
| Press → badge responds | 0.1 s |
| Voice → room speakers | 0.2 s |
| Finish speaking → text on badge | 3 s in a quiet queue |
| First-time user asks a question with no instructions | 9 of 10 people |

One physical question took 2.173 s from finishing to the private speaker view on firmware 0.46.0.
No other target has been measured.

## What exists and what is new

| Already there | New |
| --- | --- |
| Buttons, mic capture, Opus compression during speech | Sending sound while you speak, not after |
| Encrypted Wi-Fi link, safe upload, retry | Fast link from badge to PC and playback to the room |
| Local transcription and the big screen | Automatic posting, names, answered state |
| Cautious same-language grouping, with room for a meaning model | Grouping across Malay, English and Mandarin |
| Board and case space for a small speaker | Chime. Firmware keeps the speaker off today |
| Staff dashboard | The line, host badge, Mute and Next |

**Three things to settle in the build:**

- **Sleeping badges can't ping at once.** Planned Wi-Fi rest can last up to 120 seconds. Badges must stay
  connected during sessions with Q&A, using the agenda. The battery cost needs measuring.
- **The approval rule changes.** Today every question waits for a person. README and the voice service say so,
  and both change when automatic posting ships.
- **The existing word checks are English-first and strict.** They compare words like "no" and "tidak" literally,
  so they would block correct matches between languages.

## Build order

| Step | Build | Done when |
| --- | --- | --- |
| **Q1 · Try the flow** | A clickable badge, host badge and big screen in the browser. Fake data, no hardware. | Five people who have never seen it ask both ways without help. Fix the words and buttons first. |
| **Q2 · One live badge** | One badge streams to the PC and out of a loud speaker. No line or dashboard. | Delay is measured and speech is clear at 2 m from the speaker without squealing. **If not, stop and rethink live.** |
| **Q3 · Screen questions** | Automatic posting, preview on the badge, grouping, names, answered state. | On 200 labelled question pairs, no two different questions combine. Report the repeats it missed. |
| **Q4 · The line and host badge** | Join, leave, call, skip, Mute, Next, chime. | Three badges run a 10-minute Q&A with no staff help, including a Wi-Fi drop. |
| **Q5 · Real room** | A talk with every badge we have, then [25, 100 and 500](LIVE-QA-500.md#rehearsal-and-release). | Measure the targets above, check the host never sorts questions and publish only the room size that passed. |

Q1 and Q3 need no new hardware work. Q2 can run alongside Q1.

## Left out for now

- **Host approval.** The host is busy. Staff can still remove a question from the dashboard.
- **AI rewriting questions.** People should recognise their own words.
- **Voice trigger on "any questions?".** One press is quicker to trust, and it can't fire by accident.
- **Live captions, upvoting and phone app.** Add only if Q5 shows people miss them.
