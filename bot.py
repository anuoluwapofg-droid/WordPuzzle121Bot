import os
import logging
import sys
import random
import json
import sqlite3
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, CallbackQueryHandler
from telegram.error import Conflict

# --- Configuration ---
BOT_TOKEN = os.environ.get("BOT_TOKEN")
if not BOT_TOKEN:
    logging.error("BOT_TOKEN environment variable not set!")
    sys.exit(1)

ADMIN_IDS = []
admin_ids_str = os.environ.get("ADMIN_IDS", "")
if admin_ids_str:
    ADMIN_IDS = [int(x.strip()) for x in admin_ids_str.split(",") if x.strip().isdigit()]

# --- Logging ---
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# --- Database Setup ---
def init_db():
    conn = sqlite3.connect('wordpuzzle_bot.db')
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users
                 (user_id INTEGER PRIMARY KEY,
                  username TEXT,
                  score INTEGER DEFAULT 0,
                  games_played INTEGER DEFAULT 0,
                  games_won INTEGER DEFAULT 0,
                  total_points INTEGER DEFAULT 0)''')
    c.execute('''CREATE TABLE IF NOT EXISTS game_sessions
                 (session_id TEXT PRIMARY KEY,
                  user_id INTEGER,
                  word TEXT,
                  attempts INTEGER DEFAULT 0,
                  max_attempts INTEGER DEFAULT 6,
                  guessed_letters TEXT,
                  status TEXT DEFAULT 'active',
                  start_time TIMESTAMP)''')
    c.execute('''CREATE TABLE IF NOT EXISTS word_stats
                 (word TEXT PRIMARY KEY,
                  times_used INTEGER DEFAULT 0,
                  success_rate REAL DEFAULT 0)''')
    conn.commit()
    conn.close()
    logger.info("Database initialized")

init_db()

# --- Word Lists ---
WORDS = {
    'easy': ['cat', 'dog', 'sun', 'hat', 'cup', 'pen', 'map', 'bed', 'fox', 'owl',
             'star', 'moon', 'tree', 'book', 'fish', 'bird', 'rain', 'snow', 'wind', 'fire',
             'cake', 'milk', 'bread', 'rice', 'meat', 'soup', 'bean', 'corn', 'pear', 'plum'],
    'medium': ['apple', 'happy', 'smile', 'dream', 'cloud', 'green', 'heart', 'light', 'magic', 'ocean',
               'piano', 'queen', 'river', 'stone', 'tiger', 'unity', 'vivid', 'wonder', 'zebra', 'bloom',
               'crisp', 'dance', 'eagle', 'flame', 'grace', 'haven', 'jolly', 'knife', 'lunar', 'mirth'],
    'hard': ['jazz', 'quiz', 'zephyr', 'puzzle', 'oxygen', 'luxury', 'matrix', 'spirit', 'summer', 'winter',
             'crystal', 'forest', 'garden', 'hidden', 'island', 'jungle', 'kernel', 'legend', 'mystic', 'nature',
             'orbit', 'plasma', 'radar', 'solar', 'tunnel', 'velvet', 'whisky', 'xenon', 'youth', 'zenith'],
    'expert': ['jazz', 'pneumonia', 'xylophone', 'ruby', 'crystal', 'diamond', 'emerald', 'puzzle', 'rhythm',
               'elephant', 'giraffe', 'kangaroo', 'penguin', 'squirrel', 'tortoise', 'chimney', 'knight',
               'pneumonia', 'rhythm', 'labyrinth', 'parchment', 'crescent', 'majesty', 'noble', 'queenly']
}

WORD_CATEGORIES = ['easy', 'medium', 'hard', 'expert']

# --- User Statistics Functions ---
def get_user_stats(user_id):
    conn = sqlite3.connect('wordpuzzle_bot.db')
    c = conn.cursor()
    c.execute("SELECT user_id, username, score, games_played, games_won, total_points FROM users WHERE user_id=?", (user_id,))
    row = c.fetchone()
    conn.close()
    if row:
        return {
            'user_id': row[0],
            'username': row[1],
            'score': row[2],
            'games_played': row[3],
            'games_won': row[4],
            'total_points': row[5]
        }
    return None

def update_user_stats(user_id, username, points=0, won=False):
    conn = sqlite3.connect('wordpuzzle_bot.db')
    c = conn.cursor()
    c.execute("INSERT INTO users (user_id, username, score, games_played, games_won, total_points) VALUES (?, ?, ?, ?, ?, ?)",
              (user_id, username, 0, 0, 0, 0))
    c.execute("UPDATE users SET username=?, score=score+?, games_played=games_played+1, total_points=total_points+?",
              (username, points, points))
    if won:
        c.execute("UPDATE users SET games_won=games_won+1 WHERE user_id=?", (user_id,))
    conn.commit()
    conn.close()

def update_word_stats(word, success=False):
    conn = sqlite3.connect('wordpuzzle_bot.db')
    c = conn.cursor()
    c.execute("INSERT INTO word_stats (word, times_used, success_rate) VALUES (?, ?, ?)",
              (word, 0, 0.0))
    c.execute("UPDATE word_stats SET times_used=times_used+1 WHERE word=?", (word,))
    if success:
        c.execute("SELECT times_used, success_rate FROM word_stats WHERE word=?", (word,))
        row = c.fetchone()
        if row:
            times_used = row[0]
            success_rate = ((row[1] * (times_used - 1)) + 1) / times_used
            c.execute("UPDATE word_stats SET success_rate=? WHERE word=?", (success_rate, word))
    conn.commit()
    conn.close()

def save_game_session(session_id, user_id, word, max_attempts=6):
    conn = sqlite3.connect('wordpuzzle_bot.db')
    c = conn.cursor()
    c.execute("INSERT INTO game_sessions (session_id, user_id, word, attempts, max_attempts, guessed_letters, status, start_time) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
              (session_id, user_id, word, 0, max_attempts, '', 'active', datetime.now().isoformat()))
    conn.commit()
    conn.close()

def update_game_session(session_id, attempts=None, guessed_letters=None, status=None):
    conn = sqlite3.connect('wordpuzzle_bot.db')
    c = conn.cursor()
    updates = []
    params = []
    if attempts is not None:
        updates.append("attempts=?")
        params.append(attempts)
    if guessed_letters is not None:
        updates.append("guessed_letters=?")
        params.append(guessed_letters)
    if status is not None:
        updates.append("status=?")
        params.append(status)
    if updates:
        params.append(session_id)
        c.execute(f"UPDATE game_sessions SET {', '.join(updates)} WHERE session_id=?", params)
        conn.commit()
    conn.close()

def get_game_session(session_id):
    conn = sqlite3.connect('wordpuzzle_bot.db')
    c = conn.cursor()
    c.execute("SELECT session_id, user_id, word, attempts, max_attempts, guessed_letters, status FROM game_sessions WHERE session_id=?", (session_id,))
    row = c.fetchone()
    conn.close()
    if row:
        return {
            'session_id': row[0],
            'user_id': row[1],
            'word': row[2],
            'attempts': row[3],
            'max_attempts': row[4],
            'guessed_letters': row[5],
            'status': row[6]
        }
    return None

def get_word_from_category(category):
    words = WORDS.get(category, WORDS['easy'])
    return random.choice(words)

def display_word(word, guessed_letters):
    display = ''
    for letter in word:
        if letter in guessed_letters:
            display += letter + ' '
        else:
            display += '_ '
    return display.strip()

# --- Command Handlers ---
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    user_id = user.id
    username = user.username or user.first_name
    
    # Register user
    stats = get_user_stats(user_id)
    if not stats:
        update_user_stats(user_id, username)
    
    welcome_text = (
        f"🧩 **Word Puzzle Bot**\n\n"
        f"Hi {user.first_name}! Welcome to Word Puzzle!\n\n"
        f"**How to Play:**\n"
        f"• I'll give you a hidden word\n"
        f"• Guess one letter at a time\n"
        f"• You have 6 attempts\n"
        f"• Solve the puzzle to win!\n\n"
        f"**Commands:**\n"
        f"/new - Start a new puzzle\n"
        f"/guess <letter> - Guess a letter\n"
        f"/hint - Get a hint\n"
        f"/stats - View your stats\n"
        f"/leaderboard - Top players\n"
        f"/help - Show this message\n\n"
        f"**Categories:**\n"
        f"/easy - Start easy puzzle\n"
        f"/medium - Start medium puzzle\n"
        f"/hard - Start hard puzzle\n"
        f"/expert - Start expert puzzle\n\n"
        f"Ready to play? Send /new to start!"
    )
    
    await update.message.reply_text(welcome_text, parse_mode='Markdown')

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    help_text = (
        "🧩 **Word Puzzle Help**\n\n"
        "**Commands:**\n"
        "/new - Start a new puzzle\n"
        "/guess <letter> - Guess a letter (e.g., /guess a)\n"
        "/hint - Get a hint\n"
        "/stats - View your statistics\n"
        "/leaderboard - Top players\n"
        "/easy - Easy puzzle\n"
        "/medium - Medium puzzle\n"
        "/hard - Hard puzzle\n"
        "/expert - Expert puzzle\n\n"
        "**Game Rules:**\n"
        "• You have 6 attempts\n"
        "• Each wrong guess costs 1 attempt\n"
        "• Solve the word before running out\n\n"
        "**Scoring:**\n"
        "• Easy: +10 points\n"
        "• Medium: +20 points\n"
        "• Hard: +30 points\n"
        "• Expert: +50 points"
    )
    await update.message.reply_text(help_text, parse_mode='Markdown')

async def new_game(update: Update, context: ContextTypes.DEFAULT_TYPE, category='easy'):
    user_id = update.effective_user.id
    username = update.effective_user.username or update.effective_user.first_name
    
    # Register user
    stats = get_user_stats(user_id)
    if not stats:
        update_user_stats(user_id, username)
    
    # Get word
    word = get_word_from_category(category)
    
    # Create session
    session_id = f"{user_id}_{datetime.now().timestamp()}"
    save_game_session(session_id, user_id, word, max_attempts=6)
    
    # Store in context
    context.user_data['session_id'] = session_id
    context.user_data['category'] = category
    
    # Display puzzle
    guessed = ''
    display = display_word(word, guessed)
    
    score_text = {
        'easy': '10 points',
        'medium': '20 points',
        'hard': '30 points',
        'expert': '50 points'
    }
    
    await update.message.reply_text(
        f"🧩 **New {category.capitalize()} Puzzle!**\n\n"
        f"Word: `{display}`\n\n"
        f"**Hints:** {len(word)} letters\n"
        f"**Attempts:** 0/6\n"
        f"**Reward:** {score_text.get(category, '10 points')}\n\n"
        f"Send `/guess <letter>` to guess a letter!\n"
        f"Example: `/guess a`",
        parse_mode='Markdown'
    )

async def easy_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await new_game(update, context, 'easy')

async def medium_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await new_game(update, context, 'medium')

async def hard_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await new_game(update, context, 'hard')

async def expert_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await new_game(update, context, 'expert')

async def guess_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    username = update.effective_user.username or update.effective_user.first_name
    
    # Check if game is active
    session_id = context.user_data.get('session_id')
    if not session_id:
        await update.message.reply_text("❌ No active game! Start a new puzzle with /new")
        return
    
    session = get_game_session(session_id)
    if not session or session['status'] != 'active':
        await update.message.reply_text("❌ No active game! Start a new puzzle with /new")
        return
    
    # Get guess
    args = context.args
    if not args:
        await update.message.reply_text("❌ Please provide a letter!\nUsage: /guess <letter>")
        return
    
    guess = args[0].lower()
    if len(guess) != 1 or not guess.isalpha():
        await update.message.reply_text("❌ Please guess a single letter (a-z)!")
        return
    
    word = session['word']
    guessed_letters = session['guessed_letters']
    attempts = session['attempts']
    max_attempts = session['max_attempts']
    
    # Check if letter already guessed
    if guess in guessed_letters:
        await update.message.reply_text(f"ℹ️ You already guessed '{guess}'")
        return
    
    # Check if letter is in word
    guessed_letters += guess
    attempts += 1
    
    # Update session
    update_game_session(session_id, attempts=attempts, guessed_letters=guessed_letters)
    
    # Check win/loss
    display = display_word(word, guessed_letters)
    is_won = '_' not in display
    is_lost = attempts >= max_attempts
    
    category = context.user_data.get('category', 'easy')
    points_map = {'easy': 10, 'medium': 20, 'hard': 30, 'expert': 50}
    points = points_map.get(category, 10)
    
    if guess in word:
        if is_won:
            # Player won
            update_game_session(session_id, status='won')
            update_user_stats(user_id, username, points=points, won=True)
            update_word_stats(word, success=True)
            
            await update.message.reply_text(
                f"🎉 **Congratulations! You solved it!**\n\n"
                f"Word: `{word}`\n"
                f"Attempts: {attempts}/{max_attempts}\n"
                f"Points Earned: +{points}\n\n"
                f"Start a new puzzle with /new",
                parse_mode='Markdown'
            )
            context.user_data.pop('session_id', None)
        else:
            # Still playing
            await update.message.reply_text(
                f"✅ Good guess! '{guess}' is in the word!\n\n"
                f"Word: `{display}`\n"
                f"Attempts: {attempts}/{max_attempts}\n"
                f"Guessed: {', '.join(sorted(guessed_letters)) if guessed_letters else 'None'}\n\n"
                f"Send `/guess <letter>` to continue!",
                parse_mode='Markdown'
            )
    else:
        if is_lost:
            # Player lost
            update_game_session(session_id, status='lost')
            update_word_stats(word, success=False)
            
            await update.message.reply_text(
                f"😢 **Game Over!**\n\n"
                f"The word was: `{word}`\n"
                f"Attempts: {attempts}/{max_attempts}\n\n"
                f"Better luck next time!\n"
                f"Start a new puzzle with /new",
                parse_mode='Markdown'
            )
            context.user_data.pop('session_id', None)
        else:
            # Still playing
            remaining = max_attempts - attempts
            await update.message.reply_text(
                f"❌ '{guess}' is not in the word!\n\n"
                f"Word: `{display}`\n"
                f"Attempts: {attempts}/{max_attempts}\n"
                f"Remaining: {remaining}\n"
                f"Guessed: {', '.join(sorted(guessed_letters)) if guessed_letters else 'None'}\n\n"
                f"Send `/guess <letter>` to continue!",
                parse_mode='Markdown'
            )

async def hint_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Check if game is active
    session_id = context.user_data.get('session_id')
    if not session_id:
        await update.message.reply_text("❌ No active game! Start a new puzzle with /new")
        return
    
    session = get_game_session(session_id)
    if not session or session['status'] != 'active':
        await update.message.reply_text("❌ No active game! Start a new puzzle with /new")
        return
    
    word = session['word']
    guessed_letters = session['guessed_letters']
    
    # Find an unguessed letter
    unguessed = [letter for letter in word if letter not in guessed_letters]
    if unguessed:
        hint_letter = unguessed[0]
        await update.message.reply_text(
            f"💡 **Hint:**\n\n"
            f"The word contains the letter: `{hint_letter.upper()}`\n"
            f"Try guessing it!",
            parse_mode='Markdown'
        )
    else:
        # All letters guessed but not won yet (shouldn't happen)
        await update.message.reply_text("🤔 All letters have been guessed! Try solving it!")

async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    username = update.effective_user.username or update.effective_user.first_name
    
    stats = get_user_stats(user_id)
    if not stats:
        await update.message.reply_text("❌ No stats found! Play some games first.")
        return
    
    win_rate = (stats['games_won'] / stats['games_played'] * 100) if stats['games_played'] > 0 else 0
    
    stats_text = (
        f"📊 **Your Statistics**\n\n"
        f"Username: {username}\n"
        f"Score: {stats['score']} points\n"
        f"Games Played: {stats['games_played']}\n"
        f"Games Won: {stats['games_won']}\n"
        f"Win Rate: {win_rate:.1f}%\n"
        f"Total Points: {stats['total_points']}\n\n"
        f"Keep playing to improve!"
    )
    
    await update.message.reply_text(stats_text, parse_mode='Markdown')

async def leaderboard_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    conn = sqlite3.connect('wordpuzzle_bot.db')
    c = conn.cursor()
    c.execute("SELECT username, score, games_played, games_won FROM users ORDER BY score DESC LIMIT 10")
    rows = c.fetchall()
    conn.close()
    
    if not rows:
        await update.message.reply_text("📭 No players yet! Be the first to play!")
        return
    
    leaderboard = "🏆 **Leaderboard**\n\n"
    for i, row in enumerate(rows, 1):
        medal = "🥇" if i == 1 else "🥈" if i == 2 else "🥉" if i == 3 else f"{i}."
        leaderboard += f"{medal} {row[0]} - {row[1]} points ({row[2]} games, {row[3]} wins)\n"
    
    await update.message.reply_text(leaderboard, parse_mode='Markdown')

async def cancel_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    session_id = context.user_data.get('session_id')
    if session_id:
        update_game_session(session_id, status='cancelled')
        context.user_data.pop('session_id', None)
        await update.message.reply_text("❌ Game cancelled! Start a new puzzle with /new")
    else:
        await update.message.reply_text("ℹ️ No active game to cancel!")

# --- Message Handler ---
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle plain text messages."""
    if not update.message.text:
        return
    
    text = update.message.text.lower().strip()
    
    # Check if user is trying to guess without command
    if len(text) == 1 and text.isalpha():
        # Automatically guess
        await guess_command(update, context)
        return
    
    await update.message.reply_text(
        "❌ I didn't understand that!\n\n"
        "Use these commands:\n"
        "/new - Start a new puzzle\n"
        "/guess <letter> - Guess a letter\n"
        "/help - Show all commands"
    )

# --- Error Handler ---
async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.error(f"Error: {context.error}")
    
    if isinstance(context.error, Conflict):
        logger.warning("Conflict error - another instance running")
    elif update and hasattr(update, 'message') and update.message:
        await update.message.reply_text("❌ An error occurred. Please try again.")

# --- Main Function ---
def main():
    logger.info("🧩 Starting Word Puzzle Bot...")
    
    application = Application.builder().token(BOT_TOKEN).build()
    
    # Command handlers
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("new", easy_command))
    application.add_handler(CommandHandler("easy", easy_command))
    application.add_handler(CommandHandler("medium", medium_command))
    application.add_handler(CommandHandler("hard", hard_command))
    application.add_handler(CommandHandler("expert", expert_command))
    application.add_handler(CommandHandler("guess", guess_command))
    application.add_handler(CommandHandler("hint", hint_command))
    application.add_handler(CommandHandler("stats", stats_command))
    application.add_handler(CommandHandler("leaderboard", leaderboard_command))
    application.add_handler(CommandHandler("cancel", cancel_command))
    
    # Message handler
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    # Error handler
    application.add_error_handler(error_handler)
    
    logger.info("✅ Bot is ready!")
    
    application.bot.delete_webhook()
    
    try:
        application.run_polling(
            allowed_updates=Update.ALL_TYPES,
            drop_pending_updates=True
        )
    except Conflict as e:
        logger.error(f"Conflict error: {e}")
    except Exception as e:
        logger.error(f"Fatal error: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
