import nest_asyncio
nest_asyncio.apply()

import logging
import asyncio
import os
import sqlite3
import datetime
import requests
import json
import re
from telethon import TelegramClient, events
from dotenv import load_dotenv

logging.basicConfig(level=logging.INFO)

# Load variables from .env file
load_dotenv()

# Get credentials from environment variables
api_id = int(os.getenv("API_ID"))  # must be int
api_hash = os.getenv("API_HASH")
bot_token = os.getenv("BOT_TOKEN")

# Ollama configuration
OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_MODEL = os.getenv("MODEL")  # Change this to your preferred model

# Create telegram client
client = TelegramClient('bot', api_id, api_hash)

# Database setup
DB_NAME = "chat_history.db"

def init_database():
    """Initialize SQLite database and create tables"""
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    
    # Create table for storing chat history
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS chat_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            question TEXT NOT NULL,
            answer TEXT NOT NULL,
            language TEXT DEFAULT 'english',
            message_type TEXT DEFAULT 'text',
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Create table for storing image generation requests (keeping for future use)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS image_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            username TEXT,
            prompt TEXT NOT NULL,
            file_path TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Create table for storing user registrations for messaging
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS registered_users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER UNIQUE NOT NULL,
            username TEXT,
            display_name TEXT NOT NULL,
            registration_date DATETIME DEFAULT CURRENT_TIMESTAMP,
            is_active BOOLEAN DEFAULT 1
        )
    ''')
    
    # Create table for storing forwarded messages
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS forwarded_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            from_user_id INTEGER NOT NULL,
            to_user_id INTEGER NOT NULL,
            message_content TEXT NOT NULL,
            delivery_status TEXT DEFAULT 'sent',
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # Create table for storing pending replies
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS pending_replies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            replier_user_id INTEGER NOT NULL,
            original_sender_id INTEGER NOT NULL,
            original_message TEXT NOT NULL,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # NEW: Create table for storing friendship weights
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS friendships (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user1_id INTEGER NOT NULL,
            user2_id INTEGER NOT NULL,
            weight INTEGER DEFAULT 1,
            last_interaction DATETIME DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(user1_id, user2_id)
        )
    ''')
    
    conn.commit()
    conn.close()
    logging.info("Database initialized successfully")

def save_chat_history(user_id, username, question, answer, message_type="text", language="english"):
    """Save question and answer to database"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO chat_history (user_id, username, question, answer, message_type, language)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (user_id, username, question, answer, message_type, language))
        
        conn.commit()
        conn.close()
        logging.info(f"Chat history saved for user {user_id} in {language}")
        
    except Exception as e:
        logging.error(f"Error saving chat history: {e}")

def get_user_chat_history(user_id, limit=10):
    """Get recent chat history for a user"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT question, answer, language, timestamp FROM chat_history 
            WHERE user_id = ? 
            ORDER BY timestamp DESC 
            LIMIT ?
        ''', (user_id, limit))
        
        results = cursor.fetchall()
        conn.close()
        return results
        
    except Exception as e:
        logging.error(f"Error getting chat history: {e}")
        return []

def get_total_stats():
    """Get overall bot statistics"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('SELECT COUNT(*) FROM chat_history')
        total_chats = cursor.fetchone()[0]
        
        cursor.execute('SELECT COUNT(DISTINCT user_id) FROM chat_history')
        unique_users = cursor.fetchone()[0]
        
        cursor.execute('SELECT COUNT(*) FROM image_requests')
        total_images = cursor.fetchone()[0]
        
        conn.close()
        return total_chats, unique_users, total_images
        
    except Exception as e:
        logging.error(f"Error getting total stats: {e}")
        return 0, 0, 0

def register_user(user_id, username, display_name):
    """Register a user for messaging feature"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT OR REPLACE INTO registered_users (user_id, username, display_name)
            VALUES (?, ?, ?)
        ''', (user_id, username, display_name))
        
        conn.commit()
        conn.close()
        logging.info(f"User {user_id} registered as {display_name}")
        return True
        
    except Exception as e:
        logging.error(f"Error registering user: {e}")
        return False

