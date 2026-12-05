"""
Contains the StartGameView class which handles the start game view in the Discord bot.
"""

import asyncio
import datetime
import json
import logging
import time
from typing import TYPE_CHECKING

import discord
import psutil

from eggsplode import database
from eggsplode.strings import (
    achievement_unlocked_message,
    app_info,
    app_messages,
    default_recipes,
    format_message,
    replace_emojis,
    sql_re,
    test_guild_id,
)
from eggsplode.ui.base import BaseView, TextView

if TYPE_CHECKING:
    from eggsplode.commands import EggsplodeApp
    from eggsplode.core import Game

logger = logging.getLogger(__name__)

COVERED_RECIPE_EXCEPTIONS = (
    AttributeError,
    IndexError,
    OverflowError,
    TypeError,
    ValueError,
    json.JSONDecodeError,
    ZeroDivisionError,
)


async def check_permissions(game: "Game", interaction: discord.Interaction):
    if (not interaction.user) or interaction.user.id != game.config["players"][0]:
        await interaction.respond(
            view=TextView("not_game_creator"),
            ephemeral=True,
            delete_after=5,
        )
        return False
    return True


class StartGameView(BaseView):
    def __init__(self, game: "Game"):
        super().__init__(timeout=600, disable_on_timeout=True)
        self.game = game
        self.game.events.game_end += self.terminate_view
        self.game.config["recipe_id"] = "classic"
        self.game.config["recipe"] = default_recipes["classic"]
        self.recipes = default_recipes
        self.player_emojis: dict[int, str] = {}

        self.header = discord.ui.Section()
        self.title = discord.ui.TextDisplay(format_message("start"))
        self.header.add_item(self.title)
        self.start_game_button = discord.ui.Button(
            label=format_message("start_button"),
            style=discord.ButtonStyle.green,
            emoji="🚀",
        )
        self.start_game_button.callback = self.start_game
        self.header.accessory = self.start_game_button
        self.add_item(self.header)

        self.players_container = discord.ui.Container()
        self.join_game_button = discord.ui.Button(
            label=format_message("join_button"),
            style=discord.ButtonStyle.blurple,
            emoji="👋",
        )
        self.join_game_button.callback = self.join_game
        self.players_container.add_section(
            discord.ui.TextDisplay(format_message("players")),
            accessory=self.join_game_button,
        )
        self.players_display = discord.ui.TextDisplay(self.game.player_list)
        self.players_container.add_item(self.players_display)
        self.add_item(self.players_container)

        self.help_button = discord.ui.Button(
            label=format_message("help_button"),
            style=discord.ButtonStyle.secondary,
            emoji="❓",
        )
        self.help_button.callback = self.help
        self.settings_container = discord.ui.Container()
        self.settings_container.add_section(
            discord.ui.TextDisplay(format_message("settings")),
            accessory=self.help_button,
        )
        self.recipe_select = discord.ui.Select(
            options=[],
            placeholder=format_message("recipe_custom_placeholder"),
            min_values=1,
            max_values=1,
        )
        self.recipe_select.callback = self.recipe_callback
        self.edit_recipe_button = discord.ui.Button(
            label=format_message("edit_button"),
            style=discord.ButtonStyle.secondary,
            emoji="✏️",
        )
        self.edit_recipe_button.callback = self.edit_recipe
        self.settings_container.add_section(
            discord.ui.TextDisplay(format_message("recipe")),
            discord.ui.TextDisplay(format_message("recipe_description")),
            accessory=self.edit_recipe_button,
        )
        self.recipe_action_row = discord.ui.ActionRow(self.recipe_select)
        self.settings_container.add_item(self.recipe_action_row)
        self.settings_container.add_separator()
        self.advanced_settings_button = discord.ui.Button(
            label=format_message("view_button"),
            style=discord.ButtonStyle.secondary,
            emoji="⚙️",
        )
        self.advanced_settings_button.callback = self.advanced_settings
        self.settings_container.add_section(
            discord.ui.TextDisplay(format_message("advanced_settings")),
            discord.ui.TextDisplay(format_message("advanced_settings_description")),
            accessory=self.advanced_settings_button,
        )
        self.add_item(self.settings_container)

    async def on_timeout(self):
        if not self.is_ignoring_interactions:
            self.ignore_interactions()
            await self.game.events.game_end()
            self.title.content = format_message("game_timeout")
            await super().on_timeout()

    async def join_game(self, interaction: discord.Interaction):
        if not interaction.user:
            return
        await interaction.response.defer(invisible=True)
        if interaction.user.id in self.game.config["players"]:
            await interaction.respond(
                view=LeaveGameView(self, interaction.user.id), ephemeral=True
            )
            return
        self.game.config["players"].append(interaction.user.id)
        await self.load_player_list()
        await interaction.edit(view=self)

    async def remove_player(self, user_id: int):
        if not self.message:
            return
        need_to_reload = self.game.config["players"].index(user_id) == 0
        self.game.config["players"].remove(user_id)
        await self.load_player_list()
        if not self.game.config["players"]:
            self.title.content = format_message("game_cancelled")
            await self.game.events.game_end()
            need_to_reload = False
        if need_to_reload:
            if self.game.config["recipe_id"] not in default_recipes:
                self.game.config["recipe_id"] = ""
            await self.load_data()
        await self.message.edit(view=self)

    def terminate_view(self):
        if not self.is_ignoring_interactions:
            self.ignore_interactions()
            self.remove_item(self.players_container)
            self.remove_item(self.settings_container)
            self.remove_item(self.join_game_button)
            self.header.accessory = discord.ui.Button(emoji="🚫", disabled=True)

    async def start_game(self, interaction: discord.Interaction):
        if not await check_permissions(self.game, interaction):
            return
        if len(self.game.config["players"]) < 2:
            await interaction.respond(
                view=TextView("not_enough_players_to_start"),
                ephemeral=True,
                delete_after=5,
            )
            return
        await interaction.response.defer()
        self.ignore_interactions()
        self.disable_all_items()
        self.start_game_button.label = format_message("started")
        await interaction.edit(view=self)

        async def run_game():
            try:
                await self.game.start(interaction)
            except Exception:  # pylint: disable=broad-except
                logger.exception(
                    "Game %s: Unhandled error while running.", self.game.id
                )

        asyncio.create_task(run_game())

    async def help(self, interaction: discord.Interaction):
        await interaction.respond(view=HelpView(), ephemeral=True)

    async def load_data(self):
        await self.load_player_list()
        await self.load_recipes()

    async def load_player_list(self):
        for player_id in self.game.config["players"]:
            if player_id not in self.player_emojis:
                player_achievements = await database.get_user_achievements(player_id)
                for achievement in player_achievements:
                    if achievement.is_unlocked:
                        self.player_emojis[player_id] = achievement.emoji
                        break
                else:
                    self.player_emojis[player_id] = "🐣"
        self.players_display.content = "\n".join(
            format_message(
                "players_list_item_with_emoji",
                player_id,
                emoji=self.player_emojis.get(player_id, "🐣"),
            )
            for player_id in self.game.config["players"]
        )

    async def load_recipes(self):
        user_recipes = await database.get_user_recipes(self.game.config["players"][0])
        for i in range(4):
            recipe_id = f"custom_{self.game.config['players'][0]}_{i}"
            if recipe_id in user_recipes:
                continue
            user_recipes[recipe_id] = default_recipes["classic"] | {
                "name": f"Custom Recipe {i+1}",
                "description": format_message("custom_recipe_description"),
                "emoji": "✏️",
            }
        self.recipes = default_recipes | user_recipes
        self.recipe_select.options = self.get_recipe_options(self.recipes)

    def get_recipe_options(self, recipes: dict) -> list[discord.SelectOption]:
        return [
            discord.SelectOption(
                value=id,
                label=(recipe.get("name") or f"Custom Recipe {i+1}")[:90],
                description=(
                    recipe.get("description")
                    or format_message("custom_recipe_description")
                )[:90],
                emoji=replace_emojis(recipe.get("emoji") or "✏️"),
                default=id == self.game.config["recipe_id"],
            )
            for i, (id, recipe) in enumerate(recipes.items())
        ]

    async def recipe_callback(self, interaction: discord.Interaction):
        await interaction.edit(view=self)
        if await check_permissions(self.game, interaction):
            if not self.recipe_select.values:
                return
            recipe_id = self.game.config["recipe_id"] = self.recipe_select.values[0]
            self.game.config["recipe"] = self.recipes[recipe_id]
        self.recipe_select.options = self.get_recipe_options(self.recipes)
        await interaction.edit(view=self)

    async def advanced_settings(self, interaction: discord.Interaction):
        await interaction.response.send_modal(
            SettingsModal(
                self.game, is_in_test_guild=interaction.guild_id == test_guild_id
            )
        )

    async def edit_recipe(self, interaction: discord.Interaction):
        await interaction.response.send_modal(EditRecipeModal(self))


