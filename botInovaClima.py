import logging
import os
import requests
import asyncio
from datetime import datetime, timedelta
import gspread

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

# --- Configurações Iniciais do Bot ---
TELEGRAM_BOT_TOKEN = ""
OPENWEATHER_API_KEY = ""

# Localizações predefinidas para o projeto InovaClima
LOCATIONS = {
    "sitio": { 
        "name": "Área Rural (Sítio)",
        "latitude": ,
        "longitude": ,
    },
    "centro": {
        "name": "Centro Urbano",
        "latitude": , 
        "longitude": , 
    },
}

# Configurações do Google Sheets
GOOGLE_SHEETS_CREDENTIALS_FILE = "google_sheets_credentials.json" 
GOOGLE_SHEETS_SPREADSHEET_NAME = "InovaClimaPlanilha" 

# Configuração de logging
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s", level=logging.INFO
)
logger = logging.getLogger(__name__)

# Dicionário para armazenar o estado dos chats e timers
chat_states = {}

# Objeto para interagir com o Google Sheets (inicializado no main)
gs_client = None
spreadsheet = None
worksheet = None

# --- Funções para Interagir com Google Sheets ---

def setup_google_sheets():
    """Autentica com o Google Sheets e prepara a planilha."""
    global gs_client, spreadsheet, worksheet
    try:
        # Autentica usando as credenciais da conta de serviço
        gs_client = gspread.service_account(filename=GOOGLE_SHEETS_CREDENTIALS_FILE)
        
        # Abre a planilha pelo nome
        spreadsheet = gs_client.open(GOOGLE_SHEETS_SPREADSHEET_NAME) 
        
        # Seleciona a primeira aba
        worksheet = spreadsheet.sheet1 
        
        # Verifica se o cabeçalho já existe, senão adiciona
        if not worksheet.row_values(1):
            header = ['Timestamp', 'Localizacao', 'Latitude', 'Longitude', 'Temperatura', 'Humidade', 'Descricao']
            worksheet.append_row(header)
            logger.info("Cabeçalho adicionado à planilha Google Sheets.")
        
        logger.info(f"Conectado à planilha Google Sheets: '{GOOGLE_SHEETS_SPREADSHEET_NAME}'") #
        return True
    except Exception as e:
        logger.error(f"Erro ao configurar a integração com o Google Sheets: {e}")
        logger.error(f"Certifique-se de que '{GOOGLE_SHEETS_CREDENTIALS_FILE}' está na mesma pasta, que a planilha '{GOOGLE_SHEETS_SPREADSHEET_NAME}' foi compartilhada com a conta de serviço '{os.environ.get('GOOGLE_SERVICE_ACCOUNT_EMAIL', 'N/A')}'.") #
        return False

def append_row_to_sheet(data):
    """Adiciona uma linha de dados à planilha Google Sheets."""
    if worksheet:
        try:
            worksheet.append_row(data)
            logger.info(f"Dados adicionados ao Google Sheet: {data}")
        except Exception as e:
            logger.error(f"Erro ao adicionar dados à planilha Google Sheets: {e}")
    else:
        logger.warning("Planilha Google Sheets não inicializada. Não foi possível adicionar dados.")

# --- Funções para Obter e Formatar Dados Climáticos ---

