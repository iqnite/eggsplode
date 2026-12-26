"""
Contains informational and help views.
"""

import datetime
import time
from typing import TYPE_CHECKING

import discord
import psutil

from eggsplode import database
from eggsplode.strings import app_info, format_message, replace_emojis

if TYPE_CHECKING:
    from eggsplode.commands import EggsplodeApp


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
                emoji="⬆️",
            )
        ).add_item(
            discord.ui.Button(
                label=format_message("link_support_label"),
                url=format_message("link_support_url"),
                emoji="♥️",
            )
        )


def get_uptime() -> datetime.timedelta:
    return datetime.timedelta(seconds=time.time() - psutil.boot_time())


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
                emoji="🎉",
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


class HelpView(discord.ui.DesignerView):
    def __init__(self):
        super().__init__(timeout=None)
        self.help_text = discord.ui.TextDisplay(format_message("help0"))
        self.button_row = InfoLinkRow()
        self.add_item(self.help_text).add_item(self.button_row)
