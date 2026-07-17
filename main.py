import nest_asyncio
nest_asyncio.apply()

import logging
import asyncio
import os
import datetime
import re
from aiohttp import web
import psycopg2
from psycopg2.extras import RealDictCursor
from telethon import TelegramClient, events
from dotenv import load_dotenv
from groq import Groq

logging.basicConfig(level=logging.INFO)

# Load variables from .env file
load_dotenv()

# Telegram credentials
api_id = int(os.getenv("API_ID"))
api_hash = os.getenv("API_HASH")
bot_token = os.getenv("BOT_TOKEN")

# Groq configuration
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = os.getenv("MODEL", "llama-3.3-70b-versatile")
groq_client = Groq(api_key=GROQ_API_KEY)

# PostgreSQL configuration
DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "port": os.getenv("DB_PORT", "8000"),
    "dbname": os.getenv("DB_NAME", "telegram_bot_db"),
    "user": os.getenv("DB_USER", "postgres"),
    "password": os.getenv("DB_PASSWORD", ""),
    "sslmode": os.getenv("DB_SSLMODE", "prefer"),
}

# Create telegram client
client = TelegramClient('bot', api_id, api_hash)


# ─────────────────────────────────────────────
# DATABASE HELPERS
# ─────────────────────────────────────────────

def get_connection():
    """Get a new PostgreSQL connection"""
    return psycopg2.connect(**DB_CONFIG)


