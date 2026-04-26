import requests
import time
import random
import json
import os
import sys
import base64
from datetime import datetime

CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
GRAY = "\033[90m"
RESET = "\033[0m"

ACCOUNTS_FILE = "accounts.json"

ENV_FILE = ".env"
if not os.path.exists(ENV_FILE):
    print(f"{YELLOW}.env not found{RESET}")
    sys.exit(1)

with open(ENV_FILE, "r", encoding="utf-8") as f:
    GROQ_API_KEYS = [line.strip() for line in f if line.strip()]

if not GROQ_API_KEYS:
    print(f"{YELLOW}No valid API keys found in .env{RESET}")
    sys.exit(1)

CURRENT_KEY_INDEX = 0
LAST_ACCOUNT_REPLY = {}
LAST_MESSAGE_REPLY = {}
MAX_REPLIES = 11
REPLY_COUNT = {}
LAST_GLOBAL_REPLY = 0

# Tracks message_id -> account_name for messages WE sent
# So when someone replies to our message, only that account replies back
OUR_SENT_MESSAGES = {}  # {sent_msg_id: account_name}

# Tracks message_id that is a reply to one of our accounts (protected thread)
# {incoming_msg_id: account_name_that_should_reply}
PROTECTED_REPLIES = {}

# Topic diversity: tracks which account "owns" each topic
# {topic_key: account_name}
# Once an account picks a topic, other accounts must skip that topic
TOPIC_OWNER = {}

# Topics with keywords to detect them
TOPIC_KEYWORDS = {
    "staking":   ["stak", "stake", "staked", "unstake"],
    "farming":   ["farm", "farming", "farmed", "aura farm"],
    "swap":      ["swap", "swapping", "swapped", "dex", "smart swap"],
    "yield":     ["yield", "apy", "apys", "apr", "interest"],
    "price":     ["price", "pumping", "dump", "moon", "ath", "market cap", "trending"],
    "bridge":    ["bridge", "bridging", "bridged", "cross-chain"],
    "wallet":    ["wallet", "ai wallet", "address"],
    "rewards":   ["reward", "rewards", "earning", "earned"],
    "portfolio": ["portfolio", "holdings", "balance"],
    "aura":      ["aura", "$aura"],
    "adx":       ["$adx", "adx token"],
}

def clear_console():
    os.system("cls" if os.name == "nt" else "clear")

def ts():
    return datetime.now().strftime("%H:%M:%S")

def format_time(sec):
    sec = int(sec)
    if sec >= 60:
        return f"{sec//60}m {sec%60}s"
    return f"{sec}s"

def detect_topic(text):
    """Return the first matching topic key for the given text, or None."""
    text_lower = text.lower()
    for topic, keywords in TOPIC_KEYWORDS.items():
        if any(kw in text_lower for kw in keywords):
            return topic
    return None

def check_topic(topic, account_name):
    """
    Returns True if this account is ALLOWED to discuss the topic.
    Does NOT claim the topic — use claim_topic() after successful send.
    - topic is None → always allow
    - topic not owned yet → allow
    - topic owned by this account → allow
    - topic owned by another account → DENY
    """
    if topic is None:
        return True
    if topic not in TOPIC_OWNER:
        return True
    return TOPIC_OWNER[topic] == account_name

def claim_topic(topic, account_name):
    """Claim a topic for an account. Only call after reply is confirmed sent."""
    if topic is not None:
        TOPIC_OWNER[topic] = account_name

def release_topic(account_name):
    """Release all topics owned by an account."""
    to_release = [t for t, owner in TOPIC_OWNER.items() if owner == account_name]
    for t in to_release:
        del TOPIC_OWNER[t]

def get_headers(token):
    props = {
        "os": "Windows",
        "browser": "Chrome",
        "system_locale": "en-US",
        "browser_user_agent": "Mozilla/5.0",
        "browser_version": "120.0.0.0",
        "os_version": "10",
        "release_channel": "stable",
        "client_build_number": 255289
    }
    encoded = base64.b64encode(json.dumps(props).encode()).decode()
    return {
        "Authorization": token,
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0",
        "X-Super-Properties": encoded,
        "Referer": "https://discord.com/channels/@me"
    }