async def get_weather_data_and_format(location_key, api_key):
    """
    Função para obter dados climáticos da OpenWeatherMap e formatá-los.
    Retorna uma tupla (mensagem_formatada, dados_para_sheets).
    """
    location_info = LOCATIONS[location_key]
    lat = location_info["latitude"]
    lon = location_info["longitude"]
    loc_name = location_info["name"]

    url = f"http://api.openweathermap.org/data/2.5/weather?lat={lat}&lon={lon}&appid={api_key}&units=metric&lang=pt_br"
    try:
        response = requests.get(url)
        response.raise_for_status() # Lança uma exceção para erros HTTP
        data = response.json()

        # Extraindo dados relevantes
        temperature = data["main"]["temp"]
        humidity = data["main"]["humidity"]
        description = data["weather"][0]["description"]

        # Mensagem formatada para o Telegram
        message = (
            f"☀️ *Clima atual em {loc_name}:*\n"
            f"Temperatura: *{temperature:.1f}°C*\n"
            f"Humidade: *{humidity}%*\n"
            f"Condição: _{description.capitalize()}_"
        )

        # Dados para o Google Sheets
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        sheets_data = [timestamp, loc_name, lat, lon, temperature, humidity, description.capitalize()]

        return message, sheets_data

    except requests.exceptions.RequestException as e:
        logger.error(f"Erro ao obter dados do clima para {loc_name}: {e}")
        return (
            f"Desculpe, não consegui obter os dados do clima para *{loc_name}* no momento. Tente novamente mais tarde.",
            None,
        )
    except KeyError as e:
        logger.error(f"Erro ao processar dados da OpenWeatherMap (chave ausente) para {loc_name}: {e}")
        return (
            f"Desculpe, houve um problema ao interpretar os dados do clima para *{loc_name}*.",
            None,
        )

# --- Funções de Comando do Bot ---

async def send_all_weather_job(context: ContextTypes.DEFAULT_TYPE):
    """
    Função assíncrona para enviar as mensagens de clima de todas as localizações,
    utilizada pelo job de repetição e salva no Google Sheets.
    """
    chat_id = context.job.chat_id
    
    # Envia dados para o Sítio
    sitio_msg, sitio_sheets_data = await get_weather_data_and_format("sitio", OPENWEATHER_API_KEY)
    await context.bot.send_message(chat_id=chat_id, text=sitio_msg, parse_mode="Markdown")
    if sitio_sheets_data:
        append_row_to_sheet(sitio_sheets_data)
    await asyncio.sleep(1) 

    # Envia dados para o Centro
    centro_msg, centro_sheets_data = await get_weather_data_and_format("centro", OPENWEATHER_API_KEY)
    await context.bot.send_message(chat_id=chat_id, text=centro_msg, parse_mode="Markdown")
    if centro_sheets_data:
        append_row_to_sheet(centro_sheets_data)

    # Atualiza o último tempo de envio para o status
    if chat_id in chat_states:
        chat_states[chat_id]["last_sent_time"] = datetime.now()
    logger.info(f"Dados de clima para Sítio e Centro enviados e registrados para chat {chat_id}.")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Inicia o bot e configura o envio repetitivo de dados de ambas as localizações.
    """
    chat_id = update.effective_chat.id
    await update.message.reply_text(
        "Olá! Recebido. Vou enviar os dados climáticos de ambas as localizações imediatamente e depois a cada hora."
    )

    # Remove qualquer job existente para este chat_id
    if chat_id in chat_states and "job" in chat_states[chat_id]:
        chat_states[chat_id]["job"].schedule_removal()
        logger.info(f"Job existente para chat {chat_id} removido.")

    # Adiciona um job para enviar mensagens a cada hora
    job = context.job_queue.run_repeating(
        send_all_weather_job,
        interval=timedelta(hours=1),
        first=0, # Envia imediatamente
        chat_id=chat_id,
        name=f"all_weather_job_{chat_id}"
    )
    chat_states[chat_id] = {"job": job, "last_sent_time": datetime.now()}
    logger.info(f"Novo job de clima (Sítio e Centro) agendado para chat {chat_id}.")


async def stop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Para o envio repetitivo de dados.
    """
    chat_id = update.effective_chat.id
    if chat_id in chat_states and "job" in chat_states[chat_id]:
        chat_states[chat_id]["job"].schedule_removal()
        del chat_states[chat_id]
        await update.message.reply_text("Envio de dados climáticos interrompido com sucesso!")
        logger.info(f"Job de clima para chat {chat_id} interrompido.")
    else:
        await update.message.reply_text("Não há nenhum envio de dados climáticos ativo para parar.")