def init_database():
    """Initialize PostgreSQL database and create tables"""
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS chat_history (
            id SERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL,
            username TEXT,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,
            language TEXT DEFAULT 'english',
            message_type TEXT DEFAULT 'text',
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS image_requests (
            id SERIAL PRIMARY KEY,
            user_id BIGINT NOT NULL,
            username TEXT,
            prompt TEXT NOT NULL,
            file_path TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS registered_users (
            id SERIAL PRIMARY KEY,
            user_id BIGINT UNIQUE NOT NULL,
            username TEXT,
            display_name TEXT NOT NULL,
            registration_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_active BOOLEAN DEFAULT TRUE
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS forwarded_messages (
            id SERIAL PRIMARY KEY,
            from_user_id BIGINT NOT NULL,
            to_user_id BIGINT NOT NULL,
            message_content TEXT NOT NULL,
            delivery_status TEXT DEFAULT 'sent',
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS pending_replies (
            id SERIAL PRIMARY KEY,
            replier_user_id BIGINT NOT NULL,
            original_sender_id BIGINT NOT NULL,
            original_message TEXT NOT NULL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS friendships (
            id SERIAL PRIMARY KEY,
            user1_id BIGINT NOT NULL,
            user2_id BIGINT NOT NULL,
            weight INTEGER DEFAULT 1,
            last_interaction TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user1_id, user2_id)
        )
    ''')

    conn.commit()
    cursor.close()
    conn.close()
    logging.info("PostgreSQL database initialized successfully")


def save_chat_history(user_id, username, question, answer, message_type="text", language="english"):
    """Save question and answer to database"""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO chat_history (user_id, username, question, answer, message_type, language)
            VALUES (%s, %s, %s, %s, %s, %s)
        ''', (user_id, username, question, answer, message_type, language))
        conn.commit()
        cursor.close()
        conn.close()
        logging.info(f"Chat history saved for user {user_id}")
    except Exception as e:
        logging.error(f"Error saving chat history: {e}")


def get_user_chat_history(user_id, limit=10):
    """Get recent chat history for a user"""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT question, answer, language, timestamp FROM chat_history
            WHERE user_id = %s
            ORDER BY timestamp DESC
            LIMIT %s
        ''', (user_id, limit))
        results = cursor.fetchall()
        cursor.close()
        conn.close()
        return results
    except Exception as e:
        logging.error(f"Error getting chat history: {e}")
        return []


def get_total_stats():
    """Get overall bot statistics"""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT COUNT(*) FROM chat_history')
        total_chats = cursor.fetchone()[0]
        cursor.execute('SELECT COUNT(DISTINCT user_id) FROM chat_history')
        unique_users = cursor.fetchone()[0]
        cursor.execute('SELECT COUNT(*) FROM image_requests')
        total_images = cursor.fetchone()[0]
        cursor.close()
        conn.close()
        return total_chats, unique_users, total_images
    except Exception as e:
        logging.error(f"Error getting total stats: {e}")
        return 0, 0, 0


def register_user(user_id, username, display_name):
    """Register a user for messaging feature"""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO registered_users (user_id, username, display_name)
            VALUES (%s, %s, %s)
            ON CONFLICT (user_id) DO UPDATE
            SET username = EXCLUDED.username,
                display_name = EXCLUDED.display_name,
                is_active = TRUE
        ''', (user_id, username, display_name))
        conn.commit()
        cursor.close()
        conn.close()
        logging.info(f"User {user_id} registered as {display_name}")
        return True
    except Exception as e:
        logging.error(f"Error registering user: {e}")
        return False


def get_registered_users():
    """Get all registered users"""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT user_id, username, display_name FROM registered_users
            WHERE is_active = TRUE
            ORDER BY display_name
        ''')
        results = cursor.fetchall()
        cursor.close()
        conn.close()
        return results
    except Exception as e:
        logging.error(f"Error getting registered users: {e}")
        return []


def find_user_by_display_name(display_name):
    """Find user by their display name"""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT user_id, username, display_name FROM registered_users
            WHERE LOWER(display_name) = LOWER(%s) AND is_active = TRUE
        ''', (display_name,))
        result = cursor.fetchone()
        cursor.close()
        conn.close()
        return result
    except Exception as e:
        logging.error(f"Error finding user: {e}")
        return None


def save_forwarded_message(from_user_id, to_user_id, message_content, delivery_status="sent"):
    """Save forwarded message to database"""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO forwarded_messages (from_user_id, to_user_id, message_content, delivery_status)
            VALUES (%s, %s, %s, %s)
        ''', (from_user_id, to_user_id, message_content, delivery_status))
        conn.commit()
        cursor.close()
        conn.close()
        logging.info(f"Forwarded message saved: {from_user_id} -> {to_user_id}")
        if delivery_status == "delivered":
            update_friendship_weight(from_user_id, to_user_id)
    except Exception as e:
        logging.error(f"Error saving forwarded message: {e}")


def save_pending_reply(replier_user_id, original_sender_id, original_message):
    """Save pending reply request to database"""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('DELETE FROM pending_replies WHERE replier_user_id = %s', (replier_user_id,))
        cursor.execute('''
            INSERT INTO pending_replies (replier_user_id, original_sender_id, original_message)
            VALUES (%s, %s, %s)
        ''', (replier_user_id, original_sender_id, original_message))
        conn.commit()
        cursor.close()
        conn.close()
        return True
    except Exception as e:
        logging.error(f"Error saving pending reply: {e}")
        return False


def get_pending_reply(replier_user_id):
    """Get pending reply for a user"""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT original_sender_id, original_message FROM pending_replies
            WHERE replier_user_id = %s
        ''', (replier_user_id,))
        result = cursor.fetchone()
        cursor.close()
        conn.close()
        return result
    except Exception as e:
        logging.error(f"Error getting pending reply: {e}")
        return None


def clear_pending_reply(replier_user_id):
    """Clear pending reply for a user"""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('DELETE FROM pending_replies WHERE replier_user_id = %s', (replier_user_id,))
        conn.commit()
        cursor.close()
        conn.close()
    except Exception as e:
        logging.error(f"Error clearing pending reply: {e}")


def update_friendship_weight(user1_id, user2_id):
    """Update friendship weight between two users"""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        if user1_id > user2_id:
            user1_id, user2_id = user2_id, user1_id
        cursor.execute('''
            INSERT INTO friendships (user1_id, user2_id, weight, last_interaction)
            VALUES (%s, %s, 1, CURRENT_TIMESTAMP)
            ON CONFLICT (user1_id, user2_id) DO UPDATE
            SET weight = friendships.weight + 1,
                last_interaction = CURRENT_TIMESTAMP
        ''', (user1_id, user2_id))
        conn.commit()
        cursor.close()
        conn.close()
        logging.info(f"Updated friendship weight between {user1_id} and {user2_id}")
    except Exception as e:
        logging.error(f"Error updating friendship weight: {e}")