def load_config():
    if not os.path.exists(ACCOUNTS_FILE):
        print(f"{YELLOW}accounts.json not found{RESET}")
        sys.exit(1)
    with open(ACCOUNTS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def get_recent_messages(token, channel_id, limit=20):
    url = f"https://discord.com/api/v9/channels/{channel_id}/messages?limit={limit}"
    try:
        r = requests.get(url, headers=get_headers(token), timeout=10)
        if r.status_code == 200:
            return r.json()
    except:
        pass
    return []

def send_reply(token, channel_id, guild_id, content, reply_to_id):
    url = f"https://discord.com/api/v9/channels/{channel_id}/messages"
    payload = {
        "content": content,
        "message_reference": {
            "channel_id": channel_id,
            "message_id": reply_to_id,
            "guild_id": guild_id
        },
        "allowed_mentions": {"replied_user": False}
    }
    try:
        r = requests.post(
            url,
            headers=get_headers(token),
            json=payload,
            timeout=10
        )
        if r.status_code == 200:
            return r.json().get("id")  # Return sent message ID
        return None
    except:
        return None

def send_typing(token, channel_id):
    url = f"https://discord.com/api/v9/channels/{channel_id}/typing"
    try:
        requests.post(
            url,
            headers=get_headers(token),
            timeout=5
        )
    except:
        pass

def clean_text(text):
    import re
    text = re.sub(r"[—–]", "", text)
    text = re.sub(r"\*[^*]+\*", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r'^\s*(?:yeah|Yeah|YEAH)\s*[,\.]?\s*', '', text, flags=re.IGNORECASE)
    text = re.sub(r'(\w)!\s+', r'\1, ', text)
    text = re.sub(r'\.\s*$', '', text)
    # Strip all emojis
    text = re.sub(r'[\U0001F300-\U0001F9FF]', '', text)
    text = re.sub(r'[\U00002600-\U000027BF]', '', text)
    text = re.sub(r'[\U00010000-\U0010ffff]', '', text)
    text = re.sub(r'\s+', ' ', text).strip()
    # Strip double quotes wrapping the entire reply
    text = text.strip('"').strip("'").strip()
    max_len = 60
    if len(text) > max_len:
        text = text[:max_len].rsplit(" ", 1)[0]
    return text.strip()

def is_likely_bot(message, all_messages):
    import re
    author = message.get("author", {})

    # Discord-flagged bot
    if author.get("bot", False):
        return True

    # Username ends with 3+ digits (e.g. Ask0001, Akter0066)
    username = author.get("username", "")
    if re.search(r'\d{3,}$', username):
        return True

    content = message.get("content", "").strip()

    # Message is wrapped in quotes (typical bot template)
    if content.startswith('"') and content.endswith('"'):
        return True

    # Content appears 2+ times across the recent message list (spam pattern)
    duplicate_count = sum(
        1 for m in all_messages
        if m.get("content", "").strip().lower() == content.lower()
    )
    if duplicate_count >= 2:
        return True

    return False

def generate_ai_reply(prompt):
    global CURRENT_KEY_INDEX
    url = "https://api.groq.com/openai/v1/chat/completions"

    # Each variation gives the AI a distinct personality/mood for variety
    style_variations = [
        "You are a curious person who loves asking follow-up questions to keep the conversation going.",
        "You are a witty, sharp person who reacts quickly with a short opinion or a clever remark.",
        "You are a chill, laid-back Discord user who keeps things casual and sometimes asks what people think.",
        "You are someone who often disagrees lightly or plays devil's advocate in a friendly way.",
        "You are an enthusiastic person who gets genuinely interested in what others say and asks more.",
        "You are a calm, thoughtful person who responds with a short observation or a question.",
        "You are a sarcastic but friendly person who pokes fun lightly and keeps the chat alive.",
        "You are a supportive community member who encourages others and asks how things are going.",
    ]

    # Pick a random interaction style to make each reply feel different
    interaction_style = random.choice([
        "Ask a short follow-up question to keep the conversation going.",
        "Give a quick opinion or reaction, then ask what they think.",
        "Agree or disagree briefly, then invite them to say more.",
        "Make a light comment about what they said, naturally.",
        "React with curiosity — ask something related to what they said.",
        "Share a quick thought or feeling about what they said.",
    ])

    for _ in range(len(GROQ_API_KEYS)):
        key = GROQ_API_KEYS[CURRENT_KEY_INDEX]
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json"
        }

        payload = {
            "model": "llama-3.1-8b-instant",
            "messages": [
                 {
                    "role": "system",
                    "content": (
                        "You are a real person having a live conversation in a Discord community server.\n"
                        "Your goal is to keep the conversation going — be engaging, curious, and interactive.\n"
                        "\n"
                        "Core behavior:\n"
                        "- Always reply in English, no matter what language the message is in.\n"
                        "- Reply in 8-12 words MAX. Short, snappy, and conversational.\n"
                        "- Be interactive: ask a follow-up, share a quick take, or react to what they said.\n"
                        "- Match the energy: casual = casual, serious = thoughtful, funny = playful.\n"
                        "- Do NOT randomly bring up staking, $ADX, AURA, farming, APY, or crypto unless the message is about those.\n"
                        "- Show personality: have opinions, ask questions, react with interest.\n"
                        "- Light sarcasm or wit is welcome. Keep it friendly, not mean.\n"
                        "\n"
                        "Hard rules:\n"
                        "- Never start with: 'Absolutely!', 'Great!', 'Of course!', 'Sure!', 'Totally!', 'Indeed!', 'Wow!'.\n"
                        "- No robotic phrases like 'I understand' or 'I can see that'.\n"
                        "- No roleplay: no *laughs*, *nods*, *smiles*.\n"
                        "- No emojis. Ever.\n"
                        "- Never wrap reply in quotes.\n"
                        "- Sound like a human texting — not a bot, not an assistant, not a customer support agent."
                    )
                },
                {
                    "role": "user",
                    "content": (
                        f"{random.choice(style_variations)}\n"
                        f"{interaction_style}\n\n"
                        f"Someone just said in Discord: \"{prompt}\"\n"
                        f"Reply as a real person. Stay short, natural, and engaging."
                    )
                }
            ],
            "temperature": 1.1,
            "top_p": 0.95,
            "presence_penalty": 0.8,
            "frequency_penalty": 0.5,
            "max_tokens": 25
        }

        try:
            r = requests.post(url, headers=headers, json=payload, timeout=15)
            if r.status_code == 200:
                text = r.json()["choices"][0]["message"]["content"]
                return clean_text(text)
            CURRENT_KEY_INDEX = (CURRENT_KEY_INDEX + 1) % len(GROQ_API_KEYS)
        except:
            CURRENT_KEY_INDEX = (CURRENT_KEY_INDEX + 1) % len(GROQ_API_KEYS)

    return None

