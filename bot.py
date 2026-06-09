# -*- coding: utf-8 -*-
"""
بوت مسابقات لسيرفر زاويتنا
- أسئلة معلومات عامة عربية بأزرار (أ ب ج د)
- نقاط + بونص سرعة
- لوحة متصدرين محفوظة
"""

import os
import json
import random
import asyncio
from datetime import datetime

import discord
from discord.ext import commands

# ===================== الإعدادات (من متغيرات Railway) =====================
TOKEN = os.environ["DISCORD_TOKEN"]                       # توكن البوت (إلزامي)
PREFIX = os.environ.get("PREFIX", "@")                    # بادئة الأوامر
QUESTIONS_PER_GAME = int(os.environ.get("QUESTIONS_PER_GAME", "5"))  # عدد الأسئلة بالجولة
ANSWER_SECONDS = int(os.environ.get("ANSWER_SECONDS", "20"))         # مهلة كل سؤال (ثواني)
DATA_DIR = os.environ.get("DATA_DIR", ".")                # مكان حفظ لوحة المتصدرين

LEADERBOARD_FILE = os.path.join(DATA_DIR, "leaderboard.json")
LETTERS = ["أ", "ب", "ج", "د"]

# ألوان
C_QUESTION = 0x5865F2
C_CORRECT = 0x57F287
C_BOARD = 0xFEE75C

# ===================== تحميل الأسئلة =====================
with open("questions.json", "r", encoding="utf-8") as f:
    QUESTIONS = json.load(f)

# ===================== لوحة المتصدرين =====================
# الشكل: { "guild_id": { "user_id": {"name": "...", "points": 0} } }
def load_board():
    try:
        with open(LEADERBOARD_FILE, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}

def save_board(board):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = LEADERBOARD_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(board, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, LEADERBOARD_FILE)

board = load_board()

def add_points(guild_id, user_id, name, points):
    g = board.setdefault(str(guild_id), {})
    u = g.setdefault(str(user_id), {"name": name, "points": 0})
    u["name"] = name
    u["points"] += points
    save_board(board)

# ===================== أزرار السؤال =====================
class AnswerButton(discord.ui.Button):
    def __init__(self, label, index):
        super().__init__(label=label, style=discord.ButtonStyle.primary)
        self.index = index

    async def callback(self, interaction: discord.Interaction):
        view: "QuestionView" = self.view
        uid = interaction.user.id
        if uid in view.answers:
            await interaction.response.send_message("جاوبت على هالسؤال من قبل ✋", ephemeral=True)
            return
        view.answers[uid] = (self.index, datetime.utcnow())
        view.names[uid] = interaction.user.display_name
        await interaction.response.send_message("تم تسجيل جوابك ✅", ephemeral=True)


class QuestionView(discord.ui.View):
    def __init__(self, options, correct_index, timeout):
        super().__init__(timeout=timeout)
        self.correct_index = correct_index
        self.answers = {}   # uid -> (choice_index, timestamp)
        self.names = {}     # uid -> display_name
        self.start = datetime.utcnow()
        for i in range(len(options)):
            self.add_item(AnswerButton(LETTERS[i], i))


# ===================== إعداد البوت =====================
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix=PREFIX, intents=intents, help_command=None)

active_channels = set()  # القنوات اللي فيها مسابقة شغالة


@bot.event
async def on_ready():
    print(f"✅ تم تسجيل الدخول كـ {bot.user} | عدد الأسئلة: {len(QUESTIONS)}")
    await bot.change_presence(activity=discord.Game(name=f"{PREFIX}مسابقة"))