def get_user_friends(user_id, limit=20):
    """Get user's friends list ordered by weight"""
    try:
        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('''
            SELECT
                CASE WHEN f.user1_id = %s THEN f.user2_id ELSE f.user1_id END as friend_id,
                f.weight,
                f.last_interaction,
                ru.display_name,
                ru.username
            FROM friendships f
            JOIN registered_users ru ON (
                CASE WHEN f.user1_id = %s THEN f.user2_id ELSE f.user1_id END = ru.user_id
            )
            WHERE (f.user1_id = %s OR f.user2_id = %s)
            AND ru.is_active = TRUE
            ORDER BY f.weight DESC, f.last_interaction DESC
            LIMIT %s
        ''', (user_id, user_id, user_id, user_id, limit))
        results = cursor.fetchall()
        cursor.close()
        conn.close()
        return results
    except Exception as e:
        logging.error(f"Error getting user friends: {e}")
        return []


def get_friendship_stats(user_id):
    """Get friendship statistics for a user"""
    try:
        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute('''
            SELECT COUNT(*) FROM friendships f
            JOIN registered_users ru1 ON f.user1_id = ru1.user_id
            JOIN registered_users ru2 ON f.user2_id = ru2.user_id
            WHERE (f.user1_id = %s OR f.user2_id = %s)
            AND ru1.is_active = TRUE AND ru2.is_active = TRUE
        ''', (user_id, user_id))
        total_friends = cursor.fetchone()[0]

        cursor.execute('''
            SELECT COALESCE(SUM(weight), 0) FROM friendships
            WHERE user1_id = %s OR user2_id = %s
        ''', (user_id, user_id))
        total_interactions = cursor.fetchone()[0]

        cursor.execute('''
            SELECT
                CASE WHEN f.user1_id = %s THEN ru2.display_name ELSE ru1.display_name END as friend_name,
                f.weight
            FROM friendships f
            JOIN registered_users ru1 ON f.user1_id = ru1.user_id
            JOIN registered_users ru2 ON f.user2_id = ru2.user_id
            WHERE (f.user1_id = %s OR f.user2_id = %s)
            AND ru1.is_active = TRUE AND ru2.is_active = TRUE
            ORDER BY f.weight DESC
            LIMIT 1
        ''', (user_id, user_id, user_id))
        best_friend = cursor.fetchone()

        cursor.close()
        conn.close()
        return total_friends, total_interactions, best_friend
    except Exception as e:
        logging.error(f"Error getting friendship stats: {e}")
        return 0, 0, None


def get_friend_suggestions(user_id, limit=5):
    """Get friend suggestions based on mutual connections"""
    try:
        conn = get_connection()
        cursor = conn.cursor()

        # Get current friends to exclude
        cursor.execute('''
            SELECT CASE WHEN user1_id = %s THEN user2_id ELSE user1_id END
            FROM friendships WHERE user1_id = %s OR user2_id = %s
        ''', (user_id, user_id, user_id))
        current_friends = [row[0] for row in cursor.fetchall()]
        current_friends.append(user_id)

        exclude_ids = tuple(current_friends) if current_friends else (0,)

        # Friends of friends
        cursor.execute('''
            SELECT
                ru.user_id,
                ru.display_name,
                ru.username,
                COUNT(DISTINCT mf.friend_id) as mutual_count,
                AVG(mf.weight) as avg_weight,
                COUNT(DISTINCT mf.friend_id) * AVG(mf.weight) as score
            FROM registered_users ru
            JOIN (
                SELECT
                    CASE WHEN f2.user1_id = mf.friend_id THEN f2.user2_id ELSE f2.user1_id END as suggested_id,
                    mf.friend_id,
                    mf.weight
                FROM (
                    SELECT
                        CASE WHEN f1.user1_id = %s THEN f1.user2_id ELSE f1.user1_id END as friend_id,
                        f1.weight
                    FROM friendships f1
                    WHERE f1.user1_id = %s OR f1.user2_id = %s
                ) mf
                JOIN friendships f2 ON (f2.user1_id = mf.friend_id OR f2.user2_id = mf.friend_id)
                WHERE CASE WHEN f2.user1_id = mf.friend_id THEN f2.user2_id ELSE f2.user1_id END
                    NOT IN %s
            ) mutual_friend ON ru.user_id = mutual_friend.suggested_id
            WHERE ru.is_active = TRUE
            GROUP BY ru.user_id, ru.display_name, ru.username
            ORDER BY score DESC
            LIMIT %s
        ''', (user_id, user_id, user_id, exclude_ids, limit))
        suggestions = cursor.fetchall()

        if not suggestions:
            cursor.execute('''
                SELECT ru.user_id, ru.display_name, ru.username,
                       0, COALESCE(SUM(f.weight), 0), COALESCE(SUM(f.weight), 0)
                FROM registered_users ru
                LEFT JOIN friendships f ON (f.user1_id = ru.user_id OR f.user2_id = ru.user_id)
                WHERE ru.user_id NOT IN %s AND ru.is_active = TRUE
                GROUP BY ru.user_id, ru.display_name, ru.username
                ORDER BY COALESCE(SUM(f.weight), 0) DESC, ru.registration_date DESC
                LIMIT %s
            ''', (exclude_ids, limit))
            suggestions = cursor.fetchall()

        cursor.close()
        conn.close()
        return suggestions
    except Exception as e:
        logging.error(f"Error getting friend suggestions: {e}")
        return []


