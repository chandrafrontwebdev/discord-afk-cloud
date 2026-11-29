import asyncio
import logging
import os
import time

from aiohttp import web
import discord
from discord.ext import commands

TOKEN = os.getenv("DISCORD_TOKEN")
RAW_VC_ID = os.getenv("DEFAULT_VC_ID")
COMMAND_PREFIX = os.getenv("COMMAND_PREFIX", "!")
AUTO_JOIN = os.getenv("AUTO_JOIN", "true").lower() == "true"
SELF_MUTE = os.getenv("SELF_MUTE", "true").lower() == "true"
SELF_DEAF = os.getenv("SELF_DEAF", "true").lower() == "true"
PORT = int(os.getenv("PORT", "8080"))

if not TOKEN:
    raise SystemExit("ERROR: DISCORD_TOKEN belum diatur.")
if not RAW_VC_ID or not RAW_VC_ID.isdigit():
    raise SystemExit("ERROR: DEFAULT_VC_ID wajib diisi angka ID voice channel.")

DEFAULT_VC_ID = int(RAW_VC_ID)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("afk-bot")

bot = commands.Bot(command_prefix=COMMAND_PREFIX, self_bot=True)

bot.state = {
    "connected_since": None,
    "target_channel_id": None,
    "manual_leave": False,
    "reconnecting": False,
}


async def start_health_server():
    async def handle_ping(request):
        status = "connected" if bot.state["connected_since"] else "disconnected"
        return web.Response(text=f"OK - {status}")

    app = web.Application()
    app.router.add_get("/", handle_ping)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()
    log.info("Health server aktif di port %s", PORT)


async def join_voice(channel: discord.VoiceChannel) -> bool:
    try:
        existing_vc = channel.guild.voice_client
        if existing_vc:
            await existing_vc.disconnect(force=True)

        log.info("Menghubungkan ke #%s (ID: %s) ...", channel.name, channel.id)
        await channel.connect(reconnect=True)

        await bot.ws.voice_state(
            channel.guild.id, channel.id, self_mute=SELF_MUTE, self_deaf=SELF_DEAF
        )

        bot.state["connected_since"] = time.time()
        bot.state["target_channel_id"] = channel.id
        bot.state["manual_leave"] = False

        log.info("Berhasil masuk #%s (mute=%s, deaf=%s).", channel.name, SELF_MUTE, SELF_DEAF)
        return True

    except Exception as exc:
        log.error("Gagal masuk #%s: %s", channel.name, exc)
        return False


@bot.event
async def on_ready():
    log.info("Login sebagai %s (ID: %s)", bot.user.name, bot.user.id)

    if AUTO_JOIN and not bot.state["manual_leave"]:
        channel = bot.get_channel(DEFAULT_VC_ID)
        if isinstance(channel, discord.VoiceChannel):
            await join_voice(channel)
        else:
            log.error("Voice channel ID %s tidak ditemukan.", DEFAULT_VC_ID)


@bot.event
async def on_voice_state_update(member, before, after):
    if member.id != bot.user.id:
        return

    if before.channel is not None and after.channel is None:
        bot.state["connected_since"] = None

        if bot.state["manual_leave"] or bot.state["reconnecting"]:
            return

        target_id = bot.state["target_channel_id"] or DEFAULT_VC_ID
        channel = bot.get_channel(target_id)
        if isinstance(channel, discord.VoiceChannel):
            bot.state["reconnecting"] = True
            log.warning("Terputus dari voice channel. Reconnect dalam 5 detik...")
            await asyncio.sleep(5)
            await join_voice(channel)
            bot.state["reconnecting"] = False


@bot.command(name="join")
async def cmd_join(ctx, channel_id: int = None):
    target_id = channel_id or DEFAULT_VC_ID
    channel = bot.get_channel(target_id)

    if not isinstance(channel, discord.VoiceChannel):
        log.warning("Channel ID %s tidak valid atau bukan voice channel.", target_id)
        return

    bot.state["manual_leave"] = False
    await join_voice(channel)


@bot.command(name="leave")
async def cmd_leave(ctx):
    bot.state["manual_leave"] = True
    bot.state["target_channel_id"] = None
    bot.state["connected_since"] = None

    if ctx.voice_client:
        await ctx.voice_client.disconnect(force=True)
        log.info("Keluar dari voice channel via perintah.")


@bot.command(name="status")
async def cmd_status(ctx):
    if bot.state["connected_since"]:
        uptime_seconds = int(time.time() - bot.state["connected_since"])
        hours, remainder = divmod(uptime_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)

        channel = bot.get_channel(bot.state["target_channel_id"])
        channel_name = channel.name if channel else "unknown"
        uptime_str = f"{hours:02d}:{minutes:02d}:{seconds:02d}"

        msg = (
            f"```ansi\n"
            f"\x1b[1;32m[Connected]\x1b[0m to "
            f"\x1b[1;34m#{channel_name}\x1b[0m for "
            f"\x1b[1;35m{uptime_str}\x1b[0m\n"
            f"```"
        )
        await ctx.send(msg)
    else:
        msg = (
            f"```ansi\n"
            f"\x1b[1;31m[Disconnected]\x1b[0m — tidak berada di voice channel\n"
            f"```"
        )
        await ctx.send(msg)


async def main():
    await start_health_server()
    async with bot:
        await bot.start(TOKEN)


if __name__ == "__main__":
    log.info("Menjalankan AFK Voice Bot ...")
    asyncio.run(main())
