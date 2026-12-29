# Skylight for Home Assistant

A custom integration for [Skylight](https://www.skylight.com/) family calendars and chore
charts, built on [pyskylight](https://github.com/dknowles2/pyskylight).

> **Unofficial.** Not affiliated with or endorsed by Skylight. It talks to the same cloud
> API the Skylight apps use, which is reverse-engineered and can change without notice.

## Status

In daily use against real hardware, built to core-integration standards (config flow,
coordinator, reauth, diagnostics, full test coverage). Covers calendars, chores, lists,
rewards, recipes, photos and albums, countdowns, display controls, management actions,
custom Lovelace cards, and automation blueprints.

Not exposed on purpose: Skylight's task box, which holds unscheduled task templates rather
than things that can be completed, and nudges — the spoken reminders, which a calendar
display accepts and never plays. See [docs/architecture.md](docs/architecture.md).

<!-- ha-marketplace:exclude-start -->
## Installation

### Marketplace / HACS

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=dknowles2&repository=ha-skylight&category=integration)

Or manually add `https://github.com/dknowles2/ha-skylight` as a custom repository of type
*Integration* in **Settings → Marketplace** (Home Assistant 2026.11+) or **HACS**, install
**Skylight**, and restart Home Assistant if prompted.

### Manual

Download `skylight.zip` from the [latest
release](https://github.com/dknowles2/ha-skylight/releases/latest), unpack it into
`config/custom_components/skylight/`, and restart.

Copying the folder out of a git checkout also works, but its `manifest.json` carries a
`0000.0.0` placeholder — the real version is stamped in when a release is built — so Home
Assistant would report a version that tells you nothing.
<!-- ha-marketplace:exclude-end -->

## Configuration

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=skylight)

Or go to **Settings → Devices & Services → Add Integration → Skylight**, then sign in with the
email and password you use for the Skylight app.

The integration signs in through Skylight's OAuth flow and stores your credentials and the
session it gets back in the config entry, so it can renew the session unattended and a
restart does not sign in again. If the password changes, Home Assistant raises a
re-authentication prompt rather than failing quietly.

**Skylight may email you a code.** Since November 2026 Skylight can follow the password with
a six-digit code sent to the account's email. When it does, the setup (or
re-authentication) form asks for it, and can ask Skylight for a new one. The code is only
ever requested while you are at that form: if the stored session stops working in the
background, the integration asks you to re-authenticate instead of setting off an email.