def clean_response_text(raw_response):
    """Clean the response by removing think tags"""
    if not raw_response:
        return "No response generated"
    cleaned = re.sub(r'<think>.*?</think>', '', raw_response, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r'</?think>', '', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\n\s*\n', '\n\n', cleaned).strip()
    return cleaned if cleaned else "No response generated"


# ─────────────────────────────────────────────
# GROQ API
# ─────────────────────────────────────────────

async def get_ollama_response(message_text, language="english"):
    """Get response from Groq API"""
    try:
        if language != "english":
            prompt = f"Please respond in {language.title()} language: {message_text}"
        else:
            prompt = message_text

        loop = asyncio.get_event_loop()
        response = await loop.run_in_executor(
            None,
            lambda: groq_client.chat.completions.create(
                model=GROQ_MODEL,
                messages=[{"role": "user", "content": prompt}],
                max_tokens=1000
            )
        )
        raw = response.choices[0].message.content
        return clean_response_text(raw)

    except Exception as e:
        logging.error(f"Error getting Groq response: {e}")
        return "Sorry, I encountered an error processing your request."


# ─────────────────────────────────────────────
# KEEP-ALIVE WEB SERVER (for Render free tier)
# ─────────────────────────────────────────────

async def handle_ping(request):
    return web.Response(text="Bot is alive!")

async def start_web_server():
    app = web.Application()
    app.router.add_get("/", handle_ping)
    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.getenv("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logging.info(f"Keep-alive web server running on port {port}")


# ─────────────────────────────────────────────
# BOT HANDLERS
# ─────────────────────────────────────────────

async def main():
    init_database()
    await start_web_server()
    await client.start(bot_token=bot_token)
    print("Bot started successfully!")
    print(f"Using Groq model: {GROQ_MODEL}")

    @client.on(events.NewMessage(pattern='/start'))
    async def start_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        response_msg = (
            "🤖 Hello! I am Krypton AI Chat Bot powered by Groq AI created by SUBBU and MUJAHID.\n\n"
            "Here are all the commands you can use:\n\n"
            "🔧 Basic Commands:\n"
            "/start - Start the bot and see all commands\n"
            "/help - Get detailed help information\n"
            "/info - Get information about the Krypton ChatBot\n"
            "/history - View your recent chat history\n"
            "/stats - View your usage statistics\n"
            "\n📨 Messaging Commands:\n"
            "/register <display_name> - Register for messaging\n"
            "/send <display_name> <message> - Send message to user\n"
            "/replay - Reply to the last message you received\n"
            "/unregister - Remove yourself from messaging\n"
            "/inbox - Check your forwarded messages\n"
            "/friends - View your friends list ranked by interaction\n"
            "/suggestfriend - Get friend suggestions\n"
            "\n🌐 Language Commands:\n"
            "/kannada /hindi /tamil /telugu /bengali /marathi /gujarati\n"
            "\n💡 Example: /kannada IPC codes ಬಗ್ಗೆ ಹೇಳಿ\n"
            f"\nCurrently using model: {GROQ_MODEL}"
        )
        await event.respond(response_msg)
        save_chat_history(event.sender_id, username, "/start", response_msg, "command", "english")
        raise events.StopPropagation

    @client.on(events.NewMessage(pattern='/suggestfriend'))
    async def suggest_friend_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"

        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT display_name FROM registered_users WHERE user_id = %s AND is_active = TRUE', (event.sender_id,))
        user_result = cursor.fetchone()
        cursor.close()
        conn.close()

        if not user_result:
            response_msg = "❌ You need to register first using /register <your_name> to get friend suggestions."
            await event.respond(response_msg)
            raise events.StopPropagation

        suggestions = get_friend_suggestions(event.sender_id, 10)
        if suggestions:
            suggestions_text = "🎯 Friend Suggestions for you:\n\n"
            for i, (suggested_id, display_name, suggested_username, mutual_count, avg_weight, score) in enumerate(suggestions, 1):
                if mutual_count > 0:
                    reason = f"🔗 {mutual_count} mutual friend(s)"
                else:
                    reason = "⭐ Active user" if score and score > 10 else "🆕 New user"
                suggestions_text += f"{i}. {display_name}\n   {reason}\n   💌 /send {display_name} Hi there!\n\n"
            suggestions_text += "🚀 Start a conversation and build new friendships!"
        else:
            suggestions_text = "🤔 No friend suggestions available right now.\nTry messaging other users first!"

        await event.respond(suggestions_text)
        save_chat_history(event.sender_id, username, "/suggestfriend", suggestions_text, "command", "english")
        raise events.StopPropagation

    @client.on(events.NewMessage(pattern='/friends'))
    async def friends_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"

        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT display_name FROM registered_users WHERE user_id = %s AND is_active = TRUE', (event.sender_id,))
        user_result = cursor.fetchone()
        cursor.close()
        conn.close()

        if not user_result:
            response_msg = "❌ You need to register first using /register <your_name> to see your friends list."
            await event.respond(response_msg)
            raise events.StopPropagation

        friends_list = get_user_friends(event.sender_id, 15)
        total_friends, total_interactions, best_friend = get_friendship_stats(event.sender_id)

        if friends_list:
            friends_text = "👥 Your Friends List (Ranked by Interaction):\n\n"
            friends_text += f"📊 Total friends: {total_friends} | Total interactions: {total_interactions}\n"
            if best_friend:
                friends_text += f"🏆 Best friend: {best_friend[0]} ({best_friend[1]} messages)\n\n"
            else:
                friends_text += "\n"

            for i, (friend_id, weight, last_interaction, display_name, friend_username) in enumerate(friends_list, 1):
                rank_emoji = ["🥇", "🥈", "🥉"][i - 1] if i <= 3 else f"{i}."
                try:
                    days_ago = (datetime.datetime.now() - last_interaction).days
                    time_str = "Today" if days_ago == 0 else ("Yesterday" if days_ago == 1 else f"{days_ago} days ago")
                except:
                    time_str = "Recently"
                if weight >= 50:
                    level = "💎 Best Friend"
                elif weight >= 20:
                    level = "⭐ Close Friend"
                elif weight >= 10:
                    level = "😊 Good Friend"
                elif weight >= 5:
                    level = "👋 Friend"
                else:
                    level = "🆕 New Friend"
                friends_text += f"{rank_emoji} {display_name} - {weight} messages\n   {level} | Last: {time_str}\n\n"
        else:
            friends_text = "👥 No friends yet!\n💡 Send messages to other users using /send to build friendships!"

        await event.respond(friends_text)
        save_chat_history(event.sender_id, username, "/friends", friends_text, "command", "english")
        raise events.StopPropagation

    @client.on(events.NewMessage(pattern='/info'))
    async def info_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        response_msg = f"🤖 Krypton AI Chat Bot — Created by SUBBU and MUJAHID.\nPowered by Groq API (Model: {GROQ_MODEL})\nData stored in PostgreSQL database."
        await event.respond(response_msg)
        save_chat_history(event.sender_id, username, "/info", response_msg, "command", "english")
        raise events.StopPropagation

    @client.on(events.NewMessage(pattern='/help'))
    async def help_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        help_text = (
            "📖 Help - All Commands:\n\n"
            "/start - Start the bot\n"
            "/help - This help message\n"
            "/info - Bot information\n"
            "/history - Your recent chat history\n"
            "/stats - Your usage statistics\n\n"
            "📨 Messaging:\n"
            "/register <name> - Register (e.g. /register John)\n"
            "/send <name> <msg> - Send message\n"
            "/replay - Reply to last received message\n"
            "/unregister - Remove yourself\n"
            "/inbox - View received messages\n"
            "/friends - Friends list ranked by interaction\n"
            "/suggestfriend - Get friend suggestions\n\n"
            "🌐 Languages:\n"
            "/kannada /hindi /tamil /telugu /bengali /marathi /gujarati\n\n"
            "Example: /hindi What is AI?\n"
            "Or just send any message for AI response!"
        )
        await event.respond(help_text)
        save_chat_history(event.sender_id, username, "/help", help_text, "command", "english")
        raise events.StopPropagation

    @client.on(events.NewMessage(pattern=r'/register (.+)'))
    async def register_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        display_name = event.pattern_match.group(1).strip()

        if len(display_name) < 2 or len(display_name) > 30:
            response_msg = "❌ Display name must be between 2 and 30 characters."
            await event.respond(response_msg)
            raise events.StopPropagation

        if not re.match(r'^[a-zA-Z0-9_]+$', display_name):
            response_msg = "❌ Display name can only contain letters, numbers, and underscores (no spaces)."
            await event.respond(response_msg)
            raise events.StopPropagation

        existing_user = find_user_by_display_name(display_name)
        if existing_user and existing_user[0] != event.sender_id:
            response_msg = f"❌ Display name '{display_name}' is already taken. Please choose another."
            await event.respond(response_msg)
            raise events.StopPropagation

        if register_user(event.sender_id, username, display_name):
            response_msg = f"✅ Successfully registered as '{display_name}'!"
        else:
            response_msg = "❌ Registration failed. Please try again."

        await event.respond(response_msg)
        save_chat_history(event.sender_id, username, f"/register {display_name}", response_msg, "command", "english")
        raise events.StopPropagation

    @client.on(events.NewMessage(pattern=r'/send (\S+) (.+)'))
    async def send_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        target_display_name = event.pattern_match.group(1).strip()
        message_content = event.pattern_match.group(2).strip()

        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT display_name FROM registered_users WHERE user_id = %s AND is_active = TRUE', (event.sender_id,))
        sender_result = cursor.fetchone()
        cursor.close()
        conn.close()

        if not sender_result:
            response_msg = "❌ You need to register first using /register <your_name>."
            await event.respond(response_msg)
            raise events.StopPropagation

        sender_display_name = sender_result[0]
        target_user = find_user_by_display_name(target_display_name)

        if not target_user:
            response_msg = f"❌ User '{target_display_name}' not found."
            await event.respond(response_msg)
            raise events.StopPropagation

        if target_user[0] == event.sender_id:
            response_msg = "❌ You cannot send a message to yourself!"
            await event.respond(response_msg)
            raise events.StopPropagation

        try:
            forward_message = f"💬 Message from {sender_display_name}:\n{message_content}\n\n📝 Type /replay to reply back"
            await client.send_message(target_user[0], forward_message)
            response_msg = f"✅ Message sent to {target_display_name}!"
            await event.respond(response_msg)
            save_forwarded_message(event.sender_id, target_user[0], message_content, "delivered")
        except Exception as e:
            logging.error(f"Error sending message: {e}")
            response_msg = "❌ Failed to send message."
            await event.respond(response_msg)
            save_forwarded_message(event.sender_id, target_user[0], message_content, "failed")

        save_chat_history(event.sender_id, username, f"/send {target_display_name} {message_content}", response_msg, "command", "english")
        raise events.StopPropagation

    @client.on(events.NewMessage(pattern='/replay'))
    async def replay_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"

        conn = get_connection()
        cursor = conn.cursor()
        cursor.execute('SELECT display_name FROM registered_users WHERE user_id = %s AND is_active = TRUE', (event.sender_id,))
        user_result = cursor.fetchone()
        cursor.close()
        conn.close()

        if not user_result:
            response_msg = "❌ You need to register first using /register <your_name>."
            await event.respond(response_msg)
            raise events.StopPropagation

        try:
            conn = get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                SELECT fm.from_user_id, ru.display_name, fm.message_content, fm.timestamp
                FROM forwarded_messages fm
                JOIN registered_users ru ON fm.from_user_id = ru.user_id
                WHERE fm.to_user_id = %s AND fm.delivery_status = 'delivered'
                ORDER BY fm.timestamp DESC
                LIMIT 1
            ''', (event.sender_id,))
            last_message = cursor.fetchone()
            cursor.close()
            conn.close()

            if not last_message:
                response_msg = "❌ No messages found to reply to."
                await event.respond(response_msg)
                raise events.StopPropagation

            original_sender_id, sender_display_name, original_content, timestamp = last_message
            save_pending_reply(event.sender_id, original_sender_id, original_content)
            response_msg = f"📝 Please type your reply message (not a command):"
            await event.respond(response_msg)

        except events.StopPropagation:
            raise
        except Exception as e:
            logging.error(f"Error handling replay: {e}")
            await event.respond("❌ Error retrieving messages.")

        raise events.StopPropagation

    @client.on(events.NewMessage(pattern='/unregister'))
    async def unregister_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        try:
            conn = get_connection()
            cursor = conn.cursor()
            cursor.execute('UPDATE registered_users SET is_active = FALSE WHERE user_id = %s', (event.sender_id,))
            affected = cursor.rowcount
            conn.commit()
            cursor.close()
            conn.close()
            response_msg = "✅ You have been unregistered." if affected > 0 else "❌ You are not registered."
        except Exception as e:
            logging.error(f"Error unregistering: {e}")
            response_msg = "❌ Error during unregistration."
        await event.respond(response_msg)
        save_chat_history(event.sender_id, username, "/unregister", response_msg, "command", "english")
        raise events.StopPropagation

    @client.on(events.NewMessage(pattern='/inbox'))
    async def inbox_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        try:
            conn = get_connection()
            cursor = conn.cursor()
            cursor.execute('''
                SELECT fm.message_content, ru.display_name, fm.timestamp
                FROM forwarded_messages fm
                JOIN registered_users ru ON fm.from_user_id = ru.user_id
                WHERE fm.to_user_id = %s AND fm.delivery_status = 'delivered'
                ORDER BY fm.timestamp DESC
                LIMIT 10
            ''', (event.sender_id,))
            messages = cursor.fetchall()
            cursor.close()
            conn.close()

            if messages:
                inbox_text = "📬 Your Recent Messages:\n\n"
                for i, (content, sender_name, timestamp) in enumerate(messages, 1):
                    preview = content[:100] + "..." if len(content) > 100 else content
                    inbox_text += f"{i}. {sender_name}: {preview}\n   {timestamp}\n\n"
                inbox_text += "💡 Use /replay to reply to the latest message!"
            else:
                inbox_text = "📭 No messages in your inbox yet."
        except Exception as e:
            logging.error(f"Error getting inbox: {e}")
            inbox_text = "❌ Error retrieving your inbox."

        await event.respond(inbox_text)
        save_chat_history(event.sender_id, username, "/inbox", inbox_text, "command", "english")
        raise events.StopPropagation

    @client.on(events.NewMessage(pattern='/history'))
    async def history_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        history = get_user_chat_history(event.sender_id, 5)

        if history:
            history_text = "📋 Your recent chat history:\n\n"
            for i, (question, answer, language, timestamp) in enumerate(history, 1):
                q_preview = question[:50] + "..." if len(question) > 50 else question
                a_preview = answer[:50] + "..." if len(answer) > 50 else answer
                lang_flag = f"[{language}]" if language != "english" else ""
                history_text += f"{i}. {lang_flag} Q: {q_preview}\n   A: {a_preview}\n   Time: {timestamp}\n\n"
        else:
            history_text = "No chat history found. Start chatting to build your history!"

        await event.respond(history_text)
        save_chat_history(event.sender_id, username, "/history", history_text, "command", "english")
        raise events.StopPropagation

    @client.on(events.NewMessage(pattern='/stats'))
    async def stats_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        try:
            conn = get_connection()
            cursor = conn.cursor()

            cursor.execute('SELECT COUNT(*) FROM chat_history WHERE user_id = %s', (event.sender_id,))
            total_messages = cursor.fetchone()[0]

            cursor.execute('SELECT COUNT(*) FROM forwarded_messages WHERE from_user_id = %s', (event.sender_id,))
            sent_messages = cursor.fetchone()[0]

            cursor.execute('SELECT COUNT(*) FROM forwarded_messages WHERE to_user_id = %s', (event.sender_id,))
            received_messages = cursor.fetchone()[0]

            cursor.execute('SELECT MIN(timestamp) FROM chat_history WHERE user_id = %s', (event.sender_id,))
            first_message = cursor.fetchone()

            cursor.execute('''
                SELECT language, COUNT(*) FROM chat_history
                WHERE user_id = %s AND message_type = 'text'
                GROUP BY language ORDER BY COUNT(*) DESC
            ''', (event.sender_id,))
            language_stats = cursor.fetchall()

            cursor.execute('SELECT display_name FROM registered_users WHERE user_id = %s AND is_active = TRUE', (event.sender_id,))
            registration_info = cursor.fetchone()

            cursor.close()
            conn.close()

            total_friends, total_interactions, best_friend = get_friendship_stats(event.sender_id)

            stats_text = "📊 Your Usage Statistics:\n\n"
            stats_text += f"💬 Total AI messages: {total_messages}\n"
            stats_text += f"📤 Messages sent: {sent_messages}\n"
            stats_text += f"📥 Messages received: {received_messages}\n"
            stats_text += f"👥 Total friends: {total_friends}\n"
            stats_text += f"🤝 Total interactions: {total_interactions}\n"
            stats_text += f"📝 Registered as: {registration_info[0] if registration_info else 'Not registered'}\n"
            if first_message and first_message[0]:
                stats_text += f"📅 First interaction: {first_message[0]}\n"
            if best_friend:
                stats_text += f"🏆 Best friend: {best_friend[0]} ({best_friend[1]} messages)\n"
            if language_stats:
                stats_text += "\n🌐 Language Usage:\n"
                for lang, count in language_stats:
                    stats_text += f"• {lang.title()}: {count} messages\n"

        except Exception as e:
            logging.error(f"Error getting stats: {e}")
            stats_text = "Sorry, I couldn't retrieve your statistics."

        await event.respond(stats_text)
        save_chat_history(event.sender_id, username, "/stats", stats_text, "command", "english")
        raise events.StopPropagation

    @client.on(events.NewMessage(pattern=r'/(kannada|hindi|tamil|telugu|bengali|marathi|gujarati) (.+)'))
    async def language_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        language = event.pattern_match.group(1).lower()
        question = event.pattern_match.group(2)
        response_text = await get_ollama_response(question, language)
        await event.respond(response_text)
        save_chat_history(event.sender_id, username, question, response_text, "text", language)
        raise events.StopPropagation

    @client.on(events.NewMessage(incoming=True))
    async def ai_responder(event):
        if event.text.startswith('/'):
            return

        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        message = event.text

        pending_reply = get_pending_reply(event.sender_id)
        if pending_reply:
            original_sender_id, original_message = pending_reply

            conn = get_connection()
            cursor = conn.cursor()
            cursor.execute('SELECT display_name FROM registered_users WHERE user_id = %s AND is_active = TRUE', (event.sender_id,))
            replier_result = cursor.fetchone()
            cursor.close()
            conn.close()

            if replier_result:
                try:
                    reply_message = f"💬 Reply from {replier_result[0]}:\n{message}\n\n📝 Type /replay to reply back"
                    await client.send_message(original_sender_id, reply_message)
                    clear_pending_reply(event.sender_id)
                    await event.respond("✅ Your reply has been sent!")
                    save_forwarded_message(event.sender_id, original_sender_id, message, "delivered")
                    save_chat_history(event.sender_id, username, f"Reply: {message}", "Reply sent", "reply", "english")
                    return
                except Exception as e:
                    logging.error(f"Error sending reply: {e}")
                    await event.respond("❌ Failed to send your reply.")
                    return
            else:
                clear_pending_reply(event.sender_id)

        response_text = await get_ollama_response(message)
        await event.respond(response_text)
        save_chat_history(event.sender_id, username, message, response_text, "text", "english")

    await client.run_until_disconnected()


if __name__ == "__main__":
    print(f"Starting Krypton Bot with Groq model: {GROQ_MODEL}")
    asyncio.run(main())