class EditRecipeModal(discord.ui.DesignerModal):
    def __init__(self, parent_view: StartGameView, *args, **kwargs):
        super().__init__(*args, **kwargs, title=format_message("edit_recipe_title"))
        self.parent_view = parent_view
        self.parent_message = self.parent_view.message
        if self.parent_message is None:
            raise TypeError("StartGameView message ID is None")
        self.game = parent_view.game
        self.recipe_help = discord.ui.TextDisplay(format_message("recipe_help"))
        self.add_item(self.recipe_help)
        self.recipe_input = discord.ui.InputText(
            style=discord.InputTextStyle.long,
            value=json.dumps(self.game.config["recipe"], indent=2),
            placeholder=app_messages["recipe_json_placeholder"],
            required=True,
            min_length=2,
            max_length=4000,
        )
        self.recipe_input_label = discord.ui.Label(
            format_message("recipe_json_label"), self.recipe_input
        )
        self.add_item(self.recipe_input_label)

    async def callback(self, interaction: discord.Interaction):
        if interaction.user is None:
            return
        if (
            self.recipe_input.value is not None
            and (re_match := sql_re.match(self.recipe_input.value))
            and re_match.group(1) == str(interaction.user.id)
        ):
            await database.set_user_cheated(interaction.user.id)
            await interaction.response.send_message(
                view=TextView(
                    format_message(
                        "xxy",
                        interaction.user.id,
                        achievement_unlocked_message("cheater"),
                    ),
                    verbatim=True,
                ),
                ephemeral=True,
            )
            return
        recipe_json = self.recipe_input.value
        if recipe_json is None:
            return
        if self.parent_message is None:
            raise TypeError("StartGameView message ID is None")
        if not self.game:
            return
        if not await check_permissions(self.game, interaction):
            return
        await interaction.response.defer()
        try:
            self.game.load_recipe(recipe_json)
        except COVERED_RECIPE_EXCEPTIONS as e:
            await interaction.respond(
                view=TextView("recipe_json_error", e, recipe_json), ephemeral=True
            )
            return
        self.game.config["recipe"] = json.loads(recipe_json)
        recipe_id = self.game.config["recipe_id"]
        if recipe_id and recipe_id not in default_recipes:
            await database.set_user_recipe(
                interaction.user.id, recipe_id, self.game.config["recipe"]
            )
        else:
            self.game.config["recipe_id"] = ""
        await self.parent_view.load_data()
        await interaction.followup.edit_message(
            self.parent_message.id, view=self.parent_view
        )
        if interaction.user is not None:
            await database.increase_user_custom_recipes(interaction.user.id)

    def clear_items(self) -> None: ...