async def status(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Mostra o tempo restante para o próximo envio.
    """
    chat_id = update.effective_chat.id
    if chat_id in chat_states and "job" in chat_states[chat_id]:
        last_sent_time = chat_states[chat_id]["last_sent_time"]
        time_since_last_sent = datetime.now() - last_sent_time
        time_until_next_send = timedelta(hours=1) - time_since_last_sent

        if time_until_next_send.total_seconds() > 0:
            total_seconds = int(time_until_next_send.total_seconds())
            hours = total_seconds // 3600
            minutes = (total_seconds % 3600) // 60
            seconds = total_seconds % 60
            await update.message.reply_text(
                f"Próximo envio de dados (Sítio e Centro) em: *{hours}h {minutes}m {seconds}s*."
            )
        else:
            await update.message.reply_text("O próximo envio (Sítio e Centro) está sendo processado ou será em breve.")
    else:
        await update.message.reply_text("Nenhum envio de dados climáticos ativo. Use /start para iniciar.")


async def send_now(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """
    Envia os dados climáticos imediatamente para ambas as localizações sem interferir na contagem.
    """
    chat_id = update.effective_chat.id
    await update.message.reply_text("Enviando dados climáticos de ambas as localizações agora...")
    
    # Envia dados para o Sítio
    sitio_msg, sitio_sheets_data = await get_weather_data_and_format("sitio", OPENWEATHER_API_KEY)
    await context.bot.send_message(chat_id=chat_id, text=sitio_msg, parse_mode="Markdown")
    if sitio_sheets_data:
        append_row_to_sheet(sitio_sheets_data)
    
    # Pequena pausa entre as mensagens
    await asyncio.sleep(1) 

    # Envia dados para o Centro
    centro_msg, centro_sheets_data = await get_weather_data_and_format("centro", OPENWEATHER_API_KEY)
    await context.bot.send_message(chat_id=chat_id, text=centro_msg, parse_mode="Markdown")
    if centro_sheets_data:
        append_row_to_sheet(centro_sheets_data)
    logger.info(f"Comando /enviar usado no chat {chat_id}.")


async def clima_sitio(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Envia dados climáticos apenas para a localização do Sítio."""
    chat_id = update.effective_chat.id
    await update.message.reply_text("Obtendo clima para o Sítio...")
    sitio_msg, sitio_sheets_data = await get_weather_data_and_format("sitio", OPENWEATHER_API_KEY)
    await context.bot.send_message(chat_id=chat_id, text=sitio_msg, parse_mode="Markdown")
    if sitio_sheets_data:
        append_row_to_sheet(sitio_sheets_data)
    logger.info(f"Comando /clima_sitio usado no chat {chat_id}.")


async def clima_centro(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Envia dados climáticos apenas para a localização do Centro."""
    chat_id = update.effective_chat.id
    await update.message.reply_text("Obtendo clima para o Centro Urbano...")
    centro_msg, centro_sheets_data = await get_weather_data_and_format("centro", OPENWEATHER_API_KEY)
    await context.bot.send_message(chat_id=chat_id, text=centro_msg, parse_mode="Markdown")
    if centro_sheets_data:
        append_row_to_sheet(centro_sheets_data)
    logger.info(f"Comando /clima_centro usado no chat {chat_id}.")


# --- Função Principal para Iniciar o Bot ---

def main() -> None:
    """Inicia o bot."""
    # Tenta configurar o Google Sheets
    if not setup_google_sheets():
        logger.error("Falha ao configurar o Google Sheets. O bot continuará funcionando, mas não gravará dados na planilha.")

    application = Application.builder().token(TELEGRAM_BOT_TOKEN).build()

    # Adiciona os handlers para os comandos
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("stop", stop))
    application.add_handler(CommandHandler("status", status))
    application.add_handler(CommandHandler("enviar", send_now))
    application.add_handler(CommandHandler("clima_sitio", clima_sitio)) # Novo comando
    application.add_handler(CommandHandler("clima_centro", clima_centro)) # Novo comando

    # Inicia o polling para receber atualizações do Telegram
    logger.info("Bot iniciando o polling...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
