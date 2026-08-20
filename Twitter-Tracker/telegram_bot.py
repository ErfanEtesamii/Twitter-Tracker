"""Admin-only Telegram bot for managing monitoring projects."""
import csv
import json
import logging
import os
import tempfile

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from models import Project
from utils import split_free_text_usernames

logger = logging.getLogger(__name__)

UPLOAD_DIR = "data/uploads"


class TelegramBot:
    def __init__(self, token, admin_ids, project_manager, storage, sheets, notifier, monitor_ref):
        self.token = token
        self.admin_ids = set(str(x) for x in admin_ids)
        self.pm = project_manager
        self.storage = storage
        self.sheets = sheets
        self.notifier = notifier
        self.monitor_ref = monitor_ref
        self.pending = {}
        self.upload_state = {}
        os.makedirs(UPLOAD_DIR, exist_ok=True)

    def is_admin(self, update: Update) -> bool:
        return bool(update.effective_user) and str(update.effective_user.id) in self.admin_ids

    def build_app(self):
        app = Application.builder().token(self.token).build()
        app.add_handler(CommandHandler("start", self.start))
        app.add_handler(CommandHandler("help", self.help))
        app.add_handler(CommandHandler("projects", self.projects))
        app.add_handler(CommandHandler("status", self.status))
        app.add_handler(CommandHandler("health", self.health))
        app.add_handler(CommandHandler("reload", self.reload))
        app.add_handler(CommandHandler("addproject", self.addproject))
        app.add_handler(CommandHandler("removeproject", self.removeproject))
        app.add_handler(CommandHandler("enable", self.enable))
        app.add_handler(CommandHandler("disable", self.disable))
        app.add_handler(CommandHandler("addregex", self.addregex))
        app.add_handler(CommandHandler("removeregex", self.removeregex))
        app.add_handler(CommandHandler("setchats", self.setchats))
        app.add_handler(CommandHandler("addusers", self.addusers))
        app.add_handler(CommandHandler("removeusers", self.removeusers))
        app.add_handler(CommandHandler("importusers", self.importusers))
        app.add_handler(CommandHandler("export", self.export_cmd))
        app.add_handler(CommandHandler("broadcast", self.broadcast))
        app.add_handler(CallbackQueryHandler(self.on_callback))
        app.add_handler(MessageHandler(filters.Document.ALL | filters.TEXT, self.on_message))
        return app

    # ---------------------------------------------------------------- basic

    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        kb = [
            [InlineKeyboardButton("Projects", callback_data="projects"), InlineKeyboardButton("Status", callback_data="status")],
            [InlineKeyboardButton("Health", callback_data="health"), InlineKeyboardButton("Reload", callback_data="reload")],
        ]
        await update.message.reply_text("Hi! I'm your monitor bot. Pick an action:", reply_markup=InlineKeyboardMarkup(kb))

    async def help(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        text = (
            "/projects /status /health /reload\n"
            "/addproject /removeproject /enable /disable\n"
            "/addregex /removeregex /setchats\n"
            "/addusers /removeusers /importusers\n"
            "/export /broadcast"
        )
        await update.message.reply_text(text)

    async def projects(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        lines = [
            f"• {p.name} | {'ON' if p.enabled else 'OFF'} | "
            f"users={len(p.usernames)} | regex={len(p.regexes)} | chats={len(p.chat_ids)}"
            for p in self.pm.list_projects()
        ]
        await update.message.reply_text("\n".join(lines) if lines else "No projects defined yet.")

    async def status(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        cache = self.storage.load_cache()
        await update.message.reply_text(
            f"Projects: {len(self.pm.list_projects())}\n"
            f"Sent cache: {len(cache.get('sent', []))}\n"
            f"Last runs: {len(cache.get('last_run', {}))}"
        )

    async def health(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.is_admin(update):
            return
        txt = [
            "✅ Bot health",
            f"Projects loaded: {len(self.pm.list_projects())}",
            f"Admin count: {len(self.admin_ids)}",
            f"Pending actions: {len(self.pending)}",
            f"Upload states: {len(self.upload_state)}",
        ]
        await update.message.reply_text("\n".join(txt))

    async def reload(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.is_admin(update):
            return
        self.pm.reload()
        await update.message.reply_text("Reloaded.")

    # ------------------------------------------------------------ projects

    async def addproject(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.is_admin(update):
            return
        self.pending[update.effective_user.id] = {"action": "addproject"}
        await update.message.reply_text("Send: name|sheet_id|ws_title|chat_id1,chat_id2|regex1,regex2")

    async def removeproject(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.is_admin(update):
            return
        if not context.args:
            await update.message.reply_text("Usage: /removeproject <name>")
            return
        ok = self.pm.remove_project(context.args[0])
        await update.message.reply_text("Removed." if ok else "Not found.")

    async def enable(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.is_admin(update):
            return
        if not context.args:
            await update.message.reply_text("Usage: /enable <name>")
            return
        ok = self.pm.toggle(context.args[0], True)
        await update.message.reply_text("Enabled." if ok else "Not found.")

    async def disable(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.is_admin(update):
            return
        if not context.args:
            await update.message.reply_text("Usage: /disable <name>")
            return
        ok = self.pm.toggle(context.args[0], False)
        await update.message.reply_text("Disabled." if ok else "Not found.")

    # -------------------------------------------------------------- regex

    async def addregex(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.is_admin(update):
            return
        if len(context.args) < 2:
            await update.message.reply_text("Usage: /addregex <project> <regex>")
            return
        proj, regex = context.args[0], " ".join(context.args[1:])
        ok = self.pm.add_regex(proj, regex)
        await update.message.reply_text("Added." if ok else "Not found.")

    async def removeregex(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.is_admin(update):
            return
        if len(context.args) < 2:
            await update.message.reply_text("Usage: /removeregex <project> <regex>")
            return
        proj, regex = context.args[0], " ".join(context.args[1:])
        ok = self.pm.remove_regex(proj, regex)
        await update.message.reply_text("Removed." if ok else "Not found.")

    # ---------------------------------------------------------------- chats

    async def setchats(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.is_admin(update):
            return
        if len(context.args) < 2:
            await update.message.reply_text("Usage: /setchats <project> <chat1,chat2>")
            return
        proj, chats = context.args[0], context.args[1].split(",")
        ok = self.pm.set_chat_ids(proj, chats)
        await update.message.reply_text("Updated." if ok else "Not found.")

    # ------------------------------------------------------------ usernames

    async def addusers(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.is_admin(update):
            return
        if not context.args:
            await update.message.reply_text("Usage: /addusers <project>")
            return
        self.pending[update.effective_user.id] = {"action": "addusers", "project": context.args[0]}
        await update.message.reply_text("Send usernames separated by spaces, commas, or new lines.")

    async def removeusers(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.is_admin(update):
            return
        if not context.args:
            await update.message.reply_text("Usage: /removeusers <project>")
            return
        self.pending[update.effective_user.id] = {"action": "removeusers", "project": context.args[0]}
        await update.message.reply_text("Send usernames to remove.")

    async def importusers(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.is_admin(update):
            return
        if not context.args:
            await update.message.reply_text("Usage: /importusers <project>")
            return
        if not self.pm.get(context.args[0]):
            await update.message.reply_text("Project not found.")
            return
        self.upload_state[update.effective_user.id] = {"action": "importusers", "project": context.args[0]}
        await update.message.reply_text("Now send a .txt or .csv file with usernames in column/line 1.")

    # ------------------------------------------------------- export/broadcast

    async def export_cmd(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.is_admin(update):
            return
        data = self.storage.load_projects()
        with tempfile.NamedTemporaryFile(mode="w", delete=False, suffix=".json", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            path = f.name
        try:
            with open(path, "rb") as f:
                await update.message.reply_document(document=f, filename="projects_export.json")
        finally:
            os.unlink(path)

    async def broadcast(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not self.is_admin(update):
            return
        if not context.args:
            await update.message.reply_text("Usage: /broadcast <message>")
            return
        msg = " ".join(context.args)
        for chat_id in self.admin_ids:
            self.notifier.send(chat_id, self.notifier.escape(msg))
        await update.message.reply_text("Broadcast sent.")

    # -------------------------------------------------------------- routing

    async def on_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        await q.answer()
        handlers = {
            "projects": self.projects,
            "status": self.status,
            "health": self.health,
            "reload": self.reload,
        }
        handler = handlers.get(q.data)
        if handler:
            await handler(update, context)

    async def on_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not self.is_admin(update):
            return
        uid = update.effective_user.id

        if update.message.document and uid in self.upload_state:
            await self._handle_upload(update, uid)
            return

        if uid in self.pending:
            await self._handle_pending_text(update, uid)

    async def _handle_upload(self, update: Update, uid: int):
        state = self.upload_state.pop(uid)
        document = update.message.document
        file = await document.get_file()
        path = os.path.join(UPLOAD_DIR, f"upload_{uid}_{document.file_name}")
        await file.download_to_drive(path)

        try:
            users = self._read_usernames_from_file(path)
        except Exception as exc:
            logger.exception("Failed to parse uploaded username file")
            await update.message.reply_text(f"Could not read that file: {exc}")
            return
        finally:
            try:
                os.remove(path)
            except OSError:
                pass

        if state["action"] == "importusers":
            ok = self.pm.add_users(state["project"], users)
            await update.message.reply_text(f"Imported {len(users)} usernames." if ok else "Project not found.")

    @staticmethod
    def _read_usernames_from_file(path):
        rows = []
        if path.endswith(".csv"):
            with open(path, newline="", encoding="utf-8") as f:
                for row in csv.reader(f):
                    rows.extend(row)
        else:
            with open(path, "r", encoding="utf-8") as f:
                rows = f.read().splitlines()
        return split_free_text_usernames("\n".join(rows))

    async def _handle_pending_text(self, update: Update, uid: int):
        state = self.pending.pop(uid)
        project = state.get("project", "")

        if state["action"] == "addproject":
            await self._do_addproject(update)
        elif state["action"] == "addusers":
            users = split_free_text_usernames(update.message.text or "")
            ok = self.pm.add_users(project, users)
            await update.message.reply_text(f"Added {len(users)} usernames." if ok else "Project not found.")
        elif state["action"] == "removeusers":
            users = split_free_text_usernames(update.message.text or "")
            ok = self.pm.remove_users(project, users)
            await update.message.reply_text(f"Removed {len(users)} usernames." if ok else "Project not found.")

    async def _do_addproject(self, update: Update):
        try:
            name, sheet_id, ws_title, chat_ids, regexes = update.message.text.split("|")
            p = Project(
                name=name.strip(),
                source_sheet_id=sheet_id.strip(),
                source_ws_title=ws_title.strip(),
                sent_sheet_id="",
                sent_ws_title="sent_all",
                chat_ids=[x.strip() for x in chat_ids.split(",") if x.strip()],
                regexes=[x.strip() for x in regexes.split(",") if x.strip()],
            )
            self.pm.add_project(p)
            await update.message.reply_text(f"Project '{p.name}' added.")
        except ValueError:
            await update.message.reply_text(
                "Invalid format. Expected: name|sheet_id|ws_title|chat_id1,chat_id2|regex1,regex2"
            )