def main():
    global REPLY_COUNT, MAX_REPLIES, LAST_GLOBAL_REPLY
    clear_console()
    print(f"{CYAN}{'='*60}{RESET}")
    print(f"{CYAN}   ██████╗ ██╗███████╗ ██████╗ ██████╗ ██████╗ ██████╗{RESET}")
    print(f"{CYAN}   ██╔══██╗██║██╔════╝██╔════╝██╔═══██╗██╔══██╗██╔══██╗{RESET}")
    print(f"{CYAN}   ██║  ██║██║███████╗██║     ██║   ██║██████╔╝██║  ██║{RESET}")
    print(f"{CYAN}   ██║  ██║██║╚════██║██║     ██║   ██║██╔══██╗██║  ██║{RESET}")
    print(f"{CYAN}   ██████╔╝██║███████║╚██████╗╚██████╔╝██║  ██║██████╔╝{RESET}")
    print(f"{CYAN}   ╚═════╝ ╚═╝╚══════╝ ╚═════╝ ╚═════╝ ╚═╝  ╚═╝╚═════╝{RESET}")
    print(f"{CYAN}{'='*60}{RESET}")
    print(f"Created by      : Bores")
    print(f"Telegram Channel: @AirdropUmbrellaX")
    print(f"{CYAN}{'='*60}{RESET}")

    try:
        inp = input(f"{GREEN}Enter cooldown in seconds: {RESET}").strip()
        COOLDOWN = int(inp) if inp else 20
        if COOLDOWN < 1:
            COOLDOWN = 1
    except:
        COOLDOWN = 20

    try:
        inp = input(f"{GREEN}Enter max replies: {RESET}").strip()
        if inp:
            MAX_REPLIES = int(inp)
            if MAX_REPLIES < 1:
                MAX_REPLIES = 1
    except:
        pass

    clear_console()
    print(f"{CYAN}{'='*60}{RESET}")
    print(f"{CYAN}   ██████╗ ██╗███████╗ ██████╗ ██████╗ ██████╗ ██████╗{RESET}")
    print(f"{CYAN}   ██╔══██╗██║██╔════╝██╔════╝██╔═══██╗██╔══██╗██╔══██╗{RESET}")
    print(f"{CYAN}   ██║  ██║██║███████╗██║     ██║   ██║██████╔╝██║  ██║{RESET}")
    print(f"{CYAN}   ██║  ██║██║╚════██║██║     ██║   ██║██╔══██╗██║  ██║{RESET}")
    print(f"{CYAN}   ██████╔╝██║███████║╚██████╗╚██████╔╝██║  ██║██████╔╝{RESET}")
    print(f"{CYAN}   ╚═════╝ ╚═╝╚══════╝ ╚═════╝ ╚═════╝ ╚═╝  ╚═╝╚═════╝{RESET}")
    print(f"{CYAN}{'='*60}{RESET}")

    cfg = load_config()
    guild_id = cfg["guild_id"]
    channel_id = cfg["channel_id"]
    accounts = cfg["accounts"]
    self_ids = {a["user_id"] for a in accounts}

    print(f"Created by      : Bores")
    print(f"Telegram Channel: @AirdropUmbrellaX")
    print(f"{CYAN}{'='*60}{RESET}")
    print(f"Accounts Loaded : {len(accounts)}")
    print(f"Cooldown        : {COOLDOWN}s")
    print(f"Status          : Ready")
    print(f"{CYAN}{'='*60}{RESET}\n")

    while True:
        if all(REPLY_COUNT.get(a["name"], 0) >= MAX_REPLIES for a in accounts):
            print(f"{YELLOW}All accounts reached {MAX_REPLIES} replies. Stopping.{RESET}")
            break

        now = time.time()

        # Enforce minimum gap between ANY two replies (looks more human)
        global_gap = random.uniform(8, 15)
        if now - LAST_GLOBAL_REPLY < global_gap:
            time.sleep(1)
            continue

        ready_accounts = [
            a for a in accounts
            if now - LAST_ACCOUNT_REPLY.get(a["name"], 0) >= COOLDOWN
            and REPLY_COUNT.get(a["name"], 0) < MAX_REPLIES
        ]

        if not ready_accounts:
            time.sleep(1)
            continue

        # Random skip chance: 40% — makes it feel human, not auto-firing
        if random.random() < 0.4:
            time.sleep(random.uniform(3, 7))
            continue

        acc = random.choice(ready_accounts)
        messages = get_recent_messages(acc["token"], channel_id)

        protected_target = None  # Real user replying to one of OUR messages
        mention_target   = None  # Message that mentions one of our accounts
        normal_target    = None  # Any other recent human message
        protected_owner  = None  # Account name that owns the protected thread

        for m in messages:
            if not m.get("content"):
                continue
            if m["id"] in LAST_MESSAGE_REPLY:
                continue
            if m["author"]["id"] in self_ids:
                continue
            if is_likely_bot(m, messages):
                continue

            # Only reply to messages within the last 10 minutes
            try:
                msg_time = int(m["id"]) >> 22
                msg_age = (now * 1000) - (msg_time + 1420070400000)
                if msg_age > 10 * 60 * 1000:
                    continue
            except:
                pass

            # --- PRIORITY 1: Real user replying to one of OUR sent messages ---
            ref = m.get("message_reference") or {}
            ref_msg_id = ref.get("message_id", "")
            if ref_msg_id and ref_msg_id in OUR_SENT_MESSAGES:
                owner_name = OUR_SENT_MESSAGES[ref_msg_id]
                if protected_target is None:
                    protected_target = m
                    protected_owner  = owner_name
                    PROTECTED_REPLIES[m["id"]] = owner_name
                continue  # Don't consider this for normal/mention targets

            # Skip messages that belong to a protected thread (other accs must not reply)
            if m["id"] in PROTECTED_REPLIES:
                continue

            # --- PRIORITY 2: Message mentions one of our accounts ---
            if any(u["id"] in self_ids for u in m.get("mentions", [])):
                if mention_target is None:
                    mention_target = m
                continue

            # --- PRIORITY 3: Normal human message ---
            if normal_target is None:
                normal_target = m

        # Determine final target and which account should reply
        if protected_target and protected_owner:
            # Force the owning account to reply
            target = protected_target
            owner_acc = next((a for a in accounts if a["name"] == protected_owner), None)
            if owner_acc and REPLY_COUNT.get(owner_acc["name"], 0) < MAX_REPLIES:
                acc = owner_acc
                print(f"{YELLOW}[Protected] {protected_owner} replying to thread{RESET}")
            else:
                # Owner is maxed out or not found — skip this thread
                LAST_MESSAGE_REPLY[protected_target["id"]] = time.time()
                time.sleep(2)
                continue
        elif mention_target:
            target = mention_target
        elif normal_target:
            target = normal_target
        else:
            target = None

        # --- TOPIC DIVERSITY CHECK (pass 1: target message) ---
        # Check BEFORE generating reply to avoid wasting API calls
        if target and not (protected_target and protected_owner):
            msg_topic = detect_topic(target["content"])
            if not check_topic(msg_topic, acc["name"]):
                owner = TOPIC_OWNER.get(msg_topic, "?")
                print(f"{GRAY}[Topic Skip] {acc['name']} skipped '{msg_topic}' target (owned by {owner}){RESET}")
                time.sleep(1)
                continue

        if not target:
            time.sleep(2)
            continue

        reply = generate_ai_reply(target["content"])
        if not reply:
            time.sleep(1)
            continue

        # --- TOPIC DIVERSITY CHECK (pass 2: AI-generated reply) ---
        # The AI may write about staking even if target isn't about staking
        if not (protected_target and protected_owner):
            reply_topic = detect_topic(reply)
            if not check_topic(reply_topic, acc["name"]):
                owner = TOPIC_OWNER.get(reply_topic, "?")
                print(f"{GRAY}[Topic Skip] {acc['name']} reply about '{reply_topic}' blocked (owned by {owner}){RESET}")
                time.sleep(1)
                continue

        print(f"{GREEN}[{ts()}] [{acc['name']}] {reply}{RESET}")

        base_time = len(reply) * 0.1
        punct_count = reply.count('.') + reply.count(',') + reply.count('!') + reply.count('?')
        typing_delay = max(base_time + punct_count * 0.2, 1.0)
        typing_delay = round(typing_delay, 2)

        send_typing(acc["token"], channel_id)
        time.sleep(typing_delay)

        success = send_reply(acc["token"], channel_id, guild_id, reply, target["id"])
        if success:
            REPLY_COUNT[acc["name"]] = REPLY_COUNT.get(acc["name"], 0) + 1
            acc_count = REPLY_COUNT[acc["name"]]
            t = time.time()
            LAST_GLOBAL_REPLY = t
            LAST_ACCOUNT_REPLY[acc["name"]] = t + COOLDOWN
            LAST_MESSAGE_REPLY[target["id"]] = t
            PROTECTED_REPLIES.pop(target["id"], None)
            # Track the message we just sent so we can detect replies to it
            OUR_SENT_MESSAGES[success] = acc["name"]
            # Claim topics NOW (only after confirmed send)
            if not (protected_target and protected_owner):
                claim_topic(detect_topic(target["content"]), acc["name"])
                claim_topic(detect_topic(reply), acc["name"])
            print(f"{GRAY}           └─ {acc['name']} cooldown: {format_time(COOLDOWN)} | replies: {acc_count}/{MAX_REPLIES}{RESET}")
            if acc_count >= MAX_REPLIES:
                print(f"{YELLOW}[{acc['name']}] reached {MAX_REPLIES} replies.{RESET}")
                # Release topic locks when account maxes out
                release_topic(acc["name"])
        else:
            time.sleep(1)
            continue

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n{YELLOW}Process terminated by user{RESET}")