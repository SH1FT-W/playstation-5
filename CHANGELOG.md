# Changelog

## Unreleased

## 27.1.1 – 01.01.2027

- **New:** The media player shows the game and cover of whoever is playing. If the console's account is not in a game,
  it uses the first additional PSN profile that plays on a PS5 while the console is on.
- **New:** The media player shows the online ID of whoever is playing below the title (attribute `app_name`, which
  repeated the title before).
- **Fix:** Switching on from rest mode failed on some consoles with "fromhex() arg must contain an even number of
  hexadecimal digits" because their registration key has an odd number of digits. No new link needed. Refs #7

## 26.12.9 – 22.12.2026

- **Fix:** Removing the PS5 left the notice about the expired PSN login under Repairs until the next restart. It now goes
  with it.

## 26.12.8 – 22.12.2026

- **Fix:** Switching off also works on consoles that reset the connection right after the session request. Home Assistant
  now waits a moment before it opens the control connection and repeats it on a reset or no answer, and it sends rest
  mode even if the console names no session (user with a passcode, "was not turned off properly" dialog). Confirmed by
  a user with this problem. Refs #6
- **Fix:** The power switch no longer shows "off" while the console is still on because it did not accept rest mode.
  Home Assistant keeps trying as before (up to five attempts), but the switch and the media player now stay "on" and
  the status sensor shows `changing` until the console accepts. Before, they showed "off" for up to four minutes, so
  pressing the switch again meant "on" and ended the attempts. Refs #6
- **Fix:** A console that accepts rest mode but stays on gets the command again. Before, it was sent only once.
- **Fix:** Attempts still pending end as soon as the console is in rest mode. Before, a console put to rest with the
  controller and woken again within that time could be put to rest once more.
- Diagnostics contain the result of the last rest mode attempt. Refs #6
- **Fix:** When the console temporarily refuses the control session for rest mode (reason `80108bff`), Home Assistant
  tries again. Before, it asked to link the PS5 again although the link was fine. Refs #6
- Rest mode errors in the log name the step that failed and the reason ("control connection: ECONNRESET" instead of
  "Ruhemodus: "), never the console's address, and all log messages are in English. The debug log also shows the steps
  of a rest mode command. Refs #6
- **Fix:** After an error during setup the typed values stay in the form. A wrong PIN emptied the account ID and the
  NPSSO token too, and a mistyped address was gone. Now only the PIN is asked again.
- **Fix:** Adding the console again after the browser or app was closed at the PIN step (for example to fetch the NPSSO
  token) ended with "already in progress" until Home Assistant restarted. The same happened when the console was also
  discovered. Now setup simply starts over.
- Setup says to switch on "Enable Remote Play" on the PS5 before linking.

## 26.12.7 – 20.12.2026

- **Fix:** An IP address or host name pasted with a space or line break around it (during setup or in
  "Reconfigure") is now used without them. Before, the name could not be looked up and the console seemed not to
  answer ("The PS5 does not answer").
- **Fix:** "Add integration" no longer offers a console that is already set up. With a second PS5, the first one
  was preselected in the list, and picking it ended the setup with "This PS5 is already set up".
- Tests: address with spaces in setup and "Reconfigure"; a console that is already set up is not in the list.

## 26.12.6 – 20.12.2026

- **New:** French, Spanish, Italian and Dutch translations for setup, options, repairs, entities and error
  messages.
- Setup and "Reconfigure" now say that a host name works as well as an IP address, and recommend a fixed IP address
  for the console in the router (DHCP reservation), so Home Assistant always finds it at the same address.
- Tests: all six languages have every key; the address hint is in every language.

## 26.12.5 – 20.12.2026

- **Fix:** Linking, turning off and waking with a host name instead of an IP address now always connect over
  IPv4. When the name also had an IPv6 address listed first, the connection went there and the console, which
  only speaks IPv4, was not reached.

## 26.12.4 – 20.12.2026

- **Fix:** A host name entered instead of an IP address (for example `ps5.fritz.box`) is now resolved without
  blocking Home Assistant. Before, the status query every 5 seconds looked the name up inside Home Assistant's event
  loop, which stalled it for as long as the DNS lookup took. A name that does not resolve counts as a console that
  does not answer (off).
- The error "Sony could not be reached" in the options and in the PSN login repair no longer talks about looking up
  the account ID, which those forms do not do.
- README and website: the PS5 menu is called **Link Device** (not "Pair device"), "New in" shows 26.12.
- Tests: host name resolved outside the event loop for status, wake-up and linking; a name that does not resolve.

## 26.12.3 – 10.12.2026

