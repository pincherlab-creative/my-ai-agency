import os
import logging
import tempfile
import random
import asyncio
import urllib.parse
import json
import aiohttp
from datetime import datetime
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.types import FSInputFile
from openai import OpenAI
from pypdf import PdfReader
import docx

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
DEEPSEEK_KEY = os.getenv("DEEPSEEK_KEY")
GROQ_KEY = os.getenv("GROQ_KEY")
HF_TOKEN = os.getenv("HF_TOKEN") # <--- Новый ключ для Hugging Face

ADMIN_ID = 7172384171 
DATA_DIR = "/data"

logging.basicConfig(level=logging.INFO)

client = OpenAI(api_key=DEEPSEEK_KEY, base_url="https://api.deepseek.com")
audio_client = OpenAI(api_key=GROQ_KEY, base_url="https://api.groq.com/openai/v1")

bot = Bot(token=TELEGRAM_TOKEN)
dp = Dispatcher()

SYSTEM_PROMPT = """Ты — PincherLab, цифровое рекламное агентство полного цикла. 
Твоя команда: Менеджер (Даша), Креативный директор (Саша), Копирайтер (Паша), Арт-директор (Наташа), Дизайнер (Глаша).
Если к тебе обращаются по имени, отвечай от лица этого специалиста. Если просто ставят задачу — отвечай как Даша."""

active_client = {}

TOPICS = [
    "Современные тренды в диджитал-рекламе 2024-2025",
    "Как работают лучшие рекламные кампании на фестивале Каннские Львы",
    "Психология потребителя: почему люди покупают",
    "Нейминг: как создавать бренды, которые запоминаются",
]

def get_client_file(client_name):
    if not os.path.exists(DATA_DIR):
        os.makedirs(DATA_DIR)
    return os.path.join(DATA_DIR, f"{client_name}.json")

def save_history(client_name, history):
    with open(get_client_file(client_name), "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=2)

def load_history(client_name):
    file_path = get_client_file(client_name)
    if os.path.exists(file_path):
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)
    return []