If Skylight wants its updated terms accepted, signing in is blocked until you do. The form
says so; sign in at [app.ourskylight.com](https://app.ourskylight.com), accept them, and
try again.

## What you get

One **device per frame**, holding entities for each family profile on that frame. Skylight
categories that are calendar buckets rather than people — a shared `Family` calendar,
`Family Birthdays`, an `(unused)` leftover — are skipped, since they cannot hold chores:

| Entity | Description |
| --- | --- |
| `sensor.<frame>_<profile>_chores_due` | Chores assigned to that profile that are due today or overdue and not yet done |
| `sensor.<frame>_<profile>_chores_completed` | Chores that profile has completed today |
| `sensor.<frame>_<profile>_chores_progress` | Percentage of today's chores completed, with `completed`, `due`, and `total` attributes |
| `sensor.<frame>_<profile>_routine_progress` | Same, for routine chores only |
| `sensor.<frame>_<profile>_other_chores_progress` | Same, for non-routine chores |
| `sensor.<frame>_<profile>_reward_points` | Current reward point balance, or unknown if the profile has no balance recorded |
| `sensor.<frame>_<profile>_lifetime_points` | Points earned all-time. Disabled by default |
| `number.<frame>_<profile>_<reward>` | What one of that profile's rewards costs, in points. Editable, and the target of the redeem action |
| `event.<frame>_reward_redeemed` | Fires whenever a reward is redeemed, wherever it happened |
| `sensor.<frame>_next_countdown` | Days remaining until the soonest upcoming countdown, with `event`, `date`, and `countdowns` attributes |
| `image.<frame>_latest_photo` | The most recent photo sent to the frame (uses thumbnail for videos), with `message_id`, `caption`, `asset_type`, and `created_at` attributes |

Per-profile chore sensors and chore lists also carry the profile's `entity_picture` when set
in Skylight.

Each physical display appears as its own device beneath its frame, with status sensors and
controls for everything the hardware will let you change:

| Entity | Description |
| --- | --- |
| `switch.<device>_show_captions` / `_blur_effect` / `_side_by_side` / `_show_heart` / `_startup_sound` | Slideshow and startup sound toggles |
| `number.<device>_brightness` | Screen brightness, 0–255 |
| `number.<device>_slideshow_speed` | Seconds per photo |
| `select.<device>_current_album` | Photo album shown in the slideshow (`All photos` or any album on the frame) |
| `time.<device>_sleeps_at` / `_wakes_at` | When the screen sleeps and wakes |
| `binary_sensor.<device>_sleeping` | Whether the display is currently asleep |
| `binary_sensor.<device>_sleep_schedule` | Whether the sleep schedule is enabled |
| `binary_sensor.<device>_activated` | Whether the display is activated (diagnostic, disabled by default) |
| `sensor.<device>_sleep_mode` | Read-only; the API will not accept writes to this |
| `sensor.<device>_slideshow_style` | Current slideshow layout style (diagnostic, disabled by default) |

The core display controls were verified against real hardware — written, read back, and
restored.

A **Skylight Buddy** gets these as well:

| Entity | Description |
| --- | --- |
| `switch.<device>_nightlight` | Turn the nightlight on and off |
| `number.<device>_nightlight_brightness` | Nightlight brightness |
| `select.<device>_nightlight_color` | Nightlight colour |
| `number.<device>_sleep_sound_volume` | Sleep sound volume |
| `sensor.<device>_sleep_sound` | Read-only |

A calendar display does not, even though the API happily stores all five for one. See
[Buddy-only settings](docs/architecture.md#buddy-only-settings).

One calendar per frame:

| Entity | Description |
| --- | --- |
| `calendar.<frame>_calendar` | Every event across the calendars synced into that household — the same thing the frame displays. Events can be created, edited, and deleted from Home Assistant. A repeating event can be neither changed nor deleted from Home Assistant; do that on the frame |

And one to-do entity per Skylight list:

| Entity | Description |
| --- | --- |
| `todo.<frame>_<list>` | A Skylight grocery or to-do list. Items can be added, renamed, checked off, reordered, assigned to sections via the item description, and deleted from Home Assistant, and changes show up on the frame. Exposes `list_id`, `kind`, `color`, `default_grocery_list`, `hide_on_device`, and `sections` attributes. The grocery list also takes recipe ingredients; see [Recipes and the grocery list](#recipes-and-the-grocery-list) |
| `todo.<frame>_<profile>_chores` | That profile's chores for today, including anything overdue. Check one off here and the frame's chore chart updates, and reorder them to change the order on the chart. Exposes `category_id`, `color`, and `selected_for_chore_chart` attributes |
| `event.<frame>_chore_completed` | Fires whenever a chore is completed, wherever it happened |
| `todo.<frame>_up_for_grabs` | The frame's unclaimed chores — what the Skylight app calls *Up for Grabs*. Checking one off claims it for whoever ticked the box; see below |

Data refreshes every minute, and immediately after any change you make from Home
Assistant. A failed poll keeps showing the last known state for a few minutes rather than
blanking everything — Skylight returns the occasional 500 — and only reports entities as
unavailable once the failures persist.

## Reacting to what happens on the frame

Chores get ticked off and rewards get redeemed at the frame, not here. Two `event` entities
per frame turn that into something automations can trigger on:

| Entity | Fires when | Attributes |
| --- | --- | --- |
| `event.<frame>_chore_completed` | Any chore is completed | `chore`, `chore_id`, `occurrence_id`, `reward_points`, `profile`, `category_id`, `up_for_grabs`, `completed_at` |
| `event.<frame>_reward_redeemed` | Any reward is redeemed | `reward`, `reward_id`, `point_value`, `profile`, `category_id`, `redeemed_at` |

```yaml
automation:
  - triggers:
      - trigger: state
        entity_id: event.the_knowles_chore_completed
    conditions:
      - "{{ trigger.to_state.attributes.event_type == 'completed' }}"
    actions:
      - action: notify.mobile_app_phone
        data:
          message: >-
            {{ trigger.to_state.attributes.profile }} finished
            {{ trigger.to_state.attributes.chore }}
```

For an Up for Grabs chore, `profile` is whoever claimed it — the only record of who to
credit.

Each entity's own state is when the event fired, which is when the poll noticed: up to a
minute after the fact, since Skylight offers nothing to push with. `completed_at` and
`redeemed_at` carry the real times.

Nothing already in the data when Home Assistant starts fires. Today's finished chores and
a week of redemptions are in the first snapshot, and replaying that at every restart would
mean a burst of notifications for things you already saw.

## Rewards

Each reward is a `number` entity whose value is its point cost — editable, since Skylight
accepts a new price. `balance` and `affordable` attributes say whether the profile can
currently reach it.

Redeeming is an action rather than a button, because it spends points irreversibly and a
dashboard tap is too easy:

```yaml
actions:
  - action: skylight.redeem_reward
    target:
      entity_id: number.the_knowles_jacob_10_robux
```

To put it on a dashboard, use a button card with that as its `tap_action`.

A reward belongs to one family profile, so nothing names a recipient — that profile is the
one credited. Skylight owns the rules and enforces them: it deducts the points, refuses a
second redemption, and refuses one the balance cannot cover. Home Assistant does not
predict any of that, because a balance changes between polls; a refusal comes back
carrying Skylight's own wording, such as *Not enough points to redeem reward*.

**Only rewards that can still be redeemed get entities.** `respawn_on_redemption` does not
reset a reward: Skylight mints a new resource and keeps the old one as a record of the
redemption. The entity is keyed on the profile and the reward's name rather than that id,
so it survives a respawn instead of being replaced.

Rewards can also be created for one or more profiles with `skylight.create_rewards`,
deleted with `skylight.delete_reward`, and unredeemed with `skylight.unredeem_reward`.

### Awarding and deducting points

Points — the stars on the chore chart — can be moved from Home Assistant, for chores done
away from the frame or privileges withdrawn:

```yaml
actions:
  - action: skylight.award_points
    target:
      entity_id: sensor.the_knowles_jacob_reward_points
    data:
      points: 3
```

`skylight.deduct_points` is the same shape. Both take a positive number; deduction sends
the negative, because Skylight rejects a change of zero.

Skylight does **not** stop at zero: deducting more than the balance leaves it negative, and
lowers the lifetime figure with it. That is the frame's behaviour, so the lifetime sensor
is a `total` rather than a `total_increasing` one.

Redemptions fire `event.<frame>_reward_redeemed`, whether they happened here or at the
frame — see [Reacting to what happens on the frame](#reacting-to-what-happens-on-the-frame).

## Recipes and the grocery list

Skylight's meal planner holds recipes, each one free text with its ingredients written
into it. `skylight.add_recipe` pushes a recipe's ingredients onto the grocery list:

```yaml
actions:
  - action: skylight.add_recipe
    target:
      entity_id: todo.the_knowles_grocery_list
    data:
      recipe: Taco Night
```

The recipe is named rather than picked by id, exactly as it reads in the Skylight app;
capitals and stray spaces do not matter. A name that matches nothing, or matches two
recipes, is refused rather than guessed at.

Skylight parses the ingredients out of the recipe itself, on its own servers, so **the
items appear a few seconds after the action runs** — around ten in practice. Home
Assistant polls again on a short delay to pick them up, so the list fills in on its own.

**The destination is not a choice.** Ingredients always land on the frame's default
grocery list, whatever list you target — verified against a frame with two shopping
lists, where the second stayed empty. Targeting anything else is refused with a message
naming the list Skylight will actually use, rather than quietly filling the wrong one.

To see which recipes exist, `skylight.get_recipes` returns them all, sorted by name: each
one's `name`, its `description` (the ingredients and method, exactly as written in the app)
and whether it is still a `draft`. Recipes belong to the frame, so any of its to-do lists
will do as the target:

```yaml
actions:
  - action: skylight.get_recipes
    target:
      entity_id: todo.the_knowles_grocery_list
    response_variable: meal_planner
  - action: notify.mobile_app_phone
    data:
      message: >-
        {{ meal_planner['todo.the_knowles_grocery_list'].recipes
           | map(attribute='name') | join(', ') }}
```

It answers from the last poll rather than asking Skylight again.

Additional meal-planner actions let you list meal categories (`skylight.get_meal_categories`),
query scheduled meals over a date range (`skylight.get_meal_sittings`), and create new
recipes (`skylight.create_recipe`).

## Actions

Beyond the entity controls above, the integration provides `skylight.*` actions for managing
frames, displays, content, and account settings from automations or Developer Tools. Frame
actions accept either a frame device or any display device under it; account actions accept
an optional `config_entry_id` (only needed when multiple Skylight accounts are loaded):

| Area | Actions |
| --- | --- |
| **Displays** | `rename_device`, `delete_device` |
| **Countdowns** | `get_countdowns` |
| **Meals & recipes** | `add_recipe`, `get_recipes`, `create_recipe`, `get_meal_categories`, `get_meal_sittings` |
| **Photos & albums** | `get_messages`, `update_message_caption`, `delete_message`, `get_albums`, `create_album`, `delete_album` |
| **Lists** | `create_list`, `update_list`, `delete_list`, `move_list_items_to_section` |
| **Chores** | `create_chores`, `search_chores`, `get_task_notification_settings`, `update_task_notification_settings` |
| **Rewards & points** | `redeem_reward`, `award_points`, `deduct_points`, `create_rewards`, `delete_reward`, `unredeem_reward` |
| **Calendars** | `search_calendar_events`, `get_source_calendars`, `update_source_calendar`, `delete_source_calendar`, `get_calendar_accounts`, `add_webcal`, `get_event_notification_settings`, `update_event_notification_settings` |
| **Profiles & household** | `create_category`, `update_category`, `delete_category`, `get_household_config`, `update_household_config`, `get_frame_users`, `rename_frame` |
| **Account & utilities** | `get_calendar_frames`, `get_photo_frames`, `get_plus_access`, `get_activities`, `get_colors`, `get_avatars`, `update_user`, `update_user_profile`, `set_push_notifications`, `set_marketing_emails`, `get_reminder_profile`, `update_reminder_profile` |

## Up for Grabs chores

Skylight lets a chore sit unassigned until somebody claims it. Those live on their own
to-do entity per frame, because they belong to no profile.

Completing one is different from completing an ordinary chore: Skylight records *who*
claimed it, and the API refuses a completion that does not say. So Home Assistant has to
know which of its people you are.

Open **Configure** on the Skylight integration and pair each Skylight profile with a Home
Assistant person. Checking off an Up for Grabs chore then credits whoever pressed the
button — the person linked to that Home Assistant user account.

If the person acting has no mapping, the completion is refused with an explanatory error
rather than credited to somebody else. That includes automations and voice assistants,
which carry no user at all. Everything else — renaming, rescheduling, deleting, reopening
— works without a mapping, and ordinary assigned chores never need one.

## Choosing which frames to show

An account can hold frames you would rather Home Assistant left alone — a test frame, or
one shared by a relative. **Configure → Choose which frames to show** picks them.

Leave every frame ticked and the integration follows the account, so a frame added later
appears on its own. Untick one and everything on it — calendar, chores, lists, displays —
is removed rather than left behind unavailable; tick it again and it comes back.

## Building a dashboard

See [docs/dashboard.md](docs/dashboard.md) for worked examples: a family view with a column
per person, a child's chore screen for a small wall display, progress meters, and a rewards
card that finds a person's rewards rather than listing them.

## The cards

The integration ships two Lovelace cards. Nothing to install: they are served by the
integration and registered with the frontend, so there is no HACS plugin entry, no resource
to configure, and no separate version to track. Both appear in the card picker with a
visual editor, so there is no YAML to write.

**Skylight chores** — one profile's chart, sized for a wall display. The whole row is the
button, reward points show as a badge, a chore with a time of day shows it, and how much is
left is drawn across the top.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/chores-dark.png">
  <img src="docs/images/chores-light.png" width="470"
       alt="A card headed Jacob's chores reading 2 of 6, with a progress bar. Six rows: two checked off and struck through, the rest with empty circles. Rows show a time of day on the right and an amber star badge where the chore earns points.">
</picture>

```yaml
type: custom:skylight-chores
entity: todo.the_knowles_jacob_chores
title: Jacob's chores
```

**Skylight rewards** — a profile's rewards, how close they are, and a redeem button on the
ones in reach. Rewards are discovered rather than listed, because they are created and
renamed on the frame.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/rewards-dark.png">
  <img src="docs/images/rewards-light.png" width="470"
       alt="A card headed Jacob's rewards showing 12 stars earned, then four rewards. The two he can afford are marked Ready with a full green bar and a Redeem button; the other two show a part-filled bar and how many more stars are needed.">
</picture>

```yaml
type: custom:skylight-rewards
profile: Jacob
```

See [docs/dashboard.md](docs/dashboard.md) for both in a full layout, what each option
does, and the built-in-card equivalents if you would rather not use them.

If a card appears on some devices and not others, see
[If the card does not appear on one device](docs/dashboard.md#if-the-card-does-not-appear-on-one-device);
a kiosk display holding a cached page is the usual reason.

## Blueprints

Three automation blueprints live in
[`blueprints/automation/skylight/`](blueprints/automation/skylight):

- **[Reward within reach](blueprints/automation/skylight/reward_within_reach.yaml)** —
  someone has earned enough points to redeem a reward.
- **[Reward redeemed](blueprints/automation/skylight/reward_redeemed.yaml)** — someone
  redeemed one, whether on the frame, in the Skylight app, or from Home Assistant.
- **[Chore completed, with an undo](blueprints/automation/skylight/chore_completed.yaml)** —
  someone ticked a chore off, with a *Not done* button on the notification that puts it
  back. Unchecking returns the points too, because Skylight takes them back when a chore is
  reopened.

The two reward ones ask for a device to notify and write the message themselves, which is
all most setups need. Both also take a sequence of your own actions, for a speaker
announcement or anything else — leave that empty unless you want it. Choosing both runs
both.

The chore one needs the Home Assistant mobile app: the undo is an actionable notification,
which is an app feature rather than something a generic notify action can do. Give it every
profile's chore list, because the notification does not know which list holds the chore and
searches them. A chore that was *up for grabs* may not be found at all — claiming one takes
it off the unclaimed list, and there is no way back to it — so the notification says so
rather than failing quietly.

You choose how long the undo stays live. After that the button stops working and the
notification is cleared, which is what stops one sitting on a phone for days and reopening
something finished last week.

Import any of them by pasting its URL into **Settings → Automations & scenes → Blueprints →
Import blueprint**. They are not installed with the integration: Home Assistant discovers
blueprints only under your own `blueprints/` folder, and the release zip contains just the
component.

## Troubleshooting

Enable debug logging:

```yaml
logger:
  default: info
  logs:
    custom_components.skylight: debug
    pyskylight: debug
```

The integration supports **diagnostics** — from the device or config entry page, *Download
diagnostics* gives the raw API payloads with names, emails, and share tokens redacted.
That output is the most useful thing to attach to a bug report.

## Brand assets

`custom_components/skylight/brand/` holds the official Skylight monogram (`icon.png`,
`icon@2x.png`) and wordmark (`logo.png`, `logo@2x.png`), served natively by Home Assistant's
local brands proxy.

## Development

```bash
uv sync
```

```bash
uv run pytest
```

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy custom_components/skylight
```

Enable the git hooks (ruff, mypy, pytest, lockfile freshness, translation sync):

```bash
uv run pre-commit install
```

Tests run against a fake `pyskylight` client, so no account or network is needed. Snapshot
tests pin the entity registry and diagnostics output; update them deliberately with
`uv run pytest --snapshot-update` and read the diff before committing.

CI runs the test suite with coverage (floor: 95%), the linters, the pre-commit hooks, and
the two validators an integration has to satisfy: **hassfest**, the same one Home Assistant
core uses, and the **HACS** action.

`main` is protected: changes land through a pull request, and all four jobs have to pass
before one can be merged. There is no bypass, including for the repository owner.

Architecture and conventions are documented in
[docs/architecture.md](docs/architecture.md); releases in
[docs/releasing.md](docs/releasing.md).

## Versioning

Calendar versioning, `YYYY.M.N` — year, unpadded month, and a point release counting
from 0 within that month. `2026.8.0` is the first release of August 2026, `2026.8.1` the
next. This matches how Home Assistant itself is versioned, so a Skylight version reads
against a Home Assistant version without translation.

Deliberately not semantic versioning: this integration has no API for anyone to depend
on. What people care about is how current it is. Breaking changes are called out in the
release notes instead of being encoded in the number.

The version is not committed. `custom_components/skylight/manifest.json` carries a
`0000.0.0` placeholder in the repository, and the release workflow stamps the real version
in when it builds the zip that HACS installs. Cutting a release is publishing a draft that
Release Drafter has been assembling as pull requests merged — see
[docs/releasing.md](docs/releasing.md).

## License

Apache-2.0