def get_registered_users():
    """Get all registered users"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT user_id, username, display_name FROM registered_users 
            WHERE is_active = 1 
            ORDER BY display_name
        ''')
        
        results = cursor.fetchall()
        conn.close()
        return results
        
    except Exception as e:
        logging.error(f"Error getting registered users: {e}")
        return []

def find_user_by_display_name(display_name):
    """Find user by their display name"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT user_id, username, display_name FROM registered_users 
            WHERE LOWER(display_name) = LOWER(?) AND is_active = 1
        ''', (display_name,))
        
        result = cursor.fetchone()
        conn.close()
        return result
        
    except Exception as e:
        logging.error(f"Error finding user: {e}")
        return None

def save_forwarded_message(from_user_id, to_user_id, message_content, delivery_status="sent"):
    """Save forwarded message to database"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('''
            INSERT INTO forwarded_messages (from_user_id, to_user_id, message_content, delivery_status)
            VALUES (?, ?, ?, ?)
        ''', (from_user_id, to_user_id, message_content, delivery_status))
        
        conn.commit()
        conn.close()
        logging.info(f"Forwarded message saved: {from_user_id} -> {to_user_id}")
        
        # NEW: Update friendship weight when message is successfully delivered
        if delivery_status == "delivered":
            update_friendship_weight(from_user_id, to_user_id)
        
    except Exception as e:
        logging.error(f"Error saving forwarded message: {e}")

def save_pending_reply(replier_user_id, original_sender_id, original_message):
    """Save pending reply request to database"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        # Clear any existing pending replies for this user
        cursor.execute('DELETE FROM pending_replies WHERE replier_user_id = ?', (replier_user_id,))
        
        cursor.execute('''
            INSERT INTO pending_replies (replier_user_id, original_sender_id, original_message)
            VALUES (?, ?, ?)
        ''', (replier_user_id, original_sender_id, original_message))
        
        conn.commit()
        conn.close()
        logging.info(f"Pending reply saved for user {replier_user_id}")
        return True
        
    except Exception as e:
        logging.error(f"Error saving pending reply: {e}")
        return False

def get_pending_reply(replier_user_id):
    """Get pending reply for a user"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('''
            SELECT original_sender_id, original_message FROM pending_replies 
            WHERE replier_user_id = ?
        ''', (replier_user_id,))
        
        result = cursor.fetchone()
        conn.close()
        return result
        
    except Exception as e:
        logging.error(f"Error getting pending reply: {e}")
        return None

def clear_pending_reply(replier_user_id):
    """Clear pending reply for a user"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        cursor.execute('DELETE FROM pending_replies WHERE replier_user_id = ?', (replier_user_id,))
        
        conn.commit()
        conn.close()
        logging.info(f"Pending reply cleared for user {replier_user_id}")
        
    except Exception as e:
        logging.error(f"Error clearing pending reply: {e}")

def update_friendship_weight(user1_id, user2_id):
    """Update friendship weight between two users"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        # Ensure consistent ordering (smaller ID first)
        if user1_id > user2_id:
            user1_id, user2_id = user2_id, user1_id
        
        # Check if friendship already exists
        cursor.execute('''
            SELECT weight FROM friendships 
            WHERE user1_id = ? AND user2_id = ?
        ''', (user1_id, user2_id))
        
        result = cursor.fetchone()
        
        if result:
            # Increment weight
            new_weight = result[0] + 1
            cursor.execute('''
                UPDATE friendships 
                SET weight = ?, last_interaction = CURRENT_TIMESTAMP 
                WHERE user1_id = ? AND user2_id = ?
            ''', (new_weight, user1_id, user2_id))
            logging.info(f"Updated friendship weight between {user1_id} and {user2_id} to {new_weight}")
        else:
            # Create new friendship
            cursor.execute('''
                INSERT INTO friendships (user1_id, user2_id, weight, last_interaction)
                VALUES (?, ?, 1, CURRENT_TIMESTAMP)
            ''', (user1_id, user2_id))
            logging.info(f"Created new friendship between {user1_id} and {user2_id}")
        
        conn.commit()
        conn.close()
        
    except Exception as e:
        logging.error(f"Error updating friendship weight: {e}")

def get_user_friends(user_id, limit=20):
    """Get user's friends list ordered by weight (descending)"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        # Get friends where user is either user1 or user2
        cursor.execute('''
            SELECT 
                CASE 
                    WHEN f.user1_id = ? THEN f.user2_id 
                    ELSE f.user1_id 
                END as friend_id,
                f.weight,
                f.last_interaction,
                ru.display_name,
                ru.username
            FROM friendships f
            JOIN registered_users ru ON (
                CASE 
                    WHEN f.user1_id = ? THEN f.user2_id 
                    ELSE f.user1_id 
                END = ru.user_id
            )
            WHERE (f.user1_id = ? OR f.user2_id = ?) 
            AND ru.is_active = 1
            ORDER BY f.weight DESC, f.last_interaction DESC
            LIMIT ?
        ''', (user_id, user_id, user_id, user_id, limit))
        
        results = cursor.fetchall()
        conn.close()
        return results
        
    except Exception as e:
        logging.error(f"Error getting user friends: {e}")
        return []

def get_friendship_stats(user_id):
    """Get friendship statistics for a user"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        # Count total friends
        cursor.execute('''
            SELECT COUNT(*) FROM friendships f
            JOIN registered_users ru1 ON f.user1_id = ru1.user_id
            JOIN registered_users ru2 ON f.user2_id = ru2.user_id
            WHERE (f.user1_id = ? OR f.user2_id = ?) 
            AND ru1.is_active = 1 AND ru2.is_active = 1
        ''', (user_id, user_id))
        total_friends = cursor.fetchone()[0]
        
        # Get total interactions
        cursor.execute('''
            SELECT SUM(weight) FROM friendships 
            WHERE user1_id = ? OR user2_id = ?
        ''', (user_id, user_id))
        total_interactions = cursor.fetchone()[0] or 0
        
        # Get best friend (highest weight)
        cursor.execute('''
            SELECT 
                CASE 
                    WHEN f.user1_id = ? THEN ru2.display_name 
                    ELSE ru1.display_name 
                END as friend_name,
                f.weight
            FROM friendships f
            JOIN registered_users ru1 ON f.user1_id = ru1.user_id
            JOIN registered_users ru2 ON f.user2_id = ru2.user_id
            WHERE (f.user1_id = ? OR f.user2_id = ?) 
            AND ru1.is_active = 1 AND ru2.is_active = 1
            ORDER BY f.weight DESC
            LIMIT 1
        ''', (user_id, user_id, user_id))
        
        best_friend = cursor.fetchone()
        conn.close()
        
        return total_friends, total_interactions, best_friend
        
    except Exception as e:
        logging.error(f"Error getting friendship stats: {e}")
        return 0, 0, None

def get_friend_suggestions(user_id, limit=5):
    """Get friend suggestions based on mutual connections and friend weights"""
    try:
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        
        # Get user's current friends (to exclude from suggestions)
        cursor.execute('''
            SELECT 
                CASE 
                    WHEN f.user1_id = ? THEN f.user2_id 
                    ELSE f.user1_id 
                END as friend_id
            FROM friendships f
            WHERE f.user1_id = ? OR f.user2_id = ?
        ''', (user_id, user_id, user_id))
        
        current_friends = [row[0] for row in cursor.fetchall()]
        current_friends.append(user_id)  # Exclude self
        
        # Create placeholder string for SQL IN clause
        placeholders = ','.join('?' * len(current_friends))
        
        # Find potential friends who are friends with user's friends
        # This query finds "friends of friends" and calculates a suggestion score
        cursor.execute(f'''
            SELECT 
                suggested_user.user_id,
                suggested_user.display_name,
                suggested_user.username,
                COUNT(DISTINCT mutual_friend.friend_id) as mutual_friends_count,
                AVG(mutual_friend.weight) as avg_friend_weight,
                COUNT(DISTINCT mutual_friend.friend_id) * AVG(mutual_friend.weight) as suggestion_score
            FROM registered_users suggested_user
            JOIN (
                SELECT 
                    CASE 
                        WHEN f2.user1_id = mf.friend_id THEN f2.user2_id 
                        ELSE f2.user1_id 
                    END as suggested_id,
                    mf.friend_id,
                    mf.weight
                FROM (
                    SELECT 
                        CASE 
                            WHEN f1.user1_id = ? THEN f1.user2_id 
                            ELSE f1.user1_id 
                        END as friend_id,
                        f1.weight
                    FROM friendships f1
                    WHERE f1.user1_id = ? OR f1.user2_id = ?
                ) mf
                JOIN friendships f2 ON (f2.user1_id = mf.friend_id OR f2.user2_id = mf.friend_id)
                WHERE CASE 
                    WHEN f2.user1_id = mf.friend_id THEN f2.user2_id 
                    ELSE f2.user1_id 
                END NOT IN ({placeholders})
            ) mutual_friend ON suggested_user.user_id = mutual_friend.suggested_id
            WHERE suggested_user.is_active = 1
            GROUP BY suggested_user.user_id, suggested_user.display_name, suggested_user.username
            ORDER BY suggestion_score DESC, mutual_friends_count DESC
            LIMIT ?
        ''', (user_id, user_id, user_id) + tuple(current_friends) + (limit,))
        
        suggestions = cursor.fetchall()
        
        # If no mutual friend suggestions, get users with highest overall activity
        if not suggestions:
            cursor.execute(f'''
                SELECT 
                    ru.user_id,
                    ru.display_name,
                    ru.username,
                    0 as mutual_friends_count,
                    COALESCE(activity.total_weight, 0) as avg_friend_weight,
                    COALESCE(activity.total_weight, 0) as suggestion_score
                FROM registered_users ru
                LEFT JOIN (
                    SELECT 
                        CASE 
                            WHEN f.user1_id NOT IN ({placeholders}) THEN f.user1_id
                            WHEN f.user2_id NOT IN ({placeholders}) THEN f.user2_id
                            ELSE NULL
                        END as active_user_id,
                        SUM(f.weight) as total_weight
                    FROM friendships f
                    GROUP BY active_user_id
                ) activity ON ru.user_id = activity.active_user_id
                WHERE ru.user_id NOT IN ({placeholders})
                AND ru.is_active = 1
                ORDER BY suggestion_score DESC, ru.registration_date DESC
                LIMIT ?
            ''', tuple(current_friends) + tuple(current_friends) + tuple(current_friends) + (limit,))
            
            suggestions = cursor.fetchall()
        
        conn.close()
        return suggestions
        
    except Exception as e:
        logging.error(f"Error getting friend suggestions: {e}")
        return []

def clean_response_text(raw_response):
    """Clean the response by removing think tags and other unwanted elements"""
    if not raw_response:
        return "No response generated"
    
    # Remove <think> tags and their content (case insensitive)
    cleaned_response = re.sub(r'<think>.*?</think>', '', raw_response, flags=re.DOTALL | re.IGNORECASE)
    
    # Remove </think> tags that might be left over
    cleaned_response = re.sub(r'</think>', '', cleaned_response, flags=re.IGNORECASE)
    
    # Remove <think> tags that might be left over
    cleaned_response = re.sub(r'<think>', '', cleaned_response, flags=re.IGNORECASE)
    
    # Remove extra whitespace and newlines
    cleaned_response = re.sub(r'\n\s*\n', '\n\n', cleaned_response)  # Replace multiple newlines with double newlines
    cleaned_response = cleaned_response.strip()
    
    return cleaned_response if cleaned_response else "No response generated"

async def get_ollama_response(message_text, language="english"):
    """Get response from Ollama API"""
    try:
        # Create language-specific prompt if not English
        if language != "english":
            prompt = f"Please respond in {language.title()} language: {message_text}"
        else:
            prompt = message_text
        
        # Prepare the request payload
        payload = {
            "model": OLLAMA_MODEL,
            "prompt": prompt,
            "stream": False
        }
        
        # Make async request to Ollama (using requests in a thread to avoid blocking)
        loop = asyncio.get_event_loop()
        response = await loop.run_in_executor(
            None, 
            lambda: requests.post(OLLAMA_URL, json=payload, timeout=30)
        )
        
        if response.status_code == 200:
            result = response.json()
            raw_response = result.get("response", "No response generated")
            
            # Clean up the response - remove <think> tags and their content
            cleaned_response = clean_response_text(raw_response)
            
            return cleaned_response
        else:
            logging.error(f"Ollama API error: {response.status_code} - {response.text}")
            return "Sorry, I encountered an error with the AI service."
            
    except requests.exceptions.ConnectionError:
        logging.error("Cannot connect to Ollama. Make sure Ollama is running on localhost:11434")
        return "Sorry, the AI service is not available. Please make sure Ollama is running."
    except requests.exceptions.Timeout:
        logging.error("Ollama request timed out")
        return "Sorry, the AI service is taking too long to respond."
    except Exception as e:
        logging.error(f"Error getting Ollama response: {e}")
        return "Sorry, I encountered an error processing your request."

async def main():
    # Initialize database
    init_database()
    
    # Start the client
    await client.start(bot_token=bot_token)
    print("Bot started successfully!")
    print(f"Using Ollama model: {OLLAMA_MODEL}")

    # Handler for start command
    @client.on(events.NewMessage(pattern='/start'))
    async def start_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        
        # Comprehensive welcome message with all commands
        response_msg = (
            "🤖 Hello! I am Krypton AI Chat Bot powered by Ollama created by SUBBU and MUJAHID.\n\n"
            "Here are all the commands you can use:\n\n"
            "🔧 Basic Commands:\n"
            "/start - Start the bot and see all commands\n"
            "/help - Get detailed help information\n"
            "/info - Get information about the Krypton ChatBot\n"
            "/history - View your recent chat history\n"
            "/stats - View your usage statistics\n"
            "/models - List available Ollama models\n"
            "\n📨 Messaging Commands:\n"
            "/register <display_name> - Register for messaging (e.g., /register John)\n"
            "/send <display_name> <message> - Send message to user (e.g., /send John Hello!)\n"
            "/replay - Reply to the last message you received\n"
            "/unregister - Remove yourself from messaging\n"
            "/inbox - Check your forwarded messages\n"
            "/friends - View your friends list ranked by interaction\n"
            "/suggestfriend - Get friend suggestions based on mutual connections\n"
            "\n🌐 Language Commands:\n"
            "/kannada <question> - Get response in Kannada\n"
            "/hindi <question> - Get response in Hindi\n"
            "/tamil <question> - Get response in Tamil\n"
            "/telugu <question> - Get response in Telugu\n"
            "/bengali <question> - Get response in Bengali\n"
            "/marathi <question> - Get response in Marathi\n"
            "/gujarati <question> - Get response in Gujarati\n"
            "\n💡 Examples:\n"
            "• /kannada IPC codes ಬಗ್ಗೆ ಹೇಳಿ\n"
            "• /register MyName\n"
            "• /send MyName Hello there!\n"
            "• After receiving a message, use /replay to reply back\n"
            "• /friends - See who you chat with most\n"
            "• /suggestfriend - Discover new friends!\n"
            "\n🗨 You can also send any message and I'll respond using Ollama AI!\n"
            f"Currently using model: {OLLAMA_MODEL}"
        )
        
        await event.respond(response_msg)
        
        # Save to database
        save_chat_history(event.sender_id, username, "/start", response_msg, "command", "english")
        logging.info(f'Start command received from {event.sender_id}')

    # NEW: Handler for /suggestfriend command
    @client.on(events.NewMessage(pattern='/suggestfriend'))
    async def suggest_friend_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        
        # Check if user is registered
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute('SELECT display_name FROM registered_users WHERE user_id = ? AND is_active = 1', (event.sender_id,))
        user_result = cursor.fetchone()
        conn.close()
        
        if not user_result:
            response_msg = "❌ You need to register first using /register <your_name> to get friend suggestions."
            await event.respond(response_msg)
            save_chat_history(event.sender_id, username, "/suggestfriend", response_msg, "command", "english")
            return
        
        # Get friend suggestions
        suggestions = get_friend_suggestions(event.sender_id, 10)
        
        if suggestions:
            suggestions_text = "🎯 Friend Suggestions for you:\n\n"
            suggestions_text += "💡 These users are connected to your friends or are highly active!\n\n"
            
            for i, (suggested_id, display_name, suggested_username, mutual_count, avg_weight, score) in enumerate(suggestions, 1):
                # Determine suggestion reason
                if mutual_count > 0:
                    reason = f"🔗 {mutual_count} mutual friend(s)"
                    if avg_weight > 10:
                        reason += f" (very active: {avg_weight:.1f} avg messages)"
                    elif avg_weight > 5:
                        reason += f" (active: {avg_weight:.1f} avg messages)"
                else:
                    if score > 20:
                        reason = "⭐ Highly active user"
                    elif score > 10:
                        reason = "😊 Active user"
                    else:
                        reason = "🆕 New user"
                
                # Add suggestion with send command example
                suggestions_text += f"{i}. {display_name}\n"
                suggestions_text += f"   {reason}\n"
                suggestions_text += f"   💌 Send: /send {display_name} Hi there!\n\n"
                
            suggestions_text += "🚀 Start a conversation and build new friendships!"
                
        else:
            suggestions_text = (
                "🤔 No friend suggestions available right now.\n\n"
                "💡 Tips to get suggestions:\n"
                "• Make friends by messaging other users\n"
                "• Your friends' connections will appear as suggestions\n"
                "• More active users get better suggestions\n\n"
                "Try using /send to reach out to users you know!"
            )
        
        await event.respond(suggestions_text)
        save_chat_history(event.sender_id, username, "/suggestfriend", suggestions_text, "command", "english")
        logging.info(f'Suggest friend command received from {event.sender_id}')

    # Handler for /friends command
    @client.on(events.NewMessage(pattern='/friends'))
    async def friends_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        
        # Check if user is registered
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute('SELECT display_name FROM registered_users WHERE user_id = ? AND is_active = 1', (event.sender_id,))
        user_result = cursor.fetchone()
        conn.close()
        
        if not user_result:
            response_msg = "❌ You need to register first using /register <your_name> to see your friends list."
            await event.respond(response_msg)
            save_chat_history(event.sender_id, username, "/friends", response_msg, "command", "english")
            return
        
        # Get user's friends
        friends_list = get_user_friends(event.sender_id, 15)
        friendship_stats = get_friendship_stats(event.sender_id)
        total_friends, total_interactions, best_friend = friendship_stats
        
        if friends_list:
            friends_text = f"👥 Your Friends List (Ranked by Interaction):\n\n"
            
            # Add stats summary
            friends_text += f"📊 Summary:\n"
            friends_text += f"• Total friends: {total_friends}\n"
            friends_text += f"• Total interactions: {total_interactions}\n"
            
            if best_friend:
                friends_text += f"• Best friend: {best_friend[0]} ({best_friend[1]} messages)\n\n"
            else:
                friends_text += "\n"
            
            friends_text += "🏆 Friends Ranking:\n"
            
            for i, (friend_id, weight, last_interaction, display_name, friend_username) in enumerate(friends_list, 1):
                # Add ranking emoji
                if i == 1:
                    rank_emoji = "🥇"
                elif i == 2:
                    rank_emoji = "🥈"
                elif i == 3:
                    rank_emoji = "🥉"
                else:
                    rank_emoji = f"{i}."
                
                # Format last interaction date
                try:
                    last_date = datetime.datetime.strptime(last_interaction, "%Y-%m-%d %H:%M:%S")
                    days_ago = (datetime.datetime.now() - last_date).days
                    if days_ago == 0:
                        time_str = "Today"
                    elif days_ago == 1:
                        time_str = "Yesterday"
                    else:
                        time_str = f"{days_ago} days ago"
                except:
                    time_str = "Recently"
                
                # Determine friendship level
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
                
                friends_text += f"{rank_emoji} {display_name} - {weight} messages\n"
                friends_text += f"   {level} | Last chat: {time_str}\n\n"
                
        else:
            friends_text = (
                "👥 No friends yet! 😔\n\n"
                "💡 To make friends:\n"
                "1. Send messages to other users using /send\n"
                "2. Reply to messages using /replay\n"
                "3. The more you chat, the higher your friendship ranking!\n\n"
                "Start by finding users with /users command (if available) or ask others to register!"
            )
        
        await event.respond(friends_text)
        save_chat_history(event.sender_id, username, "/friends", friends_text, "command", "english")
        logging.info(f'Friends command received from {event.sender_id}')

    # Handler for /info command
    @client.on(events.NewMessage(pattern='/info'))
    async def info_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        
        response_msg = f"This Kryton AI Chat Bot is created in Python with Ollama API (Model: {OLLAMA_MODEL}) and stores chat history in SQLite database."
        await event.respond(response_msg)
        
        # Save to database
        save_chat_history(event.sender_id, username, "/info", response_msg, "command", "english")
        logging.info(f'Info command received from {event.sender_id}')

    # Handler for /help command
    @client.on(events.NewMessage(pattern='/help'))
    async def help_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        
        help_text = (
            "Here are the commands you can use:\n"
            "/start - Start the bot\n"
            "/help - Get help information\n"
            "/info - Get information about the Kryton ChatBot\n"
            "/history - View your recent chat history\n"
            "/stats - View your usage statistics\n"
            "/models - List available Ollama models\n"
            "\n📨 Messaging Commands:\n"
            "/register <display_name> - Register for messaging (e.g., /register John)\n"
            "/send <display_name> <message> - Send message to user (e.g., /send John Hello!)\n"
            "/replay - Reply to the last message you received\n"
            "/unregister - Remove yourself from messaging\n"
            "/inbox - Check your forwarded messages\n"
            "/friends - View your friends list ranked by interaction weight\n"
            "/suggestfriend - Get friend suggestions based on mutual connections\n"
            "\n🌐 Language Commands:\n"
            "/kannada <question> - Get response in Kannada\n"
            "/hindi <question> - Get response in Hindi\n"
            "/tamil <question> - Get response in Tamil\n"
            "/telugu <question> - Get response in Telugu\n"
            "/bengali <question> - Get response in Bengali\n"
            "/marathi <question> - Get response in Marathi\n"
            "/gujarati <question> - Get response in Gujarati\n"
            "\nExample: /kannada IPC codes ಬಗ್ಗೆ ಹೇಳಿ\n"
            "Example: /register MyName\n"
            "Example: /send MyName Hello there!\n"
            "Example: After receiving a message, use /replay to reply back\n"
            "Example: /friends to see who you chat with most\n"
            "Example: /suggestfriend to discover new friends\n"
            "\nYou can also send any message and I'll respond using Ollama AI!"
        )
        await event.respond(help_text)
        
        # Save to database
        save_chat_history(event.sender_id, username, "/help", help_text, "command", "english")
        logging.info(f'Help command received from {event.sender_id}')

    # Handler for /models command
    @client.on(events.NewMessage(pattern='/models'))
    async def models_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        
        try:
            # Get available models from Ollama
            response = requests.get("http://localhost:11434/api/tags", timeout=10)
            if response.status_code == 200:
                models_data = response.json()
                models = models_data.get("models", [])
                
                if models:
                    models_text = "🤖 Available Ollama Models:\n\n"
                    for model in models:
                        name = model.get("name", "Unknown")
                        size = model.get("size", 0)
                        size_gb = round(size / (1024**3), 2) if size > 0 else 0
                        models_text += f"• {name} ({size_gb} GB)\n"
                    models_text += f"\n📍 Currently using: {OLLAMA_MODEL}"
                else:
                    models_text = "No models found. Please install models using 'ollama pull <model_name>'"
            else:
                models_text = "Could not fetch models. Make sure Ollama is running."
                
        except Exception as e:
            logging.error(f"Error fetching models: {e}")
            models_text = "Error fetching available models."
        
        await event.respond(models_text)
        
        # Save to database
        save_chat_history(event.sender_id, username, "/models", models_text, "command", "english")
        logging.info(f'Models command received from {event.sender_id}')

    # Handler for /register command
    @client.on(events.NewMessage(pattern=r'/register (.+)'))
    async def register_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        display_name = event.pattern_match.group(1).strip()
        
        # Validate display name
        if len(display_name) < 2 or len(display_name) > 30:
            response_msg = "❌ Display name must be between 2 and 30 characters."
            await event.respond(response_msg)
            save_chat_history(event.sender_id, username, f"/register {display_name}", response_msg, "command", "english")
            return
        
        # Check for invalid characters (no spaces allowed)
        if not re.match(r'^[a-zA-Z0-9_]+, display_name'):
            response_msg = "❌ Display name can only contain letters, numbers, and underscores (no spaces allowed)."
            await event.respond(response_msg)
            save_chat_history(event.sender_id, username, f"/register {display_name}", response_msg, "command", "english")
            return

        
        # Check if display name is already taken by another user
        existing_user = find_user_by_display_name(display_name)
        if existing_user and existing_user[0] != event.sender_id:
            response_msg = f"❌ Display name '{display_name}' is already taken. Please choose a different name."
            await event.respond(response_msg)
            save_chat_history(event.sender_id, username, f"/register {display_name}", response_msg, "command", "english")
            return
        
        # Register the user
        if register_user(event.sender_id, username, display_name):
            response_msg = f"✅ Successfully registered as '{display_name}'! You can now receive messages from other users."
        else:
            response_msg = "❌ Registration failed. Please try again."
        
        await event.respond(response_msg)
        save_chat_history(event.sender_id, username, f"/register {display_name}", response_msg, "command", "english")
        logging.info(f'Register command received from {event.sender_id}: {display_name}')

    # Handler for /send command - MODIFIED to show username:message format and add replay option
    @client.on(events.NewMessage(pattern=r'/send (\S+) (.+)'))
    async def send_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        
        target_display_name = event.pattern_match.group(1).strip()
        message_content = event.pattern_match.group(2).strip()
        
        # Check if sender is registered
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute('SELECT display_name FROM registered_users WHERE user_id = ? AND is_active = 1', (event.sender_id,))
        sender_result = cursor.fetchone()
        conn.close()
        
        if not sender_result:
            response_msg = "❌ You need to register first using /register <your_name> before sending messages."
            await event.respond(response_msg)
            save_chat_history(event.sender_id, username, f"/send {target_display_name} {message_content}", response_msg, "command", "english")
            return
        
        sender_display_name = sender_result[0]
        
        # Find target user
        target_user = find_user_by_display_name(target_display_name)
        if not target_user:
            response_msg = f"❌ User '{target_display_name}' not found. Use /users to see registered users."
            await event.respond(response_msg)
            save_chat_history(event.sender_id, username, f"/send {target_display_name} {message_content}", response_msg, "command", "english")
            return
        
        target_user_id = target_user[0]
        
        # Can't send to yourself
        if target_user_id == event.sender_id:
            response_msg = "❌ You cannot send a message to yourself!"
            await event.respond(response_msg)
            save_chat_history(event.sender_id, username, f"/send {target_display_name} {message_content}", response_msg, "command", "english")
            return
        
        try:
            # Send message to target user in username:message format with replay option
            forward_message = f"💬 Message from {sender_display_name}:\n{message_content}\n\n📝 Type /replay to reply back to {sender_display_name}"
            await client.send_message(target_user_id, forward_message)
            
            # Confirm to sender
            response_msg = f"✅ Message sent to {target_display_name}!"
            await event.respond(response_msg)
            
            # Save to database
            save_forwarded_message(event.sender_id, target_user_id, message_content, "delivered")
            save_chat_history(event.sender_id, username, f"/send {target_display_name} {message_content}", response_msg, "command", "english")
            
            logging.info(f'Message forwarded: {event.sender_id} -> {target_user_id}')
            
        except Exception as e:
            logging.error(f"Error forwarding message: {e}")
            response_msg = "❌ Failed to send message. The user might have blocked the bot or stopped it."
            await event.respond(response_msg)
            
            # Save failed attempt
            save_forwarded_message(event.sender_id, target_user_id, message_content, "failed")
            save_chat_history(event.sender_id, username, f"/send {target_display_name} {message_content}", response_msg, "command", "english")

    # Handler for /replay command
    @client.on(events.NewMessage(pattern='/replay'))
    async def replay_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        
        # Check if user is registered
        conn = sqlite3.connect(DB_NAME)
        cursor = conn.cursor()
        cursor.execute('SELECT display_name FROM registered_users WHERE user_id = ? AND is_active = 1', (event.sender_id,))
        user_result = cursor.fetchone()
        conn.close()
        
        if not user_result:
            response_msg = "❌ You need to register first using /register <your_name> before using replay."
            await event.respond(response_msg)
            save_chat_history(event.sender_id, username, "/replay", response_msg, "command", "english")
            return
        
        # Get the most recent message received by this user
        try:
            conn = sqlite3.connect(DB_NAME)
            cursor = conn.cursor()
            
            cursor.execute('''
                SELECT fm.from_user_id, ru.display_name, fm.message_content, fm.timestamp
                FROM forwarded_messages fm
                JOIN registered_users ru ON fm.from_user_id = ru.user_id
                WHERE fm.to_user_id = ? AND fm.delivery_status = 'delivered'
                ORDER BY fm.timestamp DESC 
                LIMIT 1
            ''', (event.sender_id,))
            
            last_message = cursor.fetchone()
            conn.close()
            
            if not last_message:
                response_msg = "❌ No messages found to reply to. You haven't received any messages yet."
                await event.respond(response_msg)
                save_chat_history(event.sender_id, username, "/replay", response_msg, "command", "english")
                return
            
            original_sender_id, sender_display_name, original_content, timestamp = last_message
            
            # Save pending reply information
            save_pending_reply(event.sender_id, original_sender_id, original_content)
            
            response_msg = (f"📝 Please type your reply message (not a command):")
            
            await event.respond(response_msg)
            save_chat_history(event.sender_id, username, "/replay", response_msg, "command", "english")
            logging.info(f'Replay command received from {event.sender_id}')
            
        except Exception as e:
            logging.error(f"Error handling replay command: {e}")
            response_msg = "❌ Error retrieving messages to reply to."
            await event.respond(response_msg)
            save_chat_history(event.sender_id, username, "/replay", response_msg, "command", "english")

    # Handler for /unregister command
    @client.on(events.NewMessage(pattern='/unregister'))
    async def unregister_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        
        try:
            conn = sqlite3.connect(DB_NAME)
            cursor = conn.cursor()
            
            cursor.execute('UPDATE registered_users SET is_active = 0 WHERE user_id = ?', (event.sender_id,))
            
            if cursor.rowcount > 0:
                response_msg = "✅ You have been unregistered from the messaging system."
            else:
                response_msg = "❌ You are not registered in the messaging system."
            
            conn.commit()
            conn.close()
            
        except Exception as e:
            logging.error(f"Error unregistering user: {e}")
            response_msg = "❌ Error during unregistration. Please try again."
        
        await event.respond(response_msg)
        save_chat_history(event.sender_id, username, "/unregister", response_msg, "command", "english")
        logging.info(f'Unregister command received from {event.sender_id}')

    # Handler for /inbox command
    @client.on(events.NewMessage(pattern='/inbox'))
    async def inbox_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        
        try:
            conn = sqlite3.connect(DB_NAME)
            cursor = conn.cursor()
            
            # Get recent forwarded messages to this user
            cursor.execute('''
                SELECT fm.message_content, ru.display_name, fm.timestamp 
                FROM forwarded_messages fm
                JOIN registered_users ru ON fm.from_user_id = ru.user_id
                WHERE fm.to_user_id = ? AND fm.delivery_status = 'delivered'
                ORDER BY fm.timestamp DESC 
                LIMIT 10
            ''', (event.sender_id,))
            
            messages = cursor.fetchall()
            conn.close()
            
            if messages:
                inbox_text = "📬 Your Recent Messages:\n\n"
                for i, (content, sender_name, timestamp) in enumerate(messages, 1):
                    content_preview = content[:100] + "..." if len(content) > 100 else content
                    inbox_text += f"{i}. {sender_name}:{content_preview}\n   {timestamp}\n\n"
                inbox_text += "💡 Use /replay to reply to the latest message!"
            else:
                inbox_text = "📭 No messages in your inbox yet."
            
        except Exception as e:
            logging.error(f"Error getting inbox: {e}")
            inbox_text = "❌ Error retrieving your inbox."
        
        await event.respond(inbox_text)
        save_chat_history(event.sender_id, username, "/inbox", inbox_text, "command", "english")
        logging.info(f'Inbox command received from {event.sender_id}')

    # Handler for /history command
    @client.on(events.NewMessage(pattern='/history'))
    async def history_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        
        history = get_user_chat_history(event.sender_id, 5)
        
        if history:
            history_text = "📋 Your recent chat history:\n\n"
            for i, (question, answer, language, timestamp) in enumerate(history, 1):
                # Truncate long messages for display
                q_preview = question[:50] + "..." if len(question) > 50 else question
                a_preview = answer[:50] + "..." if len(answer) > 50 else answer
                lang_flag = f"[{language}]" if language != "english" else ""
                history_text += f"{i}. {lang_flag} Q: {q_preview}\n   A: {a_preview}\n   Time: {timestamp}\n\n"
        else:
            history_text = "No chat history found. Start chatting to build your history!"
        
        await event.respond(history_text)
        
        # Save to database
        save_chat_history(event.sender_id, username, "/history", history_text, "command", "english")
        logging.info(f'History command received from {event.sender_id}')

    # Handler for /stats command
    @client.on(events.NewMessage(pattern='/stats'))
    async def stats_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        
        try:
            conn = sqlite3.connect(DB_NAME)
            cursor = conn.cursor()
            
            # Get chat statistics
            cursor.execute('SELECT COUNT(*) FROM chat_history WHERE user_id = ?', (event.sender_id,))
            total_messages = cursor.fetchone()[0]
            
            cursor.execute('SELECT COUNT(*) FROM image_requests WHERE user_id = ?', (event.sender_id,))
            total_images = cursor.fetchone()[0]
            
            # Get forwarded message stats
            cursor.execute('SELECT COUNT(*) FROM forwarded_messages WHERE from_user_id = ?', (event.sender_id,))
            sent_messages = cursor.fetchone()[0]
            
            cursor.execute('SELECT COUNT(*) FROM forwarded_messages WHERE to_user_id = ?', (event.sender_id,))
            received_messages = cursor.fetchone()[0]
            
            cursor.execute('''
                SELECT timestamp FROM chat_history 
                WHERE user_id = ? 
                ORDER BY timestamp ASC 
                LIMIT 1
            ''', (event.sender_id,))
            first_message = cursor.fetchone()
            
            # Get language usage stats
            cursor.execute('''
                SELECT language, COUNT(*) FROM chat_history 
                WHERE user_id = ? AND message_type = 'text'
                GROUP BY language
                ORDER BY COUNT(*) DESC
            ''', (event.sender_id,))
            language_stats = cursor.fetchall()
            
            # Check if user is registered for messaging
            cursor.execute('SELECT display_name FROM registered_users WHERE user_id = ? AND is_active = 1', (event.sender_id,))
            registration_info = cursor.fetchone()
            
            # NEW: Get friendship stats
            friendship_stats = get_friendship_stats(event.sender_id)
            total_friends, total_interactions, best_friend = friendship_stats
            
            conn.close()
            
            stats_text = f"📊 Your Usage Statistics:\n\n"
            stats_text += f"💬 Total AI messages: {total_messages}\n"
            stats_text += f"🎨 Images generated: {total_images}\n"
            stats_text += f"📤 Messages sent: {sent_messages}\n"
            stats_text += f"📥 Messages received: {received_messages}\n"
            stats_text += f"👥 Total friends: {total_friends}\n"
            stats_text += f"🤝 Total interactions: {total_interactions}\n"
            
            if registration_info:
                stats_text += f"📝 Registered as: {registration_info[0]}\n"
            else:
                stats_text += f"📝 Not registered for messaging\n"
                
            if first_message:
                stats_text += f"📅 First interaction: {first_message[0]}\n"
            
            if best_friend:
                stats_text += f"🏆 Best friend: {best_friend[0]} ({best_friend[1]} messages)\n"
            
            if language_stats:
                stats_text += f"\n🌐 Language Usage:\n"
                for lang, count in language_stats:
                    stats_text += f"• {lang.title()}: {count} messages\n"
            
        except Exception as e:
            logging.error(f"Error getting stats: {e}")
            stats_text = "Sorry, I couldn't retrieve your statistics."
        
        await event.respond(stats_text)
        
        # Save to database
        save_chat_history(event.sender_id, username, "/stats", stats_text, "command", "english")
        logging.info(f'Stats command received from {event.sender_id}')

    # Handler for language-specific commands (e.g., /kannada, /hindi, /tamil)
    @client.on(events.NewMessage(pattern=r'/(\w+) (.+)'))
    async def language_handler(event):
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        
        language = event.pattern_match.group(1).lower()
        question = event.pattern_match.group(2)
        
        # List of supported languages
        supported_languages = ['kannada', 'hindi', 'tamil', 'telugu', 'bengali', 'marathi', 'gujarati']
        
        if language in supported_languages:
            # Get response from Ollama in specified language
            response_text = await get_ollama_response(question, language)
            
            if response_text:
                await event.respond(response_text)
                
                # Save to database with language info
                save_chat_history(event.sender_id, username, question, response_text, "text", language)
            else:
                error_msg = f"Sorry, I couldn't generate a response in {language.title()}."
                await event.respond(error_msg)
                
                # Save error to database
                save_chat_history(event.sender_id, username, question, error_msg, "error", language)
                
            logging.info(f"Language command received from {event.sender_id}: /{language} {question}")
        # If not a supported language, let other handlers process it
        else:
            # Check if it might be a send command that wasn't caught by the pattern
            if language == 'send':
                return  # Let it be handled by other patterns
            return

    # AI response handler for regular messages (not commands)
    @client.on(events.NewMessage)
    async def ai_responder(event):
        # Skip if it's a command (starts with /)
        if event.text.startswith('/'):
            return
        
        user = await event.get_sender()
        username = user.username or user.first_name or "Unknown"
        message = event.text
        
        # Check if user has a pending reply
        pending_reply = get_pending_reply(event.sender_id)
        
        if pending_reply:
            original_sender_id, original_message = pending_reply
            
            # Get replier's display name
            conn = sqlite3.connect(DB_NAME)
            cursor = conn.cursor()
            cursor.execute('SELECT display_name FROM registered_users WHERE user_id = ? AND is_active = 1', (event.sender_id,))
            replier_result = cursor.fetchone()
            conn.close()
            
            if replier_result:
                replier_display_name = replier_result[0]
                
                try:
                    # Send reply to original sender
                    reply_message = f"💬 Reply from {replier_display_name}:\n{message}\n\n📝 Type /replay to reply back to {replier_display_name}"
                    await client.send_message(original_sender_id, reply_message)
                    
                    # Clear pending reply
                    clear_pending_reply(event.sender_id)
                    
                    # Confirm to replier
                    response_msg = f"✅ Your reply has been sent!"
                    await event.respond(response_msg)
                    
                    # Save to database
                    save_forwarded_message(event.sender_id, original_sender_id, message, "delivered")
                    save_chat_history(event.sender_id, username, f"Reply: {message}", response_msg, "reply", "english")
                    
                    logging.info(f'Reply sent: {event.sender_id} -> {original_sender_id}')
                    return
                    
                except Exception as e:
                    logging.error(f"Error sending reply: {e}")
                    response_msg = "❌ Failed to send your reply. Please try again."
                    await event.respond(response_msg)
                    save_chat_history(event.sender_id, username, f"Reply: {message}", response_msg, "error", "english")
                    return
            else:
                # User not registered, clear pending reply and fall through to AI response
                clear_pending_reply(event.sender_id)
        
        # Regular AI response if no pending reply
        response_text = await get_ollama_response(message)
        
        if response_text:
            await event.respond(response_text)
            
            # Save to database
            save_chat_history(event.sender_id, username, message, response_text, "text", "english")
        else:
            error_msg = "Sorry, I couldn't generate a response."
            await event.respond(error_msg)
            
            # Save error to database
            save_chat_history(event.sender_id, username, message, error_msg, "error", "english")
            
        logging.info(f"Message received from {event.sender_id}: {event.text}")

    # Keep the bot running
    await client.run_until_disconnected()

# Run the bot
if __name__ == "__main__":
    print(f"Starting bot with Ollama model: {OLLAMA_MODEL}")
    print("Make sure Ollama is running: ollama serve")
    asyncio.run(main())