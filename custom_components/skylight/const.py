"""Constants for the Skylight integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "skylight"

MANUFACTURER: Final = "Skylight"

# Redeeming spends points and cannot be undone by a stray dashboard tap, so it
# is an action targeted at a reward rather than a button.
SERVICE_REDEEM_REWARD: Final = "redeem_reward"

# Awarding and deducting reward points — "stars" on the frame. Skylight rejects
# a change of zero, so both take a positive number and deduction negates it.
SERVICE_AWARD_POINTS: Final = "award_points"
SERVICE_DEDUCT_POINTS: Final = "deduct_points"
ATTR_POINTS: Final = "points"

# Pushing a recipe's ingredients onto the grocery list. Skylight parses them out
# of the recipe's free text, so this is an action rather than anything readable
# as entity state.
SERVICE_ADD_RECIPE: Final = "add_recipe"
ATTR_RECIPE: Final = "recipe"

# Reading the frame's recipes back. They are polled already (add_recipe needs
# them to resolve a name), so this answers from the coordinator, not the API.
SERVICE_GET_RECIPES: Final = "get_recipes"

# Device management actions targeting a physical Skylight display.
SERVICE_RENAME_DEVICE: Final = "rename_device"
SERVICE_DELETE_DEVICE: Final = "delete_device"
ATTR_DEVICE_ID: Final = "device_id"
ATTR_NAME: Final = "name"

# Frame-level read action returning configured calendar countdowns.
SERVICE_GET_COUNTDOWNS: Final = "get_countdowns"

# Meal planning actions (categories, sittings, recipe creation).
SERVICE_GET_MEAL_CATEGORIES: Final = "get_meal_categories"
SERVICE_GET_MEAL_SITTINGS: Final = "get_meal_sittings"
SERVICE_CREATE_RECIPE: Final = "create_recipe"
ATTR_DATE_MIN: Final = "date_min"
ATTR_DATE_MAX: Final = "date_max"
ATTR_SUMMARY: Final = "summary"
ATTR_MEAL_CATEGORY: Final = "meal_category"
ATTR_DESCRIPTION: Final = "description"
ATTR_DRAFT: Final = "draft"

# Photo (message) and album actions.
SERVICE_GET_MESSAGES: Final = "get_messages"
SERVICE_UPDATE_MESSAGE_CAPTION: Final = "update_message_caption"
SERVICE_DELETE_MESSAGE: Final = "delete_message"
SERVICE_GET_ALBUMS: Final = "get_albums"
SERVICE_CREATE_ALBUM: Final = "create_album"
SERVICE_DELETE_ALBUM: Final = "delete_album"
ATTR_PAGE: Final = "page"
ATTR_MESSAGE_ID: Final = "message_id"
ATTR_CAPTION: Final = "caption"
ATTR_ALBUM_ID: Final = "album_id"
ATTR_TITLE: Final = "title"

# List management and section actions.
SERVICE_CREATE_LIST: Final = "create_list"
SERVICE_UPDATE_LIST: Final = "update_list"
SERVICE_DELETE_LIST: Final = "delete_list"
SERVICE_MOVE_LIST_ITEMS_TO_SECTION: Final = "move_list_items_to_section"
ATTR_LIST_ID: Final = "list_id"
ATTR_LABEL: Final = "label"
ATTR_KIND: Final = "kind"
ATTR_COLOR: Final = "color"
ATTR_DEFAULT_GROCERY_LIST: Final = "default_grocery_list"
ATTR_HIDE_ON_DEVICE: Final = "hide_on_device"
ATTR_ITEM_IDS: Final = "item_ids"
ATTR_SECTION: Final = "section"

# Multi-profile chore creation, search, and task notification settings actions.
SERVICE_CREATE_CHORES: Final = "create_chores"
SERVICE_SEARCH_CHORES: Final = "search_chores"
SERVICE_GET_TASK_NOTIFICATION_SETTINGS: Final = "get_task_notification_settings"
SERVICE_UPDATE_TASK_NOTIFICATION_SETTINGS: Final = "update_task_notification_settings"
ATTR_PROFILES: Final = "profiles"
ATTR_START: Final = "start"
ATTR_START_TIME: Final = "start_time"
ATTR_RECURRING: Final = "recurring"
ATTR_RECURRENCE_SET: Final = "recurrence_set"
ATTR_REWARD_POINTS: Final = "reward_points"
ATTR_EMOJI_ICON: Final = "emoji_icon"
ATTR_ROUTINE: Final = "routine"
ATTR_QUERY: Final = "query"
ATTR_SETTINGS: Final = "settings"

# Reward management actions (create, delete, unredeem).
SERVICE_CREATE_REWARDS: Final = "create_rewards"
SERVICE_DELETE_REWARD: Final = "delete_reward"
SERVICE_UNREDEEM_REWARD: Final = "unredeem_reward"
ATTR_POINT_VALUE: Final = "point_value"
ATTR_RESPAWN_ON_REDEMPTION: Final = "respawn_on_redemption"
ATTR_REWARD_ID: Final = "reward_id"

# Calendar search, source calendars, WebCal, and event notification actions.
SERVICE_SEARCH_CALENDAR_EVENTS: Final = "search_calendar_events"
SERVICE_GET_SOURCE_CALENDARS: Final = "get_source_calendars"
SERVICE_UPDATE_SOURCE_CALENDAR: Final = "update_source_calendar"
SERVICE_DELETE_SOURCE_CALENDAR: Final = "delete_source_calendar"
SERVICE_GET_CALENDAR_ACCOUNTS: Final = "get_calendar_accounts"
SERVICE_ADD_WEBCAL: Final = "add_webcal"
SERVICE_GET_EVENT_NOTIFICATION_SETTINGS: Final = "get_event_notification_settings"
SERVICE_UPDATE_EVENT_NOTIFICATION_SETTINGS: Final = "update_event_notification_settings"
ATTR_CALENDAR_ID: Final = "calendar_id"
ATTR_FIELDS: Final = "fields"
ATTR_URL: Final = "url"

# Profile, household, frame, account, and utility actions.
SERVICE_CREATE_CATEGORY: Final = "create_category"
SERVICE_UPDATE_CATEGORY: Final = "update_category"
SERVICE_DELETE_CATEGORY: Final = "delete_category"
SERVICE_GET_HOUSEHOLD_CONFIG: Final = "get_household_config"
SERVICE_UPDATE_HOUSEHOLD_CONFIG: Final = "update_household_config"
SERVICE_GET_FRAME_USERS: Final = "get_frame_users"
SERVICE_RENAME_FRAME: Final = "rename_frame"
SERVICE_GET_CALENDAR_FRAMES: Final = "get_calendar_frames"
SERVICE_GET_PHOTO_FRAMES: Final = "get_photo_frames"
SERVICE_GET_PLUS_ACCESS: Final = "get_plus_access"
SERVICE_GET_ACTIVITIES: Final = "get_activities"
SERVICE_GET_COLORS: Final = "get_colors"
SERVICE_GET_AVATARS: Final = "get_avatars"
SERVICE_UPDATE_USER: Final = "update_user"
SERVICE_UPDATE_USER_PROFILE: Final = "update_user_profile"
SERVICE_SET_PUSH_NOTIFICATIONS: Final = "set_push_notifications"
SERVICE_SET_MARKETING_EMAILS: Final = "set_marketing_emails"
SERVICE_GET_REMINDER_PROFILE: Final = "get_reminder_profile"
SERVICE_UPDATE_REMINDER_PROFILE: Final = "update_reminder_profile"
ATTR_CATEGORY_ID: Final = "category_id"
ATTR_CONFIG_ENTRY_ID: Final = "config_entry_id"
ATTR_ENABLED: Final = "enabled"

# The ingredients do not exist when the call returns: Skylight parses them
# server-side and the items appear a few seconds later — about ten, measured.
# So the usual write-then-refresh shows an unchanged list, and a second refresh
# is scheduled far enough out to catch them.
RECIPE_INGREDIENT_DELAY: Final = timedelta(seconds=20)

# Options key holding {skylight_category_id: home_assistant_person_entity_id}.
# Completing an "Up for Grabs" chore has to name who claimed it, and Home
# Assistant only knows which of its own people clicked the box.
CONF_PROFILE_MAP: Final = "profile_map"

# Options key holding the frame ids to expose. Absent or empty means all of
# them, so an account that never opens the options flow is unaffected. An
# account can hold frames nobody wants in Home Assistant — a test frame, or one
# shared by a relative.
CONF_FRAMES: Final = "frames"

# Kept in the entry's data since Skylight started emailing a sign-in code: the
# token, so a restart refreshes it instead of signing in (and asking for a code)
# again, and a stable device id, so Skylight sees one device across sign-ins.
CONF_TOKEN: Final = "token"
CONF_DEVICE_FINGERPRINT: Final = "device_fingerprint"

# Buckets from GET /chores/all that make up "now": overdue, due today, and
# undated. `future` is left out so the Up for Grabs list matches the scope of
# the per-profile chore lists.
CURRENT_CHORE_BUCKETS: Final = ("late", "today", "today_timed", "any_day")

# How far back to keep redeemed rewards in view. A redeemed reward drops out of
# the default listing, so without a lookback its button would vanish from the
# registry on the press and reappear whenever it respawned.
REWARD_LOOKBACK: Final = timedelta(days=7)

# Skylight is a cloud service with no push channel we know of, so we poll.
# Chores and calendar events change on human timescales; a minute is plenty
# responsive without being rude to an API we do not own.
SCAN_INTERVAL: Final = timedelta(minutes=1)

# How many consecutive failed polls to ride out before entities go unavailable.
# Skylight returns the occasional 500, and at a one-minute interval a single bad
# response should not blank a wall calendar's worth of entities. Three minutes of
# stale data is a better answer than three minutes of nothing; past that,
# something is actually wrong and saying so is the honest thing.
TOLERATED_FAILURES: Final = 3

# How far ahead the coordinator pulls events, purely so a calendar entity can
# report the current or next event. The calendar panel queries its own ranges.
CALENDAR_LOOKAHEAD: Final = timedelta(days=14)