class SettingsModal(discord.ui.DesignerModal):
    def __init__(self, game: "Game", *args, is_in_test_guild: bool = False, **kwargs):
        super().__init__(
            *args, **kwargs, title=format_message("balancing_settings_title")
        )
        self.game = game
        self.inputs = {
            "turn_timeout": {
                "label": format_message("setting_label_turn_timeout"),
                "input": discord.ui.InputText(
                    placeholder=format_message("setting_placeholder_turn_timeout"),
                    value=self.game.config.get("turn_timeout", None),
                    required=False,
                ),
                "min": 10,
                "max": 120,
                "type": int,
            },
        }
        if is_in_test_guild:
            self.inputs["deck_size"] = {
                "label": format_message("setting_label_deck_size"),
                "input": discord.ui.InputText(
                    placeholder="",
                    value=self.game.config.get("deck_size", None),
                    required=False,
                ),
                "type": int,
            }
            self.inputs["hands"] = {
                "label": "Hands",
                "input": discord.ui.InputText(
                    placeholder="",
                    value=self.game.config.get("hands", None),
                    required=False,
                    style=discord.InputTextStyle.long,
                ),
            }
        self.add_item(
            discord.ui.TextDisplay(format_message("balancing_settings_deck_size"))
        )
        for i in self.inputs.values():
            self.add_item(discord.ui.Label(i["label"], i["input"]))

    async def callback(self, interaction: discord.Interaction):
        if not self.game:
            return
        if not await check_permissions(self.game, interaction):
            return
        response = format_message("settings_updated")
        for input_name, item in self.inputs.items():
            item_input = item["input"]
            item_label = item["label"]
            if item_input.value == "":
                self.game.config.pop(input_name, None)
                response += "\n" + format_message(
                    "settings_updated_success", item_label, item_input.placeholder
                )
                continue
            if not (
                validation := self.validate(
                    item_input.value,
                    item.get("type", None),
                    item.get("min", None),
                    item.get("max", None),
                )
            )[0]:
                response += "\n" + format_message(
                    "settings_updated_error",
                    item_label,
                    item_input.value,
                    validation[1],
                )
                continue
            self.game.config[input_name] = item_input.value
            response += "\n" + format_message(
                "settings_updated_success", item_label, item_input.value
            )
        await interaction.respond(
            view=TextView(response, verbatim=True), ephemeral=True, delete_after=5
        )

    @staticmethod
    def validate(value, required_type=None, min_value=None, max_value=None):
        if required_type and not isinstance(value, required_type):
            try:
                value = required_type(value)
            except ValueError:
                return False, format_message(
                    "validate_must_be_type", required_type.__name__
                )
        if min_value and value < min_value:
            return False, format_message("validate_minimum", min_value)
        if max_value and value > max_value:
            return False, format_message("validate_maximum", max_value)
        return True, ""

    def clear_items(self) -> None: ...


