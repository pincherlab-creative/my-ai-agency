import os
import logging
import tempfile
import random
import asyncio
import json
import sqlite3
import urllib.parse
import aiohttp
from datetime import datetime
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from aiogram.types import FSInputFile
from openai import OpenAI
from pypdf import PdfReader
import docx
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas
from pptx import Presentation

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
DEEPSEEK_KEY = os.getenv("DEEPSEEK_KEY")
GROQ_KEY = os.getenv("GROQ_KEY")

ADMIN_ID = 7172384171 
DATA_DIR = "/data"
DB_PATH = os.path.join(DATA_DIR, "agency.db")

logging.basicConfig(level=logging.INFO)

client = OpenAI(api_key=DEEPSEEK_KEY, base_url="https://api.deepseek.com")
audio_client = OpenAI(api_key=GROQ_KEY, base_url="https://api.groq.com/openai/v1")

bot = Bot(token=TELEGRAM_TOKEN)
dp = Dispatcher()

SYSTEM_PROMPT = """Ты — PincherLab, цифровое рекламное агентство полного цикла. 
Твоя команда: Менеджер (Даша), Креативный директор (Саша), Копирайтер (Паша), Арт-директор (Наташа), Дизайнер (Глаша).
Ты общаешься с Владельцем (Боссом). Отвечай профессионально, но живо, как крутая команда."""

active_client = {}

TOPICS = [
    "Современные тренды в диджитал-рекламе 2024-2025",
    "Как работают лучшие рекламные кампании на фестивале Каннские Львы",
    "Психология потребителя: почему люди покупают",
    "Нейминг: как создавать бренды, которые запоминаются",
]

