# -*- coding: utf-8 -*-
"""
بوت سيرفر زاويتنا
- مسابقات معلومات عامة عربية بأزرار (أ ب ج د) + نقاط وبونص سرعة
- لعبة كاندي بوم الجماعية بالأدوار (مطابقة حلوى + باور-أبس)
- لوحة متصدرين موحّدة محفوظة للعبتين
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

# ===================== إعدادات كاندي بوم =====================
CANDIES = ["🍎", "🍋", "🍇", "🍊", "🍓"]   # أنواع الحلوى
GRID_ROWS = 4                              # صفوف اللوحة
GRID_COLS = 5                              # أعمدة اللوحة
TURNS_EACH = 8                             # عدد أدوار كل لاعب
MAX_PLAYERS = 4                            # أقصى عدد لاعبين
START_ROCKETS = 2                          # رصيد الصواريخ لكل لاعب
START_DISCOS = 1                           # رصيد كرات الديسكو
START_BOMBS = 2                            # رصيد القنابل
# معامل تحويل نقاط كاندي بوم للوحة الموحّدة (1 = النقاط كاملة)
CANDY_SCORE_SCALE = float(os.environ.get("CANDY_SCORE_SCALE", "1"))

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

# ===================== أزرار السؤال (المسابقة) =====================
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


# ===================== منطق كاندي بوم =====================
class Player:
    def __init__(self, uid, name):
        self.id = uid
        self.name = name
        self.score = 0
        self.rockets = START_ROCKETS
        self.discos = START_DISCOS
        self.bombs = START_BOMBS


class CandyGame:
    """منطق اللعبة الجماعية بالأدوار."""

    def __init__(self, players):
        self.players = players
        self.current = 0
        self.turns_left = TURNS_EACH * len(players)
        self.grid = [[random.choice(CANDIES) for _ in range(GRID_COLS)]
                     for _ in range(GRID_ROWS)]
        self.selected = None
        self.mode = "swap"   # swap | rocket_h | rocket_v | disco | bomb
        self._clear_initial_matches()

    @property
    def player(self):
        return self.players[self.current]

    def _find_matches(self):
        matched = set()
        for r in range(GRID_ROWS):
            for c in range(GRID_COLS - 2):
                a = self.grid[r][c]
                if a is not None and a == self.grid[r][c + 1] == self.grid[r][c + 2]:
                    matched.update({(r, c), (r, c + 1), (r, c + 2)})
        for c in range(GRID_COLS):
            for r in range(GRID_ROWS - 2):
                a = self.grid[r][c]
                if a is not None and a == self.grid[r + 1][c] == self.grid[r + 2][c]:
                    matched.update({(r, c), (r + 1, c), (r + 2, c)})
        return matched

    def _collapse(self, cells):
        for (r, c) in cells:
            self.grid[r][c] = None
        for c in range(GRID_COLS):
            col = [self.grid[r][c] for r in range(GRID_ROWS) if self.grid[r][c] is not None]
            missing = GRID_ROWS - len(col)
            new_col = [random.choice(CANDIES) for _ in range(missing)] + col
            for r in range(GRID_ROWS):
                self.grid[r][c] = new_col[r]

    def _clear_initial_matches(self):
        while self._find_matches():
            self._collapse(self._find_matches())

    def resolve(self):
        combo = 0
        for _ in range(100):
            matched = self._find_matches()
            if not matched:
                break
            combo += 1
            self.player.score += len(matched) * 10 * combo
            self._collapse(matched)

    def next_turn(self):
        self.turns_left -= 1
        self.current = (self.current + 1) % len(self.players)
        self.selected = None
        self.mode = "swap"

    def do_swap(self, r1, c1, r2, c2):
        if not (0 <= r2 < GRID_ROWS and 0 <= c2 < GRID_COLS):
            return False
        if abs(r1 - r2) + abs(c1 - c2) != 1:
            return False
        self.grid[r1][c1], self.grid[r2][c2] = self.grid[r2][c2], self.grid[r1][c1]
        if not self._find_matches():
            self.grid[r1][c1], self.grid[r2][c2] = self.grid[r2][c2], self.grid[r1][c1]
            return False
        self.resolve()
        return True

    def _clear_cells(self, cells):
        cells = {(r, c) for (r, c) in cells
                 if 0 <= r < GRID_ROWS and 0 <= c < GRID_COLS}
        self.player.score += len(cells) * 10
        self._collapse(cells)
        self.resolve()

    def use_rocket(self, r, c, horizontal):
        if self.player.rockets <= 0:
            return False
        self.player.rockets -= 1
        if horizontal:
            cells = {(r, cc) for cc in range(GRID_COLS)}
        else:
            cells = {(rr, c) for rr in range(GRID_ROWS)}
        self._clear_cells(cells)
        return True

    def use_disco(self, r, c):
        if self.player.discos <= 0:
            return False
        target = self.grid[r][c]
        self.player.discos -= 1
        cells = {(rr, cc) for rr in range(GRID_ROWS) for cc in range(GRID_COLS)
                 if self.grid[rr][cc] == target}
        self._clear_cells(cells)
        return True

    def use_bomb(self, r, c):
        if self.player.bombs <= 0:
            return False
        self.player.bombs -= 1
        cells = {(r + dr, c + dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1)}
        self._clear_cells(cells)
        return True


HINTS = {
    "swap": "بدّلي حلوتين متجاورتين 💥",
    "rocket_h": "اختاري حلوى لتفجير صفها الأفقي ↔️",
    "rocket_v": "اختاري حلوى لتفجير عمودها ↕️",
    "disco": "اختاري نوع حلوى لتفجيره كامل 🪩",
    "bomb": "اختاري مكان القنبلة (تفجّر 3×3) 💣",
}


class CandyButton(discord.ui.Button):
    def __init__(self, row, col, emoji):
        super().__init__(emoji=emoji, style=discord.ButtonStyle.secondary, row=row)
        self.r = row
        self.c = col

    async def callback(self, interaction):
        await self.view.handle_click(interaction, self.r, self.c)


class PowerButton(discord.ui.Button):
    def __init__(self, mode, label, emoji, style):
        super().__init__(label=label, emoji=emoji, style=style, row=GRID_ROWS)
        self.mode = mode

    async def callback(self, interaction):
        view = self.view
        g = view.game
        if interaction.user.id != g.player.id:
            await interaction.response.send_message("مو دورك 😅 انتظري دورك.", ephemeral=True)
            return
        if self.mode == "cancel":
            g.mode = "swap"
            g.selected = None
        else:
            need = {"rocket_h": "rockets", "rocket_v": "rockets",
                    "disco": "discos", "bomb": "bombs"}[self.mode]
            if getattr(g.player, need) <= 0:
                await interaction.response.send_message("ما عندك رصيد من هذي الحركة 🚫", ephemeral=True)
                return
            g.mode = self.mode
            g.selected = None
        view.build()
        await interaction.response.edit_message(content=view.render(), view=view)


class CandyView(discord.ui.View):
    def __init__(self, game, guild_id=None):
        super().__init__(timeout=900)
        self.game = game
        self.guild_id = guild_id
        self.recorded = False
        self.build()

    def build(self):
        self.clear_items()
        for r in range(GRID_ROWS):
            for c in range(GRID_COLS):
                btn = CandyButton(r, c, self.game.grid[r][c])
                if self.game.mode == "swap" and self.game.selected == (r, c):
                    btn.style = discord.ButtonStyle.primary
                self.add_item(btn)
        self.add_item(PowerButton("rocket_h", "أفقي", "↔️", discord.ButtonStyle.primary))
        self.add_item(PowerButton("rocket_v", "عمودي", "↕️", discord.ButtonStyle.primary))
        self.add_item(PowerButton("disco", "ديسكو", "🪩", discord.ButtonStyle.primary))
        self.add_item(PowerButton("bomb", "قنبلة", "💣", discord.ButtonStyle.primary))
        self.add_item(PowerButton("cancel", "إلغاء", "❌", discord.ButtonStyle.secondary))

    def render(self):
        g = self.game
        if g.turns_left <= 0:
            ranking = sorted(g.players, key=lambda p: -p.score)
            lines = "\n".join(f"{i+1}. **{p.name}** — {p.score} نقطة"
                              for i, p in enumerate(ranking))
            return f"🏁 **خلصت اللعبة!**\n\n{lines}\n\n🏆 الفائز: **{ranking[0].name}**"
        p = g.player
        scores = "  |  ".join(f"{pl.name}: {pl.score}" for pl in g.players)
        inv = f"🚀×{p.rockets}   🪩×{p.discos}   💣×{p.bombs}"
        return (f"🍬 **كاندي بوم** 🍬\n"
                f"النقاط — {scores}\n"
                f"الأدوار المتبقية: **{g.turns_left}**\n"
                f"دور: **{p.name}**\n"
                f"رصيدك: {inv}\n\n"
                f"{HINTS[g.mode]}")

    async def handle_click(self, interaction, r, c):
        g = self.game
        if interaction.user.id != g.player.id:
            await interaction.response.send_message("مو دورك 😅 انتظري دورك.", ephemeral=True)
            return

        acted = False
        if g.mode == "swap":
            if g.selected is None:
                g.selected = (r, c)
            elif g.selected == (r, c):
                g.selected = None
            else:
                sr, sc = g.selected
                acted = g.do_swap(sr, sc, r, c)
                g.selected = None
        elif g.mode == "rocket_h":
            acted = g.use_rocket(r, c, True)
        elif g.mode == "rocket_v":
            acted = g.use_rocket(r, c, False)
        elif g.mode == "disco":
            acted = g.use_disco(r, c)
        elif g.mode == "bomb":
            acted = g.use_bomb(r, c)

        if acted:
            g.next_turn()

        self.build()
        if g.turns_left <= 0:
            for item in self.children:
                item.disabled = True
            if not self.recorded:
                self.recorded = True
                for pl in g.players:
                    pts = round(pl.score * CANDY_SCORE_SCALE)
                    if pts > 0:
                        add_points(self.guild_id, pl.id, pl.name, pts)
        await interaction.response.edit_message(content=self.render(), view=self)


class Lobby(discord.ui.View):
    def __init__(self, host):
        super().__init__(timeout=300)
        self.host_id = host.id
        self.players = [Player(host.id, host.display_name)]
        self.started = False

    def render(self):
        names = "\n".join(f"• {p.name}" for p in self.players)
        return ("🍬 **كاندي بوم — غرفة اللعب** 🍬\n"
                f"اللاعبون ({len(self.players)}/{MAX_PLAYERS}):\n{names}\n\n"
                "اضغطوا «انضم» للدخول، والمضيف يضغط «ابدأ».")

    @discord.ui.button(label="انضم", emoji="🙋", style=discord.ButtonStyle.primary)
    async def join(self, interaction, button):
        if any(p.id == interaction.user.id for p in self.players):
            await interaction.response.send_message("أنت داخل أصلاً ✅", ephemeral=True)
            return
        if len(self.players) >= MAX_PLAYERS:
            await interaction.response.send_message("الغرفة ممتلئة (4 لاعبين) 🚫", ephemeral=True)
            return
        self.players.append(Player(interaction.user.id, interaction.user.display_name))
        await interaction.response.edit_message(content=self.render(), view=self)

    @discord.ui.button(label="انسحاب", emoji="🚪", style=discord.ButtonStyle.secondary)
    async def leave(self, interaction, button):
        if interaction.user.id == self.host_id:
            await interaction.response.send_message("المضيف ما يقدر ينسحب.", ephemeral=True)
            return
        self.players = [p for p in self.players if p.id != interaction.user.id]
        await interaction.response.edit_message(content=self.render(), view=self)

    @discord.ui.button(label="ابدأ", emoji="▶️", style=discord.ButtonStyle.success)
    async def start(self, interaction, button):
        if interaction.user.id != self.host_id:
            await interaction.response.send_message("المضيف بس يقدر يبدأ اللعبة.", ephemeral=True)
            return
        if self.started:
            await interaction.response.defer()
            return
        self.started = True
        view = CandyView(CandyGame(self.players), interaction.guild_id)
        await interaction.response.edit_message(content=view.render(), view=view)


# ===================== إعداد البوت =====================
intents = discord.Intents.default()
intents.message_content = True
bot = commands.Bot(command_prefix=PREFIX, intents=intents, help_command=None)

active_channels = set()  # القنوات اللي فيها مسابقة شغالة


@bot.event
async def on_ready():
    print(f"✅ تم تسجيل الدخول كـ {bot.user} | عدد الأسئلة: {len(QUESTIONS)}")
    await bot.change_presence(activity=discord.Game(name=f"{PREFIX}مساعدة"))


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


@bot.command(name="كاندي", aliases=["candy"])
async def cmd_candy(ctx):
    if ctx.guild is None:
        await ctx.send("اللعبة تشتغل داخل السيرفرات فقط 🙏")
        return
    lobby = Lobby(ctx.author)
    await ctx.send(content=lobby.render(), view=lobby)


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
    e = discord.Embed(title="📋 أوامر بوت زاويتنا", color=C_QUESTION)
    e.add_field(name=f"{PREFIX}مسابقة", value="ابدأ جولة أسئلة معلومات عامة", inline=False)
    e.add_field(name=f"{PREFIX}كاندي", value="افتح غرفة لعبة كاندي بوم (1–4 لاعبين)", inline=False)
    e.add_field(name=f"{PREFIX}نقاطي", value="اعرف نقاطك وترتيبك", inline=False)
    e.add_field(name=f"{PREFIX}المتصدرين", value="لوحة أعلى 10 لاعبين", inline=False)
    e.add_field(name=f"{PREFIX}مساعدة", value="عرض هذي القائمة", inline=False)
    e.add_field(
        name="🍬 كاندي بوم — الحركات الخاصة",
        value="↔️ صاروخ أفقي / ↕️ صاروخ عمودي يفجّر صف أو عمود\n"
              "🪩 كرة ديسكو تفجّر نوع الحلوى المختار كامل\n"
              "💣 قنبلة تفجّر مربع 3×3",
        inline=False,
    )
    await ctx.send(embed=e)


bot.run(TOKEN)