class HelpView(discord.ui.DesignerView):
    def __init__(self):
        super().__init__(timeout=None)
        self.help_text = discord.ui.TextDisplay(format_message("help0"))
        self.button_row = InfoLinkRow()
        self.add_item(self.help_text).add_item(self.button_row)


class LeaveGameView(BaseView):
    def __init__(self, parent_view: StartGameView, user_id: int):
        super().__init__(timeout=None)
        self.parent_view = parent_view
        self.game = parent_view.game
        self.user_id = user_id
        self.warning = discord.ui.TextDisplay(format_message("leave_game_warning"))
        self.add_item(self.warning)
        self.confirm_button = discord.ui.Button(
            label=format_message("leave_game_button"), style=discord.ButtonStyle.danger
        )
        self.confirm_button.callback = self.leave_game_callback
        self.action_row = discord.ui.ActionRow(self.confirm_button)
        self.add_item(self.action_row)

    async def leave_game_callback(self, interaction: discord.Interaction):
        if (
            not self.game
            or self.game.started
            or not interaction.user
            or interaction.user.id not in self.game.config["players"]
        ):
            return
        self.ignore_interactions()
        await self.parent_view.remove_player(self.user_id)
        self.disable_all_items()
        await interaction.edit(delete_after=0, view=self)


