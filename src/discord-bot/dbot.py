import discord
from discord.ext import commands
import asyncio
import os
import re
from pathlib import Path


def load_dotenv_if_exists() -> None:
    env_path = Path(__file__).resolve().parent / ".env"
    if not env_path.exists():
        return

    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


load_dotenv_if_exists()
TOKEN = os.getenv("DISCORD_BOT_TOKEN")

# Config: allowed Discord user IDs and channel IDs for deploy commands.
ALLOWED_USERS = []      # Discord user IDs
ALLOWED_CHANNELS = []   # Discord channel IDs
COMMAND = "bash /home/bgtadmin/deploy.sh"
ERROR_PATTERNS = [
    r"Traceback \(most recent call last\)",
    r"CommandError:",
    r"\bERROR\b",
    r"\bFAILED\b",
    r"DEPLOY FAILED",
]

is_deploying = False

intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(command_prefix="!", intents=intents)


async def run_deploy(channel, user):
    global is_deploying

    if is_deploying:
        await channel.send("Another deploy is already running. Wait until it finishes.")
        return

    is_deploying = True
    await channel.send(f"{user} started deploy.")

    try:
        process = await asyncio.create_subprocess_shell(
            COMMAND,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT
        )

        await channel.send("Deploy started.\n```log start```")

        buffer = ""
        all_output = ""

        while True:
            line = await process.stdout.readline()
            if not line:
                break

            decoded = line.decode()
            buffer += decoded
            all_output += decoded

            if len(buffer) > 1500:
                await channel.send(f"```{buffer}```")
                buffer = ""

        if buffer:
            await channel.send(f"```{buffer}```")

        return_code = await process.wait()

        has_error_in_output = any(
            re.search(pattern, all_output, re.IGNORECASE) for pattern in ERROR_PATTERNS
        )

        if return_code == 0 and not has_error_in_output:
            await channel.send("Deploy finished successfully.")
        else:
            await channel.send(f"Deploy failed (exit code: {return_code})")
            error_lines = [
                ln for ln in all_output.splitlines()
                if any(re.search(pattern, ln, re.IGNORECASE) for pattern in ERROR_PATTERNS)
            ]
            if error_lines:
                tail = "\n".join(error_lines[-12:])[:1800]
                await channel.send(f"```{tail}```")

    except Exception as e:
        await channel.send(f"Exception: {str(e)}")

    finally:
        is_deploying = False


class DeployView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=60)

    @discord.ui.button(label="Deploy", style=discord.ButtonStyle.green)
    async def deploy_button(self, interaction: discord.Interaction, button: discord.ui.Button):

        if interaction.user.id not in ALLOWED_USERS:
            await interaction.response.send_message("Not allowed.", ephemeral=True)
            return

        if interaction.channel.id not in ALLOWED_CHANNELS:
            await interaction.response.send_message("Wrong channel.", ephemeral=True)
            return

        await interaction.response.send_message(
            "Confirm deploy?",
            view=ConfirmView(),
            ephemeral=True
        )


class ConfirmView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=30)

    @discord.ui.button(label="Confirm", style=discord.ButtonStyle.red)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):

        if interaction.user.id not in ALLOWED_USERS:
            await interaction.response.send_message("Not allowed.", ephemeral=True)
            return

        await interaction.response.send_message("Running deploy...", ephemeral=True)

        await run_deploy(interaction.channel, interaction.user)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.gray)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_message("Cancelled.", ephemeral=True)


@bot.command(name="dp", aliases=["deploy"])
async def deploy(ctx):

    if ctx.author.id not in ALLOWED_USERS:
        await ctx.send("Not allowed.")
        return

    if ctx.channel.id not in ALLOWED_CHANNELS:
        await ctx.send("Wrong channel.")
        return

    await ctx.send("Click the button to deploy:", view=DeployView())


if not TOKEN:
    raise RuntimeError("Missing DISCORD_BOT_TOKEN environment variable")

bot.run(TOKEN)