def init_db():
    if not os.path.exists(DATA_DIR):
        os.makedirs(DATA_DIR)
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS clients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE,
            history TEXT
        )
    ''')
    conn.commit()
    conn.close()

def save_history(client_name, history):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    history_json = json.dumps(history, ensure_ascii=False)
    cursor.execute('''
        INSERT INTO clients (name, history) VALUES (?, ?)
        ON CONFLICT(name) DO UPDATE SET history=excluded.history
    ''', (client_name, history_json))
    conn.commit()
    conn.close()

def load_history(client_name):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('SELECT history FROM clients WHERE name = ?', (client_name,))
    row = cursor.fetchone()
    conn.close()
    if row:
        return json.loads(row[0])
    return []

def get_all_clients():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('SELECT name FROM clients')
    rows = cursor.fetchall()
    conn.close()
    return [row[0] for row in rows]

def delete_client_db(client_name):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('DELETE FROM clients WHERE name = ?', (client_name,))
    conn.commit()
    conn.close()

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

def create_pdf_document(text: str, client_name: str) -> str:
    file_path = f"{client_name}_Offer.pdf"
    c = canvas.Canvas(file_path, pagesize=letter)
    width, height = letter
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, height - 50, f"PincherLab: Offer for {client_name}")
    c.setFont("Helvetica", 11)
    text_object = c.beginText(50, height - 80)
    text_object.setLeading(14)
    lines = text.split('\n')
    for line in lines:
        words = line.split(' ')
        current_line = ""
        for word in words:
            if len(current_line) + len(word) < 80:
                current_line += word + " "
            else:
                text_object.textLine(current_line)
                current_line = word + " "
        text_object.textLine(current_line)
    c.drawText(text_object)
    c.save()
    return file_path

def create_presentation(text: str, client_name: str) -> str:
    prs = Presentation()
    title_slide_layout = prs.slide_layouts[0]
    slide = prs.slides.add_slide(title_slide_layout)
    title = slide.shapes.title
    subtitle = slide.placeholders[1]
    title.text = f"Стратегия для {client_name}"
    subtitle.text = "Подготовлено агентством PincherLab"
    
    paragraphs = [p for p in text.split('\n') if p.strip()]
    for i in range(0, len(paragraphs), 4):
        bullet_slide_layout = prs.slide_layouts[1]
        slide = prs.slides.add_slide(bullet_slide_layout)
        shapes = slide.shapes
        title_shape = shapes.title
        title_shape.text = paragraphs[i][:50] 
        body_shape = shapes.placeholders[1]
        tf = body_shape.text_frame
        for p in paragraphs[i+1:i+4]:
            p_obj = tf.add_paragraph()
            p_obj.text = p
            p_obj.level = 0
            
    file_path = f"{client_name}_Presentation.pptx"
    prs.save(file_path)
    return file_path

async def summarize_history(client_name, history):
    if len(history) < 12:
        return history
    
    old_messages = history[:-6]
    text_to_summarize = "\n".join([f"{msg['role']}: {msg['content']}" for msg in old_messages])
    prompt = f"Сделай краткую выжимку (резюме) этого диалога с клиентом. Выдели главное: о чем договорились, какие детали брифа важны, какие идеи обсуждали. Пиши тезисно.\n\nДиалог:\n{text_to_summarize}"
    
    try:
        response = client.chat.completions.create(
            model="deepseek-chat",
            messages=[{"role": "user", "content": prompt}]
        )
        summary = response.choices[0].message.content
        new_history = [{"role": "system", "content": f"[КРАТКОЕ РЕЗЮМЕ]:\n{summary}"}]
        new_history.extend(history[-6:])
        save_history(client_name, new_history)
        return new_history
    except Exception as e:
        print(f"Ошибка выжимки: {e}")
        return history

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

@dp.message(Command("clients"))
async def list_clients(message: types.Message):
    files = get_all_clients()
    if not files:
        await message.answer("Пока нет ни одного клиента.")
    else:
        client_list = "\n".join([f"• {f}" for f in files])
        await message.answer(f"📁 Твои клиенты:\n{client_list}")

@dp.message(Command("new_client"))
async def new_client(message: types.Message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Напиши имя клиента: /new_client Кофейня")
        return
    client_name = parts[1].strip()
    active_client[message.from_user.id] = client_name
    save_history(client_name, [])
    await message.answer(f"✅ Клиент {client_name} создан и выбран.")

@dp.message(Command("switch"))
async def switch_client(message: types.Message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Напиши имя клиента: /switch Кофейня")
        return
    client_name = parts[1].strip()
    if client_name in get_all_clients():
        active_client[message.from_user.id] = client_name
        await message.answer(f"🔄 Переключился на клиента {client_name}.")
    else:
        await message.answer(f"Клиент {client_name} не найден. Создай его через /new_client")

@dp.message(Command("delete_client"))
async def delete_client(message: types.Message):
    parts = message.text.split(maxsplit=1)
    if len(parts) < 2:
        await message.answer("Напиши имя клиента: /delete_client Кофейня")
        return
    client_name = parts[1].strip()
    if client_name in get_all_clients():
        delete_client_db(client_name)
        if active_client.get(message.from_user.id) == client_name:
            active_client[message.from_user.id] = None
        await message.answer(f"🗑️ Клиент {client_name} удален из базы данных.")
    else:
        await message.answer(f"Клиент {client_name} не найден.")

@dp.message(Command("word"))
async def get_word_report(message: types.Message):
    await message.answer("📝 Готовлю документ Word...")
    user_id = message.from_user.id
    client_name = active_client.get(user_id, "Агентство")
    
    history = load_history(client_name)
    if len(history) > 1:
        last_answer = history[-1]["content"]
        file_path = create_word_document(last_answer)
        document = FSInputFile(file_path, filename=f"{client_name}_Report.docx")
        await message.answer_document(document, caption=f"Документ Word готов!")
        os.remove(file_path)
    else:
        await message.answer("Пока нет ответов для сохранения.")

@dp.message(Command("pdf"))
async def get_pdf_report(message: types.Message):
    await message.answer("📄 Готовлю красивое PDF-предложение...")
    user_id = message.from_user.id
    client_name = active_client.get(user_id, "Агентство")
    
    history = load_history(client_name)
    if len(history) > 1:
        last_answer = history[-1]["content"]
        try:
            file_path = create_pdf_document(last_answer, client_name)
            document = FSInputFile(file_path, filename=f"{client_name}_Offer.pdf")
            await message.answer_document(document, caption=f"PDF-предложение готово!")
            os.remove(file_path)
        except Exception as e:
            await message.answer(f"Ошибка создания PDF: {e}")
    else:
        await message.answer("Пока нет ответов для сохранения.")

@dp.message(Command("ppt"))
async def get_ppt_report(message: types.Message):
    await message.answer("📊 Собираю презентацию...")
    user_id = message.from_user.id
    client_name = active_client.get(user_id, "Агентство")
    
    history = load_history(client_name)
    if len(history) > 1:
        last_answer = history[-1]["content"]
        try:
            file_path = create_presentation(last_answer, client_name)
            document = FSInputFile(file_path, filename=f"{client_name}_Presentation.pptx")
            await message.answer_document(document, caption=f"Презентация готова! 📊")
            os.remove(file_path)
        except Exception as e:
            await message.answer(f"Ошибка создания PPTX: {e}")
    else:
        await message.answer("Пока нет ответов для сохранения.")

@dp.message(Command("start"))
async def start(message: types.Message):
    active_client[message.from_user.id] = None
    await message.answer(
        "👋 Привет, Босс! Я твое ИИ-агентство *PincherLab*.\n\n"
        "Я работаю в режиме 'Офис', если не выбран клиент.\n\n"
        "Команды:\n"
        "/new_client Имя — создать клиента\n"
        "/switch Имя — переключиться на клиента\n"
        "/clients — список всех\n"
        "/word, /pdf, /ppt — документы\n"
        "/delete_client Имя — удалить",
        parse_mode="Markdown"
    )

@dp.message(Command("reset"))
async def reset(message: types.Message):
    client_name = active_client.get(message.from_user.id, "Агентство")
    save_history(client_name, [])
    await message.answer(f"🧹 Память очищена.")

@dp.message(lambda message: message.document and message.document.mime_type == "application/pdf")
async def handle_pdf(message: types.Message):
    user_id = message.from_user.id
    client_name = active_client.get(user_id, "Агентство")
    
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
    client_name = active_client.get(user_id, "Агентство")
        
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

@dp.message()
async def handle_message(message: types.Message):
    user_id = message.from_user.id
    client_name = active_client.get(user_id, "Агентство")
    
    text = message.text.lower()
    
    if "нарисуй" in text or "сгенерируй" in text or "визуал" in text:
        await message.answer("🎨 Наташа (Арт-директор) придумывает концепт...")
        prompt_for_ai = f"Создай детальный промпт на английском для нейросети-художника (без текста на картинке). Запрос: {message.text}. Ответь только английским текстом промпта."
        try:
            response = client.chat.completions.create(
                model="deepseek-chat",
                messages=[{"role": "user", "content": prompt_for_ai}]
            )
            english_prompt = response.choices[0].message.content.strip()
            encoded_prompt = urllib.parse.quote(english_prompt)
            image_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width=1024&height=1024&nologo=true&model=flux"
            
            async with aiohttp.ClientSession() as session:
                async with session.get(image_url, timeout=60) as resp:
                    if resp.status == 200:
                        img_data = await resp.read()
                        with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as temp_img:
                            temp_img.write(img_data)
                            temp_img_name = temp_img.name
                        
                        photo = FSInputFile(temp_img_name, filename="concept.jpg")
                        await message.answer_photo(
                            photo=photo, 
                            caption=f"Визуальный концепт от Наташи готов! 🎨\n\n_Промпт: {english_prompt}_", 
                            parse_mode="Markdown"
                        )
                        os.remove(temp_img_name)
                    else:
                        await message.answer("Не удалось скачать картинку. Попробуй еще раз.")
            
            history = load_history(client_name)
            history.append({"role": "user", "content": message.text})
            history.append({"role": "assistant", "content": f"[Сгенерирован визуал] {english_prompt}"})
            save_history(client_name, history)
            
        except Exception as e:
            await message.answer(f"Ошибка рисования: {e}")
    else:
        await message.answer("Даша (Менеджер) думает...")
        await process_text(message, message.text, user_id, client_name)

async def process_text(message: types.Message, text: str, user_id: int, client_name: str):
    try:
        knowledge = get_knowledge_base()
        full_system_prompt = f"{SYSTEM_PROMPT}\n\nБаза знаний:\n{knowledge}\n\nКонтекст: {client_name}"
        
        history = load_history(client_name)
        history = await summarize_history(client_name, history)
        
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
    init_db() 
    asyncio.create_task(daily_report_scheduler())
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())