def get_knowledge_base():
    try:
        with open("knowledge.txt", "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return "База знаний пока пуста."

def create_word_document(text: str) -> str:
    doc = docx.Document()
    for paragraph in text.split('\n'):
        if paragraph.strip():
            doc.add_paragraph(paragraph)
    file_path = "report.docx"
    doc.save(file_path)
    return file_path

async def daily_report_scheduler():
    while True:
        now = datetime.now()
        if now.hour == 9 and now.minute == 0:
            await send_daily_report(ADMIN_ID)
            await asyncio.sleep(60)
        else:
            await asyncio.sleep(30)

async def send_daily_report(chat_id: int):
    topic = random.choice(TOPICS)
    prompt = f"Ты — Саша (Креативный директор). Проведи исследование на тему: '{topic}'. Напиши краткий отчет (до 1000 символов). Выдели 3 главных инсайта."
    try:
        response = client.chat.completions.create(model="deepseek-chat", messages=[{"role": "user", "content": prompt}])
        report = response.choices[0].message.content
        text = f"☀️ *Утренний отчет PincherLab*\n\n*Тема:* {topic}\n\n{report}"
        max_length = 4000
        for i in range(0, len(text), max_length):
            chunk = text[i:i + max_length]
            await bot.send_message(chat_id, chunk, parse_mode="Markdown")
    except Exception as e:
        print(f"Ошибка отчета: {e}")

# --- КОМАНДЫ ---
@dp.message(Command("clients"))
async def list_clients(message: types.Message):
    if not os.path.exists(DATA_DIR):
        await message.answer("Пока нет ни одного клиента.")
        return
    files = [f.replace(".json", "") for f in os.listdir(DATA_DIR) if f.endswith(".json")]
    if not files:
        await message.answer("Пока нет ни одного клиента.")
    else:
        client_list = "\n".join([f"• {f}" for f in files])
        await message.answer(f"📁 *Твои клиенты:*\n{client_list}", parse_mode="Markdown")

@dp.message(Command("new_client"))
async def new_client(message: types.Message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Напиши имя клиента: /new_client Кофейня")
        return
    client_name = parts[1].strip()
    active_client[message.from_user.id] = client_name
    save_history(client_name, [])
    await message.answer(f"✅ Клиент *{client_name}* создан и выбран.", parse_mode="Markdown")

@dp.message(Command("switch"))
async def switch_client(message: types.Message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Напиши имя клиента: /switch Кофейня")
        return
    client_name = parts[1].strip()
    if os.path.exists(get_client_file(client_name)):
        active_client[message.from_user.id] = client_name
        await message.answer(f"🔄 Переключился на клиента *{client_name}*.", parse_mode="Markdown")
    else:
        await message.answer(f"Клиент *{client_name}* не найден. Создай его через /new_client", parse_mode="Markdown")

@dp.message(Command("delete_client"))
async def delete_client(message: types.Message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Напиши имя клиента: /delete_client Кофейня")
        return
    client_name = parts[1].strip()
    file_path = get_client_file(client_name)
    if os.path.exists(file_path):
        os.remove(file_path)
        if active_client.get(message.from_user.id) == client_name:
            active_client[message.from_user.id] = None
        await message.answer(f"🗑️ Клиент *{client_name}* удален.", parse_mode="Markdown")
    else:
        await message.answer(f"Клиент *{client_name}* не найден.")

@dp.message(Command("word"))
async def get_word_report(message: types.Message):
    await message.answer("📝 Готовлю документ Word...")
    user_id = message.from_user.id
    client_name = active_client.get(user_id)
    if not client_name:
        await message.answer("Сначала выбери или создай клиента (/new_client или /switch).")
        return
    
    history = load_history(client_name)
    if len(history) > 1:
        last_answer = history[-1]["content"]
        file_path = create_word_document(last_answer)
        document = FSInputFile(file_path, filename=f"{client_name}_Report.docx")
        await message.answer_document(document, caption=f"Документ готов!")
        os.remove(file_path)
    else:
        await message.answer("По этому клиенту пока нет ответов.")

@dp.message(Command("start"))
async def start(message: types.Message):
    active_client[message.from_user.id] = None
    await message.answer(
        "👋 Привет! Я твое ИИ-агентство *PincherLab*.\n\n"
        "Команды:\n"
        "/new_client Имя — создать клиента\n"
        "/switch Имя — переключиться\n"
        "/clients — список всех\n"
        "/word — последний ответ в Word\n"
        "/delete_client Имя — удалить",
        parse_mode="Markdown"
    )

@dp.message(Command("reset"))
async def reset(message: types.Message):
    client_name = active_client.get(message.from_user.id)
    if client_name:
        save_history(client_name, [])
        await message.answer(f"🧹 Память клиента *{client_name}* очищена.", parse_mode="Markdown")
    else:
        await message.answer("🧹 Память очищена.")

# --- ОБРАБОТЧИКИ ---
@dp.message(lambda message: message.document and message.document.mime_type == "application/pdf")
async def handle_pdf(message: types.Message):
    user_id = message.from_user.id
    client_name = active_client.get(user_id)
    if not client_name:
        await message.answer("Сначала выбери клиента (/new_client или /switch).")
        return
    
    await message.answer("📄 Читаю PDF-файл...")
    try:
        file_id = message.document.file_id
        file = await bot.get_file(file_id)
        file_path = file.file_path
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as temp_file:
            await bot.download_file(file_path, temp_file.name)
            temp_file_name = temp_file.name
        reader = PdfReader(temp_file_name)
        text_content = ""
        for page in reader.pages:
            text_content += page.extract_text() + "\n"
        os.remove(temp_file_name)
        if not text_content.strip():
            await message.answer("В этом PDF нет текста.")
            return
        prompt = f"Я отправил тебе PDF-файл. Вот его содержимое:\n\n{text_content[:8000]}\n\nПроанализируй и задай вопросы."
        await process_text(message, prompt, user_id, client_name)
    except Exception as e:
        await message.answer(f"Ошибка чтения PDF: {e}")

@dp.message(lambda message: message.voice is not None)
async def handle_voice(message: types.Message):
    user_id = message.from_user.id
    client_name = active_client.get(user_id)
    if not client_name:
        await message.answer("Сначала выбери клиента (/new_client или /switch).")
        return
        
    await message.answer("🎤 Слушаю голосовое...")
    try:
        file_id = message.voice.file_id
        file = await bot.get_file(file_id)
        file_path = file.file_path
        with tempfile.NamedTemporaryFile(suffix=".ogg", delete=False) as temp_file:
            await bot.download_file(file_path, temp_file.name)
            temp_file_name = temp_file.name
        with open(temp_file_name, "rb") as audio_file:
            transcript = audio_client.audio.transcriptions.create(model="whisper-large-v3", file=audio_file)
        os.remove(temp_file_name)
        text_from_voice = transcript.text
        await message.answer(f"📝 Я услышал: «{text_from_voice}»\n\nКоманда думает...")
        await process_text(message, text_from_voice, user_id, client_name)
    except Exception as e:
        await message.answer(f"Ошибка распознавания: {e}")

# --- ГЕНЕРАЦИЯ КАРТИНОК ЧЕРЕЗ HUGGING FACE ---
@dp.message()
async def handle_message(message: types.Message):
    user_id = message.from_user.id
    client_name = active_client.get(user_id)
    if not client_name:
        await message.answer("Сначала выбери клиента (/new_client или /switch).")
        return
    
    text = message.text.lower()
    
    if "нарисуй" in text or "сгенерируй" in text or "визуал" in text:
        await message.answer("🎨 Наташа (Арт-директор) придумывает концепт...")
        
        # Просим DeepSeek сделать промпт
        prompt_for_ai = f"Создай детальный промпт на английском для нейросети-художника (без текста на картинке). Запрос: {message.text}. Ответь только английским текстом промпта."
        
        try:
            response = client.chat.completions.create(
                model="deepseek-chat",
                messages=[{"role": "user", "content": prompt_for_ai}]
            )
            english_prompt = response.choices[0].message.content.strip()
            
            # Запрос к Hugging Face
            API_URL = "https://api-inference.huggingface.co/models/black-forest-labs/FLUX.1-schnell"
            headers = {"Authorization": f"Bearer {HF_TOKEN}"}
            payload = {"inputs": english_prompt}
            
            async with aiohttp.ClientSession() as session:
                async with session.post(API_URL, headers=headers, json=payload, timeout=60) as resp:
                    if resp.status == 200:
                        img_data = await resp.read()
                        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as temp_img:
                            temp_img.write(img_data)
                            temp_img_name = temp_img.name
                        
                        photo = FSInputFile(temp_img_name, filename="concept.png")
                        await message.answer_photo(
                            photo=photo, 
                            caption=f"Визуальный концепт от Наташи готов! 🎨\n\n_Промпт: {english_prompt}_", 
                            parse_mode="Markdown"
                        )
                        os.remove(temp_img_name)
                    else:
                        error_text = await resp.text()
                        await message.answer(f"Ошибка Hugging Face: {error_text}")
                        
        except Exception as e:
            await message.answer(f"Ошибка: {e}")
    else:
        await message.answer("Даша (Менеджер) думает...")
        await process_text(message, message.text, user_id, client_name)

async def process_text(message: types.Message, text: str, user_id: int, client_name: str):
    try:
        knowledge = get_knowledge_base()
        full_system_prompt = f"{SYSTEM_PROMPT}\n\nБаза знаний:\n{knowledge}\n\nКлиент: {client_name}"
        
        history = load_history(client_name)
        messages = [{"role": "system", "content": full_system_prompt}]
        
        for msg in history[-10:]:
            messages.append(msg)
            
        messages.append({"role": "user", "content": text})

        response = client.chat.completions.create(model="deepseek-chat", messages=messages)
        answer = response.choices[0].message.content
        
        history.append({"role": "user", "content": text})
        history.append({"role": "assistant", "content": answer})
        save_history(client_name, history)

        max_length = 4000
        for i in range(0, len(answer), max_length):
            chunk = answer[i:i + max_length]
            await message.answer(chunk)
    except Exception as e:
        await message.answer(f"Ошибка мозга: {e}")

async def main():
    asyncio.create_task(daily_report_scheduler())
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
