# HA-Annahmen

<!-- Vorlage aus repo-vorlagen/vorlagen/ha-annahmen.md. Liegt im Repo als docs/ha-annahmen.md.
     Der HA-Beta-Bericht (repo-vorlagen/ha-beta-bericht.md) gleicht diese Liste jeden Monat mit den
     Neuerungen der HA-Beta ab. Nur festhalten, was bei einer Änderung in HA still kaputtginge. -->

Worauf sich dieses Repo bei Home Assistant verlässt. Bei jeder Änderung am Code mitpflegen.

**Getestet mit:** HA 2026.9.3 und 2026.12.0 · **Mindestversion:** 2026.9.0 (`hacs.json`)

## Annahmen

| Annahme | Wo im Code | Abgesichert durch |
|---|---|---|
| `async_update_entry(entry, data=…)` ohne Neuladen löst kein Reload aus (Token-Rotation jede Stunde) | `cloud.py` `_save_token` | `tests/test_cloud.py::test_cloud_values` |
| `async_schedule_reload` nach `async_update_entry` lädt mit den neuen Daten (NPSSO, Token) | `cloud.py` `async_activate`, `deactivate` | `test_options_enable_and_disable`, `test_token_expired_creates_repair` |
| Reparatur mit `is_fixable=True` ruft `repairs.async_create_fix_flow(hass, issue_id, data)` mit dem `data` des Issues auf | `cloud.py` `_issue`, `repairs.py` | `test_token_expired_creates_repair` |
| `async_create_issue` mit gleicher ID ersetzt das Issue (Wechsel WARNING → ERROR, kein Duplikat) | `cloud.py` `_issue` | `test_expiring_soon_warns`, `test_npsso_rejected_asks_once` |
| `UpdateFailed(translation_domain=…, translation_key=…)` macht die Cloud-Entitäten nur nicht verfügbar, der lokale Coordinator läuft weiter | `cloud.py` `_async_update_data` | `test_token_expired_creates_repair` |
| `entry.async_create_background_task` blockiert das Setup nicht (erste Cloud-Abfrage) | `__init__.py` | `test_setup_does_not_wait_for_cloud` |
| `async_update_and_abort(…, data_updates=…)` behält übrige Felder im Eintrag (PSN-Cloud bei Neukopplung); danach `async_schedule_reload` von Hand (der Update-Listener folgt den Schlüsseln nicht), weil `async_update_reload_and_abort` mit Update-Listener gemeldet wird | `config_flow.py` Reauth | `tests/test_config_flow.py::test_reauth` |
| Ein Flow, der einen Eintrag mit Update-Listener selbst neu lädt (`_abort_if_unique_id_configured(updates=…)` ohne `reload_on_update=False`, `async_update_reload_and_abort`), wird gemeldet (ab 2026.9 Warnung, für eigene Integrationen weiter nur Log): neue Adresse (DHCP, Benutzer, Reconfigure) speichert der Flow nur, neu lädt der Update-Listener | `config_flow.py` `_use_host`, `async_step_dhcp`, `async_step_reconfigure`; `__init__.py` `_async_update_listener` | `test_dhcp_new_address_reloads`, `test_reconfigure` (beide prüfen: neu geladen, keine Meldung) |
| Subentries (#3): `async_get_supported_subentry_types` → `ConfigSubentryFlow`; `async_create_entry(unique_id=…)` legt den Subentry an, `async_update_and_abort` ändert ihn, `_get_reconfigure_subentry()` liefert ihn | `config_flow.py` `PSNProfileFlow` | `tests/test_profiles.py::test_add_profile`, `test_reconfigure_profile` |
| Update-Listener feuern bei jedem `async_update_entry` (auch stündliche Token-Speicherung) und bei Subentry-Anlage/-Änderung/-Entfernung; der Listener lädt nur neu, wenn sich die Profil-Subentries oder die Adresse ändern | `__init__.py` `_async_update_listener` | `test_token_save_does_not_reload`, `test_add_profile`, `test_remove_profile` |
| `async_remove_subentry` löscht Geräte und Entitäten des Subentries selbst (`async_clear_config_subentry`); den Spielzeit-Store löscht `async_unload_entry` beim folgenden Neuladen. Ist der Eintrag nicht geladen (deaktiviert, Setup-Fehler), gibt es weder Listener noch Entladen: dann löscht das nächste Setup bzw. `async_remove_entry` den Store über die Liste `profiles` im Konsolen-Store | `__init__.py` | `test_remove_profile`, `test_remove_profile_without_cloud`, `test_profile_removed_while_not_loaded`, `test_remove_entry_removes_known_profile_stores` |
| Ein Subentry, das während des Setups entfernt wird, lässt `async_add_entities(config_subentry_id=…)` scheitern: die Plattformen überspringen es, nach dem Anmelden des Listeners wird einmal verglichen und ggf. neu geladen | `cloud.py` `live_profiles`, `__init__.py` | `test_profile_removed_during_setup` |
| Die per `entry.async_on_unload` registrierten Listener laufen erst nach `async_unload_entry` ab: der Spielzeit-Zähler meldet sich darum selbst ab, bevor er speichert oder gelöscht wird | `playtime.py` `_close` | `test_no_count_after_unload` |
| `async_add_entities(…, config_subentry_id=…)` hängt Entitäten und Gerät an den Subentry | `sensor.py`, `binary_sensor.py`, `image.py` | `test_profile_values`, `test_add_profile` |
| `DeviceInfo` ist ab 2026.12 eine Dataclass (vorher TypedDict): nur in einem Aufruf mit Schlüsselwörtern bauen, nicht per `info[...] = …` setzen oder mit `**` entpacken (gemeldet, bricht 2027.12); das Konsolen-Gerät legt `async_get_or_create` mit einzelnen Argumenten an. `DeviceEntry.config_subentry_id` statt des abgekündigten `config_entries_subentries` | `entity.py` `ps5_device_info`, `async_register_ps5_device`, `profile_device_info` | `tests/test_profiles.py::test_add_profile` (keine Meldung, Subentry und via_device am Gerät) |
| `DeviceInfo(via_device_id=…)` braucht die Registry-ID eines schon angelegten Geräts (`via_device` ist abgekündigt): das Konsolen-Gerät wird im Setup vorab angelegt | `__init__.py`, `entity.py` `profile_device_info` | `test_profile_values` |
| `Store.async_remove` verwirft auch ein noch ausstehendes `async_delay_save` (der Test-Speicher von pytest-homeassistant bildet das nicht nach, nur gelesen in `helpers/storage.py`) | `playtime.py` `async_remove` | `test_remove_profile` |
| `entry.async_start_reauth` aus einer Hintergrund-Aufgabe (Ruhemodus-Wiederholung) startet genau einen Reauth-Flow | `coordinator.py` `_standby_retry` | `tests/test_init.py::test_retry_not_linked_starts_reauth` |
| `ConfigFlow._async_current_ids(include_ignore=False)` liefert die unique_ids (formatierte MAC) der eingerichteten Konsolen ohne ignorierte: die Auswahl beim Hinzufügen lässt diese weg | `config_flow.py` `async_step_user` | `tests/test_config_flow.py::test_user_flow_hides_consoles_already_set_up` |
| DHCP-Erkennung über `manifest.json` `dhcp` (Hostname `ps5-*`, MAC-Präfix, `registered_devices`) | `config_flow.py` `async_step_dhcp` | `test_dhcp` |
| `async_set_unique_id(…, raise_on_progress=False)` erlaubt das Einrichten von Hand, solange ein anderer Flow derselben Konsole offen ist (entdeckt oder abgebrochen); legt der Flow den Eintrag an, beendet HA die übrigen mit derselben unique_id | `config_flow.py` `_use_host` | `tests/test_config_flow.py::test_setup_again_after_an_abandoned_dialog` |
| `Store.async_delay_save` startet seinen Timer bei jedem Aufruf neu und schreibt beim Beenden von HA (FINAL_WRITE) noch ausstehende Daten | `playtime.py` `sample` (nur alle 60 s neu einplanen) | `tests/test_playtime.py::test_restart_keeps_counts` (Speichern beim Entladen) |
| `async_track_time_change(hour=0, minute=0, second=0)` feuert um Mitternacht in HAs Zeitzone (auch ohne Abfrage, Test stoppt den Coordinator); `dt_util.start_of_local_day`/`as_local` folgen `hass.config.time_zone` | `playtime.py` `async_load`, `next_midnight`, `_roll` | `test_midnight_without_poll`, `test_midnight_splits_running_session`, `test_new_week_on_monday` |
| Coordinator-Listener werden nach jeder erfolgreichen Abfrage aufgerufen, auch ohne geänderte Daten (Zählung alle 5 s); bei wiederholtem Fehler nicht, dann pausiert die Zählung (Lücke > 10 Min. fällt weg) | `playtime.py` `async_load` (`async_add_listener`) | `test_counts_only_while_on` |
| Sensor mit `device_class` duration + `state_class` total + `last_reset` (Tages-/Wochenbeginn) wird von der Statistik als zurückgesetzter Zähler gelesen | `sensor.py` `PlayTimeSensor` | `test_counts_only_while_on` (Attribute) |
| `async_remove_entry` läuft beim Löschen des Eintrags (Spielzeit-Store und Reparaturhinweis zum PSN-Login mit löschen, HA räumt beides nicht selbst weg) | `__init__.py` | `test_restart_on_a_later_day`, `test_cloud.py::test_repair_removed_with_the_entry`, `test_profiles.py::test_remove_after_failed_setup` |
| `ImageEntity.__init__(self, hass)` muss von Hand aufgerufen werden (Mehrfachvererbung) | `image.py` | `test_cloud_values` |
| `async_create_clientsession(hass, cookie_jar=DummyCookieJar())` gibt eine eigene Session ohne Cookies (HAs gemeinsame Session behält Cookies, und aiohttp lässt gespeicherte Cookies den gesendeten `Cookie`-Kopf überschreiben); im Setup erzeugt löst HA sie beim Entladen, sonst `detach()` | `cloud.py` `psn_session`, `async_exchange_npsso` | `tests/test_cloud.py::test_npsso_exchange_keeps_no_sony_cookies` |
| Weck-Entität (#4): `button.press`, `input_button.press` und `script.turn_on` nehmen `entity_id` und drücken/starten genau diese Entität; `script.turn_on` wartet nicht auf das Ende des Skripts. `OptionsFlow.async_create_entry(data=…)` ersetzt die Optionen ganz (darum gibt der Flow die Weck-Entität bei jedem Speichern mit); eine geleerte Entitätsauswahl fehlt in `user_input` | `coordinator.py` `_async_press_wake_entity`, `config_flow.py` `PS5OptionsFlow` | `tests/test_init.py::test_wake_entity_when_fully_off`, `test_wake_entity_script`, `tests/test_cloud.py::test_options_wake_entity` |

## Fremde Integrationen

Keine. Die PSN-Cloud spricht Sony direkt an (`psn.py`), nicht über die HA-Integration „PlayStation Network“.

## Prüfbefehl

Gegen eine andere HA-Version: `requirements_test.txt` anpassen und `python -m pytest -q -p no:logging`. Montags
läuft `.github/workflows/pruefung.yml` zusätzlich gegen die neueste HA.

```sh
python -m pytest -q -p no:logging
```