class EndGameView(BaseView):
    def __init__(self, game: "Game"):
        super().__init__(timeout=30, disable_on_timeout=True)
        self.game = game
        self.warning = discord.ui.TextDisplay(format_message("end_game_warning"))
        self.add_item(self.warning)
        self.button = discord.ui.Button(
            label=format_message("end_game_button"), style=discord.ButtonStyle.danger
        )
        self.button.callback = self.end_game_callback
        self.action_row = discord.ui.ActionRow(self.button)
        self.add_item(self.action_row)

    async def end_game_callback(self, interaction: discord.Interaction):
        if not self.game:
            return
        self.disable_all_items()
        await interaction.edit(view=self)
        if self.game:
            await self.game.events.game_end()
        self.ignore_interactions()
        await interaction.respond(view=TextView("game_ended"))


class InfoLinkRow(discord.ui.ActionRow):
    def __init__(self):
        super().__init__()  # pylint: disable=no-value-for-parameter
        self.add_item(
            discord.ui.Button(
                label=format_message("link_online_help_label"),
                url=format_message("link_online_help_url"),
                emoji="❓",
            )
        ).add_item(
            discord.ui.Button(
                label=format_message("link_official_server_label"),
                url=format_message("link_official_server_url"),
                emoji=replace_emojis("💬"),
            )
        ).add_item(
            discord.ui.Button(
                label=format_message("link_website_label"),
                url=format_message("link_website_url"),
                emoji=replace_emojis("🌐"),
            )
        ).add_item(
            discord.ui.Button(
                label=format_message("link_vote_label"),
                url=format_message("link_vote_url"),
                emoji="🎉",
            )
        ).add_item(
            discord.ui.Button(
                label=format_message("link_support_label"),
                url=format_message("link_support_url"),
                emoji="♥️",
            )
        )


class InfoView(discord.ui.DesignerView):
    def __init__(self, app: "EggsplodeApp"):
        super().__init__(timeout=None)
        self.app = app
        self.container = discord.ui.Container()
        self.add_item(self.container)
        self.action_row = InfoLinkRow()
        self.add_item(self.action_row)

    async def create_container(self):
        self.container.add_section(
            discord.ui.TextDisplay(
                format_message("version_eggsplode", app_info["version"])
            ),
            discord.ui.TextDisplay(
                format_message("version_pycord", discord.__version__)
            ),
            accessory=discord.ui.Button(
                label=format_message("changelog_button"),
                url=format_message("link_changelog_url"),
                emoji="📜",
            ),
        )
        self.container.add_separator()
        self.container.add_text(
            format_message("status_latency", self.app.latency * 1000)
        )
        uptime = get_uptime()
        self.container.add_text(
            format_message(
                "status_uptime",
                uptime.days,
                uptime.seconds // 3600,
                (uptime.seconds // 60) % 60,
                uptime.seconds % 60,
            )
        )
        self.container.add_text(
            format_message("status_memory", psutil.virtual_memory().percent)
        )
        self.container.add_separator()
        application_info = await self.app.application_info()
        self.container.add_section(
            discord.ui.TextDisplay(
                format_message(
                    "status_installs",
                    users=await database.get_len_users(),
                    servers=application_info.approximate_guild_count,
                )
            ),
            accessory=discord.ui.Button(
                label=format_message("install_button"),
                url=format_message("link_install_url"),
                emoji="➕",
            ),
        )
        if self.app.admin_maintenance:
            self.container.add_text(format_message("maintenance"))


def get_uptime() -> datetime.timedelta:
    return datetime.timedelta(seconds=time.time() - psutil.boot_time())