- **New:** Wake entity for a console that is fully off. Wake-up over the network only works from rest mode. Under
  **Configure** you can now choose a button or a script that can start the console when it is fully off, for example
  the button of a Bluetooth wake integration. Switching the console on (power switch or media player) presses it
  whenever the console does not answer the status query; from rest mode the network wake-up is used as before. The
  switch then shows "on" for up to two minutes while the console starts. A wake entity that is unavailable or
  deleted gives an error that names it. Refs #4
- Tests: wake entity from fully off (button, script), not used from rest mode, unavailable or wrong kind, longer
  transition, option stored, emptied and kept when the PSN cloud is switched on or off. Refs #4

## 26.12.2 – 03.12.2026

- **Fix:** A new address for the console (found via DHCP, entered during setup or in "Reconfigure") now reloads the
  entry through its update listener instead of from the config flow. Home Assistant reports a flow that reloads an
  entry with an update listener itself ("has an update listener and should use it for scheduling a reload").
- Home Assistant 2026.12: device infos are built in one go instead of setting or unpacking them like a dict, which
  Home Assistant now reports as deprecated (it stops working in 2027.12).
- Tests: a new address from DHCP on a loaded entry and a new address via "Reconfigure" reload the entry without a
  report; no deprecation reports while setting up a console with a profile; the tests also run against Home
  Assistant 2026.12.

## 26.12.1 – 02.12.2026

- **New:** More PSN profiles per console, for families sharing a console and friends who play via Remote Play.
  "Add PSN profile" on the console's entry takes an online ID; the profile is read with the console's PSN login, so
  no second NPSSO is needed. Each profile gets its own device (connected via the console) with online status, last
  online, game with cover and platform, trophy level and counts, latest trophy, avatar, "On this PS5" and play time
  today and this week (counted while the console is on and the profile is on a PS5, per game while it plays one).
  The two accounts must be PSN friends and the profile's privacy settings must allow it; what Sony hides stays
  unavailable and is logged once, without a repair. Each profile costs one request a minute plus the trophy round
  every 15 minutes. Removing a profile also removes its device and play time. Refs #3
- Tests: adding, changing and removing profiles, hidden and failing profiles, request counts, play time per profile,
  diagnostics. Refs #3

## 26.11.5 – 28.11.2026

- **New:** Sensor "Latest trophy" with the name of the most recently earned trophy. Attributes: `description`,
  `grade` (platinum, gold, silver, bronze), `game`, `icon_url`, `earned_at` and `rarity` (share of players who
  earned it, in %); the trophy icon is the sensor's picture. It is fetched only when one of the trophy counts
  changed, so it costs no extra requests while nothing new is earned. Name and description come in the Home
  Assistant language. Refs #2

## 26.11.4 – 26.11.2026

- **Fix:** The current game and its cover also show while the PSN profile is set to "appear offline". Sony still
  lists the running game then, but reports the platform as offline, and the integration only took the game while
  it said online. Whether the console is on now comes from the local status alone, as it already did for the game
  sensor; the game cover follows it too, so it no longer stays up in rest mode. Refs #1
- **Fix:** The PSN cloud talks to Sony on a session of its own without a cookie store. Before, Sony's login cookies
  stayed in Home Assistant's shared web session and won over the NPSSO token sent with the next exchange: a new
  NPSSO pasted into the repair, or a second console with another PSN account, could quietly reach Sony as the old
  login.
- Tests: two NPSSO exchanges in a row against a local stand-in for Sony that sets the login cookie.

## 26.11.3 – 05.11.2026

- README and project page: new layout, shorter and easier to scan, with one table at the core. New title picture.

## 26.11.2 – 04.11.2026

