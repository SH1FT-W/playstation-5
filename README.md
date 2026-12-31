<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/readme-title-dark.webp" />
  <img src="docs/images/readme-title-light.webp" alt="PlayStation 5: your PS5 in Home Assistant, fully local. Local, no cloud. Wake and rest mode. In the Marketplace." />
</picture>

[![Version](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FSH1FT-W%2Fplaystation-5%2Fmain%2Fcustom_components%2Fps5%2Fmanifest.json&query=%24.version&label=version&style=flat-square&color=0070D1&labelColor=111111)](https://github.com/SH1FT-W/playstation-5/releases/latest)
[![Home Assistant](https://img.shields.io/badge/Home%20Assistant-2026.9%2B-0070D1?style=flat-square&labelColor=111111&logo=homeassistant&logoColor=white)](https://www.home-assistant.io)
[![Marketplace](https://img.shields.io/badge/Marketplace-default-0070D1?style=flat-square&labelColor=111111)](https://hacs.xyz)

<a href="https://sh1ft-w.github.io/playstation-5"><b>Website</b></a>&emsp;<a href="#get-started">Get started</a>&emsp;<a href="#entities">Entities</a>&emsp;<a href="#examples">Examples</a>&emsp;<a href="CHANGELOG.md">Changelog</a>

</div>

<br/>

Your PS5 in Home Assistant, the way the PS App sees it at home: **on, rest mode or off, wake it up, send it to sleep.** Straight over your network, without cloud, MQTT or an extra app.

The PS5 does not tell the local network which game is running. If you want the game, trophies and online status too, add your PlayStation Network login. Control never goes through it.

## What you get

|  | Local | With PSN login |
|:--|:--:|:--:|
| On, rest mode or off, every 5 seconds | ✓ | ✓ |
| Wake up (about 5 seconds) and rest mode | ✓ | ✓ |
| Play time today and this week | ✓ | ✓ |
| System software update available | ✓ | ✓ |
| Current game with cover | | ✓ |
| Play time per game | | ✓ |
| Trophies, online status, PS Plus, avatar | | ✓ |
| More PSN profiles (family, friends via Remote Play) | | ✓ |

**New in 26.12:** more PSN profiles per console for the family and friends, and a [wake entity](#wake-from-fully-off) that starts a console that is fully off. Every change is in the [changelog](CHANGELOG.md).

<a id="get-started"></a><a id="install"></a><a id="set-up"></a>
## Get started

[![Open in the Marketplace](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=SH1FT-W&repository=playstation-5&category=integration)

Before you start, check three switches on the PS5: **Enable Remote Play**, and under **Power Saving > Features Available in Rest Mode** both **Stay Connected to the Internet** and **Enable Turning On PS5 from Network**. Without them it cannot be woken.

1. **Install it.** Search for **PlayStation 5** under **Settings > Marketplace** (called HACS before Home Assistant 2026.11), download it and restart Home Assistant.
2. **Add the console.** It usually shows up under **Settings > Devices & services > Discovered**. If not, choose **Add integration > PlayStation 5** and pick it or enter its IP address or host name. It has to be on or in rest mode. Tip: give the PS5 a fixed IP address in your router (DHCP reservation) or use its host name, so it always stays at the same address.
3. **Pair it.** On the PS5 open **Settings > System > Remote Play > Link Device** and enter the 8-digit PIN in Home Assistant.
4. **Your PSN account.** Enter the account ID if you know it (it is filled in when the PlayStation Network integration is set up). Otherwise paste an NPSSO token: sign in at playstation.com, open https://ca.account.sony.com/api/v1/ssocookie and copy the value after `npsso`. Leave **Also use the NPSSO token for the PSN cloud** ticked to switch on game, trophies and online status right away.

You can add the PSN login later under **three dots > Configure**. A new IP address is picked up by itself; if not, use **three dots > Reconfigure**.

<details>
<summary>Install by hand</summary>

1. Download the [latest release](https://github.com/SH1FT-W/playstation-5/releases/latest).
2. Copy `custom_components/ps5` into `/config/custom_components/` and restart Home Assistant.

</details>

<a id="entities"></a>
## Entities

IDs for a console named "PlayStation 5". Names and setup texts are in English, German, French, Spanish, Italian and Dutch.

| Entity | Shows |
|:--|:--|
| `media_player.playstation_5` | Playing (with game and cover), on or off. Switches on and off. |
| `switch.playstation_5_power` | On = running, off = rest mode. The one for automations. |
| `sensor.playstation_5_status` | On, rest mode or off. A console that does not answer counts as off, never as an error. |
| `sensor.playstation_5_play_time_today`<br>`sensor.playstation_5_play_time_this_week` | Minutes the console was on. Today from midnight, the week from Monday. Kept across restarts. |
| `update.playstation_5_system_software` | Installed version against Sony's latest, with release notes. |

<details>
<summary>With the PSN login</summary>

| Entity | Shows |
|:--|:--|
| `sensor.playstation_5_game` | Current game, attribute `title_id` |
| `sensor.playstation_5_play_time_in_game_today` | Minutes in a game today, attribute `games` per game |
| `sensor.playstation_5_online_status`, `_last_online`, `_online_id` | Your PSN profile |
| `sensor.playstation_5_trophy_level`, `_trophy_level_progress` | Trophy level |
| `sensor.playstation_5_platinum_trophies`, `_gold_`, `_silver_`, `_bronze_trophies` | Trophy counts |
| `sensor.playstation_5_latest_trophy` | Latest earned trophy, attributes `description`, `grade`, `game`, `icon_url`, `earned_at`, `rarity` (earned rate in %) |
| `sensor.playstation_5_psn_login_expires` | When the current login token runs out |
| `binary_sensor.playstation_5_playstation_plus` | PS Plus active |
| `image.playstation_5_game_cover`, `image.playstation_5_avatar` | Cover and avatar |

</details>

<a id="profiles"></a>
## More PSN profiles

Children with their own accounts or friends who play via Remote Play: add each profile under **Settings > Devices & services > PlayStation 5 > Add PSN profile** with its online ID. It needs the PSN login of the console (see above), and the profile is read with that login, so no second NPSSO.

Each profile gets its own device next to the console with online status, last online, game (with `platform` and cover), trophy level and counts, latest trophy, avatar, and:

| Entity | Shows |
|:--|:--|
| `binary_sensor.<profile>_on_this_ps5` | The profile is online on a PS5 (or plays a game there) while this console is on |
| `sensor.<profile>_play_time_today`<br>`sensor.<profile>_play_time_this_week` | Minutes counted by that same rule, attributes `in_game` and `games` per game. Same reset and restart rules as the console's play time. |

What Sony shows decides what you get:

- **The console's account and the profile must be PSN friends,** and the profile's privacy settings must let friends see its online status and trophies (on the PS5: **Settings > Users and Accounts > Privacy**). For a child account, set it in the family settings.
- What Sony hides stays **unavailable** in Home Assistant. The log says once which part is hidden, and again once it is visible. No repair, nothing else stops.
- PSN does not say which PS5 a profile is on. A friend on their own PS5 counts as "on this PS5" while yours happens to be on too. With "appear offline" a profile only counts while it plays a game.
- Each profile adds one request a minute (presence) and a few every 15 minutes (trophies, profile; the latest trophy only when the counts change).
- The console's media player shows the game and cover of whoever is playing: the console's account first, then the profiles in the order they were added. Below the title it shows that player's online ID (attribute `app_name`). The console's own game sensor and cover image stay with the console's account.
- Remove a profile with the three dots on its entry. Its device, entities and play time go with it.

<a id="wake-from-fully-off"></a>
## Wake from fully off

Sony's wake-up over the network only reaches a console in rest mode. If something else in Home Assistant can start your PS5 when it is fully off, for example the button of a Bluetooth wake integration such as [wakepsx-on-bt](https://github.com/FreeTHX/wakepsx-on-bt), or a script of your own, set it under **Settings > Devices & services > PlayStation 5 > Configure > Wake entity** (a button or a script).

- Switching the console on (power switch or media player) presses that entity whenever the console does not answer. In rest mode the network wake-up is used as before.
- The switch shows "on" for up to two minutes while the console starts, then the console's real state counts again.
- If the wake entity is unavailable or was deleted, switching on fails with a message that names it.
- This integration does not use Bluetooth itself. Empty the field to go back to rest mode only.

<a id="examples"></a>
## Examples

Switch the TV to the console's input when the PS5 starts:

```yaml
triggers:
  - trigger: state
    entity_id: switch.playstation_5_power
    to: "on"
actions:
  - action: media_player.select_source
    target:
      entity_id: media_player.living_room_tv
    data:
      source: HDMI 2
```

<details>
<summary>Rest mode after two hours a day</summary>

```yaml
triggers:
  - trigger: numeric_state
    entity_id: sensor.playstation_5_play_time_today
    above: 120
actions:
  - action: switch.turn_off
    target:
      entity_id: switch.playstation_5_power
```

</details>

## Your data

- **Control stays at home.** Status, wake-up and rest mode go straight between Home Assistant and the console.
- **Your PSN login stays in Home Assistant** and is only sent to Sony's own servers. Sony's token runs out after 10 days, so Home Assistant fetches a new one 3 days before. You are only asked again when Sony rejects the NPSSO (about every two months).
- **Diagnostics leave out** pairing keys, tokens, account IDs, online IDs, IP and MAC address.

## Good to know

- Wake-up over the network works from rest mode only, not when the console is fully off. If something else in Home Assistant can wake it from fully off, set it as the wake entity, see [Wake from fully off](#wake-from-fully-off).
- If the PS5 refuses rest mode (it does for about a minute after waking up), Home Assistant retries in the background for about four minutes. The switch stays on and the status sensor shows `changing` until the console accepts.
- No game launching or button presses. That would need a full Remote Play session.
- System updates are installed by the PS5 itself in rest mode. The update entity only shows that one is there.

<details>
<summary>Troubleshooting</summary>

- **"The PS5 is not waiting for a link".** Keep **Link Device** open on the PS5 until Home Assistant is done.
- **Switching off asks for a new PIN.** The device was removed on the PS5 under Remote Play. Pair again.
- **Rest mode does nothing.** Turn on debug logging for the integration (**Settings > Devices & services > PlayStation 5 > three dots > Enable debug logging**), switch the console off and wait five minutes. The log then names the step the console refused.
- **Wake-up does nothing.** Check the three switches under [Get started](#get-started).
- **Cloud entities unavailable.** Sony is not reachable or the login was rejected. Look at **Settings > Repairs**.
- **A profile's values unavailable.** Sony hides them: check friendship and privacy settings under [More PSN profiles](#profiles). The log names the hidden part.
- **Debug log:**

  ```yaml
  logger:
    logs:
      custom_components.ps5: debug
  ```

When you open an [issue](https://github.com/SH1FT-W/playstation-5/issues), attach the diagnostics (**Settings > Devices & services > PlayStation 5 > three dots > Download diagnostics**). Never post your NPSSO token.

</details>

<details>
<summary>Remove</summary>

1. **Settings > Devices & services > PlayStation 5 > three dots > Delete**.
2. On the PS5, remove the device under **Settings > System > Remote Play**.
3. Remove the repository in the Marketplace (or delete `/config/custom_components/ps5`) and restart Home Assistant.

</details>

<details>
<summary>How it works</summary>

| Channel | Used for | How often |
|:--|:--|:--|
| DDP, UDP 9302 | Status and wake-up, like the PS App at home | every 5 seconds |
| Remote Play, TCP 9295 | Pairing once, then a short session that only sends rest mode | when switching off |
| PSN (optional) | Game, trophies, profile; per added profile its presence | every minute |
| Sony's update page | Latest system software | every 6 hours |

The Remote Play handshake is re-implemented after [pyremoteplay](https://github.com/ktnrg45/pyremoteplay) by ktnrg45, and the key tables in `keys.py` are taken from it; pyremoteplay builds on [Chiaki](https://git.sr.ht/~thestr4ng3r/chiaki). The PSN sign-in uses the same public PS App client parameters as [PSNAWP](https://github.com/isFakeAccount/psnawp). Thanks for the groundwork. Details in [`NOTICE`](NOTICE), protocol notes in [`CLAUDE.md`](CLAUDE.md) (German).

</details>

<details>
<summary>Development</summary>

```bash
python -m pytest -q -p no:logging        # fake PS5 on localhost in tests/fake_ps5.py, no console needed
uvx ruff check . && uvx ruff format --check .
uvx mypy@2.3.1 --python-executable <venv>/bin/python
python tools/pruefe-uebersetzungen.py    # strings.json against translations/*.json
```

Test requirements: `pip install -r requirements_test.txt`. GitHub Actions runs the same checks plus HACS validation and hassfest. Quality scale: platinum, [self-assessed](custom_components/ps5/quality_scale.yaml).

</details>

## License

[GPLv3](LICENSE), because the Remote Play protocol and key tables come from pyremoteplay. Copyright 2026 SH1FT-W.

<sub>PlayStation 5 is an independent project, not affiliated with, endorsed or sponsored by Sony Interactive Entertainment. PlayStation, PS5 and PlayStation Network are trademarks or registered trademarks of Sony Interactive Entertainment Inc.</sub>

<br/>

<div align="center">
<a href="https://sh1ft-w.github.io"><img src="https://sh1ft-w.github.io/readme/footer.png" width="640" alt="All SH1FT-W projects"></a>
<br/>
<sub>More open source for Home Assistant and the Mac at <a href="https://sh1ft-w.github.io">sh1ft-w.github.io</a></sub>
<br/>
<sub>Like this project? <a href="https://buymeacoffee.com/sh1ft_w">Buy me a coffee</a></sub>
</div>