# ===================== تشغيل جولة مسابقة =====================
async def run_game(ctx):
    if ctx.guild is None:
        await ctx.send("المسابقة تشتغل داخل السيرفرات فقط 🙏")
        return

    channel_id = ctx.channel.id
    if channel_id in active_channels:
        await ctx.send("فيه مسابقة شغالة بهالقناة حالياً 🎮 خلّوها تخلص الأول.")
        return

    active_channels.add(channel_id)
    try:
        count = min(QUESTIONS_PER_GAME, len(QUESTIONS))
        questions = random.sample(QUESTIONS, count)
        session_points = {}  # uid -> نقاط هالجولة
        session_names = {}

        await ctx.send(
            embed=discord.Embed(
                title="🎮 بدأت المسابقة!",
                description=f"عدد الأسئلة: **{count}**\nمهلة كل سؤال: **{ANSWER_SECONDS}** ثانية\nاضغطوا الزر الصح بأسرع وقت — كل ما كنت أسرع، نقاطك أكثر 🔥",
                color=C_QUESTION,
            )
        )
        await asyncio.sleep(2)

        for n, q in enumerate(questions, start=1):
            options = q["options"]
            correct = q["correct"]
            opts_text = "\n".join(f"**{LETTERS[i]})** {opt}" for i, opt in enumerate(options))

            embed = discord.Embed(
                title=f"❓ السؤال {n} من {count}",
                description=f"{q['question']}\n\n{opts_text}",
                color=C_QUESTION,
            )
            embed.set_footer(text=f"التصنيف: {q.get('category', 'عام')} • عندك {ANSWER_SECONDS} ثانية")

            view = QuestionView(options, correct, ANSWER_SECONDS)
            msg = await ctx.send(embed=embed, view=view)

            await view.wait()  # ينتظر لين تخلص المهلة

            # تعطيل الأزرار بعد انتهاء الوقت
            for item in view.children:
                item.disabled = True
            try:
                await msg.edit(view=view)
            except discord.HTTPException:
                pass

            # حساب النقاط
            correct_lines = []
            for uid, (choice, ts) in view.answers.items():
                if choice == correct:
                    elapsed = (ts - view.start).total_seconds()
                    remaining = max(0, ANSWER_SECONDS - elapsed)
                    bonus = round(5 * remaining / ANSWER_SECONDS)
                    pts = 10 + bonus
                    session_points[uid] = session_points.get(uid, 0) + pts
                    session_names[uid] = view.names.get(uid, "لاعب")
                    correct_lines.append((uid, pts))

            # ترتيب من جاب أعلى نقاط بالسؤال
            correct_lines.sort(key=lambda x: x[1], reverse=True)

            reveal = discord.Embed(
                title="✅ الإجابة الصحيحة",
                description=f"**{LETTERS[correct]}) {options[correct]}**",
                color=C_CORRECT,
            )
            if correct_lines:
                lines = "\n".join(f"<@{uid}> +{pts}" for uid, pts in correct_lines)
                reveal.add_field(name="جاوبوا صح 🎉", value=lines, inline=False)
            else:
                reveal.add_field(name="محّد جاوب صح 😅", value="حظ أوفر بالسؤال الجاي!", inline=False)
            await ctx.send(embed=reveal)

            await asyncio.sleep(3)

        # نهاية الجولة: حفظ النقاط + عرض النتيجة
        if session_points:
            for uid, pts in session_points.items():
                add_points(ctx.guild.id, uid, session_names.get(uid, "لاعب"), pts)

            ranked = sorted(session_points.items(), key=lambda x: x[1], reverse=True)
            medals = ["🥇", "🥈", "🥉"]
            result_lines = []
            for i, (uid, pts) in enumerate(ranked):
                prefix = medals[i] if i < 3 else f"{i+1}."
                result_lines.append(f"{prefix} <@{uid}> — **{pts}** نقطة")
            desc = "\n".join(result_lines)
        else:
            desc = "محّد جمع نقاط هالجولة 😅 جرّبوا مرة ثانية!"

        await ctx.send(
            embed=discord.Embed(
                title="🏁 خلصت المسابقة — نتائج هالجولة",
                description=desc,
                color=C_BOARD,
            ).set_footer(text=f"شوف ترتيبك العام: {PREFIX}المتصدرين")
        )
    finally:
        active_channels.discard(channel_id)


# ===================== الأوامر =====================
@bot.command(name="مسابقة", aliases=["كويز", "بداية", "quiz"])
async def cmd_quiz(ctx):
    await run_game(ctx)


@bot.command(name="نقاطي", aliases=["points", "نقاط"])
async def cmd_points(ctx):
    if ctx.guild is None:
        await ctx.send("الأمر يشتغل داخل السيرفرات فقط 🙏")
        return
    g = board.get(str(ctx.guild.id), {})
    me = g.get(str(ctx.author.id))
    if not me:
        await ctx.send("لسا ما عندك نقاط 🙃 شارك بالمسابقة بـ "
                       f"`{PREFIX}مسابقة`")
        return
    # حساب الترتيب
    ranked = sorted(g.items(), key=lambda x: x[1]["points"], reverse=True)
    rank = next((i + 1 for i, (uid, _) in enumerate(ranked) if uid == str(ctx.author.id)), None)
    await ctx.send(
        embed=discord.Embed(
            title="⭐ نقاطك",
            description=f"عندك **{me['points']}** نقطة\nترتيبك: **{rank}** من {len(ranked)}",
            color=C_BOARD,
        )
    )


@bot.command(name="المتصدرين", aliases=["لوحة", "leaderboard", "top"])
async def cmd_board(ctx):
    if ctx.guild is None:
        await ctx.send("الأمر يشتغل داخل السيرفرات فقط 🙏")
        return
    g = board.get(str(ctx.guild.id), {})
    if not g:
        await ctx.send("لوحة المتصدرين فاضية 🗒️ ابدأوا مسابقة بـ "
                       f"`{PREFIX}مسابقة`")
        return
    ranked = sorted(g.items(), key=lambda x: x[1]["points"], reverse=True)[:10]
    medals = ["🥇", "🥈", "🥉"]
    lines = []
    for i, (uid, data) in enumerate(ranked):
        prefix = medals[i] if i < 3 else f"**{i+1}.**"
        lines.append(f"{prefix} <@{uid}> — **{data['points']}** نقطة")
    await ctx.send(
        embed=discord.Embed(
            title="🏆 لوحة المتصدرين",
            description="\n".join(lines),
            color=C_BOARD,
        )
    )


@bot.command(name="مساعدة", aliases=["help", "اوامر", "أوامر"])
async def cmd_help(ctx):
    e = discord.Embed(title="📋 أوامر بوت المسابقات", color=C_QUESTION)
    e.add_field(name=f"{PREFIX}مسابقة", value="ابدأ جولة أسئلة جديدة", inline=False)
    e.add_field(name=f"{PREFIX}نقاطي", value="اعرف نقاطك وترتيبك", inline=False)
    e.add_field(name=f"{PREFIX}المتصدرين", value="لوحة أعلى 10 لاعبين", inline=False)
    e.add_field(name=f"{PREFIX}مساعدة", value="عرض هذي القائمة", inline=False)
    await ctx.send(embed=e)


bot.run(TOKEN)