- **Fix:** Turning the console on while rest mode is still being retried in the background (after the PS5 refused
  it) now stops those retries. Before, the next retry put the console back to sleep within up to 210 seconds
  (HACS review hacs/default#13227).
- Tests: turning on during the rest mode retries.

## 26.11.1 – 02.11.2026

- **New:** An NPSSO token pasted during setup also switches on the PSN cloud (game, trophies, online status) right
  away, so it no longer has to be entered a second time in the options. A box (ticked by default) decides; untick it
  and the token is only used to look up the account ID, as before. Existing entries and re-pairing stay unchanged.
- **New:** Play time sensors for parental limits: "Play time today" and "Play time this week" (from Monday) in
  minutes, counted locally from the time the console is on, so they also work without the cloud. With the PSN
  cloud there is also "Play time in game today", and the attribute `games` lists the minutes per game. A session
  that runs over midnight is split at midnight (Home Assistant's time zone), the counters survive restarts, and the
  time Home Assistant itself is down is not counted.
- **Fix:** If the PS5 no longer knows the link while rest mode is being retried in the background, Home Assistant
  now shows the console's real state right away (besides starting the re-pairing); before, "off" stayed for up to
  45 seconds and a wrong warning followed.
- README: "New" cards include 26.10.3 and play time, example automation for a daily limit; the project page shows
  the current version and news.
- Tests: play time (only while on, real state during a rest mode command, midnight split, midnight without a poll,
  new week on Monday, long gaps, restart on the same and a later day, clock behind at boot, in game with the PSN
  cloud), link deleted during the rest mode retries, cloud from setup (also across a PIN retry), re-pairing leaves the
  cloud alone.

## 26.10.3 – 25.10.2026

- **Fix:** The PSN cloud asked for a new NPSSO token every 3 days. Sony's refresh token runs out a fixed 10 days
  after it was issued (renewals do not extend it), and the repair showed up 7 days before. Home Assistant now keeps
  the NPSSO token and fetches a new refresh token by itself 3 days before expiry, also right after a long downtime.
  A repair only appears when Sony rejects the NPSSO (about every two months). Existing setups get the repair one
  last time, after that it renews itself.
- The diagnostics also redact the stored NPSSO token.
- Tests: renewal via NPSSO, rescue of an expired token, rejected and unreachable NPSSO, no early warning.

## 26.10.2 – 19.10.2026

- **Fix:** If the PS5 is switched off completely while the rest mode command is being retried (no answer on the
  network any more), Home Assistant stops sending right away; before, all attempts kept running and a wrong warning
  showed up at the end.
- Errors of Sony's update page (not reachable, no version number) are translated.
- Tests: error paths of the update page and "fully off" during the retries; fictitious online name in the test data.
- **Security:** The diagnostics now also redact the PSN account ID and the cloud's refresh token.
- **Fix:** "Re-pair" dropped the PSN cloud fields from the entry; the cloud had to be set up again afterwards.
- **Fix:** After a rest mode command the console did not accept, "off" stays while Home Assistant retries in the
  background (up to 210 s); before, the entity jumped back to "on" after 45 s and the log warned too early. A second
  "off" no longer starts a second retry chain.
- **Fix:** Unreadable answers from the PS5 (no HTTP, endless header) are a clean error instead of a crash.
- Setup no longer waits for Sony: the first cloud request and the update page run in the background (cloud entities
  are unavailable until the first answer).
- The device only reports its network connection with a real MAC address.
- README: entities are never "unavailable" (console off = off), background retries explained.
- Tooling: GitHub checks (ruff, mypy, translations, pytest with a coverage threshold, hassfest, weekly against the
  latest Home Assistant), `tools/pruefe-uebersetzungen.py`, `tools/next-version` from the shared template.

## 26.10.1 – 16.10.2026

- **New version numbers:** From now on the version counts **year.month.number of the release in that month**: `26.10.1` is the first release in October 2026, next month starts again at `.1` (for example `26.11.1`). The jump from `1.2.3` to `26.10.1` is intentional: Home Assistant recognises `26.10.1` as newer, and the update shows up as usual.

## 1.2.3 – 13.10.2026

- Avatar and game cover show a picture right after startup (instead of "unknown" until the first change).

## 1.2.2 – 13.10.2026

- Sturdier rest mode (found live): shortly after waking up the PS5 drops the session and then reports "Remote Play
  busy" (0x80108B10) for about a minute. Now: no error, Home Assistant retries in the background after 20/40/60/90 s.
- "Busy" no longer triggers re-pairing; only real pairing errors do (0x80108B02/0x80108B09).

## 1.2.1 – 13.10.2026

- Media player: rest mode counts as "off" (Home Assistant deprecated "standby"); rest mode and off are still told
  apart in the status sensor.

## 1.2.0 – 13.10.2026

- Optional PSN cloud (Configure → NPSSO): current game with cover (game sensor, media player, image), online status,
  last online, trophy level and progress, platinum/gold/silver/bronze, PS Plus, avatar, online ID. Only the refresh
  token is stored (replaced on every renewal); its expiry is a sensor, and a repair with an input field shows up
  7 days before and when it expires. Control stays local.
- Update entity "System software": installed (local) against the latest version on Sony's update page, with release
  notes. Home Assistant cannot install it; the PS5 does that itself in rest mode.
- Important: the PS5 does not report the current game locally (only the PS4 did); without the cloud the game sensor
  stays empty.

## 1.1.0 – 13.10.2026

- Look up the account ID with an NPSSO token (for everyone who does not know their PSN account ID); the token is not
  stored.
- Discovery also by MAC address (Sony prefix) and for known devices (IP change).

## 1.0.0 – 13.10.2026

First version: status, current game, wake-up, rest mode, locally over DDP/Remote Play; pairing with a PIN, DHCP
discovery, re-pair, reconfigure, diagnostics.
